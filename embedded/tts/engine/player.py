"""오디오 재생 — sounddevice 기반 (MP3→PCM 변환 포함)."""

from __future__ import annotations

import asyncio
import io
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import sounddevice as sd


def _mp3_to_pcm(mp3_path: Path) -> tuple[np.ndarray, int]:
    """ffmpeg으로 MP3 → PCM int16 변환. (sample_rate, samples) 반환."""
    result = subprocess.run(
        [
            "ffmpeg", "-i", str(mp3_path),
            "-f", "s16le", "-acodec", "pcm_s16le",
            "-ar", "48000", "-ac", "2",
            "-loglevel", "error",
            "pipe:1",
        ],
        capture_output=True,
    )
    samples = np.frombuffer(result.stdout,dtype=np.int16).astype(np.float32).reshape(-1, 2) / 32768.0
    return samples, 48000


def _find_jabra_output_device() -> int:
    """Jabra 우선 선택. detector.py `_find_jabra_device` 패턴과 일관. 미발견 시 default 출력 폴백.

    S14P31D101-311 fix: 144 시점 `DEVICE = 24` 하드코딩이 환경 변동으로 Jetson APE 내부 디바이스를
    가리켜 TTS가 무음 출력. 자동 탐색으로 환경 robust 회복.
    """
    devices = sd.query_devices()
    jabras = [i for i, d in enumerate(devices)
              if "jabra" in d["name"].lower() and d["max_output_channels"] > 0]
    if not jabras:
        return sd.default.device[1]
    return jabras[0]


DEVICE = _find_jabra_output_device()


def play_file(path: Path) -> None:
    """MP3 파일을 스피커로 재생 (블로킹)."""
    samples, sr = _mp3_to_pcm(path)
    if len(samples) > 0:
        sd.play(samples, samplerate=sr, device=DEVICE)
        sd.wait()


async def play_file_async(path: Path) -> None:
    """MP3 파일 비동기 재생."""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, play_file, path)


def play_pcm(samples: np.ndarray, sample_rate: int = 16000) -> None:
    """PCM float32 배열 직접 재생 (블로킹)."""
    sd.play(samples, samplerate=sample_rate, device=DEVICE)
    sd.wait()
