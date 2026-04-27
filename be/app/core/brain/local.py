import json
import httpx
from app.core.brain.base import BaseBrain
from app.core.schemas import ReasonRequest, ReasonResponse
from app.core.config import settings

SYSTEM_PROMPT = """당신은 DeskMate 로봇의 AI 비서입니다.
사용자의 명령과 현재 상황 정보를 보고, 아래 목록에서 적절한 행동을 선택하여 JSON으로 응답하세요.

## 사용 가능한 액션
pick_and_place, push, tap_desk, wave, phone_mount, speak_only, idle, save_mode

## 응답 형식 (반드시 이 JSON만 출력)
{
  "action": "pick_and_place",
  "target_object": "obj_001",
  "arm": "L",
  "destination": "home",
  "tts_text": "명령을 수행할게요!",
  "priority": 1
}

## 규칙
- action은 위 목록에서만 선택
- arm은 "L", "R", "both" 중 선택
- destination은 "home", "user", "trash" 중 선택 (단, save_mode일 경우 사용자가 말한 모드 이름(예: dinner, focus, movie)을 영어로 변환하여 입력)
- JSON 외 다른 텍스트 출력 금지"""


class LocalBrain(BaseBrain):
    async def reason(self, req: ReasonRequest) -> ReasonResponse:
        prompt = f"context: {json.dumps(req.context, ensure_ascii=False)}\ncommand: {req.command.text}"

        async with httpx.AsyncClient(timeout=30) as client:
            res = await client.post(
                settings.brain_url,
                json={
                    "model": settings.brain_model,
                    "system": SYSTEM_PROMPT,
                    "prompt": prompt,
                    "stream": False,
                },
            )
            res.raise_for_status()
            text = res.json()["response"]
            data = json.loads(text)
            return ReasonResponse(**data)