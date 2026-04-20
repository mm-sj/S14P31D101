"""S14P31D101-145 · KeywordRouter 단위 테스트.

실행:
    cd embedded && uv run python -m voice.test_router

티켓 완료 조건 검증:
    - 3종 카테고리 라우팅 정상 동작
    - E-Stop 키워드 최우선 처리 (동시 발화 시 먼저 실행)
    - 라우팅 지연 100ms 이내
"""
from voice.router import (
    DEFAULT_KEYWORD_CATEGORIES,
    KeywordCategory,
    KeywordRouter,
)


def test_category_priority_ordering() -> None:
    priorities = [(cat, cat.priority) for cat in KeywordCategory]
    priorities.sort(key=lambda x: x[1])
    order = [cat.slug for cat, _ in priorities]
    assert order == ["e_stop", "cancel", "approve", "wake"], f"예상 순서와 다름: {order}"


def test_default_keyword_mapping() -> None:
    assert DEFAULT_KEYWORD_CATEGORIES["stop"] is KeywordCategory.E_STOP
    assert DEFAULT_KEYWORD_CATEGORIES["cancel"] is KeywordCategory.CANCEL
    assert DEFAULT_KEYWORD_CATEGORIES["yes"] is KeywordCategory.APPROVE
    assert DEFAULT_KEYWORD_CATEGORIES["confirm"] is KeywordCategory.APPROVE
    assert DEFAULT_KEYWORD_CATEGORIES["jarvis"] is KeywordCategory.WAKE


def test_single_dispatch_invokes_correct_handler() -> None:
    router = KeywordRouter()
    called: list[tuple[str, str, float]] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: called.append(("stop_handler", kw, s)))
    router.register(KeywordCategory.APPROVE, lambda kw, s: called.append(("yes_handler", kw, s)))

    event = router.dispatch("stop", 0.9)
    assert event is not None
    assert event.category is KeywordCategory.E_STOP
    assert called == [("stop_handler", "stop", 0.9)], f"잘못 호출됨: {called}"


def test_unknown_keyword_returns_none() -> None:
    router = KeywordRouter()
    called: list = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: called.append((kw, s)))
    event = router.dispatch("unknown_keyword", 0.9)
    assert event is None, f"예상: None, 실제: {event}"
    assert called == [], f"미등록 키워드에도 핸들러 호출됨: {called}"


def test_unregister_removes_handler() -> None:
    router = KeywordRouter()
    calls: list = []
    handler = lambda kw, s: calls.append(kw)  # noqa: E731
    router.register(KeywordCategory.E_STOP, handler)
    router.dispatch("stop", 0.9)
    router.unregister(KeywordCategory.E_STOP, handler)
    router.dispatch("stop", 0.9)
    assert len(calls) == 1, f"unregister 후에도 호출됨: {calls}"


def test_dispatch_batch_respects_priority() -> None:
    """E-Stop이 다른 카테고리보다 먼저 실행되어야 한다."""
    router = KeywordRouter()
    call_order: list[str] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: call_order.append("E_STOP"))
    router.register(KeywordCategory.CANCEL, lambda kw, s: call_order.append("CANCEL"))
    router.register(KeywordCategory.APPROVE, lambda kw, s: call_order.append("APPROVE"))
    router.register(KeywordCategory.WAKE, lambda kw, s: call_order.append("WAKE"))

    # 의도적으로 뒤섞인 순서로 이벤트 제공
    events = [
        ("yes", 0.92),
        ("jarvis", 0.85),
        ("stop", 0.99),
        ("cancel", 0.77),
    ]
    results = router.dispatch_batch(events)
    assert call_order == ["E_STOP", "CANCEL", "APPROVE", "WAKE"], f"우선순위 정렬 실패: {call_order}"
    assert [r.category for r in results] == [
        KeywordCategory.E_STOP, KeywordCategory.CANCEL, KeywordCategory.APPROVE, KeywordCategory.WAKE
    ]


def test_dispatch_latency_under_100ms() -> None:
    """핸들러 디스패치 지연 ≤ 100ms (티켓 완료 조건)."""
    router = KeywordRouter()
    router.register(KeywordCategory.E_STOP, lambda kw, s: None)
    router.register(KeywordCategory.CANCEL, lambda kw, s: None)
    router.register(KeywordCategory.APPROVE, lambda kw, s: None)
    router.register(KeywordCategory.WAKE, lambda kw, s: None)

    results = router.dispatch_batch([
        ("stop", 0.9), ("cancel", 0.9), ("yes", 0.9), ("jarvis", 0.9)
    ])
    worst = max(r.latency_ms for r in results)
    assert worst < 100.0, f"라우팅 지연 100ms 초과: {worst:.3f}ms"
    print(f"  최악 라우팅 지연: {worst:.3f}ms (요구: <100ms)")


def test_batch_drops_unknown_keywords() -> None:
    router = KeywordRouter()
    calls: list = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append(kw))
    results = router.dispatch_batch([("stop", 0.9), ("mystery", 0.99)])
    assert calls == ["stop"]
    assert len(results) == 1


