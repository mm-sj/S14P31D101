"""tts_text 다국어 누설 검출 모듈 (S14P31D101-134 후속).

목적: LLM이 한국어 응답 안에 한자/키릴/일본어/영문 문장을 섞어 답하는 경우를
검출. validation.py의 스키마 검증을 통과한 응답에서도 발생할 수 있어 별도
레이어로 분리.

정책 (옵션 B - 스마트 휴리스틱):
- 한자/키릴/히라가나/카타카나 → 무조건 누설 (개별 문자)
- 영문 단어 6글자 이상이 2개 이상 → 누설 (영어 문장 의심)
- 영문 단어 1개 또는 5글자 이하 → 통과 (iPhone, USB, WiFi 등 브랜드/약어 허용)

사용:
    from llm.language_filter import detect_language_leak
    leaks = detect_language_leak(tts_text)  # [] or ['保', '重', ...]
    if leaks:
        # 재요청 또는 fallback
"""

from __future__ import annotations

import re

# 한자(CJK), 키릴, 히라가나, 카타카나
_NON_LATIN_LEAK_RE = re.compile(
    r"[\u4e00-\u9fff]"   # CJK 한자
    r"|[\u0400-\u04ff]"   # 키릴
    r"|[\u3040-\u309f]"   # 히라가나
    r"|[\u30a0-\u30ff]"   # 카타카나
)

_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")
_LONG_WORD_THRESHOLD = 6
_LONG_WORD_COUNT_THRESHOLD = 2


def detect_language_leak(text: str) -> list[str]:
    """tts_text의 다국어 누설 검출.
    
    Args:
        text: 검사할 문자열
    
    Returns:
        누설된 토큰 리스트. 누설 없으면 빈 리스트.
        - 한자/키릴/히라가나/카타카나: 개별 문자 단위
        - 영문 long word (6+자): 단어 단위
        - 순서 보존 + 중복 제거
    """
    if not isinstance(text, str) or not text:
        return []
    
    # 1. 비 라틴 누설 (개별 문자)
    non_latin = _NON_LATIN_LEAK_RE.findall(text)
    
    # 2. 영문 long word (6글자 이상이 2개 이상이면 누설)
    eng_words = _LATIN_WORD_RE.findall(text)
    long_words = [w for w in eng_words if len(w) >= _LONG_WORD_THRESHOLD]
    eng_leak = long_words if len(long_words) >= _LONG_WORD_COUNT_THRESHOLD else []
    
    # 3. 순서 보존 dedup
    seen = set()
    result = []
    for tok in non_latin + eng_leak:
        if tok not in seen:
            seen.add(tok)
            result.append(tok)
    return result


def has_language_leak(text: str) -> bool:
    """누설 여부 boolean (편의 함수)."""
    return len(detect_language_leak(text)) > 0
