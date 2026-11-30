"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent

# Load backend/.env first, then root .env if present
load_dotenv(BASE_DIR / ".env")
load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    """Runtime settings for PharmaLead AI backend."""

    JWT_SECRET: str = os.getenv("JWT_SECRET", "pharmalead-dev-secret-change-in-prod")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))

    MANAGER_USERNAME: str = os.getenv("MANAGER_USERNAME", "manager")
    DEMO_PASSWORD: str = os.getenv("DEMO_PASSWORD", "PharmaDemo2026!")

    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'pharmalead.db').as_posix()}"
    )
    AUTO_IMPORT_ON_START: bool = (
        os.getenv("AUTO_IMPORT_ON_START", "true").strip().lower() == "true"
    )

    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "none").strip().lower()
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-2.5-flash").strip()

    DATA_INPUT_DIR: Path = PROJECT_ROOT / "data" / "input"
    FRONTEND_DIST_DIR: Path = PROJECT_ROOT / "frontend" / "dist"

    @property
    def as_of_date(self) -> date:
        raw = os.getenv("AS_OF_DATE", "").strip()
        if raw:
            try:
                return date.fromisoformat(raw)
            except ValueError:
                pass
        return date.today()


settings = Settings()
