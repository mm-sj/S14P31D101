"""S14P31D101-324: 부팅 시 STT/LLM/TTS cold-start 흡수.

main.py 에서 1줄 호출:
    from preflight import warm_start
    result = warm_start(stt, reasoner,
                        enable=os.environ.get("WARMSTART", "1") != "0")
    log.info(f"warm-start: {result}")

ENV 토글:
    WARMSTART=0  → 즉시 return {"skipped": True}, 314 회귀 시 비활성화 통로
    WARMSTART=1  → STT/LLM/TTS 더미 호출 (default)

산출물 dict (시연 매뉴얼 §부팅 점검 표 입력):
    skipped              : bool
    stt_cold_sec         : float | None — 첫 transcribe 시간 (운영 args 동등)
    llm_warm_sec         : float | None — 첫 reason() 호출 시간 (운영 경로 동등)
    llm_warm_retried     : bool | None  — fallback 반환 여부 (319 raw='' 패턴 모니터 입력)
    tts_cache_decoded_sec: float | None — 캐시 mp3 1개 ffmpeg 디코딩 시간 (재생 X)
    tts_cache_count      : int | None   — 캐시 디렉토리 mp3 개수
    tts_cache_expected   : int          — pre_response 텍스트 풀 합산 (현재 10)
"""
from __future__ import annotations

import logging
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from llm.reason import OllamaReasoner
from llm.validation import FALLBACK_RESPONSE
from tts.engine.player import _mp3_to_pcm
from tts.engine.pre_response import CACHE_DIR as TTS_CACHE_DIR
from tts.engine.pre_response import all_messages
from voice.stt_whisper import WhisperSTT

log = logging.getLogger("preflight")

SAMPLE_RATE = 16000
# 운영 args 동등(vad_filter=True) cold-path 진입을 위한 발화 wav.
# 합성 노이즈/사인파는 Silero VAD reject 또는 Whisper hallucination 폭주(86s 실측)로
# cold 흡수 분리 불가 → 314 코퍼스 짧은 발화 1개를 트리에 commit.
_WARMSTART_WAV = Path(__file__).parent / "voice" / "_warmstart_sample.wav"


def _load_dummy_audio() -> np.ndarray:
    """warm-start용 16kHz mono float32 audio 로드. stdlib wave 만 사용."""
    with wave.open(str(_WARMSTART_WAV), "rb") as w:
        if w.getframerate() != SAMPLE_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise RuntimeError(
                f"warm-start wav 포맷 불일치: sr={w.getframerate()} ch={w.getnchannels()} "
                f"sampwidth={w.getsampwidth()} (요구: 16kHz mono int16)"
            )
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def warm_start(
    stt: WhisperSTT,
    reasoner: OllamaReasoner,
    *,
    enable: bool = True,
) -> dict[str, Any]:
    """Cold-start 흡수. 측정 결과 dict 반환. 단계별 예외는 dict["*_error"] 로 누락 처리."""
    if not enable:
        return {"skipped": True, "reason": "WARMSTART=0"}

    result: dict[str, Any] = {"skipped": False}

    # 1) STT — 운영 transcribe 경로 동등(beam/vad/hotwords 인스턴스 값 그대로).
    #    합성 노이즈는 VAD reject 또는 hallucination 폭주를 일으켜 cold 분리 불가 →
    #    트리에 commit된 314 코퍼스 짧은 발화 wav 사용.
    try:
        dummy = _load_dummy_audio()
        t0 = time.monotonic()
        segments, _info = stt._model.transcribe(
            dummy,
            language=stt._language,
            beam_size=stt._beam_size,
            vad_filter=stt._vad_filter_internal,
            hotwords=stt._hotwords,
        )
        # faster-whisper transcribe 는 lazy generator. 소진 필수.
        _ = " ".join(seg.text.strip() for seg in segments)
        result["stt_cold_sec"] = round(time.monotonic() - t0, 3)
    except Exception as e:
        result["stt_cold_sec"] = None
        result["stt_error"] = f"{type(e).__name__}: {e}"
        log.warning(f"STT warm 실패: {e}")

    # 2) LLM — 운영 reason() 경로 동등. think=False(qwen3 thinking-native + format=json 충돌 회피, 302/319),
    #         max_retries=0(retry 시간 부풀림 차단). FALLBACK 반환 시 llm_warm_retried=True 로 운영 모니터 입력.
    try:
        t0 = time.monotonic()
        reason_obj = reasoner.reason(
            command_text="안녕",
            context={"objects": [], "mode": "office"},
            max_retries=0,
            think=False,
        )
        result["llm_warm_sec"] = round(time.monotonic() - t0, 3)
        result["llm_warm_retried"] = (
            reason_obj.get("tts_text") == FALLBACK_RESPONSE.get("tts_text")
        )
    except Exception as e:
        result["llm_warm_sec"] = None
        result["llm_warm_retried"] = None
        result["llm_error"] = f"{type(e).__name__}: {e}"
        log.warning(f"LLM warm 실패: {e}")

    # 3) TTS 캐시 무결성 + 1개 사전 디코딩 (ffmpeg + numpy decode cold 흡수, 재생 X).
    try:
        cache_files = sorted(TTS_CACHE_DIR.glob("*.mp3"))
        result["tts_cache_count"] = len(cache_files)
        result["tts_cache_expected"] = len(all_messages())
        if len(cache_files) < result["tts_cache_expected"]:
            log.warning(
                f"TTS cache 누락: {len(cache_files)}/{result['tts_cache_expected']} "
                "— `python -m tts.engine.generate_cache` 재실행 필요"
            )
        if cache_files:
            t0 = time.monotonic()
            _ = _mp3_to_pcm(cache_files[0])
            result["tts_cache_decoded_sec"] = round(time.monotonic() - t0, 3)
        else:
            result["tts_cache_decoded_sec"] = None
    except Exception as e:
        result["tts_cache_count"] = None
        result["tts_cache_decoded_sec"] = None
        result["tts_error"] = f"{type(e).__name__}: {e}"
        log.warning(f"TTS cache warm 실패: {e}")

    return result
