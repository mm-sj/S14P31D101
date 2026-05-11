"""TTS 합성 래퍼 — edge-tts / gTTS 백엔드 선택.

환경변수 TTS_BACKEND=edge|gtts (디폴트 edge).
edge-tts neural voice (ko-KR-SunHiNeural) 가 gTTS보다 한국어 자연스러움 우수.
gTTS는 캐시 빌드 fallback / 미세하게 빠른 합성이 필요할 때만 사용.
"""

from __future__ import annotations

import asyncio
import io
import os
from pathlib import Path

import edge_tts

EDGE_VOICE = "ko-KR-SunHiNeural"
SAMPLE_RATE = 24000  # edge-tts 기본 출력 sr


def _backend() -> str:
    return os.environ.get("TTS_BACKEND", "edge").lower()


async def _edge_synth(text: str, voice: str = EDGE_VOICE) -> bytes:
    communicate = edge_tts.Communicate(text, voice)
    buf = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf += chunk["data"]
    return buf


async def _gtts_synth(text: str) -> bytes:
    """gTTS는 동기 API라 thread pool에서 돌림."""
    def _sync() -> bytes:
        from gtts import gTTS
        buf = io.BytesIO()
        gTTS(text, lang="ko").write_to_fp(buf)
        return buf.getvalue()
    return await asyncio.to_thread(_sync)


async def synthesize_to_mp3(text: str, voice: str = EDGE_VOICE) -> bytes:
    """텍스트 → MP3 바이트. 백엔드는 TTS_BACKEND env 로 선택."""
    if _backend() == "edge":
        return await _edge_synth(text, voice)
    return await _gtts_synth(text)


async def synthesize_to_file(text: str, path: Path, voice: str = EDGE_VOICE) -> Path:
    """텍스트 → MP3 파일 저장."""
    data = await synthesize_to_mp3(text, voice)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
