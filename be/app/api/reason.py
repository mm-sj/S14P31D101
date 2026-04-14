from fastapi import APIRouter
from pydantic import BaseModel
from typing import Any

router = APIRouter()


class Command(BaseModel):
    source: str
    text: str | None = None


class ReasonRequest(BaseModel):
    context: dict[str, Any]
    command: Command


class ReasonResponse(BaseModel):
    action: str
    target_object: str | None = None
    arm: str
    destination: str | None = None
    tts_text: str
    priority: int


@router.post("/api/reason", response_model=ReasonResponse)
def reason(req: ReasonRequest) -> ReasonResponse:
    """stub: 항상 고정된 응답 반환 (218번 티켓에서 LLM으로 교체)"""
    return ReasonResponse(
        action="pick_and_place",
        target_object="obj_001",
        arm="L",
        destination="home",
        tts_text="명령을 수행할게요!",
        priority=1,
    )
