from app.core.config import settings
from app.core.brain.base import BaseBrain


def get_brain() -> BaseBrain:
    if settings.brain_provider == "cloud":
        from app.core.brain.cloud import CloudBrain
        return CloudBrain()
    else:
        from app.core.brain.local import LocalBrain
        return LocalBrain()
