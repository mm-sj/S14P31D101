"""4모드 키워드 매칭기.

Tier 1: 확정 매칭 (정규화 일치 또는 Levenshtein ≤ 1) → keyword path로 즉시 전환.
Tier 2: 유사 매칭 (Lev ≤ 2 또는 stem 포함)               → LLM 위임.
Tier 3: 매칭 실패                                          → LLM 위임.

Tier 2 임계가 3이면 "배고파 vs 나갈래" 같은 3글자 짧은 텍스트끼리 거리 3 이내로
붙어 false positive가 난다. 한국어 2~3어절 발화 기준으로 2가 실전 타협점.

Whisper 오인식(146 Run 4의 "집중 모두를 바꿔줘" 류)은 Tier 2로 밀어내 LLM이
문맥으로 처리하게 하고, Tier 1은 false positive를 최소화해 "영화관 갈래" 같은
일반 대화에서 모드가 튀지 않도록 한다.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Optional

MODE_KEYWORDS: dict[str, list[str]] = {
    "focus": [
        "집중 모드", "집중모드", "집중할래", "집중 할래",
        "공부할래", "공부 할래", "작업 시작", "작업시작",
    ],
    "outing": [
        "외출 모드", "외출모드", "외출할래",
        "나갈래", "퇴근", "퇴근할래",
    ],
    "movie": [
        "영화 모드", "영화모드", "영화 볼래", "영화볼래",
        "넷플릭스", "넷플릭스 볼래", "넷플릭스 틀어줘",
    ],
    "game": [
        "게임 모드", "게임모드", "게임할래", "게임 할래", "게임 하자",
    ],
}

MODE_STEMS: dict[str, list[str]] = {
    "focus": ["집중", "공부"],
    "outing": ["외출", "퇴근"],
    "movie": ["영화", "넷플릭스"],
    "game": ["게임"],
}

_STRIP_PUNCT = "!?.,~^;:'\"()[]{}"


@dataclass(frozen=True)
class MatchResult:
    tier: int  # 1 / 2 / 3
    mode: Optional[str]
    distance: int  # 최소 Levenshtein (매칭 실패 시 -1)
    matched_keyword: Optional[str]
    reason: str  # "exact" / "levenshtein" / "levenshtein-fuzzy" / "stem" / "no-match" / "empty"


def _normalize(text: str) -> str:
    """공백·구두점 제거 + NFC + lowercase. 한국어 모드 키워드 비교용."""
    text = unicodedata.normalize("NFC", text)
    out = []
    for ch in text:
        if ch.isspace() or ch in _STRIP_PUNCT:
            continue
        out.append(ch.lower())
    return "".join(out)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


class KeywordMatcher:
    def __init__(
        self,
        keywords: Optional[dict[str, list[str]]] = None,
        stems: Optional[dict[str, list[str]]] = None,
        tier1_max_distance: int = 1,
        tier2_max_distance: int = 2,
    ) -> None:
        self._keywords = keywords if keywords is not None else MODE_KEYWORDS
        self._stems = stems if stems is not None else MODE_STEMS
        self._tier1 = tier1_max_distance
        self._tier2 = tier2_max_distance

        self._norm_keywords: dict[str, list[tuple[str, str]]] = {
            mode: [(kw, _normalize(kw)) for kw in kws]
            for mode, kws in self._keywords.items()
        }
        self._norm_stems: dict[str, list[tuple[str, str]]] = {
            mode: [(s, _normalize(s)) for s in ss]
            for mode, ss in self._stems.items()
        }

    def match(self, text: str) -> MatchResult:
        if not text or not text.strip():
            return MatchResult(3, None, -1, None, "empty")

        norm = _normalize(text)

        best_mode: Optional[str] = None
        best_kw: Optional[str] = None
        best_dist: Optional[int] = None
        for mode, pairs in self._norm_keywords.items():
            for raw_kw, norm_kw in pairs:
                d = _levenshtein(norm, norm_kw)
                if best_dist is None or d < best_dist:
                    best_dist = d
                    best_mode = mode
                    best_kw = raw_kw

        if best_dist is not None and best_dist <= self._tier1:
            reason = "exact" if best_dist == 0 else "levenshtein"
            return MatchResult(1, best_mode, best_dist, best_kw, reason)

        if best_dist is not None and best_dist <= self._tier2:
            return MatchResult(2, best_mode, best_dist, best_kw, "levenshtein-fuzzy")

        # stem 포함 — 예: "집중 모두를 바꿔줘" → "집중" 포함 → Tier 2 LLM 위임
        for mode, pairs in self._norm_stems.items():
            for raw_stem, norm_stem in pairs:
                if norm_stem in norm:
                    return MatchResult(2, mode, best_dist if best_dist is not None else -1, raw_stem, "stem")

        return MatchResult(3, None, best_dist if best_dist is not None else -1, None, "no-match")
