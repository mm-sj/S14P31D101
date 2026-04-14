from pydantic import BaseModel
from typing import Any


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