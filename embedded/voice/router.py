"""Layer 1 키워드 라우터.

MultiWakeWordDetector에서 감지된 (keyword, score) 이벤트를 카테고리별 핸들러로 디스패치한다.
동일 청크에 여러 키워드가 동시 트리거되면 카테고리 priority로 정렬 — E-Stop이 항상 최우선.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class KeywordCategory(Enum):
    """Layer 1 키워드 카테고리. priority 낮을수록 먼저 실행."""
    E_STOP = ("e_stop", 0)    # 안전 critical — 최우선
    CANCEL = ("cancel", 1)    # 진행 취소
    APPROVE = ("approve", 2)  # 승인
    WAKE = ("wake", 3)        # 웨이크워드 (Layer 2 진입)

    def __init__(self, slug: str, priority: int):
        self.slug = slug
        self.priority = priority


# 기본 키워드 → 카테고리 매핑. 생성자에서 재정의하거나 register_keyword()로 추가 가능.
DEFAULT_KEYWORD_CATEGORIES: dict[str, KeywordCategory] = {
    "jarvis": KeywordCategory.WAKE,
    "stop": KeywordCategory.E_STOP,
    "cancel": KeywordCategory.CANCEL,
    "yes": KeywordCategory.APPROVE,
    "confirm": KeywordCategory.APPROVE,
}


Handler = Callable[[str, float], None]


@dataclass(frozen=True)
class RoutedEvent:
    """라우팅된 이벤트 기록. 지연·카테고리 로깅과 테스트 검증용."""
    keyword: str
    score: float
    category: KeywordCategory
    latency_ms: float


class KeywordRouter:
    """카테고리별 핸들러 레지스트리 + 우선순위 디스패치.

    핸들러는 동기 실행된다 (의도: 플래그 세팅 같은 짧은 작업). 긴 작업은 핸들러 내부에서 별도 스레드로.

    cross-suppression:
        openWakeWord context window(~1.5s) 안에서 같은 발화가 여러 키워드를 활성화하는
        embedding 겹침 문제를 완화. 마지막 디스패치 후 suppression_window_sec 내에는
        동일/더 낮은 우선순위 카테고리를 억제한다 (더 높은 우선순위, 특히 E-Stop은 통과).
    """

    def __init__(
        self,
        keyword_categories: Optional[dict[str, KeywordCategory]] = None,
        suppression_window_sec: float = 0.0,
    ):
        self._categories: dict[str, KeywordCategory] = dict(
            keyword_categories if keyword_categories is not None else DEFAULT_KEYWORD_CATEGORIES
        )
        self._handlers: dict[KeywordCategory, list[Handler]] = {
            cat: [] for cat in KeywordCategory
        }
        self._suppression_window_sec = suppression_window_sec
        self._last_dispatch_time: float = 0.0
        self._last_dispatch_category: Optional[KeywordCategory] = None

    def register(self, category: KeywordCategory, handler: Handler) -> None:
        self._handlers[category].append(handler)

    def unregister(self, category: KeywordCategory, handler: Handler) -> None:
        if handler in self._handlers[category]:
            self._handlers[category].remove(handler)

    def register_keyword(self, keyword: str, category: KeywordCategory) -> None:
        """런타임 키워드 → 카테고리 매핑 추가/갱신."""
        self._categories[keyword] = category

    def category_for(self, keyword: str) -> Optional[KeywordCategory]:
        return self._categories.get(keyword)

    def dispatch(self, keyword: str, score: float) -> Optional[RoutedEvent]:
        """단일 이벤트 디스패치. 미등록 키워드는 None 반환.

        cross-suppression 활성 시 낮은 우선순위 카테고리는 억제되어 None 반환.
        """
        t0 = time.perf_counter()
        category = self._categories.get(keyword)
        if category is None:
            return None

        if self._should_suppress(category):
            return None

        for handler in self._handlers[category]:
            handler(keyword, score)

        self._last_dispatch_time = time.time()
        self._last_dispatch_category = category

        latency_ms = (time.perf_counter() - t0) * 1000
        return RoutedEvent(keyword, score, category, latency_ms)

    def _should_suppress(self, category: KeywordCategory) -> bool:
        """cross-suppression: 이전 디스패치 후 window 안에서 낮은 우선순위면 억제.

        같은 카테고리는 통과 (E-Stop 스팸은 detector cooldown이 제어, 같은 의도 재발화도 허용).
        더 높은 우선순위(E-Stop 등)는 항상 통과.
        """
        if self._suppression_window_sec <= 0 or self._last_dispatch_category is None:
            return False
        if time.time() - self._last_dispatch_time >= self._suppression_window_sec:
            return False
        # priority 숫자 작을수록 우선순위 높음 (E_STOP=0). strictly 더 낮으면 억제.
        return category.priority > self._last_dispatch_category.priority

    def reset_suppression(self) -> None:
        """cross-suppression 상태 초기화. 테스트/디버깅용."""
        self._last_dispatch_category = None
        self._last_dispatch_time = 0.0

    def dispatch_batch(self, events: list[tuple[str, float]]) -> list[RoutedEvent]:
        """여러 이벤트를 priority 정렬 후 순차 디스패치.

        같은 청크에서 여러 키워드가 동시 트리거될 때 사용. E-Stop이 항상 먼저 실행된다.
        """
        valid = [(kw, sc) for kw, sc in events if kw in self._categories]
        valid.sort(key=lambda x: self._categories[x[0]].priority)
        results: list[RoutedEvent] = []
        for kw, sc in valid:
            event = self.dispatch(kw, sc)
            if event is not None:
                results.append(event)
        return results
