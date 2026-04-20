"""S14P31D101-146 STT Layer 2 정확도 측정.

15발화(명령 7 + 일상 5 + 외래어 3)를 순차 제시하고 STT 결과를
정답과 비교해 CER(글자 오류율) + 단순 정답률을 산출한다.

실행:
    cd embedded && uv run python -m voice.test_stt_accuracy               # whisper (기본, 80%)
    cd embedded && uv run python -m voice.test_stt_accuracy --backend=sherpa  # 비교용 baseline(26.7%)

각 프롬프트에서 Enter 후 또박또박 발화 → 침묵(endpoint) 감지 시 자동 종료.
15발화 완료 후 카테고리별/전체 요약이 출력된다.
"""
from __future__ import annotations

import argparse
import re
import threading
import time
from collections import deque
from pathlib import Path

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


def run_one(stt: StreamingSTT, device: int) -> str:
    """한 발화를 수집해 STT 텍스트를 반환. endpoint 또는 타임아웃에 종료."""
    done = threading.Event()
    captured: list[str] = []

    def on_text(text: str) -> None:
        captured.append(text)
        done.set()

    audio_queue: deque = deque(maxlen=100)
    lock = threading.Lock()

    def audio_cb(indata, frames, time_info, status):
        with lock:
            audio_queue.append(indata[:, 0].copy())

    stt.start_session(on_text=on_text)
    with sd.InputStream(
        device=device, channels=1, dtype="float32",
        samplerate=SAMPLE_RATE, blocksize=CHUNK_SAMPLES,
        callback=audio_cb,
    ):
        start = time.monotonic()
        while not done.is_set() and time.monotonic() - start < PER_UTTERANCE_MAX_SEC:
            with lock:
                chunk = audio_queue.popleft() if audio_queue else None
            if chunk is None:
                time.sleep(0.005)
                continue
            stt.feed(chunk)

    if not done.is_set():
        stt.stop_session()
    # 콜백은 별도 스레드에서 실행 (Whisper는 전사에 수초 소요). 완료 대기.
    done.wait(timeout=FINAL_WAIT_SEC)

    return captured[-1].strip() if captured else ""


def _build_sherpa():
    """sherpa-onnx 백엔드. Run 1 baseline(26.7%)과 동일 설정."""
    from voice.stt import StreamingSTT
    stt = StreamingSTT(
        timeout_sec=15.0,
        rule1_min_trailing_silence=5.0,
        rule2_min_trailing_silence=0.8,
        use_int8=True,
        hotwords_file=None,
    )
    return stt, "Zipformer-Korean int8 (sherpa-onnx)"


def _build_whisper(model_size: str):
    """faster-whisper 백엔드. CPU int8 (Jetson aarch64는 CUDA wheel 부재)."""
    from voice.stt_whisper import WhisperSTT
    stt = WhisperSTT(
        model_size=model_size,
        device="cpu",
        compute_type="int8",
        language="ko",
        beam_size=5,
        timeout_sec=15.0,
        rule1_min_trailing_silence=5.0,
        rule2_min_trailing_silence=0.8,
    )
    return stt, f"faster-whisper {model_size} int8 CPU"


def main() -> None:
    parser = argparse.ArgumentParser(description="STT Layer 2 정확도 측정")
    parser.add_argument("--backend", choices=["sherpa", "whisper"], default="whisper")
    parser.add_argument("--whisper-size", default="small",
                        choices=["tiny", "base", "small", "medium"])
    args = parser.parse_args()

    print("S14P31D101-146 · STT Layer 2 정확도 측정")
    print(f"총 {len(PROMPTS)}발화 (명령 7 / 일상 5 / 외래어 3)")
    print("-" * 60)

    print(f"백엔드 초기화 중: {args.backend}" + (f" ({args.whisper_size})" if args.backend == "whisper" else "") + "...")
    if args.backend == "sherpa":
        stt, model_label = _build_sherpa()
    else:
        stt, model_label = _build_whisper(args.whisper_size)

    device = _find_jabra()
    mic_name = sd.query_devices(device)["name"]
    print(f"마이크: [{device}] {mic_name}")
    print(f"모델 : {model_label}")
    print("-" * 60)

    results: list[dict] = []

    for idx, (category, ref) in enumerate(PROMPTS, start=1):
        print()
        print(f"[{idx:2d}/{len(PROMPTS)}] ({category:8s}) '{ref}'")
        input("    Enter 후 또박또박 발화 → 침묵 시 자동 종료: ")
        hyp = run_one(stt, device)
        error_rate = cer(ref, hyp)
        exact = normalize(ref) == normalize(hyp)
        mark = "O" if exact else "X"
        print(f"    인식: {hyp or '(빈 결과)'}")
        print(f"    CER : {error_rate:.2%}   정답: {mark}")
        results.append({
            "category": category, "ref": ref, "hyp": hyp,
            "cer": error_rate, "exact": exact,
        })

    _print_summary(results)


def _print_summary(results: list[dict]) -> None:
    print()
    print("=" * 60)
    print("결과 요약")
    print("=" * 60)

    overall_exact = sum(1 for r in results if r["exact"]) / len(results)
    overall_cer = sum(r["cer"] for r in results) / len(results)
    print(f"전체      : 정답률 {overall_exact:.1%} | 평균 CER {overall_cer:.2%} (n={len(results)})")

    for cat in ("command", "daily", "loanword"):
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
        print(f"  {i:2d} {mark} [{r['category']:8s}] CER {r['cer']:5.2%} | {r['ref']} → {r['hyp']}")


if __name__ == "__main__":
    main()
