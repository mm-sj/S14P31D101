"""[S14P31D101-301] 음성 파이프라인 e2e 병목 측정 — push-to-talk 실시간 벤치.

운영 설정 그대로:
    - STT: faster-whisper small / cpu / int8 / ko (main.py:82-87 동등)
    - LLM: qwen2.5:7b-instruct-q4_K_M (Ollama /api/chat, llm.reason.OllamaReasoner 동등 페이로드)
    - System prompt: llm.prompt_v3.SYSTEM_PROMPT_V3

기본 모드(cold): 운영 실태(KEEP_ALIVE=0). 매 호출 cold load.
--llm-warm: 페이로드에 keep_alive=5m 추가 → 모델 상주 강제. 순수 추론 시간 측정용.

운영 음성 파이프라인 모듈은 import만 하고 코드 변경 0건.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx
import numpy as np
import sounddevice as sd

from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.reason import DEFAULT_MODEL, DEFAULT_PORT
from llm.validation import validate_response_with_status
from voice.stt_whisper import WhisperSTT

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280  # 80ms @ 16kHz, voice_pipeline.py와 동일

DEFAULT_HOST = "127.0.0.1"  # §2 Q2 — 같은 기기 측정이라 루프백 권장
DEFAULT_OUTPUT_DIR = Path(__file__).parent / "results"

# §2 Q4 — dummy perception 1개 고정 (컵 1개 책상 위)
DUMMY_PERCEPTION: dict[str, Any] = {
    "objects": [
        {"object_id": "obj_001", "name": "컵", "position": "책상", "flags": {}}
    ]
}

RECOMMENDED_UTTERANCES = [
    "안녕",
    "멈춰",
    "고마워",
    "컵 치워줘",
    "수건 접어줘",
    "펜 정리해줘",
    "노트북 위에 수건 좀 덮어줄래",
    "지금 책상 위에 뭐가 있어",
    "안녕 컵 치워줘 고마워",
    "어 음 그러니까 컵을 치워줘",
]


# ─────────────────────────────── stdin 안전 입력 ───────────────────────────────


def safe_input(prompt: str = "") -> str:
    """UTF-8 안전 input.

    PortAudio 활성 + 한글 IME 입력 등으로 multi-byte 시퀀스가 잘려 들어와도
    UnicodeDecodeError 발생 없이 처리. 디코딩 실패 시 ? 치환 + stderr 경고.

    S14P31D101-302 Phase 3 크래시 재발 방지 (S14P31D101-305).
    """
    if prompt:
        print(prompt, end="", flush=True)
    line = sys.stdin.buffer.readline()
    decoded = line.decode("utf-8", errors="replace").rstrip("\n")
    if "�" in decoded:
        print(
            f"  [warn] 입력 디코딩 일부 실패. 받은 값: {decoded!r}",
            file=sys.stderr,
            flush=True,
        )
    return decoded


# ─────────────────────────────── 마이크 캡처 ───────────────────────────────


class PushToTalkMic:
    """sd.InputStream을 사이클 내내 켜두고 recording 플래그로 적재 토글."""

    def __init__(self, device: int | None) -> None:
        self._device = device
        self._chunks: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._recording = threading.Event()
        self._stream: sd.InputStream | None = None

    def __enter__(self) -> "PushToTalkMic":
        self._stream = sd.InputStream(
            device=self._device,
            channels=1,
            dtype="float32",  # §2 Q1 — 운영 voice_pipeline.py:119와 일치
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SAMPLES,
            callback=self._cb,
        )
        self._stream.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _cb(self, indata, frames, time_info, status) -> None:
        # under/overrun(status)은 무시 — 운영 voice_pipeline.py:111 패턴
        if not self._recording.is_set():
            return
        with self._lock:
            self._chunks.append(indata[:, 0].copy())

    def start_recording(self) -> None:
        with self._lock:
            self._chunks.clear()
        self._recording.set()

    def stop_recording(self) -> list[np.ndarray]:
        self._recording.clear()
        with self._lock:
            chunks = list(self._chunks)
            self._chunks.clear()
        return chunks


# ─────────────────────────────── 측정 단위 함수 ───────────────────────────────


def transcribe_with_timing(stt: WhisperSTT, chunks: list[np.ndarray]) -> tuple[str, float]:
    """STT 강제 finalize 측정. (text, stt_ms) 반환. 빈 chunks면 (\"\", 0.0)."""
    if not chunks:
        return "", 0.0

    done = threading.Event()
    result: list[str] = []

    def on_text(text: str) -> None:
        result.append(text)
        done.set()

    t0 = time.perf_counter()
    stt.start_session(on_text=on_text)
    for ch in chunks:
        stt.feed(ch)
    stt.stop_session()  # endpoint 미도달 케이스 대비 강제 finalize
    if not done.wait(timeout=30.0):
        # transcribe 워커 스레드가 30초 안에 안 끝남 — 비정상
        raise RuntimeError("STT timeout (30s)")
    t1 = time.perf_counter()
    return result[0], (t1 - t0) * 1000.0


def build_payload(
    stt_text: str, model: str, *, warm: bool, think: Optional[bool] = None
) -> dict[str, Any]:
    """OllamaReasoner.reason()과 동등한 페이로드 구성. 코드 변경 없이 동일성 유지.

    think (S14P31D101-302): None이면 페이로드 미주입(운영 동작 동일).
    qwen3 같은 thinking-native 모델에서는 False 명시해야 format=json과 충돌 회피.
    """
    command = {"source": "stt", "text": stt_text}
    user_payload = json.dumps(
        {"context": DUMMY_PERCEPTION, "command": command}, ensure_ascii=False
    )
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT_V3},
            {"role": "user", "content": user_payload},
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 100},
    }
    if warm:
        payload["keep_alive"] = "5m"
    if think is not None:
        payload["think"] = think
    return payload


