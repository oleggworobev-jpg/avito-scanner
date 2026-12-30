"""Telegram Bot API client: sending notifications and long polling."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import httpx

from avito_scanner.errors import NotifierError
from avito_scanner.models import Listing

from .config import TelegramSettings
from .templates import format_listing

API_BASE = "https://api.telegram.org"


class TelegramNotifier:
    """Minimal async Telegram client. Token is never logged."""

    def __init__(self, settings: TelegramSettings, logger: Optional[logging.Logger] = None):
        self.settings = settings
        self._logger = logger or logging.getLogger("avito_scanner.notifier")
        client_kwargs: dict = {"timeout": settings.timeout_seconds}
        if settings.proxy:
            client_kwargs["proxy"] = settings.proxy
        self._client = httpx.AsyncClient(**client_kwargs)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(
        self, method: str, payload: Optional[dict] = None, *, timeout: Optional[float] = None
    ) -> dict:
        url = f"{API_BASE}/bot{self.settings.token}/{method}"
        last_error = ""
        for attempt in range(1, 4):
            try:
                response = await self._client.post(
                    url,
                    json=payload or {},
                    timeout=timeout or self.settings.timeout_seconds,
                )
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < 3:
                    await asyncio.sleep(1.0 * attempt)
                    continue
                raise NotifierError(f"Telegram {method}: сетевая ошибка ({last_error})") from exc

            try:
                data = response.json()
            except ValueError:
                data = {}

            if response.status_code == 429:
                retry_after = int((data.get("parameters") or {}).get("retry_after", 1) or 1)
                last_error = f"429, retry_after={retry_after}"
                if attempt < 3:
                    await asyncio.sleep(min(retry_after, 30))
                    continue
                raise NotifierError(f"Telegram {method}: слишком много запросов (429)")
            if response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < 3:
                    await asyncio.sleep(1.0 * attempt)
                    continue
                raise NotifierError(f"Telegram {method}: ошибка сервера ({last_error})")
            if not data.get("ok"):
                description = data.get("description") or f"HTTP {response.status_code}"
                hint = ""
                if response.status_code == 401:
                    hint = " — проверьте TELEGRAM_BOT_TOKEN"
                elif response.status_code == 400 and "chat not found" in str(description).lower():
                    hint = " — проверьте TELEGRAM_CHAT_ID и нажмите Start у бота"
                raise NotifierError(f"Telegram {method}: {description}{hint}")
            return data

        raise NotifierError(f"Telegram {method}: {last_error or 'неизвестная ошибка'}")

    async def get_me(self) -> dict:
        data = await self._call("getMe")
        return data.get("result") or {}

    async def get_updates(self, *, offset: Optional[int] = None, timeout: int = 25) -> list[dict]:
        payload: dict = {"timeout": timeout, "allowed_updates": ["message", "edited_message"]}
        if offset is not None:
            payload["offset"] = offset
        data = await self._call("getUpdates", payload, timeout=timeout + 10)
        return data.get("result") or []

    async def send_text(self, text: str, *, disable_notification: Optional[bool] = None) -> None:
        payload = {
            "chat_id": self.settings.chat_id,
            "text": text[:4096],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": (
                self.settings.disable_notification
                if disable_notification is None
                else disable_notification
            ),
        }
        await self._call("sendMessage", payload)

    async def send_listing(self, listing: Listing) -> None:
        await self.send_text(format_listing(listing))

    async def send_listings(self, listings: list[Listing], *, pause: float = 0.4) -> None:
        for index, listing in enumerate(listings):
            await self.send_listing(listing)
            if index < len(listings) - 1 and pause > 0:
                await asyncio.sleep(pause)
