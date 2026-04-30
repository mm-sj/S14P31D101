"""Cold Start 흡수 파이프라인 — Ollama 직접 호출 버전."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

import httpx

from tts.engine.engine import synthesize_to_file
from tts.engine.player import play_file_async
from tts.engine.pre_response import pick_pre_response_cached

OLLAMA_HOST = os.getenv("LLM_HOST", "192.168.100.230")
OLLAMA_PORT = 11434
OLLAMA_MODEL = os.getenv("LLM_MODEL", "qwen3:1.7b-q4_K_M")

SYSTEM_PROMPT = """너는 Jabis 로봇의 두뇌야, 한국형 아이언맨 자비스야.
출력형식 : JSON만, 액션목록 중 고르는 것만 한다면 설명금지, 간단한 대화면 설명을 충분하게
사용자 명령을 받으면 아래 action 중 하나를 골라 JSON으로만 응답해.

허용 action:
- pick_and_place: 물체를 집어서 다른 위치로 옮길 때
- push: 물체를 사용자 쪽으로 밀어줄 때
- tap_desk: 책상을 두드려서 주의를 환기할 때
- wave: 손을 흔들어 인사할 때
- phone_mount: 휴대폰을 거치대에 올릴 때
- towel_cover: 수건으로 물체를 덮을 때
- towel_fold: 수건을 접을 때
- mode_switch: 모드를 전환할 때
- speak_only: 팔 동작 없이 말만 할 때
- idle: 아무것도 하지 않을 때

응답 예시:
{"action":"pick_and_place","target_object":"obj_001","arm":"L","destination":"home","tts_text":"컵 정리할게요!","priority":1}
실시간 정보(날씨, 뉴스, 시간 등)는 알 수 없으니 "확인할 수 없어요"라고 솔직하게 답해. 절대 지어내지 마.
반드시 JSON,한국어로만 출력. 설명 금지.
tts_text는 자연스러운 한국어 존댓말로, 친근하고 짧게 답해라."""


async def call_ollama(user_text: str, context: dict) -> dict:
    """Ollama /api/chat 직접 호출, JSON 응답 파싱."""
    payload = {
        "model": OLLAMA_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"현재 상황: {context}\n\n사용자: {user_text}"},
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/chat", json=payload)
        data = resp.json()
        return json.loads(data["message"]["content"])


async def handle_command(user_text: str, context: dict, category: str = "default") -> dict:
    """STT 완료 후 호출. 선응답 재생 + LLM 요청 동시."""
    t_start = time.monotonic()

    pre_msg, cached_path = pick_pre_response_cached(category)
    llm_task = asyncio.create_task(call_ollama(user_text, context))

    if cached_path:
        await play_file_async(cached_path)

    t_pre = time.monotonic()
    print(f"[선응답] '{pre_msg}' — {t_pre - t_start:.2f}s")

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
