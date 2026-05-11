"""STT 텍스트 라우터 — 139 하이브리드 판별 (α: keyword-first short-circuit).

- Tier 1(확정 키워드) → ModeState 즉시 업데이트, LLM 호출 스킵.
- Tier 2/3            → LLM reason 위임. action=mode_switch면 ModeState 업데이트.

reasoner=None이면 Tier 2/3는 no-op speak_only로 떨어진다. 오프라인 정확도
측정(keyword path만 검증)에서 활용한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from llm.env_facts import location_str, now_str
from llm.reason import OllamaReasoner
from mode.matcher import KeywordMatcher, MatchResult
from mode.state import MODE_STATE, ModeState

MODE_KR = {
    "focus": "집중",
    "outing": "외출",
    "movie": "영화",
    "game": "게임",
}


@dataclass(frozen=True)
class RouteResult:
    path: str          # "keyword" / "llm"
    tier: int
    action: str
    mode: Optional[str]
    mode_changed: bool
    tts_text: str
    match: MatchResult
    llm_response: Optional[dict[str, Any]] = None


def _default_context(current_mode: str) -> dict[str, Any]:
    return {
        "objects": [],
        "posture": {"neck_angle": 10.0, "neck_duration_min": 0},
        "drowsy": {"is_drowsy": False},
        "person": {"detected": True, "absent_duration_min": 0, "focus_duration_min": 0},
        "mode": current_mode,
    }


class ModeRouter:
    def __init__(
        self,
        matcher: Optional[KeywordMatcher] = None,
        reasoner: Optional[OllamaReasoner] = None,
        mode_state: ModeState = MODE_STATE,
    ) -> None:
        self._matcher = matcher or KeywordMatcher()
        self._reasoner = reasoner
        self._state = mode_state

    def route(
        self,
        text: str,
        context: Optional[dict[str, Any]] = None,
        on_tts_text: Optional[Any] = None,
    ) -> RouteResult:
        match = self._matcher.match(text)

        if match.tier == 1 and match.mode is not None:
            return self._keyword_path(match)

        ctx = dict(context) if context is not None else _default_context(self._state.get())
        ctx["mode"] = self._state.get()  # 항상 최신 모드 주입
        ctx["now"] = now_str()
        loc = location_str()
        if loc is not None:
            ctx["location"] = loc

        if self._reasoner is None:
            return RouteResult(
                path="llm",
                tier=match.tier,
                action="speak_only",
                mode=self._state.get(),
                mode_changed=False,
                tts_text="",
                match=match,
                llm_response=None,
            )

        # S14P31D101-317: on_tts_text 지정 시 streaming 분기로 위임.
        # Tier 1 keyword 경로는 이미 LLM 우회이므로 콜백 무의미 — 여기 LLM 경로에만 적용.
        llm_resp = self._reasoner.reason(text, ctx, think=False, on_tts_text=on_tts_text)
        action = llm_resp.get("action", "speak_only")
        tts_text = llm_resp.get("tts_text", "")

        mode_changed = False
        current = self._state.get()
        final_mode = current
        if action == "mode_switch":
            dest = llm_resp.get("destination")
            if dest is not None:
                mode_changed = self._state.set(dest, source="llm")
                final_mode = dest
        elif action == "schedule_alert":
            try:
                delay = int(llm_resp.get("destination") or 0)
                if delay > 0:
                    from scheduler import GLOBAL_SCHEDULER
                    GLOBAL_SCHEDULER.schedule(delay)
            except (ValueError, TypeError):
                pass

        return RouteResult(
            path="llm",
            tier=match.tier,
            action=action,
            mode=final_mode,
            mode_changed=mode_changed,
            tts_text=tts_text,
            match=match,
            llm_response=llm_resp,
        )

    def _keyword_path(self, match: MatchResult) -> RouteResult:
        target = match.mode
        assert target is not None
        current = self._state.get()
        if target == current:
            mode_changed = False
            tts = f"이미 {MODE_KR[target]} 모드예요."
        else:
            mode_changed = self._state.set(target, source="keyword")
            tts = f"{MODE_KR[target]} 모드로 전환할게요."

        return RouteResult(
            path="keyword",
            tier=1,
            action="mode_switch",
            mode=target,
            mode_changed=mode_changed,
            tts_text=tts,
            match=match,
        )
