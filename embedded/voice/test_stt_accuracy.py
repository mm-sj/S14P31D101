"""S14P31D101-146 STT Layer 2 정확도 측정 + S14P31D101-308/310 spike 메트릭 확장.

16발화(명령 7 + 일상 5 + 외래어 3 + 인사 1)를 순차 제시하고 STT 결과를
정답과 비교해 CER(글자 오류율) + 단순 정답률을 산출한다.

실행 (S14P31D101-328 이후 `uv run` 도 동일 동작 — cu126 sources 영구 등록됨):
    cd embedded && uv run python -m voice.test_stt_accuracy
    cd embedded && uv run python -m voice.test_stt_accuracy --rule1 1.2 --label run1_baseline
    cd embedded && uv run python -m voice.test_stt_accuracy --rule1 3.0 --vad-threshold 0.003 --label run2_optionE

308 spike 추가 옵션:
    --rule1 / --rule2 / --vad-threshold : 운영 파라미터를 인자로 토글 (운영 코드 미변경)
    --label                              : 결과 jsonl 파일명에 반영
    --baseline-only / --skip-baseline    : 베이스라인 RMS 측정 토글

310 hotwords/initial_prompt biasing 옵션 (운영 코드 미변경, monkey-patch):
    --hotwords STRING        : faster-whisper hotwords 단일 string (공백 구분 어휘)
    --initial-prompt STRING  : faster-whisper initial_prompt 자연어 컨텍스트
    두 인자는 동시 사용 비권장 (A/B 비교 목적상 한 번에 하나만)

각 프롬프트에서 Enter 후 또박또박 발화 → 침묵(endpoint) 감지 시 자동 종료.
16발화 완료 후 카테고리별/전체 요약 + RMS/추론시간/skipped_empty 메트릭 출력.
결과는 embedded/results/raw/308_stt_*.jsonl 에 저장.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000

HOTWORDS_FILE = Path(__file__).parent / "hotwords_ko.cjkchar.txt"

PROMPTS: list[tuple[str, str]] = [
    ("command",  "컵 치워줘"),
    ("command",  "음악 꺼줘"),
    ("command",  "집중 모드로 바꿔줘"),
    ("command",  "이거 여기 올려줘"),
    ("command",  "전등 켜줘"),
    ("command",  "지금 몇 시야"),
    ("command",  "오늘 일정 알려줘"),
    ("daily",    "오늘 날씨 어때"),
    ("daily",    "졸려 죽겠어"),
    ("daily",    "조금 쉬고 싶어"),
    ("daily",    "이거 진짜 힘드네"),
    ("daily",    "내일 미팅이 있어"),
    ("loanword", "넷플릭스 틀어줘"),
    ("loanword", "유튜브 재생해줘"),
    ("loanword", "아이폰 위치 알려줘"),
    # S14P31D101-310: 309 Step 5 부수 관찰 #3 단일 인사 발화 추가 (greeting)
    ("greeting", "안녕"),
]

CHUNK_SAMPLES = 1280
PER_UTTERANCE_MAX_SEC = 25.0  # Whisper 전사 시간(~5-10s) 포함 여유
FINAL_WAIT_SEC = 15.0  # 강제 종료 후 transcribe 완료 대기 (Whisper용)
ACCURACY_THRESHOLD = 0.80

_NORMALIZE_RE = re.compile(r"[\s\.\,\?\!\"']")


def normalize(text: str) -> str:
    """공백/기본 문장부호 제거. CER/정답률 계산용."""
    return _NORMALIZE_RE.sub("", text)


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cur.append(min(
                cur[j - 1] + 1,           # insert
                prev[j] + 1,              # delete
                prev[j - 1] + (0 if ca == cb else 1),  # substitute
            ))
        prev = cur
    return prev[-1]


def cer(ref: str, hyp: str) -> float:
    ref_n, hyp_n = normalize(ref), normalize(hyp)
    if not ref_n:
        return 0.0 if not hyp_n else 1.0
    return levenshtein(ref_n, hyp_n) / len(ref_n)


def _find_jabra() -> int:
    for i, d in enumerate(sd.query_devices()):
        if "jabra" in d["name"].lower() and d["max_input_channels"] > 0:
            return i
    return sd.default.device[0]


def run_one(stt, device: int) -> dict:
    """한 발화를 수집해 STT 텍스트 + 메트릭을 반환.

    반환 dict:
      hyp              : str       — STT 최종 텍스트 (빈 문자열이면 skipped_empty)
      rms_chunks       : list[float]— audio_cb에서 캡처한 chunk별 RMS
      session_sec      : float     — start_session ~ on_text 콜백까지 전체 시간
      transcribe_sec   : float|None— endpoint(stt.is_active False) ~ on_text 시간 (skipped_empty면 None)
      skipped_empty    : bool      — hyp == ""
    """
    done = threading.Event()
    captured: list[str] = []
    on_text_t: list = [None]
    endpoint_t: list = [None]

    def on_text(text: str) -> None:
        on_text_t[0] = time.monotonic()
        captured.append(text)
        done.set()

    audio_queue: deque = deque(maxlen=200)
    rms_chunks: list[float] = []
    lock = threading.Lock()

    def audio_cb(indata, frames, time_info, status):
        chunk = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
        with lock:
            audio_queue.append(chunk)
            rms_chunks.append(rms)

    session_start = time.monotonic()
    stt.start_session(on_text=on_text)
    with sd.InputStream(
        device=device, channels=1, dtype="float32",
        samplerate=SAMPLE_RATE, blocksize=CHUNK_SAMPLES,
        callback=audio_cb,
    ):
        while not done.is_set() and time.monotonic() - session_start < PER_UTTERANCE_MAX_SEC:
            with lock:
                chunk = audio_queue.popleft() if audio_queue else None
            if chunk is None:
                time.sleep(0.005)
                continue
            stt.feed(chunk)
            # endpoint 시점 캡처 (stt.is_active False 전이)
            if endpoint_t[0] is None and not stt.is_active:
                endpoint_t[0] = time.monotonic()

    if not done.is_set():
        if endpoint_t[0] is None:
            endpoint_t[0] = time.monotonic()
        stt.stop_session()
    done.wait(timeout=FINAL_WAIT_SEC)

    hyp = captured[-1].strip() if captured else ""
    skipped_empty = (hyp == "")
    session_sec = (on_text_t[0] - session_start) if on_text_t[0] else None
    transcribe_sec = None
    if (not skipped_empty) and endpoint_t[0] and on_text_t[0]:
        transcribe_sec = on_text_t[0] - endpoint_t[0]

    return {
        "hyp": hyp,
        "rms_chunks": rms_chunks,
        "session_sec": session_sec,
        "transcribe_sec": transcribe_sec,
        "skipped_empty": skipped_empty,
    }


def _build_sherpa(rule1: float, rule2: float):
    """sherpa-onnx 백엔드. Run 1 baseline(26.7%)과 동일 설정."""
    from voice.stt import StreamingSTT
    stt = StreamingSTT(
        timeout_sec=15.0,
        rule1_min_trailing_silence=rule1,
        rule2_min_trailing_silence=rule2,
        use_int8=True,
        hotwords_file=None,
    )
    return stt, f"Zipformer-Korean int8 (sherpa-onnx) rule1={rule1} rule2={rule2}"


def _build_whisper(model_size: str, rule1: float, rule2: float):
    """faster-whisper 백엔드. CPU int8 (Jetson aarch64는 CUDA wheel 부재).

    NOTE: 146 측정 기준 보존용 측정 도구. S14P31D101-314 운영 default
    (beam=1, vad_filter=True) 변경 후에도 146/308 비교 일관성을 위해
    beam_size=5 + vad_filter_internal=False 명시 잠금.
    """
    from voice.stt_whisper import WhisperSTT
    stt = WhisperSTT(
        model_size=model_size,
        device="cpu",
        compute_type="int8",
        language="ko",
        beam_size=5,
        vad_filter_internal=False,
        timeout_sec=15.0,
        rule1_min_trailing_silence=rule1,
        rule2_min_trailing_silence=rule2,
    )
    return stt, f"faster-whisper {model_size} int8 CPU rule1={rule1} rule2={rule2}"


def _rms_stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None, "p50": None, "p95": None, "max": None, "min": None}
    sorted_v = sorted(values)
    n = len(sorted_v)
    return {
        "n": n,
        "mean": float(statistics.mean(sorted_v)),
        "p50": float(sorted_v[n // 2]),
        "p95": float(sorted_v[min(n - 1, int(n * 0.95))]),
        "max": float(sorted_v[-1]),
        "min": float(sorted_v[0]),
    }


def run_baseline(device: int) -> dict:
    """Phase 2 베이스라인 RMS 측정: 무음 5초 + 속삭임 1회 + 정상 발화 1회.

    VAD_RMS_THRESHOLD 결정의 정량 근거. STT 디코딩은 수행하지 않음.
    """
    print()
    print("=" * 60)
    print("[Baseline] RMS 분포 측정 (VAD_RMS_THRESHOLD 결정 근거)")
    print("=" * 60)

    samples_per_sec = SAMPLE_RATE  # 1초당 샘플 수

    def collect(label: str, duration: float, instruction: str) -> list[float]:
        print()
        print(f"[Baseline · {label}]  {instruction}")
        input(f"    Enter 누르면 {duration:.0f}초 측정 시작: ")
        rms_list: list[float] = []
        t0 = time.monotonic()
        def cb(indata, frames, ti, status):
            chunk = indata[:, 0]
            rms_list.append(float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))))
        with sd.InputStream(
            device=device, channels=1, dtype="float32",
            samplerate=SAMPLE_RATE, blocksize=CHUNK_SAMPLES,
            callback=cb,
        ):
            while time.monotonic() - t0 < duration:
                time.sleep(0.05)
        stats = _rms_stats(rms_list)
        print(f"    n={stats['n']}  mean={stats['mean']:.4f}  p50={stats['p50']:.4f}  "
              f"p95={stats['p95']:.4f}  max={stats['max']:.4f}")
        return rms_list

    silent = collect("1/3 무음", 5.0, "마이크 켠 채로 조용히 (환경 노이즈 베이스라인)")
    whisper = collect("2/3 속삭임", 3.0, "작은 소리로 '안녕' 1회 (하한 케이스)")
    normal = collect("3/3 정상 발화", 3.0, "평소 톤으로 '안녕' 1회 (일반 케이스)")

    return {
        "silent": _rms_stats(silent),
        "whisper": _rms_stats(whisper),
        "normal": _rms_stats(normal),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="STT Layer 2 정확도 측정 (308 spike 메트릭 포함)")
    parser.add_argument("--backend", choices=["sherpa", "whisper"], default="whisper")
    parser.add_argument("--whisper-size", default="small",
                        choices=["tiny", "base", "small", "medium"])
    # 308 spike: 운영 파라미터 토글 (default = 운영값)
    parser.add_argument("--rule1", type=float, default=1.2,
                        help="rule1_min_trailing_silence (default 1.2 = 운영값)")
    parser.add_argument("--rule2", type=float, default=0.8,
                        help="rule2_min_trailing_silence (default 0.8 = 운영값)")
    parser.add_argument("--vad-threshold", type=float, default=0.005,
                        help="VAD_RMS_THRESHOLD monkey-patch (default 0.005 = 운영값)")
    parser.add_argument("--label", type=str, default="unlabeled",
                        help="결과 jsonl 파일명에 반영 (예: run1_baseline / run2_optionE)")
    parser.add_argument("--baseline-only", action="store_true",
                        help="베이스라인 RMS 측정만 진행 (16발화 생략)")
    parser.add_argument("--skip-baseline", action="store_true",
                        help="베이스라인 측정 생략 (16발화만 진행)")
    # S14P31D101-310: hotwords/initial_prompt biasing (운영 코드 미변경, monkey-patch)
    parser.add_argument("--hotwords", type=str, default=None,
                        help="faster-whisper hotwords 단일 string (공백 구분 어휘)")
    parser.add_argument("--initial-prompt", type=str, default=None,
                        help="faster-whisper initial_prompt 자연어 컨텍스트")
    args = parser.parse_args()

    # VAD_RMS_THRESHOLD monkey-patch (운영 코드 미변경, 모듈 상수만 덮어씀)
    if args.backend == "whisper" and args.vad_threshold != 0.005:
        import voice.stt_whisper as _sw
        print(f"[측정 도구] VAD_RMS_THRESHOLD: {_sw.VAD_RMS_THRESHOLD} → {args.vad_threshold} (monkey-patch)")
        _sw.VAD_RMS_THRESHOLD = args.vad_threshold

    print("S14P31D101-146/308 · STT Layer 2 정확도 + spike 메트릭 측정")
    print(f"label={args.label}  rule1={args.rule1}  rule2={args.rule2}  vad_threshold={args.vad_threshold}")
    print("-" * 60)

    device = _find_jabra()
    mic_name = sd.query_devices(device)["name"]
    print(f"마이크: [{device}] {mic_name}")

    # Phase 2 베이스라인 (옵션)
    baseline = None
    if not args.skip_baseline:
        baseline = run_baseline(device)

    if args.baseline_only:
        _save_baseline_only(args.label, args.rule1, args.rule2, args.vad_threshold, baseline, mic_name)
        return

    print()
    print(f"백엔드 초기화 중: {args.backend}" + (f" ({args.whisper_size})" if args.backend == "whisper" else "") + "...")
    if args.backend == "sherpa":
        stt, model_label = _build_sherpa(args.rule1, args.rule2)
    else:
        stt, model_label = _build_whisper(args.whisper_size, args.rule1, args.rule2)

    # S14P31D101-310: hotwords/initial_prompt monkey-patch (운영 코드 미변경)
    if args.backend == "whisper" and (args.hotwords or args.initial_prompt):
        import functools
        orig = stt._model.transcribe
        kwargs = {}
        if args.hotwords:
            kwargs["hotwords"] = args.hotwords
        if args.initial_prompt:
            kwargs["initial_prompt"] = args.initial_prompt
        stt._model.transcribe = functools.partial(orig, **kwargs)
        print(f"[측정 도구] biasing 주입: { {k: (v[:60] + '…' if len(v) > 60 else v) for k, v in kwargs.items()} }")

    print(f"모델 : {model_label}")
    print(f"총 {len(PROMPTS)}발화 (명령 7 / 일상 5 / 외래어 3 / 인사 1)")
    print("-" * 60)

    results: list[dict] = []

    for idx, (category, ref) in enumerate(PROMPTS, start=1):
        print()
        print(f"[{idx:2d}/{len(PROMPTS)}] ({category:8s}) '{ref}'")
        input("    Enter 후 또박또박 발화 → 침묵 시 자동 종료: ")
        m = run_one(stt, device)
        hyp = m["hyp"]
        error_rate = cer(ref, hyp)
        exact = normalize(ref) == normalize(hyp)
        mark = "O" if exact else "X"
        rms_stats = _rms_stats(m["rms_chunks"])
        print(f"    인식: {hyp or '(빈 결과)'}")
        print(f"    CER : {error_rate:.2%}   정답: {mark}   skipped_empty={m['skipped_empty']}")
        if rms_stats["n"]:
            print(f"    RMS : mean={rms_stats['mean']:.4f}  p95={rms_stats['p95']:.4f}  "
                  f"max={rms_stats['max']:.4f}  n={rms_stats['n']}")
        if m["transcribe_sec"] is not None:
            print(f"    transcribe={m['transcribe_sec']:.2f}s  session={m['session_sec']:.2f}s")
        results.append({
            "idx": idx,
            "category": category, "ref": ref, "hyp": hyp,
            "cer": error_rate, "exact": exact,
            "skipped_empty": m["skipped_empty"],
            "session_sec": m["session_sec"],
            "transcribe_sec": m["transcribe_sec"],
            "rms_stats": rms_stats,
        })

    _print_summary(results)
    _save_results(args.label, args.rule1, args.rule2, args.vad_threshold,
                  args.backend, model_label, mic_name, baseline, results,
                  hotwords=args.hotwords, initial_prompt=args.initial_prompt)


def _print_summary(results: list[dict]) -> None:
    print()
    print("=" * 60)
    print("결과 요약")
    print("=" * 60)

    overall_exact = sum(1 for r in results if r["exact"]) / len(results)
    overall_cer = sum(r["cer"] for r in results) / len(results)
    print(f"전체      : 정답률 {overall_exact:.1%} | 평균 CER {overall_cer:.2%} (n={len(results)})")

    for cat in ("command", "daily", "loanword", "greeting"):
        subset = [r for r in results if r["category"] == cat]
        if not subset:
            continue
        c_exact = sum(1 for r in subset if r["exact"]) / len(subset)
        c_cer = sum(r["cer"] for r in subset) / len(subset)
        print(f"{cat:10s}: 정답률 {c_exact:.1%} | 평균 CER {c_cer:.2%} (n={len(subset)})")

    print()
    verdict = "달성" if overall_exact >= ACCURACY_THRESHOLD else "미달"
    print(f"합격 기준 (정답률 ≥ {ACCURACY_THRESHOLD:.0%}): {verdict}")

    print()
    print("상세:")
    for i, r in enumerate(results, 1):
        mark = "O" if r["exact"] else "X"
        empty = " [SKIPPED_EMPTY]" if r.get("skipped_empty") else ""
        print(f"  {i:2d} {mark} [{r['category']:8s}] CER {r['cer']:5.2%} | {r['ref']} → {r['hyp']!r}{empty}")

    # 308 spike 메트릭 요약
    print()
    print("-" * 60)
    print("308 spike 메트릭")
    print("-" * 60)
    skipped = sum(1 for r in results if r.get("skipped_empty"))
    print(f"skipped_empty       : {skipped}/{len(results)}  (빈 결과 emit, BE에 stt_command 미발행)")

    transcribe_secs = [r["transcribe_sec"] for r in results if r.get("transcribe_sec") is not None]
    if transcribe_secs:
        ts_sorted = sorted(transcribe_secs)
        ts_p95 = ts_sorted[min(len(ts_sorted) - 1, int(len(ts_sorted) * 0.95))]
        ts_p99 = ts_sorted[min(len(ts_sorted) - 1, int(len(ts_sorted) * 0.99))]
        print(f"transcribe_sec      : mean={statistics.mean(ts_sorted):.2f}s  "
              f"p95={ts_p95:.2f}s  p99={ts_p99:.2f}s  max={max(ts_sorted):.2f}s  "
              f"(n={len(ts_sorted)}, skipped 제외)")

    all_rms = []
    for r in results:
        st = r.get("rms_stats") or {}
        if st.get("mean") is not None:
            all_rms.append(st["mean"])
    if all_rms:
        rms_overall = _rms_stats(all_rms)
        print(f"utterance RMS mean  : mean={rms_overall['mean']:.4f}  p50={rms_overall['p50']:.4f}  "
              f"p95={rms_overall['p95']:.4f}  max={rms_overall['max']:.4f}")


def _results_dir() -> Path:
    """embedded/results/raw/ — cwd 무관 절대 경로."""
    d = Path(__file__).resolve().parent.parent / "results" / "raw"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_results(label: str, rule1: float, rule2: float, vad_threshold: float,
                  backend: str, model_label: str, mic_name: str,
                  baseline: dict | None, results: list[dict],
                  hotwords: str | None = None,
                  initial_prompt: str | None = None) -> None:
    ts = int(time.time())
    out = _results_dir() / f"308_stt_{label}_{ts}.jsonl"
    with out.open("w") as f:
        f.write(json.dumps({
            "_type": "header",
            "ticket": "S14P31D101-308",
            "label": label,
            "timestamp": ts,
            "rule1": rule1, "rule2": rule2, "vad_threshold": vad_threshold,
            "backend": backend, "model": model_label, "mic": mic_name,
            "baseline": baseline,
            "n_prompts": len(results),
            "hotwords": hotwords,
            "initial_prompt": initial_prompt,
        }, ensure_ascii=False) + "\n")
        for r in results:
            f.write(json.dumps({"_type": "utterance", **r}, ensure_ascii=False) + "\n")
    print()
    print(f"결과 저장: {out}")


def _save_baseline_only(label: str, rule1: float, rule2: float, vad_threshold: float,
                        baseline: dict | None, mic_name: str) -> None:
    ts = int(time.time())
    out = _results_dir() / f"308_baseline_{label}_{ts}.json"
    with out.open("w") as f:
        json.dump({
            "ticket": "S14P31D101-308",
            "label": label,
            "timestamp": ts,
            "rule1": rule1, "rule2": rule2, "vad_threshold": vad_threshold,
            "mic": mic_name,
            "baseline": baseline,
        }, f, ensure_ascii=False, indent=2)
    print()
    print(f"베이스라인 저장: {out}")


if __name__ == "__main__":
    main()
