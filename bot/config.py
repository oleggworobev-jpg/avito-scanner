"""Telegram settings loaded from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from avito_scanner.errors import ConfigError


@dataclass(slots=True)
class TelegramSettings:
    token: str
    chat_id: str
    disable_notification: bool = False
    timeout_seconds: float = 20.0
    proxy: Optional[str] = None


def load_dotenv_files(base_dir: Optional[str] = None) -> None:
    """Load .env from cwd and from the project (config) directory without overriding env."""
    load_dotenv(override=False)
    if base_dir:
        candidate = Path(base_dir) / ".env"
        if candidate.exists():
            load_dotenv(candidate, override=False)


def load_telegram_settings(
    *, disable_notification: bool = False, base_dir: Optional[str] = None
) -> TelegramSettings:
    load_dotenv_files(base_dir)
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token:
        raise ConfigError("Не задан TELEGRAM_BOT_TOKEN (добавьте его в .env)")
    if not chat_id:
        raise ConfigError("Не задан TELEGRAM_CHAT_ID (добавьте его в .env)")
    return TelegramSettings(
        token=token,
        chat_id=chat_id,
        disable_notification=disable_notification,
        proxy=(os.getenv("TELEGRAM_PROXY") or "").strip() or None,
    )


def telegram_env_status() -> tuple[bool, bool]:
    """Return (has_token, has_chat_id) after loading .env files."""
    load_dotenv_files()
    return bool((os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()), bool(
        (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    )
