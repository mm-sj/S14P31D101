from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    brain_provider: str = "local"
    brain_url: str = "http://localhost:11434/api/generate"
    brain_model: str = "qwen2.5:7b-q4"
    jetson_ws_url: str = "ws://localhost:8765"  # 2호기 WS 주소

    class Config:
        env_file = ".env"


settings = Settings()
