from fastapi import APIRouter
from app.core.schemas import ReasonRequest, ReasonResponse
from app.core.brain import get_brain

router = APIRouter()


@router.post("/api/reason", response_model=ReasonResponse)
async def reason(req: ReasonRequest) -> ReasonResponse:
    brain = get_brain()
    return await brain.reason(req)