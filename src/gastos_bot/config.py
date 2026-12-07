from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv


load_dotenv()


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    openai_api_key: str | None
    openai_model: str
    openai_transcription_model: str
    database_path: Path
    supabase_url: str | None = None
    supabase_key: str | None = None
    webhook_secret: str | None = None

    @property
    def uses_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)


def load_settings() -> Settings:
    base_dir = Path(__file__).resolve().parents[2]
    load_dotenv(base_dir / ".env")
    database_path = Path(os.getenv("DATABASE_PATH", "data/expenses.sqlite3"))
    if not database_path.is_absolute():
        database_path = base_dir / database_path
    return Settings(
        telegram_bot_token=os.environ["TELEGRAM_BOT_TOKEN"],
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        openai_transcription_model=os.getenv("OPENAI_TRANSCRIPTION_MODEL", "gpt-4o-mini-transcribe"),
        database_path=database_path,
        supabase_url=os.getenv("SUPABASE_URL") or None,
        supabase_key=os.getenv("SUPABASE_SECRET_KEY") or None,
        webhook_secret=os.getenv("TELEGRAM_WEBHOOK_SECRET") or None,
    )


def today_local() -> date:
    """Fecha de hoy en la zona del usuario. Los servidores de Vercel corren en UTC."""
    try:
        offset_hours = float(os.getenv("BOT_UTC_OFFSET_HOURS", "-3"))
    except ValueError:
        offset_hours = -3.0
    return datetime.now(timezone(timedelta(hours=offset_hours))).date()
