from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from platformdirs import user_config_dir, user_data_dir

APP_NAME = "viralboy"

DEFAULT_MARKETING_DIR = Path.home() / "projects" / "merketing"


@dataclass
class Config:
    ig_access_token: str
    ig_business_account_id: str
    tiktok_access_token: str
    tiktok_open_id: str
    tiktok_client_key: str
    tiktok_client_secret: str
    tiktok_username: str
    anthropic_api_key: str
    gemini_api_key: str
    llm_provider: str  # "auto" | "gemini" | "anthropic" | ""
    marketing_dir: Path
    data_dir: Path
    config_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "viralboy.sqlite"

    def has_instagram(self) -> bool:
        return bool(self.ig_access_token and self.ig_business_account_id)

    def has_tiktok(self) -> bool:
        return bool(self.tiktok_access_token)

    def has_anthropic(self) -> bool:
        return bool(self.anthropic_api_key)

    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    def effective_llm_provider(self) -> str | None:
        """Resolve which LLM backend to use. Returns 'gemini', 'anthropic', or None."""
        choice = (self.llm_provider or "auto").lower()
        if choice == "gemini" and self.has_gemini():
            return "gemini"
        if choice == "anthropic" and self.has_anthropic():
            return "anthropic"
        # auto / unset / chosen-but-missing: prefer gemini, then anthropic
        if self.has_gemini():
            return "gemini"
        if self.has_anthropic():
            return "anthropic"
        return None


def _load_dotenv_from_known_locations() -> None:
    load_dotenv(Path.cwd() / ".env", override=False)
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
    load_dotenv(Path(user_config_dir(APP_NAME)) / ".env", override=False)


def load_config() -> Config:
    _load_dotenv_from_known_locations()

    data_dir = Path(user_data_dir(APP_NAME))
    config_dir = Path(user_config_dir(APP_NAME))
    data_dir.mkdir(parents=True, exist_ok=True)
    config_dir.mkdir(parents=True, exist_ok=True)

    marketing_env = os.getenv("VIRALBOY_MARKETING_DIR", "").strip()
    marketing_dir = Path(marketing_env).expanduser() if marketing_env else DEFAULT_MARKETING_DIR

    return Config(
        ig_access_token=os.getenv("IG_ACCESS_TOKEN", "").strip(),
        ig_business_account_id=os.getenv("IG_BUSINESS_ACCOUNT_ID", "").strip(),
        tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", "").strip(),
        tiktok_open_id=os.getenv("TIKTOK_OPEN_ID", "").strip(),
        tiktok_client_key=os.getenv("TIKTOK_CLIENT_KEY", "").strip(),
        tiktok_client_secret=os.getenv("TIKTOK_CLIENT_SECRET", "").strip(),
        tiktok_username=os.getenv("TIKTOK_USERNAME", "").strip().lstrip("@"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        llm_provider=os.getenv("LLM_PROVIDER", "").strip().lower(),
        marketing_dir=marketing_dir,
        data_dir=data_dir,
        config_dir=config_dir,
    )
