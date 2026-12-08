from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "SentryAI"
    APP_ENV: str = "development"
    DEBUG: bool = True

    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'data' / 'sentryai.db').as_posix()}"

    SECRET_KEY: str = "sentryai-local-dev-secret-key-change-in-production-9f8a7b6c5d4e3f2a"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    DATA_DIR: str = str(BASE_DIR / "data")
    UPLOAD_DIR: str = str(BASE_DIR / "data" / "uploads")
    PROCESSED_DIR: str = str(BASE_DIR / "data" / "processed")
    ARTIFACTS_DIR: str = str(BASE_DIR / "artifacts" / "models")
    MAX_UPLOAD_MB: int = 4096

    RISK_THRESHOLD_MEDIUM: float = 35.0
    RISK_THRESHOLD_HIGH: float = 70.0
    PREDICTION_HORIZON_DAYS: int = 14

    SEED_DEMO_USER: bool = False
    DEMO_USER_EMAIL: str = "engineer@sentryai.local"
    DEMO_USER_PASSWORD: str = ""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def ensure_directories(self) -> None:
        for path_str in (self.DATA_DIR, self.UPLOAD_DIR, self.PROCESSED_DIR, self.ARTIFACTS_DIR):
            Path(path_str).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
