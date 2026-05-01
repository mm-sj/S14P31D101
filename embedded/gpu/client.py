"""1호기용 GPU arbiter 클라이언트.

OllamaReasoner가 reason() 호출 전후로 acquire_ollama()/release_ollama()를 쓴다.
동기 HTTP (httpx.Client). 실패 시 OllamaReasoner가 fallback을 반환하도록 예외 전파.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Optional

import httpx

logger = logging.getLogger("gpu.client")


class GpuAcquireTimeout(RuntimeError):
    """arbiter가 timeout_s 내에 락을 내주지 못함. 보통 ACT가 홀딩 중."""


_DEFAULT_HOST = os.getenv("LLM_HOST", "192.168.100.230")


class GpuClient:
    def __init__(
        self,
        host: str = _DEFAULT_HOST,
        port: int = 9000,
        timeout_s: float = 5.0,
    ) -> None:
        self._base = f"http://{host}:{port}"
        self._http_timeout = timeout_s

    def _post(self, path: str, payload: dict) -> dict:
        with httpx.Client(timeout=self._http_timeout) as c:
            r = c.post(self._base + path, json=payload)
            r.raise_for_status()
            return r.json()

    def acquire(self, who: str = "ollama", *, timeout_s: float = 3.0) -> dict:
        body = self._post("/gpu/acquire", {"who": who, "timeout_s": timeout_s})
        if not body.get("granted", False):
            raise GpuAcquireTimeout(
                f"GPU arbiter가 거절: holder={body.get('holder')!r} waited_ms={body.get('waited_ms')}"
            )
        return body

    def release(self, who: str = "ollama") -> dict:
        return self._post("/gpu/release", {"who": who})

    def status(self) -> dict:
        with httpx.Client(timeout=self._http_timeout) as c:
            r = c.get(self._base + "/gpu/status")
            r.raise_for_status()
            return r.json()

    @contextmanager
    def session(self, who: str = "ollama", *, timeout_s: float = 3.0):
        """OllamaReasoner.reason() 내부에서 `with gpu.session():` 로 감싼다."""
        self.acquire(who, timeout_s=timeout_s)
        try:
            yield
        finally:
            try:
                self.release(who)
            except Exception as e:
                logger.error("release 실패 (holder 불일치 의심): %s", e)
