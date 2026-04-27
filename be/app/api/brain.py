from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.core.config import settings

router = APIRouter(prefix="/api/brain", tags=["brain"])

class SwitchRequest(BaseModel):
    provider: str  # "local" or "cloud"

@router.get("/status")
def get_brain_status():
    """현재 활성화된 두뇌(AI 엔진) 상태를 반환합니다."""
    return {"provider": settings.brain_provider}

@router.post("/switch")
def switch_brain(req: SwitchRequest):
    """
    로컬 LLM과 클라우드 LLM 간의 전환을 수행합니다.
    주의: 이 변경사항은 서버 메모리에만 적용되며 재시작 시 기본값(local)으로 초기화됩니다.
    """
    if req.provider not in ("local", "cloud"):
        raise HTTPException(status_code=400, detail="Provider must be 'local' or 'cloud'")
    
    settings.brain_provider = req.provider
    return {"message": "Brain switched successfully", "provider": settings.brain_provider}
