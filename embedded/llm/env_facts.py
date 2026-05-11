"""환경 사실(시간/위치) 주입 헬퍼.

LLM은 학습 시점 기준 정보만 알기 때문에 "지금 몇 시", "여기 어디" 같은
실시간 질문에 자체적으로 답할 수 없다. 본 모듈은 매 reason() 호출 직전
ctx 에 박아 넣을 실시간 값을 제공한다.

- now: Jetson 로컬 시간 (NTP 동기 가정).
- location: 공인 IP 기반 geolocation. 6시간 캐시.
  GPS 모듈 없으니 도시/지역 단위 정확도. 네트워크 실패 시 마지막 캐시
  반환 (없으면 None).

프롬프트 측에서는 ctx.now / ctx.location 필드가 있으면 인용해 응답,
없거나 None 이면 "확인할 수 없어요"로 거절하도록 룰을 박는다.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Optional

import httpx

_WEEKDAY_KR = "월화수목금토일"

_LOCATION_CACHE_TS: float = 0.0
_LOCATION_CACHE_VAL: Optional[str] = None
_LOCATION_TTL_SEC = 6 * 3600
_LOCATION_URL = "http://ip-api.com/json/?lang=ko&fields=status,country,regionName,city"


def now_str() -> str:
    """현재 시각 — '2026-05-11 15:42 (월)' 형식."""
    n = datetime.now()
    return n.strftime(f"%Y-%m-%d %H:%M ({_WEEKDAY_KR[n.weekday()]})")


def location_str(*, timeout_s: float = 1.5) -> Optional[str]:
    """공인 IP geolocation — '대한민국 서울특별시 강남구' 형식.

    6시간 캐시. 네트워크 실패 시 마지막 캐시 (없으면 None).
    """
    global _LOCATION_CACHE_TS, _LOCATION_CACHE_VAL
    if _LOCATION_CACHE_VAL is not None and (time.time() - _LOCATION_CACHE_TS) < _LOCATION_TTL_SEC:
        return _LOCATION_CACHE_VAL
    try:
        r = httpx.get(_LOCATION_URL, timeout=timeout_s)
        r.raise_for_status()
        d = r.json()
        if d.get("status") != "success":
            return _LOCATION_CACHE_VAL
        loc = " ".join(p for p in (d.get("country"), d.get("regionName"), d.get("city")) if p)
        _LOCATION_CACHE_TS = time.time()
        _LOCATION_CACHE_VAL = loc or None
        return _LOCATION_CACHE_VAL
    except Exception:
        return _LOCATION_CACHE_VAL
