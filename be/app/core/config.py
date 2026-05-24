import os

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    brain_provider: str = "local"
    brain_url: str = "http://localhost:11434/api/generate"
    brain_model: str = "qwen2.5:7b-q4"
    jetson_ws_url: str = "ws://127.0.0.1:9000/ws"  # BE와 server.py 동일 머신(2호기)

    class Config:
        env_file = ".env"


settings = Settings()


def is_mock_mode() -> bool:
    """coarse-grained 가드. m.sh → true, j1/j2.sh → false.
    fine-grained MOCK_TOP_CAM 등은 이 함수가 true 일 때만 의미가 있음."""
    return os.getenv("MOCK_MODE", "false").lower() == "true"
