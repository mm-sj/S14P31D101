from abc import ABC, abstractmethod
from app.core.schemas import ReasonRequest, ReasonResponse


class BaseBrain(ABC):
    @abstractmethod
    async def reason(self, req: ReasonRequest) -> ReasonResponse:
        pass