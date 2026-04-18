"""Cold Start 흡수 파이프라인.

STT 완료 후:
1) 캐시된 선응답 즉시 재생 (< 0.1s 시작)
2) 동시에 2호기 /api/reason 전송
3) LLM 응답 수신 → 실제 TTS 재생
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path

import httpx

from tts.engine.engine import synthesize_to_file
from tts.engine.player import play_file_async
from tts.engine.pre_response import pick_pre_response_cached


async def send_to_reason(payload: dict, host: str = "192.168.10.2") -> dict:
    """2호기 /api/reason 호출 (Ollama cold start 포함)."""
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(f"http://{host}:8000/api/reason", json=payload)
        return resp.json()


async def handle_command(user_text: str, context: dict, category: str = "default") -> dict:
    """
    STT 완료 후 호출.
    1) TTS 선응답 재생 + 2호기 전송 동시 실행
    2) 2호기 응답 수신 후 실제 TTS 재생
    """
    t_start = time.monotonic()

    # Phase 1: 선응답 즉시 재생 + LLM 요청 동시
    pre_msg, cached_path = pick_pre_response_cached(category)
    payload = {"command": user_text, "context": context}

    llm_task = asyncio.create_task(send_to_reason(payload))

    if cached_path:
        await play_file_async(cached_path)

    t_pre = time.monotonic()
    print(f"[선응답] '{pre_msg}' — {t_pre - t_start:.2f}s")

    # Phase 2: LLM 응답 대기 → 실제 TTS 재생
    result = await llm_task
    t_llm = time.monotonic()
    print(f"[LLM 응답] {t_llm - t_start:.2f}s")

    tts_text = result.get("tts_text", "")
    if tts_text:
        tmp = Path(tempfile.mktemp(suffix=".mp3"))
        await synthesize_to_file(tts_text, tmp)
        await play_file_async(tmp)
        tmp.unlink(missing_ok=True)

    t_end = time.monotonic()
    print(f"[완료] 총 {t_end - t_start:.2f}s | 첫 응답 {t_pre - t_start:.2f}s")

    return result
