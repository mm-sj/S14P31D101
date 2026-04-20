"""145 Phase 2 — 5종 웨이크워드 라이브 감지 테스트.

Jetson 에서 Jabra SPEAK 410 로 실시간 감지.
각 키워드 발화 시 (keyword, score, timestamp) 출력.

사용:
    cd /home/gunho/S14P31D101/embedded
    uv run python -m voice.test_wake_live

    # 또는 threshold 낮춰서 raw score 관찰
    uv run python -m voice.test_wake_live --debug-threshold 0.05
"""
import argparse
import sys
import time
from pathlib import Path

from voice.detector import MultiWakeWordDetector
from voice.router import KeywordCategory, KeywordRouter

KEYWORD_MODELS = {
    "jarvis": "jarvis_ko.onnx",
    "stop": "stop_ko.onnx",
    "cancel": "cancel_ko.onnx",
    "yes": "yes_ko.onnx",
    "confirm": "confirm_ko.onnx",
}

# 145 Phase 2 권장 threshold (Jetson 실측 + 무음 FP 테스트 반영)
# 무음 baseline에서 yes/confirm/jarvis가 0.52~0.62로 FP 유발 → 0.6~0.7로 상향
DEFAULT_THRESHOLDS = {
    "jarvis": 0.6,    # 무음 FP 0.578 차단 (발화 시 실측 max 0.930)
    "stop": 0.3,      # E-Stop: FN 금지 우선, 유지 (발화 시 실측 max 0.986)
    "cancel": 0.55,   # 실측 max 0.879, 안전 마진
    "yes": 0.75,      # 무음 FP 0.702 차단 (발화 시 실측 max 0.984)
    "confirm": 0.75,  # 발화 시 실측 max 0.970
}

# 프로덕션 철학: stop은 cooldown=0.0 유지 (매 청크 재발동 허용, handler idempotent 처리)
# 테스트 편의상 0.3s로 설정 — 1초당 ~3회 정도로 줄여서 로그 관찰 가능하게.
# 실제 actuator 통합 시점에 0.0으로 복원하고 handler 가드 적용 권장.
DEFAULT_COOLDOWNS = {
    "jarvis": 1.5,
    "stop": 0.3,      # 테스트: 로그 가독성. 프로덕션: 0.0 + handler idempotent
    "cancel": 1.0,
    "yes": 1.0,
    "confirm": 1.0,
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=int, default=90,
                        help="감지 시간 (초). 기본 90s.")
    parser.add_argument("--debug-threshold", type=float, default=None,
                        help="모든 키워드 threshold 를 이 값으로 고정 (raw score 관찰용)")
    parser.add_argument("--device", type=int, default=None,
                        help="마이크 인덱스 (생략 시 Jabra 자동)")
    args = parser.parse_args()

    thresholds = dict(DEFAULT_THRESHOLDS)
    if args.debug_threshold is not None:
        thresholds = {k: args.debug_threshold for k in KEYWORD_MODELS}

    print("=" * 60)
    print("  145 Phase 2 — 라이브 감지 테스트")
    print("=" * 60)
    print(f"  모델 {len(KEYWORD_MODELS)}종: {list(KEYWORD_MODELS)}")
    print(f"  threshold: {thresholds}")
    print(f"  cooldown:  {DEFAULT_COOLDOWNS}")
    print(f"  지속 시간: {args.duration}s  (Ctrl+C 로 중단)")
    print()

    print("[MultiWakeWordDetector 로딩]")
    t0 = time.time()
    detector = MultiWakeWordDetector(
        keyword_models=KEYWORD_MODELS,
        thresholds=thresholds,
        cooldowns=DEFAULT_COOLDOWNS,
    )
    print(f"  로드 완료 {time.time() - t0:.1f}s")

    print("\n[Router 준비]")
    # cross-suppression 1.0s: openWakeWord context window 안에서
    # 같은 발화가 여러 키워드를 활성화하는 embedding 겹침 억제.
    # 더 높은 우선순위(E-Stop)는 항상 통과.
    router = KeywordRouter(suppression_window_sec=1.0)

    trigger_log: list[tuple[float, str, float, str]] = []  # (ts, keyword, score, category)

    def make_handler(cat_name: str):
        def _h(keyword: str, score: float) -> None:
            ts = time.time() - t_stream_start
            trigger_log.append((ts, keyword, score, cat_name))
            print(f"  [{ts:6.2f}s]  {cat_name:<8} {keyword:<8} score={score:.3f}")
        return _h

    router.register(KeywordCategory.E_STOP, make_handler("E_STOP"))
    router.register(KeywordCategory.CANCEL, make_handler("CANCEL"))
    router.register(KeywordCategory.APPROVE, make_handler("APPROVE"))
    router.register(KeywordCategory.WAKE, make_handler("WAKE"))

    print("\n[마이크 스트림 시작]  말할 키워드들: 자비스 / 멈춰 / 취소 / 응 / 네")
    print("-" * 60)

    import threading
    stop_event = threading.Event()
    t_stream_start = time.time()

    def stream_thread():
        # 동시 트리거 시 우선순위 정렬(E-Stop 최우선) 보장을 위해 batch_callback 사용.
        def batch_callback(events: list[tuple[str, float]]) -> None:
            router.dispatch_batch(events)
        try:
            detector.stream(batch_callback=batch_callback, device=args.device,
                            stop_event=stop_event, warmup_sec=2.5)
        except Exception as e:
            print(f"\n[스트림 에러] {e}")

    th = threading.Thread(target=stream_thread, daemon=True)
    th.start()

    try:
        time.sleep(args.duration)
    except KeyboardInterrupt:
        print("\n  [중단됨]")
    finally:
        stop_event.set()
        th.join(timeout=2.0)

    elapsed = time.time() - t_stream_start
    print("-" * 60)
    print(f"\n[요약] {elapsed:.1f}s 동안 {len(trigger_log)}개 트리거")

    # 키워드별 집계
    from collections import defaultdict
    per_kw: dict[str, list[float]] = defaultdict(list)
    for _, kw, sc, _ in trigger_log:
        per_kw[kw].append(sc)

    print(f"\n{'keyword':<10}{'count':>8}{'min':>8}{'max':>8}{'mean':>8}")
    print("-" * 42)
    for kw in KEYWORD_MODELS:
        scores = per_kw.get(kw, [])
        if scores:
            print(f"{kw:<10}{len(scores):>8}"
                  f"{min(scores):>8.3f}{max(scores):>8.3f}{sum(scores)/len(scores):>8.3f}")
        else:
            print(f"{kw:<10}{0:>8}{'-':>8}{'-':>8}{'-':>8}")

    print()
    print("권장 Jetson threshold (최소 trigger 기준):")
    for kw in KEYWORD_MODELS:
        scores = per_kw.get(kw, [])
        if scores:
            # 최소 trigger 의 90% 아래로 설정
            suggested = min(scores) * 0.9
            print(f"  {kw:<10} {suggested:.3f}")


if __name__ == "__main__":
    main()
