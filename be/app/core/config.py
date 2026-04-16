from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    brain_provider: str = "local"
    brain_url: str = "http://localhost:11434/api/generate"
    brain_model: str = "qwen2.5:7b-q4"

    class Config:
        env_file = ".env"


settings = Settings()