def call_llm_with_timing(
    url: str, payload: dict[str, Any], timeout: float = 60.0
) -> tuple[str, float]:
    """LLM 호출. (raw_content, llm_ms) 반환. 비-200이면 본문 포함 RuntimeError."""
    t0 = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(
                f"ollama HTTP {resp.status_code}: {resp.text[:500]}"
            )
        content = resp.json()["message"]["content"]
    t1 = time.perf_counter()
    return content, (t1 - t0) * 1000.0


def parse_llm_with_timing(content: str) -> tuple[dict[str, Any], bool, float]:
    """validate_response_with_status 시간 측정. (obj, valid, parse_ms)."""
    t0 = time.perf_counter()
    obj, valid = validate_response_with_status(content)
    t1 = time.perf_counter()
    return obj, valid, (t1 - t0) * 1000.0


# ─────────────────────────────── 사이클 ───────────────────────────────


def run_cycle(
    stt: WhisperSTT,
    mic: PushToTalkMic,
    *,
    cycle: int,
    llm_url: str,
    llm_model: str,
    llm_warm: bool,
    llm_think: Optional[bool] = None,
) -> dict[str, Any]:
    """한 사이클 실행 — push-to-talk 녹음 + STT + LLM + parse 측정."""
    cycle_record: dict[str, Any] = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "cycle": cycle,
        "warmup": False,
        "llm_warm": llm_warm,
        "llm_think": llm_think,
        "label": "",
        "audio_duration_ms": None,
        "stt_text": None,
        "stt_ms": None,
        "llm_ms": None,
        "llm_parse_ms": None,
        "llm_response": None,
        "llm_valid": None,
        "total_ms": None,
        "skipped_empty": False,
        "error": None,
    }

    try:
        safe_input("\n[ENTER] 녹음 시작…")
        mic.start_recording()
        safe_input("[ENTER] 녹음 종료…")
        chunks = mic.stop_recording()

        if chunks:
            total_samples = sum(len(c) for c in chunks)
            cycle_record["audio_duration_ms"] = round(
                total_samples / SAMPLE_RATE * 1000.0, 1
            )

        # STT
        try:
            text, stt_ms = transcribe_with_timing(stt, chunks)
            cycle_record["stt_text"] = text
            cycle_record["stt_ms"] = round(stt_ms, 1)
        except Exception as e:
            cycle_record["error"] = f"stt: {e!r}"
            return cycle_record

        if not text.strip():
            cycle_record["skipped_empty"] = True
            return cycle_record

        # LLM
        try:
            payload = build_payload(text, llm_model, warm=llm_warm, think=llm_think)
            content, llm_ms = call_llm_with_timing(llm_url, payload)
            cycle_record["llm_ms"] = round(llm_ms, 1)
        except Exception as e:
            cycle_record["error"] = f"llm: {e!r}"
            return cycle_record

        # Parse
        try:
            obj, valid, parse_ms = parse_llm_with_timing(content)
            cycle_record["llm_parse_ms"] = round(parse_ms, 2)
            cycle_record["llm_response"] = obj
            cycle_record["llm_valid"] = valid
        except Exception as e:
            cycle_record["error"] = f"parse: {e!r}"
            return cycle_record

        cycle_record["total_ms"] = round(
            cycle_record["stt_ms"] + cycle_record["llm_ms"] + cycle_record["llm_parse_ms"],
            1,
        )

    except Exception as e:
        cycle_record["error"] = f"cycle: {e!r}"

    return cycle_record


# ─────────────────────────────── 워밍업 ───────────────────────────────


