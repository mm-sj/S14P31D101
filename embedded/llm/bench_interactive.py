"""인터랙티브 음성 → LLM 응답시간 시각화 벤치 (S14P31D101-317).

목적
----
"명령 처리/전송 시간 단축" 최적화를 맥북에서 빠르게 iterate 하기 위한 도구.
맥북 마이크 → faster-whisper STT → Ollama (local 또는 2호기) → JSON 응답까지
단계별 시간을 막대그래프로 시각화하고, 옵션을 슬래시 커맨드로 토글하면서
누적 통계(n / avg / p50 / p95 / min / max)를 비교할 수 있다.

비교 정확도 메모
----------------
맥북 절대시간 ≠ Jetson 절대시간.
- STT: M칩 CPU vs Orin Nano CPU
- LLM (local): M칩 Metal vs Orin Nano GPU
- 전송: localhost vs 이더넷
하지만 "노브 변화량(%)"은 거의 보존되므로 sandbox로 활용 가능. `:llm remote`로
2호기 Ollama를 호출하면 LLM 구간은 실제 Jetson 측정과 동일해진다 (STT 디바이스
차이만 남음).

실행 (Mac)
----------
프로젝트 uv 환경은 Jetson 전용 torch wheel 에 묶여있어 Mac 에선 `uv run` 이
실패한다. Mac 전용 venv 를 별도로 만든다:

    # 0) Ollama (한 번)
    brew install ollama && brew services start ollama
    ollama pull qwen3:1.7b-q4_K_M

    # 1) Mac 전용 venv (한 번, embedded/ 디렉터리에서)
    cd embedded
    uv venv --python /opt/homebrew/opt/python@3.11/bin/python3.11 .venv-mac-bench
    uv pip install --python .venv-mac-bench/bin/python \
        httpx numpy sounddevice faster-whisper
    # (wake 모드 추가 시) uv pip install ... openwakeword onnxruntime

    # 2) 실행 (PTT, 로컬 Ollama)
    PYTHONPATH=. .venv-mac-bench/bin/python -m llm.bench_interactive

    # 옵션
    PYTHONPATH=. .venv-mac-bench/bin/python -m llm.bench_interactive --wake
    PYTHONPATH=. .venv-mac-bench/bin/python -m llm.bench_interactive --llm remote
    PYTHONPATH=. .venv-mac-bench/bin/python -m llm.bench_interactive --stt-model tiny

REPL
----
    > [Enter]                # PTT: Enter → 녹음 → Enter → STT/LLM/시각화
    > :think on              # qwen3 thinking on/off
    > :np 50                 # num_predict
    > :model qwen3:0.6b      # Ollama 모델
    > :prompt v1|v2|v3|v4       # 시스템 프롬프트 버전
    > :llm local|remote      # local=127.0.0.1 / remote=192.168.100.230(2호기)
    > :fixture pp1           # action_utterances.json 텍스트로 LLM만 측정 (mic 우회)
    > :ctx pp1               # 다음 호출의 context를 fixture에서 로드
    > :stats                 # 누적 통계 표
    > :reset                 # 통계 초기화
    > :show                  # 현재 설정 확인
    > :quit
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx
import numpy as np

from llm.prompt_v1 import SYSTEM_PROMPT_V1
from llm.prompt_v2 import SYSTEM_PROMPT_V2
from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.prompt_v4 import SYSTEM_PROMPT_V4
from llm.validation import validate_response_with_status

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280  # 80ms @ 16kHz

LOCAL_HOST = "127.0.0.1"
REMOTE_HOST = os.getenv("LLM_HOST_REMOTE", "192.168.100.230")  # 2호기
DEFAULT_MODEL = os.getenv("LLM_MODEL", "qwen3:1.7b-q4_K_M")
DEFAULT_PROMPT = "v4"

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "action_utterances.json"

PROMPTS = {
    "v1": SYSTEM_PROMPT_V1,
    "v2": SYSTEM_PROMPT_V2,
    "v3": SYSTEM_PROMPT_V3,
    "v4": SYSTEM_PROMPT_V4,
}

# 기본 context (fixture pp1 와 동일 — 컵 1개)
DEFAULT_CONTEXT: dict[str, Any] = {
    "objects": [
        {
            "object_id": "obj_cup",
            "name": "컵",
            "confidence": 0.92,
            "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05},
            "is_displaced": True,
            "flags": {"protected": False, "fragile": False, "temporary": False, "heavy": False},
        }
    ],
    "posture": {"neck_angle": 10.0, "neck_duration_min": 5},
    "drowsy": {"is_drowsy": False},
    "person": {"detected": True, "absent_duration_min": 0, "focus_duration_min": 30},
    "mode": "focus",
}

# ────────────────────────────────────────────────────────────────────
# ANSI 색상 / 시각화
# ────────────────────────────────────────────────────────────────────

class C:
    RESET = "\x1b[0m"
    DIM = "\x1b[2m"
    BOLD = "\x1b[1m"
    RED = "\x1b[31m"
    GREEN = "\x1b[32m"
    YELLOW = "\x1b[33m"
    BLUE = "\x1b[34m"
    MAGENTA = "\x1b[35m"
    CYAN = "\x1b[36m"
    GREY = "\x1b[90m"


# 단계 정의 (출력 순서) — (key, label, color)
STAGES: list[tuple[str, str, str]] = [
    ("mic_capture",    "mic_capture     ", C.BLUE),
    ("stt_decode",     "stt_decode      ", C.MAGENTA),
    ("http_transport", "http_transport  ", C.GREY),
    ("ollama_load",    "ollama_load     ", C.YELLOW),
    ("ollama_prefill", "ollama_prefill  ", C.CYAN),
    ("ollama_decode",  "ollama_decode   ", C.GREEN),
]

BAR_WIDTH = 32
BLOCKS = " ▏▎▍▌▋▊▉█"  # 0~8단계


def render_bar(width_units: float, max_units: int = BAR_WIDTH) -> str:
    """소수 단위까지 표현하는 가로 막대."""
    width_units = max(0.0, min(float(max_units), width_units))
    full = int(width_units)
    frac_idx = int(round((width_units - full) * 8))
    if frac_idx == 8:
        full += 1
        frac_idx = 0
    bar = "█" * full
    if frac_idx > 0 and full < max_units:
        bar += BLOCKS[frac_idx]
    return bar.ljust(max_units)


# ────────────────────────────────────────────────────────────────────
# 데이터 모델
# ────────────────────────────────────────────────────────────────────

@dataclass
class Timings:
    """단일 발화의 단계별 시간 (ms). 미측정 단계는 0.0."""
    mic_capture: float = 0.0
    stt_decode: float = 0.0
    http_transport: float = 0.0
    ollama_load: float = 0.0
    ollama_prefill: float = 0.0
    ollama_decode: float = 0.0
    prompt_tokens: int = 0
    decode_tokens: int = 0

    @property
    def total(self) -> float:
        return (self.mic_capture + self.stt_decode + self.http_transport
                + self.ollama_load + self.ollama_prefill + self.ollama_decode)

    def stage(self, key: str) -> float:
        return float(getattr(self, key))


@dataclass
class Settings:
    llm_target: str = "local"       # local | remote
    model: str = DEFAULT_MODEL
    think: bool = False
    num_predict: int = 60
    prompt_version: str = DEFAULT_PROMPT
    keep_alive: str = os.getenv("LLM_KEEP_ALIVE", "-1")
    tts: bool = os.getenv("BENCH_TTS", "1") == "1"
    timeout: float = 60.0
    context: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_CONTEXT))
    context_id: str = "default"

    @property
    def host(self) -> str:
        return LOCAL_HOST if self.llm_target == "local" else REMOTE_HOST

    @property
    def url(self) -> str:
        return f"http://{self.host}:11434/api/chat"

    @property
    def system_prompt(self) -> str:
        return PROMPTS[self.prompt_version]


# ────────────────────────────────────────────────────────────────────
# 누적 통계
# ────────────────────────────────────────────────────────────────────

class Stats:
    def __init__(self) -> None:
        self._buckets: dict[str, list[float]] = defaultdict(list)
        self._total: list[float] = []
        self._lock = threading.Lock()

    def add(self, t: Timings) -> None:
        with self._lock:
            for k, _, _ in STAGES:
                self._buckets[k].append(t.stage(k))
            self._total.append(t.total)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._total.clear()

    def n(self) -> int:
        with self._lock:
            return len(self._total)

    def summary(self) -> dict[str, dict[str, float]]:
        with self._lock:
            out: dict[str, dict[str, float]] = {}
            for k, _, _ in STAGES:
                out[k] = _stat_block(self._buckets[k])
            out["TOTAL"] = _stat_block(self._total)
            return out


def _stat_block(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"n": 0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0}
    s = sorted(vals)
    n = len(s)
    p50 = s[n // 2]
    p95 = s[min(n - 1, max(0, int(round(n * 0.95)) - 1))]
    return {
        "n": n,
        "avg": statistics.fmean(s),
        "p50": p50,
        "p95": p95,
        "min": s[0],
        "max": s[-1],
    }


# ────────────────────────────────────────────────────────────────────
# 출력
# ────────────────────────────────────────────────────────────────────

def fmt_ms(v: float) -> str:
    # 초 단위 표시 (소수점 2자리). v는 밀리초.
    return f"{v/1000.0:6.2f}s"


def print_separator(char: str = "─", width: int = 78) -> None:
    print(C.DIM + char * width + C.RESET)


def print_settings_banner(s: Settings) -> None:
    line = (
        f"{C.BOLD}llm={s.llm_target}({s.host}){C.RESET} "
        f"model={s.model} prompt={s.prompt_version} "
        f"think={'on' if s.think else 'off'} num_predict={s.num_predict} "
        f"tts={'on' if s.tts else 'off'} ctx={s.context_id}"
    )
    print(line)


def print_response(text: str, llm_obj: dict[str, Any], is_valid: bool,
                   raw: Optional[str] = None) -> None:
    badge = f"{C.GREEN}✔ valid{C.RESET}" if is_valid else f"{C.RED}✘ invalid (fallback){C.RESET}"
    print(f"{C.BOLD}STT{C.RESET}: {text!r}")
    print(f"{C.BOLD}LLM{C.RESET}: {json.dumps(llm_obj, ensure_ascii=False)}  {badge}")
    if not is_valid and raw is not None:
        print(f"{C.DIM}[raw]{C.RESET} {raw!r}")


def print_timings(t: Timings) -> None:
    total = t.total if t.total > 0 else 1.0
    max_stage = max((t.stage(k) for k, _, _ in STAGES), default=1.0)
    max_stage = max(max_stage, 1.0)

    print(f"{C.BOLD}타이밍{C.RESET} (총 {fmt_ms(total)}):")
    for key, label, color in STAGES:
        v = t.stage(key)
        units = (v / max_stage) * BAR_WIDTH
        bar = render_bar(units)
        pct = (v / total) * 100.0
        extra = ""
        if key == "ollama_prefill" and t.prompt_tokens:
            tps = t.prompt_tokens / (v / 1000.0) if v > 0 else 0.0
            extra = f"  {C.DIM}tok={t.prompt_tokens} ({tps:.0f} t/s){C.RESET}"
        elif key == "ollama_decode" and t.decode_tokens:
            tps = t.decode_tokens / (v / 1000.0) if v > 0 else 0.0
            extra = f"  {C.DIM}tok={t.decode_tokens} ({tps:.0f} t/s){C.RESET}"
        print(f"  {color}{label}{C.RESET} {color}{bar}{C.RESET}  {fmt_ms(v)}  {pct:5.1f}%{extra}")


def print_stats(stats: Stats) -> None:
    summary = stats.summary()
    n = stats.n()
    if n == 0:
        print(f"{C.DIM}(아직 측정 데이터 없음){C.RESET}")
        return
    print(f"{C.BOLD}누적 통계 (n={n}){C.RESET}")
    header = f"  {'stage':<18}{'avg':>10}{'p50':>10}{'p95':>10}{'min':>10}{'max':>10}"
    print(C.DIM + header + C.RESET)
    for key, label, color in STAGES:
        s = summary[key]
        print(f"  {color}{label.strip():<18}{C.RESET}"
              f"{s['avg']:>9.1f}ms{s['p50']:>9.1f}ms{s['p95']:>9.1f}ms"
              f"{s['min']:>9.1f}ms{s['max']:>9.1f}ms")
    s = summary["TOTAL"]
    print(C.DIM + "  " + "─" * 68 + C.RESET)
    print(f"  {C.BOLD}{'TOTAL':<18}{C.RESET}"
          f"{s['avg']:>9.1f}ms{s['p50']:>9.1f}ms{s['p95']:>9.1f}ms"
          f"{s['min']:>9.1f}ms{s['max']:>9.1f}ms")


# ────────────────────────────────────────────────────────────────────
# Ollama 호출 (timing capture)
# ────────────────────────────────────────────────────────────────────

def _coerce_keep_alive(v: Any) -> Any:
    """ollama는 duration 문자열('5m','30s') 또는 정수 초만 허용. 문자열 '-1'/'0'은 정수로 변환."""
    if isinstance(v, str) and v.lstrip("-").isdigit():
        return int(v)
    return v


LATE_WAIT_THRESHOLD_SEC = float(os.getenv("LATE_WAIT_SEC", "9.0"))

# tts_text 필드 추출용. JSON 문자열 escape 처리.
import re as _re
_TTS_TEXT_RE = _re.compile(r'"tts_text"\s*:\s*"((?:\\.|[^"\\])*)"')


def _try_extract_tts_text(content: str) -> Optional[str]:
    """누적된 streaming content에서 tts_text 값이 완성됐으면 unescape 해서 반환.

    완성 = 닫는 따옴표가 도착해 정규식 매칭 성공.
    """
    m = _TTS_TEXT_RE.search(content)
    if not m:
        return None
    try:
        return json.loads(f'"{m.group(1)}"')
    except json.JSONDecodeError:
        return None


def _start_late_wait_timer(threshold_sec: float, enabled: bool) -> tuple[threading.Timer, threading.Event]:
    """LLM 응답이 threshold 초과 시 대기 멘트 1회 재생. enabled=False면 no-op."""
    done = threading.Event()

    def _fire() -> None:
        if done.is_set() or not enabled:
            return
        try:
            import random
            from tts.cache_manifest import LATE_WAIT_MESSAGES
            from tts.engine.player import speak
            msg = random.choice(LATE_WAIT_MESSAGES)
            print(f"{C.YELLOW}[late-wait] {threshold_sec:.0f}s 초과 — '{msg}' 재생{C.RESET}")
            speak(msg)
        except Exception as e:
            print(f"{C.RED}[late-wait] 재생 실패: {e}{C.RESET}")

    timer = threading.Timer(threshold_sec, _fire)
    timer.daemon = True
    if enabled:
        timer.start()
    return timer, done


def call_ollama(text: str, s: Settings) -> tuple[dict[str, Any], bool, dict[str, float], int, int, str, Optional[threading.Thread]]:
    """Ollama 호출 + 타이밍 캡처. stream=True 로 받아 tts_text 필드 완성되는 즉시 speak() 백그라운드 시작.

    return:
      (obj, is_valid, durs_ms, prompt_tok, decode_tok, raw_content, tts_thread)
      tts_thread: streaming 중 speak 시작했으면 그 Thread, 아니면 None.
    """
    command = {"source": "stt", "text": text} if text else None
    # 운영 경로(mode.router)와 동일하게 실시간 사실(now/location) 주입
    from llm.env_facts import location_str, now_str
    ctx = dict(s.context)
    ctx["now"] = now_str()
    loc = location_str()
    if loc is not None:
        ctx["location"] = loc
    user_payload = json.dumps({"context": ctx, "command": command}, ensure_ascii=False)
    payload = {
        "model": s.model,
        "messages": [
            {"role": "system", "content": s.system_prompt},
            {"role": "user", "content": user_payload},
        ],
        "stream": True,
        "format": "json",
        "options": {
            "temperature": 0.1,
            "num_predict": s.num_predict,
            "num_ctx": int(os.getenv("LLM_NUM_CTX", "8192")),
        },
        "keep_alive": _coerce_keep_alive(s.keep_alive),
        "think": s.think,
    }

    timer, done_evt = _start_late_wait_timer(LATE_WAIT_THRESHOLD_SEC, enabled=s.tts)
    t_send = time.perf_counter()
    content = ""
    final_chunk: dict[str, Any] = {}
    tts_thread: Optional[threading.Thread] = None

    try:
        with httpx.Client(timeout=s.timeout) as client:
            with client.stream("POST", s.url, json=payload) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    delta = chunk.get("message", {}).get("content", "")
                    if delta:
                        content += delta
                        # tts_text가 완성됐으면 즉시 speak (백그라운드) — LLM은 계속 받음
                        if tts_thread is None and s.tts:
                            extracted = _try_extract_tts_text(content)
                            if extracted:
                                # late-wait 타이머 비활성 (이미 실 응답 시작)
                                done_evt.set(); timer.cancel()
                                from tts.engine.player import speak
                                print(f"{C.GREEN}[stream-tts] tts_text 추출 → 즉시 재생 시작 ({(time.perf_counter()-t_send):.2f}s){C.RESET}")
                                tts_thread = threading.Thread(target=speak, args=(extracted,), daemon=True)
                                tts_thread.start()
                    if chunk.get("done"):
                        final_chunk = chunk
                        break
    except Exception as e:
        done_evt.set(); timer.cancel()
        print(f"{C.RED}[ollama] 호출 실패: {e}{C.RESET}")
        return ({"action": "speak_only", "tts_text": "(call failed)"}, False,
                {"http_transport": 0.0, "ollama_load": 0.0,
                 "ollama_prefill": 0.0, "ollama_decode": 0.0}, 0, 0, "", None)
    finally:
        done_evt.set()
        timer.cancel()
        if timer.is_alive():
            timer.join()
    t_recv = time.perf_counter()

    obj, is_valid = validate_response_with_status(content)

    ns = 1_000_000.0  # ns → ms
    load_ms = final_chunk.get("load_duration", 0) / ns
    prefill_ms = final_chunk.get("prompt_eval_duration", 0) / ns
    decode_ms = final_chunk.get("eval_duration", 0) / ns
    server_total_ms = final_chunk.get("total_duration", 0) / ns
    client_total_ms = (t_recv - t_send) * 1000.0
    http_ms = max(0.0, client_total_ms - server_total_ms)

    prompt_tok = int(final_chunk.get("prompt_eval_count", 0))
    decode_tok = int(final_chunk.get("eval_count", 0))

    return (obj, is_valid,
            {"http_transport": http_ms, "ollama_load": load_ms,
             "ollama_prefill": prefill_ms, "ollama_decode": decode_ms},
            prompt_tok, decode_tok, content, tts_thread)


# ────────────────────────────────────────────────────────────────────
# STT (lazy)
# ────────────────────────────────────────────────────────────────────

class STTHolder:
    """모델 로드를 첫 사용 시점까지 지연."""
    def __init__(self, model_size: str) -> None:
        self.model_size = model_size
        self._instance = None
        self._lock = threading.Lock()

    def ensure(self) -> Any:
        with self._lock:
            if self._instance is None:
                from faster_whisper import WhisperModel
                print(f"{C.DIM}[stt] faster-whisper '{self.model_size}' 로딩... (최초 1회){C.RESET}")
                self._instance = WhisperModel(
                    self.model_size,
                    device=os.environ.get("STT_DEVICE", "cpu"),
                    compute_type=os.environ.get("STT_COMPUTE", "int8"),
                    num_workers=1,
                )
            return self._instance

    def transcribe(self, audio_f32: np.ndarray) -> tuple[str, float]:
        """오디오 → (텍스트, decode_ms)."""
        model = self.ensure()
        from voice.stt_whisper import load_hotwords_from_env
        hotwords = load_hotwords_from_env()
        t0 = time.perf_counter()
        segments, _ = model.transcribe(
            audio_f32,
            language="ko",
            beam_size=int(os.environ.get("STT_BEAM", "1")),
            vad_filter=True,
            hotwords=hotwords,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        decode_ms = (time.perf_counter() - t0) * 1000.0
        return text, decode_ms


# ────────────────────────────────────────────────────────────────────
# 마이크 캡처 (PTT)
# ────────────────────────────────────────────────────────────────────

class PTTRecorder:
    """Push-to-Talk: start() → 누적 → stop() → float32 array."""
    def __init__(self, device: Optional[int] = None) -> None:
        self._device = device
        self._buf: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream = None
        self._start_t = 0.0
        self._stop_t = 0.0

    def _cb(self, indata, frames, time_info, status):  # noqa: ARG002
        with self._lock:
            self._buf.append(indata[:, 0].copy())

    def start(self) -> None:
        import sounddevice as sd
        with self._lock:
            self._buf = []
        self._stream = sd.InputStream(
            device=self._device,
            channels=1,
            dtype="float32",
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SAMPLES,
            callback=self._cb,
        )
        self._stream.start()
        self._start_t = time.perf_counter()

    def stop(self) -> tuple[np.ndarray, float]:
        """(audio_f32, mic_capture_ms) 반환."""
        if self._stream is None:
            return np.zeros(0, dtype=np.float32), 0.0
        self._stop_t = time.perf_counter()
        self._stream.stop()
        self._stream.close()
        self._stream = None
        with self._lock:
            audio = (np.concatenate(self._buf).astype(np.float32, copy=False)
                     if self._buf else np.zeros(0, dtype=np.float32))
        return audio, (self._stop_t - self._start_t) * 1000.0


# ────────────────────────────────────────────────────────────────────
# wake 모드 (opt-in)
# ────────────────────────────────────────────────────────────────────

_WAKE_DEBUG = os.environ.get("WAKE_DEBUG", "0") not in ("", "0", "false", "False")


def _wake_log(msg: str) -> None:
    if _WAKE_DEBUG:
        print(f"{C.DIM}[wake] {msg}{C.RESET}", flush=True)


def _find_jabra_alsa_card() -> Optional[int]:
    """/proc/asound/cards 에서 Jabra 카드 인덱스 동적 탐색 (main.py 동등)."""
    try:
        with open("/proc/asound/cards", encoding="utf-8") as f:
            for line in f:
                if "Jabra" not in line:
                    continue
                stripped = line.lstrip()
                return int(stripped.split(" ", 1)[0])
    except Exception:
        return None
    return None


def _force_mic_gain() -> None:
    """Jabra mic capture volume을 운영값(5/7, 0dB)으로 강제 (main.py 동등).

    부팅 시 2/7(-9dB)로 회귀하면 wake 인식률 급락 (S14P31D101-312). bench는
    main.py를 거치지 않으므로 wake 모드 진입 시 직접 강제.
    BENCH_SKIP_MIC_GAIN=1 로 끌 수 있음.
    """
    if os.environ.get("BENCH_SKIP_MIC_GAIN", "0") not in ("", "0", "false", "False"):
        _wake_log("BENCH_SKIP_MIC_GAIN — mic gain 강제 스킵")
        return
    card = _find_jabra_alsa_card()
    if card is None:
        _wake_log("Jabra ALSA 카드 미발견 — gain 설정 스킵")
        return
    try:
        import subprocess as _sp
        _sp.run(
            ["amixer", "-c", str(card), "sset", "Mic", "5"],
            check=True, capture_output=True, text=True,
        )
        _wake_log(f"mic gain 강제 → card={card} Mic=5/7 (0dB)")
    except FileNotFoundError:
        _wake_log("amixer not found — gain 설정 스킵")
    except Exception as e:
        _wake_log(f"amixer 실패 card={card}: {e!r}")


class WakeRecorder:
    """openWakeWord 트리거 → STT VAD endpoint 까지 캡처.

    mic_capture_ms 는 wake_at → endpoint_at 시간 (자비스 꼬리 + 발화 + trailing silence).
    실제 음성 길이보다 길게 잡힘 — 운영 latency 정의와 일치.

    WAKE_DEBUG=1 환경변수로 청크 단위 디버그 출력(2초마다 score, wake/endpoint timing).
    """
    def __init__(self, device: Optional[int]) -> None:
        from voice.detector import _find_jabra_device

        _force_mic_gain()

        # Jarvis 레퍼런스(/home/soypark/Jarvis/voice/wakeword.py)와 동일한 설정 채택.
        # tflite 모델 + tflite framework 가 ONNX 변환본보다 정확도 훨씬 높음 (실측).
        # MultiWakeWordDetector 는 .onnx melspec/embedding을 강제 로드해서 tflite 못 씀 →
        # openwakeword.Model 직접 사용 (bench는 stop 키워드 불필요).
        framework = os.environ.get("OWW_FRAMEWORK", "tflite")
        self._threshold = float(os.environ.get("WAKE_THRESHOLD", "0.5"))
        self._cooldown = float(os.environ.get("WAKE_COOLDOWN", "1.5"))
        _wake_log(
            f"init framework={framework} threshold={self._threshold} "
            f"cooldown={self._cooldown}s (Jarvis 레퍼런스 동일)"
        )

        try:
            from openwakeword.model import Model as _OWWModel
        except ImportError as e:
            raise RuntimeError(f"openwakeword 미설치: {e}")

        # tflite 면 builtin 모델 이름만 전달 (확장자 X). onnx 면 명시적 경로 필요.
        if framework == "tflite":
            # builtin tflite 자동 탐색 (openwakeword resources 디렉토리)
            self._oww = _OWWModel(
                inference_framework="tflite",
                wakeword_models=["hey_jarvis"],
            )
        else:
            self._oww = _OWWModel(
                inference_framework="onnx",
                wakeword_models=["hey_jarvis"],
            )
        self._wake_model_name = list(self._oww.models.keys())[0]
        _wake_log(f"openwakeword model loaded: {self._wake_model_name!r}")
        self._last_trigger = 0.0

        # device 결정 — None 이면 Jabra 자동 탐색 (운영 동일).
        if device is None:
            try:
                device = _find_jabra_device()
                _wake_log(f"device auto → {device} (Jabra 탐색)")
            except Exception as e:
                _wake_log(f"Jabra 탐색 실패: {e!r} (시스템 기본 사용)")
        self._device = device

        self._lock = threading.Lock()
        self._buf: list[np.ndarray] = []
        self._wake_at: Optional[float] = None
        self._endpoint_at: Optional[float] = None
        self._has_speech = False
        self._silence = 0.0
        self._captured: Optional[np.ndarray] = None
        self._done = threading.Event()

        # 디버그 카운터
        self._chunks_pre_wake = 0
        self._chunks_post_wake = 0
        self._max_score_pre_wake = 0.0
        self._max_rms_post_wake = 0.0
        self._stream_started_at: float = 0.0
        self._last_wake_score: float = 0.0

    def _cb(self, indata, frames, time_info, status):  # noqa: ARG002
        if status and _WAKE_DEBUG:
            _wake_log(f"stream status={status}")
        chunk = indata[:, 0].copy()
        chunk_i16 = (np.clip(chunk, -1, 1) * 32767.0).astype(np.int16)
        if self._wake_at is None:
            self._chunks_pre_wake += 1
            # openwakeword.Model.predict 는 dict 반환 (key=model name, val=score)
            scores = self._oww.predict(chunk_i16)
            sc = float(scores.get(self._wake_model_name, 0.0))
            if sc > self._max_score_pre_wake:
                self._max_score_pre_wake = sc
            # 2초마다(25 chunks × 80ms) 진행상황 출력
            if _WAKE_DEBUG and self._chunks_pre_wake % 25 == 0:
                elapsed = time.perf_counter() - self._stream_started_at
                _wake_log(
                    f"listening t={elapsed:.1f}s chunks={self._chunks_pre_wake} "
                    f"jarvis_score={sc:.3f} max={self._max_score_pre_wake:.3f}"
                )
            now = time.time()
            if sc > self._threshold and now - self._last_trigger > self._cooldown:
                self._last_trigger = now
                self._wake_at = time.perf_counter()
                self._last_wake_score = sc
                print(
                    f"{C.GREEN}🔴 wake! score={sc:.2f} — 녹음 중... "
                    f"(말씀 끝나면 자동 종료){C.RESET}",
                    flush=True,
                )
                _wake_log(
                    f"TRIGGER score={sc:.3f} after {self._chunks_pre_wake} chunks "
                    f"({(self._wake_at - self._stream_started_at):.2f}s) → 녹음 시작"
                )
                # 모델 buffer reset — 잔여 점수로 인한 즉시 재발화 방지 (Jarvis 동일).
                try:
                    self._oww.reset()
                except Exception:
                    pass
                with self._lock:
                    self._buf = []
                    self._has_speech = False
                    self._silence = 0.0
                return
            return
        with self._lock:
            self._buf.append(chunk)
        self._chunks_post_wake += 1
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms > self._max_rms_post_wake:
            self._max_rms_post_wake = rms
        dur = len(chunk) / SAMPLE_RATE
        prev_speech = self._has_speech
        if rms >= 0.005:
            self._has_speech = True
            self._silence = 0.0
            if not prev_speech:
                _wake_log(
                    f"speech onset rms={rms:.4f} "
                    f"chunk={self._chunks_post_wake} (+{self._chunks_post_wake*0.08:.2f}s)"
                )
        else:
            self._silence += dur
        limit = 0.8 if self._has_speech else 1.2
        if self._silence >= limit:
            self._endpoint_at = time.perf_counter()
            cap_ms = (self._endpoint_at - self._wake_at) * 1000.0
            _wake_log(
                f"endpoint silence={self._silence:.2f}s (limit={limit}s) "
                f"has_speech={self._has_speech} max_rms={self._max_rms_post_wake:.4f} "
                f"capture={cap_ms:.0f}ms chunks={self._chunks_post_wake}"
            )
            with self._lock:
                self._captured = (np.concatenate(self._buf).astype(np.float32, copy=False)
                                  if self._buf else np.zeros(0, dtype=np.float32))
            self._done.set()

    def wait_one_utterance(self) -> tuple[np.ndarray, float]:
        import sounddevice as sd
        self._done.clear()
        self._wake_at = None
        self._endpoint_at = None
        self._chunks_pre_wake = 0
        self._chunks_post_wake = 0
        self._max_score_pre_wake = 0.0
        self._max_rms_post_wake = 0.0
        self._last_wake_score = 0.0

        if _WAKE_DEBUG:
            try:
                import sounddevice as _sd
                info = _sd.query_devices(self._device) if self._device is not None else _sd.query_devices(_sd.default.device[0])
                _wake_log(
                    f"open stream device={self._device} name={info['name']!r} "
                    f"sr={SAMPLE_RATE} blocksize={CHUNK_SAMPLES}"
                )
            except Exception as e:
                _wake_log(f"device 조회 실패: {e!r}")

        self._stream_started_at = time.perf_counter()
        with sd.InputStream(
            device=self._device, channels=1, dtype="float32",
            samplerate=SAMPLE_RATE, blocksize=CHUNK_SAMPLES, callback=self._cb,
        ):
            print(f"{C.DIM}🎤 '자비스' 호출 대기 중... (Ctrl+C로 취소){C.RESET}")
            self._done.wait()
        _wake_log(
            f"session end wake_score={self._last_wake_score:.3f} "
            f"pre={self._chunks_pre_wake} post={self._chunks_post_wake} "
            f"max_score_pre={self._max_score_pre_wake:.3f}"
        )
        audio = self._captured if self._captured is not None else np.zeros(0, dtype=np.float32)
        cap_ms = (self._endpoint_at - self._wake_at) * 1000.0 if self._wake_at else 0.0
        return audio, cap_ms


# ────────────────────────────────────────────────────────────────────
# Fixture 로더
# ────────────────────────────────────────────────────────────────────

class FixtureStore:
    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        try:
            data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
            for it in data.get("items", []):
                self._items[it["id"]] = it
        except Exception as e:
            print(f"{C.YELLOW}[fixture] 로드 실패: {e}{C.RESET}")

    def get(self, fid: str) -> Optional[dict[str, Any]]:
        return self._items.get(fid)

    def keys(self) -> list[str]:
        return list(self._items.keys())


# ────────────────────────────────────────────────────────────────────
# REPL
# ────────────────────────────────────────────────────────────────────

HELP_TEXT = f"""{C.BOLD}슬래시 커맨드{C.RESET}
  {C.CYAN}<Enter>{C.RESET}               PTT 녹음 시작/중단 (wake 모드면 1회 자동 캡처)
  {C.CYAN}:llm local|remote{C.RESET}     LLM 호스트 (local=127.0.0.1 / remote={REMOTE_HOST})
  {C.CYAN}:model <name>{C.RESET}         Ollama 모델 (예: qwen3:1.7b-q4_K_M)
  {C.CYAN}:think on|off{C.RESET}         qwen3 thinking
  {C.CYAN}:tts on|off{C.RESET}           응답 tts_text 스피커 재생
  {C.CYAN}:np <n>{C.RESET}                num_predict
  {C.CYAN}:prompt v1|v2|v3|v4{C.RESET}      시스템 프롬프트 버전
  {C.CYAN}:fixture <id>{C.RESET}         fixture 텍스트를 mic 우회로 LLM 호출 (예: pp1)
  {C.CYAN}:ctx <id>|reset{C.RESET}       다음 호출 context 를 fixture 로 교체 / 기본 복귀
  {C.CYAN}:fixtures{C.RESET}              fixture ID 목록
  {C.CYAN}:jarvis_test [N]{C.RESET}      wake word만 N회 측정 (STT/LLM 우회, 기본 5회)
  {C.CYAN}:stats{C.RESET}                 누적 통계
  {C.CYAN}:reset{C.RESET}                 통계 초기화
  {C.CYAN}:show{C.RESET}                  현재 설정 표시
  {C.CYAN}:help{C.RESET}                  도움말
  {C.CYAN}:quit{C.RESET}                  종료"""


def process_command(line: str, s: Settings, stats: Stats, fixtures: FixtureStore) -> Optional[str]:
    """슬래시 커맨드 처리. 반환값이 'fixture:<text>' 면 LLM-only 호출 트리거."""
    parts = line.strip().split()
    if not parts:
        return None
    cmd = parts[0]
    args = parts[1:]

    if cmd in (":quit", ":q", "q"):
        raise SystemExit(0)
    if cmd == ":help":
        print(HELP_TEXT); return None
    if cmd == ":show":
        print_settings_banner(s); return None
    if cmd == ":stats":
        print_stats(stats); return None
    if cmd == ":reset":
        stats.reset(); print(f"{C.DIM}stats reset{C.RESET}"); return None
    if cmd == ":llm" and args and args[0] in ("local", "remote"):
        s.llm_target = args[0]; print_settings_banner(s); return None
    if cmd == ":model" and args:
        s.model = args[0]; print_settings_banner(s); return None
    if cmd == ":think" and args:
        s.think = (args[0] == "on"); print_settings_banner(s); return None
    if cmd == ":tts" and args:
        s.tts = (args[0] == "on"); print_settings_banner(s); return None
    if cmd == ":np" and args and args[0].isdigit():
        s.num_predict = int(args[0]); print_settings_banner(s); return None
    if cmd == ":prompt" and args and args[0] in PROMPTS:
        s.prompt_version = args[0]; print_settings_banner(s); return None
    if cmd == ":fixtures":
        ids = fixtures.keys()
        print(f"{C.DIM}fixture ids:{C.RESET} {', '.join(ids)}"); return None
    if cmd == ":ctx" and args:
        if args[0] == "reset":
            s.context = dict(DEFAULT_CONTEXT); s.context_id = "default"
            print_settings_banner(s); return None
        item = fixtures.get(args[0])
        if item is None:
            print(f"{C.RED}unknown fixture id: {args[0]}{C.RESET}"); return None
        s.context = item["context"]; s.context_id = args[0]
        print_settings_banner(s); return None
    if cmd == ":fixture" and args:
        item = fixtures.get(args[0])
        if item is None:
            print(f"{C.RED}unknown fixture id: {args[0]}{C.RESET}"); return None
        s.context = item["context"]; s.context_id = args[0]
        return f"fixture:{item['text']}"
    if cmd in (":jarvis_test", ":jarvis", ":wake_test"):
        count = 5
        if args and args[0].isdigit():
            count = max(1, int(args[0]))
        return f"jarvis_test:{count}"
    print(f"{C.YELLOW}unknown command: {line!r}  (:help){C.RESET}")
    return None


# ────────────────────────────────────────────────────────────────────
# 1회 측정 사이클
# ────────────────────────────────────────────────────────────────────

def run_cycle(text: str, mic_ms: float, stt_ms: float,
              s: Settings, stats: Stats) -> None:
    obj, is_valid, durs, ptok, dtok, raw, tts_thread = call_ollama(text, s)
    t = Timings(
        mic_capture=mic_ms,
        stt_decode=stt_ms,
        http_transport=durs["http_transport"],
        ollama_load=durs["ollama_load"],
        ollama_prefill=durs["ollama_prefill"],
        ollama_decode=durs["ollama_decode"],
        prompt_tokens=ptok,
        decode_tokens=dtok,
    )
    print_separator()
    print_settings_banner(s)
    print_response(text, obj, is_valid, raw=raw)
    print_timings(t)
    stats.add(t)
    # schedule_alert 액션이면 타이머 등록
    if is_valid and obj.get("action") == "schedule_alert":
        try:
            delay = int(obj.get("destination") or 0)
            if delay > 0:
                from scheduler import GLOBAL_SCHEDULER
                aid = GLOBAL_SCHEDULER.schedule(delay)
                print(f"{C.CYAN}[scheduler] alert#{aid} 예약 — {delay}s 후 발화{C.RESET}")
        except (ValueError, TypeError) as e:
            print(f"{C.RED}[scheduler] 등록 실패: {e}{C.RESET}")
    if s.tts and is_valid:
        if tts_thread is not None:
            # streaming 중 이미 speak 시작됨 — 끝까지 대기만
            t_tts0 = time.perf_counter()
            tts_thread.join()
            print(f"{C.DIM}[tts] streaming 재생 완료 ({time.perf_counter()-t_tts0:.2f}s 대기){C.RESET}")
        else:
            tts_text = obj.get("tts_text") or ""
            if tts_text:
                try:
                    from tts.engine.player import speak
                    t_tts0 = time.perf_counter()
                    speak(tts_text)
                    print(f"{C.DIM}[tts] '{tts_text}' 재생 {time.perf_counter()-t_tts0:.2f}s{C.RESET}")
                except Exception as e:
                    print(f"{C.RED}[tts] 재생 실패: {e}{C.RESET}")
    print(f"{C.DIM}(:stats 로 누적 통계 / :help 로 명령 목록){C.RESET}")


# ────────────────────────────────────────────────────────────────────
# wake-only 테스트
# ────────────────────────────────────────────────────────────────────

def run_jarvis_test(recorder: "WakeRecorder", count: int = 5) -> None:
    """`:jarvis_test [N]` — wake word만 N회 측정. STT/LLM/TTS 안 거침.

    각 회차의 score / 대기시간을 출력하고, 마지막에 요약 통계.
    """
    import statistics as _stats
    print(f"{C.BOLD}── Jarvis wake-only 테스트 ({count}회) ──{C.RESET}")
    print(f"{C.DIM}각 회차 'Hey Jarvis' 외쳐주세요. Ctrl+C 로 중단.{C.RESET}")
    scores: list[float] = []
    waits_ms: list[float] = []
    try:
        for i in range(1, count + 1):
            print(f"\n{C.CYAN}[{i}/{count}]{C.RESET} 대기 중…")
            t0 = time.perf_counter()
            try:
                # wait_one_utterance 는 wake 후 endpoint 까지 캡처 — wake 시점 latency 측정용으로 충분.
                _audio, _cap_ms = recorder.wait_one_utterance()
            except KeyboardInterrupt:
                print(f"\n{C.DIM}중단됨 ({i-1}/{count} 완료){C.RESET}"); break
            wait_ms = (time.perf_counter() - t0) * 1000.0
            sc = float(getattr(recorder, "_last_wake_score", 0.0))
            mx = float(getattr(recorder, "_max_score_pre_wake", 0.0))
            scores.append(sc)
            waits_ms.append(wait_ms)
            print(f"  → score={sc:.3f}  max_pre={mx:.3f}  wait={wait_ms:.0f}ms")
    finally:
        pass
    if scores:
        print(f"\n{C.BOLD}── 요약 ──{C.RESET}")
        print(f"  n={len(scores)}  trigger_score  avg={_stats.fmean(scores):.3f}  "
              f"min={min(scores):.3f}  max={max(scores):.3f}")
        print(f"  wait_ms        avg={_stats.fmean(waits_ms):.0f}  "
              f"min={min(waits_ms):.0f}  max={max(waits_ms):.0f}")


# ────────────────────────────────────────────────────────────────────
# 메인
# ────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", choices=["local", "remote"], default="local")
    ap.add_argument("--wake", action="store_true", help="자비스 웨이크워드 모드 (기본 off=PTT)")
    ap.add_argument("--device", type=int, default=None, help="sounddevice 입력 인덱스")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--prompt", choices=list(PROMPTS), default=DEFAULT_PROMPT)
    ap.add_argument("--num-predict", type=int, default=100)
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--stt-model", default=os.environ.get("STT_MODEL", "base"),
                    help="faster-whisper 모델 사이즈 (tiny/base/small/medium)")
    args = ap.parse_args()

    settings = Settings(
        llm_target=args.llm,
        model=args.model,
        think=args.think,
        num_predict=args.num_predict,
        prompt_version=args.prompt,
    )
    stats = Stats()
    fixtures = FixtureStore()
    stt = STTHolder(args.stt_model)

    recorder_ptt = PTTRecorder(device=args.device) if not args.wake else None
    recorder_wake = WakeRecorder(device=args.device) if args.wake else None

    mode_label = "wake(자비스)" if args.wake else "PTT"
    print(f"{C.BOLD}DeskMate LLM 인터랙티브 벤치{C.RESET} — mode={mode_label}")
    print_settings_banner(settings)
    print(HELP_TEXT)
    print_separator()

    while True:
        try:
            line = input(f"{C.BOLD}> {C.RESET}")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        # 슬래시 커맨드
        if line.strip().startswith(":") or line.strip().lower() == "q":
            try:
                trig = process_command(line, settings, stats, fixtures)
            except SystemExit:
                return 0
            if trig and trig.startswith("fixture:"):
                text = trig.split(":", 1)[1]
                run_cycle(text, mic_ms=0.0, stt_ms=0.0, s=settings, stats=stats)
            elif trig and trig.startswith("jarvis_test:"):
                count = int(trig.split(":", 1)[1])
                if recorder_wake is None:
                    # bench가 PTT 모드여도 일시적으로 wake recorder 만들어 테스트.
                    print(f"{C.DIM}wake 모드 아님 — 임시 WakeRecorder 생성{C.RESET}")
                    recorder_wake = WakeRecorder(device=args.device)
                run_jarvis_test(recorder_wake, count=count)
            continue

        # PTT
        if not args.wake:
            try:
                print(f"{C.YELLOW}🎙  recording... (Enter to stop){C.RESET}")
                recorder_ptt.start()
                try:
                    input()
                except KeyboardInterrupt:
                    pass
                audio, mic_ms = recorder_ptt.stop()
            except Exception as e:
                print(f"{C.RED}mic error: {e}{C.RESET}")
                continue
            if audio.size == 0:
                print(f"{C.YELLOW}(empty recording){C.RESET}"); continue
            print(f"{C.DIM}🧠 transcribing...{C.RESET}")
            text, stt_ms = stt.transcribe(audio)
            if not text:
                print(f"{C.YELLOW}(empty transcript){C.RESET}"); continue
            run_cycle(text, mic_ms=mic_ms, stt_ms=stt_ms, s=settings, stats=stats)

        # wake
        else:
            try:
                audio, mic_ms = recorder_wake.wait_one_utterance()
            except KeyboardInterrupt:
                print(f"\n{C.DIM}wake 캡처 취소{C.RESET}"); continue
            except Exception as e:
                print(f"{C.RED}wake error: {e}{C.RESET}"); continue
            if audio.size == 0:
                print(f"{C.YELLOW}(empty recording){C.RESET}"); continue
            print(f"{C.DIM}🧠 transcribing...{C.RESET}")
            text, stt_ms = stt.transcribe(audio)
            if not text:
                print(f"{C.YELLOW}(empty transcript){C.RESET}"); continue
            run_cycle(text, mic_ms=mic_ms, stt_ms=stt_ms, s=settings, stats=stats)


if __name__ == "__main__":
    sys.exit(main())