def test_register_keyword_adds_mapping() -> None:
    router = KeywordRouter()
    router.register_keyword("halt", KeywordCategory.E_STOP)
    calls: list = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append(kw))
    event = router.dispatch("halt", 0.9)
    assert event is not None
    assert event.category is KeywordCategory.E_STOP
    assert calls == ["halt"]


def test_multiple_handlers_same_category() -> None:
    router = KeywordRouter()
    calls: list = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("h1"))
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("h2"))
    router.dispatch("stop", 0.9)
    assert calls == ["h1", "h2"]


def test_confirm_dispatches_as_approve() -> None:
    """'confirm' 키워드가 기본 매핑에 포함되어 APPROVE로 디스패치되어야 한다."""
    router = KeywordRouter()
    calls: list = []
    router.register(KeywordCategory.APPROVE, lambda kw, s: calls.append(kw))
    event = router.dispatch("confirm", 0.7)
    assert event is not None
    assert event.category is KeywordCategory.APPROVE
    assert calls == ["confirm"]


def test_suppression_blocks_lower_priority_within_window() -> None:
    """E_STOP 후 window 내 APPROVE는 억제되어야 한다."""
    router = KeywordRouter(suppression_window_sec=1.0)
    calls: list[str] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("E_STOP"))
    router.register(KeywordCategory.APPROVE, lambda kw, s: calls.append("APPROVE"))
    # 먼저 E_STOP
    r1 = router.dispatch("stop", 0.9)
    assert r1 is not None
    # 곧이어 APPROVE → 억제
    r2 = router.dispatch("yes", 0.9)
    assert r2 is None, "낮은 우선순위는 억제되어야 함"
    assert calls == ["E_STOP"]


def test_suppression_allows_higher_priority_breakthrough() -> None:
    """APPROVE 후 window 내 E_STOP은 통과해야 한다 (안전 critical)."""
    router = KeywordRouter(suppression_window_sec=1.0)
    calls: list[str] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("E_STOP"))
    router.register(KeywordCategory.APPROVE, lambda kw, s: calls.append("APPROVE"))
    # 먼저 APPROVE
    r1 = router.dispatch("yes", 0.9)
    assert r1 is not None
    # 곧이어 E_STOP → 통과
    r2 = router.dispatch("stop", 0.95)
    assert r2 is not None, "E_STOP은 suppression을 뚫고 통과해야 함"
    assert calls == ["APPROVE", "E_STOP"]


def test_suppression_same_category_allowed() -> None:
    """같은 카테고리 연속 디스패치는 억제 안 됨 (E-Stop 스팸 허용)."""
    router = KeywordRouter(suppression_window_sec=1.0)
    calls: list[str] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("E_STOP"))
    r1 = router.dispatch("stop", 0.9)
    r2 = router.dispatch("stop", 0.95)  # 같은 E_STOP → 통과
    assert r1 is not None and r2 is not None
    assert calls == ["E_STOP", "E_STOP"]


def test_suppression_disabled_by_default() -> None:
    """suppression_window_sec=0 (기본)이면 모든 이벤트 통과."""
    router = KeywordRouter()
    calls: list = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: calls.append("E"))
    router.register(KeywordCategory.APPROVE, lambda kw, s: calls.append("A"))
    router.dispatch("stop", 0.9)
    router.dispatch("yes", 0.9)  # 억제 안 됨 (기본 동작)
    assert calls == ["E", "A"]


def test_estop_precedes_approve_in_same_batch() -> None:
    """같은 청크에 stop + yes + confirm 동시 트리거 시 E-Stop 먼저."""
    router = KeywordRouter()
    call_order: list[str] = []
    router.register(KeywordCategory.E_STOP, lambda kw, s: call_order.append("E_STOP"))
    router.register(KeywordCategory.APPROVE, lambda kw, s: call_order.append(f"APPROVE:{kw}"))
    events = [("yes", 0.9), ("confirm", 0.8), ("stop", 0.99)]
    router.dispatch_batch(events)
    assert call_order[0] == "E_STOP", f"E-Stop이 최우선이어야 함: {call_order}"


def main() -> None:
    tests = [
        test_category_priority_ordering,
        test_default_keyword_mapping,
        test_single_dispatch_invokes_correct_handler,
        test_unknown_keyword_returns_none,
        test_unregister_removes_handler,
        test_dispatch_batch_respects_priority,
        test_dispatch_latency_under_100ms,
        test_batch_drops_unknown_keywords,
        test_register_keyword_adds_mapping,
        test_multiple_handlers_same_category,
        test_confirm_dispatches_as_approve,
        test_suppression_blocks_lower_priority_within_window,
        test_suppression_allows_higher_priority_breakthrough,
        test_suppression_same_category_allowed,
        test_suppression_disabled_by_default,
        test_estop_precedes_approve_in_same_batch,
    ]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  ok   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL {t.__name__}: {e}")
    print()
    print(f"{len(tests) - failed}/{len(tests)} 통과")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