def warmup_stt(stt: WhisperSTT) -> None:
    """짧은 톤으로 STT 모델 가중치 적재. has_speech=True 트리거."""
    # 1초 사인 톤(440Hz, amplitude 0.05) — RMS > VAD_RMS_THRESHOLD(0.005) 보장
    t = np.linspace(0, 1.0, SAMPLE_RATE, endpoint=False, dtype=np.float32)
    tone = (np.sin(2 * np.pi * 440 * t) * 0.05).astype(np.float32)
    chunks = [tone[i : i + CHUNK_SAMPLES] for i in range(0, len(tone), CHUNK_SAMPLES)]
    chunks = [c for c in chunks if len(c) == CHUNK_SAMPLES]
    transcribe_with_timing(stt, chunks)


def warmup_llm(
    llm_url: str, model: str, warm: bool, think: Optional[bool] = None
) -> None:
    """안녕 1회 호출 — 모델 메모리 적재."""
    payload = build_payload("안녕", model, warm=warm, think=think)
    call_llm_with_timing(llm_url, payload, timeout=120.0)  # 콜드 로드 마진


# ─────────────────────────────── 보조 ───────────────────────────────


def git_commit_short() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=True,
        )
        return out.stdout.strip()
    except Exception:
        return "unknown"


def write_jsonl_line(path: Path, obj: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def print_devices() -> None:
    print("\n=== 사용 가능한 입력 디바이스 ===")
    devices = sd.query_devices()
    default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else None
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            mark = " *" if i == default_in else "  "
            print(f"{mark}[{i}] {d['name']} (in={d['max_input_channels']}ch, sr={int(d['default_samplerate'])})")
    print("(* = 기본 입력)\n")


def print_utterances() -> None:
    print("=== 권장 측정 발화 (각 발화 사이 5초 이상 간격) ===")
    for i, u in enumerate(RECOMMENDED_UTTERANCES, 1):
        print(f"{i:>2}. {u}")
    print("\n(캐시 영향 제거를 위해 발화 사이 5초 이상 간격을 권장합니다.)")
    print("(워밍업 1회 + STT/LLM 메모리 적재 후 측정 시작.)\n")


# ─────────────────────────────── main ───────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="S14P31D101-301 realtime STT/LLM bench")
    p.add_argument("--device", type=int, default=None,
                   help="sounddevice 입력 인덱스. 생략 시 시스템 기본")
    p.add_argument("--llm-host", default=DEFAULT_HOST,
                   help=f"Ollama host (기본 {DEFAULT_HOST} 루프백)")
    p.add_argument("--llm-port", type=int, default=DEFAULT_PORT)
    p.add_argument("--llm-model", default=DEFAULT_MODEL)
    p.add_argument("--llm-warm", action="store_true",
                   help="페이로드에 keep_alive=5m 추가 → 모델 상주 강제 (순수 추론 시간 측정)")
    p.add_argument("--think", choices=["default", "false", "true"], default="default",
                   help="페이로드 think 옵션 (S14P31D101-302). default=미주입(운영), false/true=명시")
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return p.parse_args()


def main() -> int:
    args = parse_args()

    think_arg: Optional[bool] = None if args.think == "default" else (args.think == "true")

    print("=" * 64)
    print("S14P31D101-301 음성 파이프라인 e2e 병목 측정")
    print(f"  STT  : faster-whisper small / cpu / int8 / ko")
    print(f"  LLM  : {args.llm_model} @ {args.llm_host}:{args.llm_port}")
    print(f"  Mode : {'WARM (keep_alive=5m)' if args.llm_warm else 'COLD (운영 실태, KEEP_ALIVE=0)'}")
    print(f"  Think: {args.think}" + (" (페이로드 미주입)" if think_arg is None else f" (페이로드 think={think_arg})"))
    print("=" * 64)
    print("[안내] 측정 정확도를 위해 다른 GPU/CPU 무거운 프로세스(YOLO, 메인 음성 파이프라인 등)는 종료 권장.")
    print()

    print_devices()
    print_utterances()

    # 출력 파일
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started_at = dt.datetime.now()
    ts_tag = started_at.strftime("%Y%m%d_%H%M%S")
    mode_tag = "warm" if args.llm_warm else "cold"
    output_path = args.output_dir / f"realtime_{ts_tag}_{mode_tag}.jsonl"

    prompt_hash = hashlib.sha256(SYSTEM_PROMPT_V3.encode("utf-8")).hexdigest()[:12]
    llm_url = f"http://{args.llm_host}:{args.llm_port}/api/chat"

    meta = {
        "meta": True,
        "ticket": "S14P31D101-301",
        "started_at": started_at.isoformat(),
        "host": f"{args.llm_host}:{args.llm_port}",
        "model": args.llm_model,
        "mode": mode_tag,
        "stt": {"model_size": "small", "device": "cpu", "compute_type": "int8", "language": "ko"},
        "prompt_hash": prompt_hash,
        "git_commit": git_commit_short(),
        "args": {"device": args.device, "llm_warm": args.llm_warm, "think": args.think},
    }
    write_jsonl_line(output_path, meta)
    print(f"[output] {output_path}")
    print()

    # STT 로딩
    print("[STT] WhisperModel 로딩 중 (small / cpu / int8 / beam=5 / VAD off) …")
    # NOTE: rule1=1.2 default 의도적 사용. S14P31D101-308 spike 측정 기준 보존
    #       (운영은 main.py에서 rule1_min_trailing_silence=3.0 명시 전달).
    # NOTE: S14P31D101-314 default 변경 후에도 308 측정 일관성 보존 위해
    #       beam_size=5 + vad_filter_internal=False 명시 잠금.
    stt = WhisperSTT(
        model_size="small",
        device="cpu",
        compute_type="int8",
        language="ko",
        beam_size=5,
        vad_filter_internal=False,
    )

    # 워밍업 — STT는 두 모드 공통, LLM은 warm 모드에서만
    # cold 모드는 매 측정이 cold load이므로 LLM 워밍업이 무의미하고 매 실행 ~12s 낭비됨.
    # warm 모드는 첫 cold 로드를 워밍업에서 흡수해야 이후 측정이 순수 추론 시간이 됨.
    # 분석 단계가 자동 제외하도록 warmup=true 마커로 jsonl에 기록.
    print("[warmup] STT … (1초 톤)")
    stt_warm = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "warmup": True, "stage": "stt", "error": None,
    }
    try:
        warmup_stt(stt)
    except Exception as e:
        stt_warm["error"] = repr(e)
        print(f"[warmup] STT 워밍업 실패(무시): {e!r}")
    write_jsonl_line(output_path, stt_warm)

    if args.llm_warm:
        print(f"[warmup] LLM … (keep_alive=5m, '안녕' 1회 — 첫 cold 로드 흡수)")
        llm_warm_rec = {
            "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
            "warmup": True, "stage": "llm", "error": None,
        }
        try:
            warmup_llm(llm_url, args.llm_model, args.llm_warm, think=think_arg)
        except Exception as e:
            llm_warm_rec["error"] = repr(e)
            print(f"[warmup] LLM 워밍업 실패(무시): {e!r}")
        write_jsonl_line(output_path, llm_warm_rec)
    else:
        print("[warmup] LLM 스킵 — cold 모드는 매 호출 cold load이므로 워밍업 불필요")

    # 측정 루프
    print("\n[ready] 측정 시작. ENTER 두 번(녹음 시작/종료) → 라벨 입력 → 다음 액션.")
    print("        측정 메뉴: [ENTER] 다시 / [s] 저장 후 다시 / [q] 종료")

    cycle_idx = 0
    try:
        with PushToTalkMic(device=args.device) as mic:
            while True:
                cycle_idx += 1
                record = run_cycle(
                    stt, mic,
                    cycle=cycle_idx,
                    llm_url=llm_url, llm_model=args.llm_model, llm_warm=args.llm_warm,
                    llm_think=think_arg,
                )

                label = safe_input("발화 라벨 입력 (생략 가능): ").strip()
                record["label"] = label

                # 결과 요약 print (측정 후 — 타이밍 영향 없음)
                if record["error"]:
                    print(f"  ! error: {record['error']}")
                elif record["skipped_empty"]:
                    print(f"  · STT 결과 비어 있음 — LLM 호출 생략")
                else:
                    print(f"  · audio={record['audio_duration_ms']}ms"
                          f" stt={record['stt_ms']}ms"
                          f" llm={record['llm_ms']}ms"
                          f" parse={record['llm_parse_ms']}ms"
                          f" total={record['total_ms']}ms")
                    print(f"  · text: {record['stt_text']!r}")
                    if record.get("llm_response"):
                        act = record["llm_response"].get("action")
                        print(f"  · llm: action={act} valid={record['llm_valid']}")

                write_jsonl_line(output_path, record)

                choice = safe_input("\n[ENTER] 다시 / [s] 저장 후 다시 / [q] 종료 : ").strip().lower()
                if choice == "q":
                    break
                # ENTER 와 s 는 동등 (이미 매 사이클 저장 — 요청서 표현 유지)
    except (KeyboardInterrupt, EOFError):
        print("\n[interrupt] 측정 중단.")

    print(f"\n[done] 총 {cycle_idx} 사이클. 결과: {output_path}")
    print("[next] 분석: .venv/bin/python -m benchmarks.analyze_realtime")
    return 0


if __name__ == "__main__":
    sys.exit(main())
