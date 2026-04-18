"""edge-tts 래퍼 — 합성 → MP3 바이트 / numpy 배열 반환."""

from __future__ import annotations

import asyncio
import io
import wave
from pathlib import Path

import edge_tts
import numpy as np

VOICE = "ko-KR-SunHiNeural"
SAMPLE_RATE = 24000  # edge-tts 기본 출력 sr


async def synthesize_to_mp3(text: str, voice: str = VOICE) -> bytes:
    """텍스트 → MP3 바이트."""
    communicate = edge_tts.Communicate(text, voice)
    buf = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf += chunk["data"]
    return buf


async def synthesize_to_file(text: str, path: Path, voice: str = VOICE) -> Path:
    """텍스트 → MP3 파일 저장."""
    data = await synthesize_to_mp3(text, voice)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
