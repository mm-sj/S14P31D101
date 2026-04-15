import json
import re
import os
from openai import AsyncOpenAI
from app.core.brain.base import BaseBrain
from app.core.schemas import ReasonRequest, ReasonResponse

SYSTEM_PROMPT = """당신은 DeskMate 로봇의 AI 비서입니다.
사용자의 명령과 현재 상황 정보를 보고, 아래 목록에서 적절한 행동을 선택하여 JSON으로 응답하세요.

## 사용 가능한 액션
pick_and_place, push, tap_desk, wave, phone_mount, speak_only, idle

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
- destination은 "home", "user", "trash" 중 선택
- JSON 외 다른 텍스트 출력 금지"""


def _extract_json(text: str) -> dict:
    """```json ... ``` 블록이 있으면 추출, 없으면 그대로 파싱"""
    match = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    return json.loads(text)


class CloudBrain(BaseBrain):
    def __init__(self):
        api_key = os.environ.get("GMS_KEY")
        if not api_key:
            raise ValueError("GMS_KEY가 .env에 설정되지 않았습니다.")
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url="https://gms.ssafy.io/gmsapi/api.openai.com/v1",
        )

    async def reason(self, req: ReasonRequest) -> ReasonResponse:
        prompt = f"context: {json.dumps(req.context, ensure_ascii=False)}\ncommand: {req.command.text}"

        res = await self.client.chat.completions.create(
            model="gpt-4.1",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_tokens=1024,
        )
        text = res.choices[0].message.content
        data = _extract_json(text)
        return ReasonResponse(**data)