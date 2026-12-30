from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from avito_scanner.models import AppConfig, Defaults, Listing, SearchProfile, TelegramConfig
from avito_scanner.scheduler import run_profile
from avito_scanner.storage import Storage

FIXTURES = Path(__file__).parent / "fixtures"


class FakeScraper:
    def __init__(self, html: str):
        self.html = html
        self.urls: list[str] = []

    async def fetch_page(self, url: str) -> str:
        self.urls.append(url)
        return self.html

    async def polite_sleep(self, multiplier: float = 1.0) -> None:
        return None


class FakeNotifier:
    def __init__(self):
        self.listings: list[Listing] = []
        self.texts: list[str] = []

    async def send_listings(self, listings: list[Listing], *, pause: float = 0.4) -> None:
        self.listings.extend(listings)

    async def send_text(self, text: str, **kwargs) -> None:
        self.texts.append(text)


def make_config(max_notifications: int = 15) -> AppConfig:
    defaults = Defaults(max_notifications_per_run=max_notifications)
    profile = SearchProfile(
        name="iPhone 15 Москва",
        url="https://www.avito.ru/moskva/telefony",
        query="iphone 15",
        price_min=50000,
        price_max=90000,
        exclude_words=["обмен"],
        require_words=["iphone"],
        max_pages=1,
    )
    return AppConfig(defaults=defaults, telegram=TelegramConfig(), searches=[profile])


def run(config: AppConfig, storage: Storage, scraper: FakeScraper, notifier: FakeNotifier, profile=None):
    return asyncio.run(
        run_profile(
            profile or config.searches[0],
            config=config,
            scraper=scraper,
            storage=storage,
            notifier=notifier,
        )
    )


def test_first_run_notifies_and_second_run_is_silent(tmp_path):
    html = (FIXTURES / "search_page.html").read_text(encoding="utf-8")
    config = make_config()
    storage = Storage(tmp_path / "avito.db")
    scraper = FakeScraper(html)
    notifier = FakeNotifier()
    try:
        result = run(config, storage, scraper, notifier)
        assert result.status == "ok"
        assert result.found == 3
        assert result.matched == 2  # third has no price -> filtered out
        assert result.new_count == 2
        assert result.notified == 2
        assert sorted(listing.id for listing in notifier.listings) == ["1234567890", "9876543210"]
        assert scraper.urls == [
            "https://www.avito.ru/moskva/telefony?q=iphone+15&pmin=50000&pmax=90000&s=104"
        ]

        notifier.listings.clear()
        result2 = run(config, storage, scraper, notifier)
        assert result2.new_count == 0
        assert result2.notified == 0
        assert notifier.listings == []

        runs = storage.last_runs(2)
        assert len(runs) == 2
        assert runs[0]["new_count"] == 0
        assert runs[1]["new_count"] == 2
    finally:
        storage.close()


def test_notify_on_first_run_false(tmp_path):
    html = (FIXTURES / "search_page.html").read_text(encoding="utf-8")
    config = make_config()
    profile = config.searches[0]
    profile.notify_on_first_run = False
    storage = Storage(tmp_path / "avito.db")
    notifier = FakeNotifier()
    try:
        result = run(config, storage, FakeScraper(html), notifier, profile)
        assert result.new_count == 2
        assert result.notified == 0
        assert notifier.listings == []

        # New listing appears later: only it should be notified.
        html_new = (
            html.replace('data-item-id="5555555555"', 'data-item-id="7777777777"')
            .replace(" (обмен)", "")
            .replace("Цена не указана", "75 000 ₽")
            .replace("Возможен обмен на Android.", "Отличное состояние, полный комплект.")
        )
        notifier.listings.clear()
        result2 = run(config, storage, FakeScraper(html_new), notifier, profile)
        assert result2.new_count == 1
        assert result2.notified == 1
        assert [listing.id for listing in notifier.listings] == ["7777777777"]
    finally:
        storage.close()


def test_notification_limit_sends_summary(tmp_path):
    html = (FIXTURES / "search_page.html").read_text(encoding="utf-8")
    config = make_config(max_notifications=1)
    storage = Storage(tmp_path / "avito.db")
    notifier = FakeNotifier()
    try:
        result = run(config, storage, FakeScraper(html), notifier)
        assert result.new_count == 2
        assert result.notified == 1
        assert len(notifier.listings) == 1
        assert len(notifier.texts) == 1
        assert "ещё <b>1</b>" in notifier.texts[0]
    finally:
        storage.close()


def test_scrape_error_is_recorded(tmp_path):
    class FailingScraper(FakeScraper):
        async def fetch_page(self, url: str) -> str:
            raise RuntimeError("IP blocked")

    config = make_config()
    storage = Storage(tmp_path / "avito.db")
    notifier = FakeNotifier()
    try:
        result = run(config, storage, FailingScraper(""), notifier)
        assert result.status == "error"
        assert "IP blocked" in (result.error or "")
        last = storage.last_run_for(config.searches[0].name)
        assert last["status"] == "error"
        assert "IP blocked" in last["error"]
        assert notifier.listings == []
    finally:
        storage.close()
