"""Domain models for the Avito scanner."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass(slots=True)
class Listing:
    """Normalized Avito listing."""

    id: str
    title: str
    url: str
    price: Optional[int] = None
    price_text: str = ""
    location: str = ""
    params: str = ""
    description: str = ""
    seller_name: str = ""
    seller_type: Optional[str] = None  # "private" | "company" | None
    seller_url: str = ""
    published_at: Optional[datetime] = None
    published_text: str = ""
    image_url: str = ""
    search_name: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def seller_label(self) -> str:
        if self.seller_type == "private":
            kind = "Частное лицо"
        elif self.seller_type == "company":
            kind = "Компания"
        else:
            kind = ""
        if self.seller_name and kind:
            return f"{kind} · {self.seller_name}"
        return kind or self.seller_name

    @property
    def text_for_search(self) -> str:
        return " ".join(part for part in (self.title, self.description, self.params) if part)


@dataclass(slots=True)
class SearchProfile:
    """One monitored search profile."""

    name: str
    url: str
    query: str = ""
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    sort: str = "date"
    max_pages: int = 1
    exclude_words: list[str] = field(default_factory=list)
    require_words: list[str] = field(default_factory=list)
    require_all_words: bool = True
    private_only: bool = False
    company_only: bool = False
    min_published_minutes: Optional[int] = None
    notify_on_first_run: bool = True
    extra_params: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Defaults:
    """Global scanner defaults."""

    interval_seconds: int = 300
    jitter_seconds: int = 60
    max_pages: int = 1
    request_delay_seconds: float = 2.0
    timeout_seconds: float = 25.0
    retries: int = 2
    retry_backoff_seconds: float = 2.0
    proxy: Optional[str] = None
    use_playwright_fallback: bool = True
    playwright_headless: bool = True
    challenge_wait_seconds: float = 12.0
    max_notifications_per_run: int = 15
    db_path: str = "data/avito.db"
    log_path: str = "logs/avito-scanner.log"
    log_level: str = "INFO"


@dataclass(slots=True)
class TelegramConfig:
    """Non-secret Telegram settings (secrets live in .env)."""

    disable_notification: bool = False


@dataclass(slots=True)
class AppConfig:
    defaults: Defaults
    telegram: TelegramConfig
    searches: list[SearchProfile]
    base_dir: str = "."
