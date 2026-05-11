"""S14P31D101-327 옵션 B — 시연 핵심 TTS 응답 manifest.

3-layer fallback의 Layer 1 (cache hit) source-of-truth.

cache_builder.py가 본 manifest를 읽어 edge-tts로 wav를 사전 합성하고,
player.py가 발화 직전 정규화된 텍스트로 cache lookup 후 hit 시 즉시 재생.

텍스트 추가/수정 시: `python -m tts.cache_builder` 재실행으로 wav 재생성.
hash 기반 idempotent (변경 없는 항목은 skip).

source:
- mode/router.py — keyword path 모드 전환 (8종)
- llm/prompt_v3.py — LLM 출력 시연 예시 (8종, 모드 전환 LLM 변형 포함)
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

DEMO_RESPONSES: list[str] = [
    # 모드 전환 (router keyword path 마침표 + LLM 느낌표 변형 — 정규화로 통합)
    "집중 모드로 전환할게요!",
    "외출 모드로 전환할게요!",
    "영화 모드로 전환할게요!",
    "게임 모드로 전환할게요!",
    "이미 집중 모드예요.",
    "이미 외출 모드예요.",
    "이미 영화 모드예요.",
    "이미 게임 모드예요.",

    # LLM 응답 시연 예시 (prompt_v3/v4 판단 예시 발췌)
    "어떤 물체를 말씀하시는 건가요?",
    "노트북은 보호 설정이 되어 있어서 옮길 수 없어요.",
    "컵 정리할게요!",
    "모니터 옮겨드릴게요!",
    "졸리시면 잠깐 스트레칭 해보세요!",
    "목이 많이 앞으로 나와 있어요. 자세를 바로잡아 볼까요?",
    # 자세 — 거북목 변형
    "거북목 자세가 오래 지속되고 있어요. 잠깐 스트레칭 해볼까요?",
    "목과 어깨를 한번 풀어볼까요?",
    "허리를 펴고 가슴을 살짝 들어 올려보세요.",
    "고개를 좌우로 천천히 돌려볼까요?",
    "잠깐 일어서서 기지개 한번 펴보세요!",
    "자세가 좋아졌어요. 그대로 유지해 주세요!",
    # 졸음
    "많이 졸려 보이세요. 잠깐 눈을 감았다 떠볼까요?",
    "찬물 한 잔 드시면 잠이 좀 깰 거예요.",
    "5분만 자리에서 일어나 걸어볼까요?",
    "환기 한번 하면 머리가 맑아져요.",
    "죄송해요, 유튜브 재생은 제가 할 수 없어요.",
    "실시간 날씨는 확인할 수 없어요.",

    # 시연 추가 — pick_and_place / home / 인사 / 사과
    "펜 정리할게요!",
    "물병 정리할게요!",
    "이어폰 정리할게요!",
    "원래 자세로 복귀할게요!",
    "안녕하세요! 잡이스예요.",
    "네, 말씀하세요!",
    "확인할 수 없어요.",
    "잘 못 알아들었어요. 다시 말씀해 주세요.",
    "죄송해요, 그건 제가 할 수 없어요.",

    # 사전 응답 (pre-response, cold_start_absorber 풀과 정합)
    "네, 바로 확인할게요.",
    "잠시만요, 생각 중이에요.",
    "알겠어요, 확인 중이에요.",
    # 응답 지연 — 9초 초과 시 발화 (LATE_WAIT_MESSAGES)
    "잠시만 기다려 주세요.",
    "조금만 더 기다려 주세요.",
    "생각이 좀 길어지고 있어요, 잠시만요.",
    # 타이머 / 리마인더 (schedule_alert) — 고정 문구
    "말해주신 시간이 됐어요!",
    "죄송해요, 절대 시각 알람은 지원하지 않아요.",
]

# 타이머 발화 풀 — 1~59초 / 1~59분 / 1~12시간 사전 합성.
# enum 매핑(prompt v4 룰 #9)으로 LLM 출력은 6값에 수렴하지만,
# 임의 값이 와도 100% 캐시 hit 되도록 방어선 추가.
_TIMER_DELAY_PHRASES: list[str] = (
    [f"{s}초 뒤에 알려드릴게요!" for s in range(1, 60)]
    + [f"{m}분 뒤에 알려드릴게요!" for m in range(1, 60)]
    + [f"{h}시간 뒤에 알려드릴게요!" for h in range(1, 13)]
)
DEMO_RESPONSES.extend(_TIMER_DELAY_PHRASES)

# Layer 3 (edge-tts 영구 실패 시 마지막 보루) — 정상 경로에서는 절대 사용되지 않음
FAIL_MESSAGE: str = "잠시 음성 출력이 지연되고 있어요."

# 응답 생성이 LATE_WAIT_THRESHOLD_SEC 초과 시 발화할 대기 멘트.
# 무작위 선택 가능하도록 풀로 둠. 실행 측에서 random.choice 또는 deterministic pick.
LATE_WAIT_MESSAGES: list[str] = [
    "잠시만 기다려 주세요.",
    "조금만 더 기다려 주세요.",
    "생각이 좀 길어지고 있어요, 잠시만요.",
]

_TRAILING_PUNCT_RE = re.compile(r"[\s.!?…]+$")


def normalize_text(text: str) -> str:
    """캐시 lookup 키 정규화.

    LLM 출력의 미세한 변동(예: 마침표/느낌표/공백)을 흡수해 cache hit 가능성을 높인다.
    - 좌우 공백 strip
    - trailing 구두점(., !, ?, …) + 공백 제거
    - 내부는 그대로 (의미 변화 방지)
    """
    text = text.strip()
    text = _TRAILING_PUNCT_RE.sub("", text)
    return text


def text_hash(text: str) -> str:
    """sha256 of normalized text. cache 파일명용."""
    norm = normalize_text(text)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def all_entries() -> list[tuple[str, str]]:
    """(원문, hash) 쌍 전체. cache_builder가 사용."""
    return [(t, text_hash(t)) for t in DEMO_RESPONSES + [FAIL_MESSAGE]]


_DEFAULT_CACHE_DIR = Path(__file__).parent / "cache_demo"


def cache_dir() -> Path:
    """TTS_CACHE_DIR ENV 우선, 없으면 embedded/tts/cache_demo."""
    return Path(os.environ.get("TTS_CACHE_DIR", str(_DEFAULT_CACHE_DIR)))


def lookup_cached(text: str) -> Path | None:
    """정규화된 텍스트로 cache wav 조회. 존재하지 않으면 None."""
    h = text_hash(text)
    path = cache_dir() / f"{h}.mp3"
    return path if path.exists() and path.stat().st_size > 0 else None


def fail_message_path() -> Path | None:
    """Layer 3 fail message wav 경로. cache 미생성 시 None (호출자 무음 처리)."""
    return lookup_cached(FAIL_MESSAGE)
