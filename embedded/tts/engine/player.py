"""오디오 재생 — sounddevice 기반 (MP3→PCM 변환 포함).

S14P31D101-327 옵션 B (시연장 네트워크 단일 실패점 제거):
3-layer fallback `speak()` 진입점 제공 — Layer 1(cache hit) → Layer 2(edge-tts + timeout)
→ Layer 3(사전 캐싱된 fail message). 기존 `play_file` 등 저수준 API는 그대로 보존.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from tts.cache_manifest import fail_message_path, lookup_cached
from tts.engine.engine import synthesize_to_file

logger = logging.getLogger("tts.player")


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


def wait_for_idle_tts(timeout: float = 10.0, poll_interval: float = 0.1) -> bool:
    """현재 TTS 재생이 끝날 때까지 대기.

    schedule_alert 발화가 진행 중인 사용자 응답을 끊지 않도록 보장.
    sounddevice 모듈 전역 stream을 polling.

    Returns:
        True: idle 도달, False: timeout 초과 (호출자가 강제 발화 결정)
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            stream = sd.get_stream()
            if not stream.active:
                return True
        except (RuntimeError, AttributeError):
            return True  # stream 없음 = idle
        time.sleep(poll_interval)
    return False


# --- S14P31D101-327 옵션 B: 3-layer speak() 진입점 ---

_DEFAULT_TIMEOUT_S = 3.0


def _fallback_enabled() -> bool:
    return os.environ.get("TTS_FALLBACK_ENABLED", "1") not in ("0", "false", "False")


def _timeout_s() -> float:
    try:
        return float(os.environ.get("TTS_FALLBACK_TIMEOUT_S", _DEFAULT_TIMEOUT_S))
    except ValueError:
        return _DEFAULT_TIMEOUT_S


async def _synth_with_timeout(text: str, path: Path, timeout: float) -> Path:
    return await asyncio.wait_for(synthesize_to_file(text, path), timeout=timeout)


def _speak_legacy(text: str) -> None:
    """기존 경로 — edge-tts 합성 후 재생 (timeout/캐시 없음)."""
    tmp = Path(tempfile.mktemp(suffix=".mp3"))
    try:
        asyncio.run(synthesize_to_file(text, tmp))
        play_file(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def speak(text: str) -> None:
    """3-layer fallback 발화 (블로킹).

    Layer 1: cache hit  → 사전 합성 wav 즉시 재생
    Layer 2: cache miss → edge-tts 호출 (TTS_FALLBACK_TIMEOUT_S)
    Layer 3: timeout/exception → 사전 캐싱된 fail message wav

    `TTS_FALLBACK_ENABLED=0` 시 1·3 무력화 + 기존 경로(`_speak_legacy`)로 회귀.
    """
    if not _fallback_enabled():
        _speak_legacy(text)
        return

    # Layer 1
    cached = lookup_cached(text)
    if cached is not None:
        logger.info(f"speak: cache hit ({cached.name})")
        play_file(cached)
        return

    # Layer 2
    tmp = Path(tempfile.mktemp(suffix=".mp3"))
    try:
        asyncio.run(_synth_with_timeout(text, tmp, _timeout_s()))
        play_file(tmp)
        return
    except asyncio.TimeoutError:
        logger.warning(f"speak: edge-tts timeout ({_timeout_s():.1f}s) → Layer 3")
    except Exception as e:
        logger.warning(f"speak: edge-tts 예외 → Layer 3 ({type(e).__name__}: {e})")
    finally:
        tmp.unlink(missing_ok=True)

    # Layer 3
    fail_path = fail_message_path()
    if fail_path is not None:
        play_file(fail_path)
    else:
        logger.error("speak: fail message wav 미생성 — 무음 처리. cache_builder 재실행 필요.")
