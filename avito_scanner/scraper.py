"""Fetching Avito search pages: httpx first, Playwright as a fallback."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Optional
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import httpx

from .errors import BlockedError, ChallengeError, ParseError, ScraperError
from .models import Defaults, SearchProfile
from .parser import (
    ITEM_SELECTOR,
    extract_title,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    visible_text,
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Upgrade-Insecure-Requests": "1",
}

SORT_CODES = {"date": "104", "price_asc": "1", "price_desc": "2"}


def build_search_urls(profile: SearchProfile) -> list[str]:
    """Build search page URLs from a profile (query, prices, sort, pagination)."""
    parsed = urlsplit(profile.url)
    pairs: list[tuple[str, str]] = parse_qsl(parsed.query, keep_blank_values=True)

    def set_param(key: str, value: Optional[str]) -> None:
        pairs[:] = [(k, v) for k, v in pairs if k != key]
        if value is not None and value != "":
            pairs.append((key, value))

    set_param("q", profile.query or None)
    set_param("pmin", str(profile.price_min) if profile.price_min is not None else None)
    set_param("pmax", str(profile.price_max) if profile.price_max is not None else None)
    set_param("s", SORT_CODES.get(profile.sort))
    for key, value in profile.extra_params.items():
        set_param(key, value)

    urls: list[str] = []
    for page in range(1, profile.max_pages + 1):
        page_pairs = list(pairs)
        if page > 1:
            page_pairs.append(("p", str(page)))
        query = urlencode(page_pairs)
        urls.append(
            urlunsplit(
                (parsed.scheme or "https", parsed.netloc, parsed.path or "/", query, "")
            )
        )
    return urls


def _playwright_proxy(proxy_url: Optional[str]) -> Optional[dict[str, str]]:
    if not proxy_url:
        return None
    parsed = urlsplit(proxy_url)
    if not parsed.hostname:
        return None
    server = f"{parsed.scheme or 'http'}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    result = {"server": server}
    if parsed.username:
        result["username"] = unquote(parsed.username)
    if parsed.password:
        result["password"] = unquote(parsed.password)
    return result


class Scraper:
    """HTTP + browser fetcher with retries, rate limiting and block detection."""

    def __init__(self, defaults: Defaults, logger: Optional[logging.Logger] = None):
        self.defaults = defaults
        self._logger = logger or logging.getLogger("avito_scanner.scraper")
        self._client: Optional[httpx.AsyncClient] = None
        self._playwright = None
        self._browser = None
        self._context = None

    # --- lifecycle ----------------------------------------------------------

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: dict = {
                "headers": HEADERS,
                "timeout": httpx.Timeout(self.defaults.timeout_seconds),
                "follow_redirects": True,
            }
            if self.defaults.proxy:
                kwargs["proxy"] = self.defaults.proxy
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._context is not None:
            try:
                await self._context.close()
            except Exception:  # pragma: no cover - best effort
                pass
            self._context = None
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:  # pragma: no cover - best effort
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:  # pragma: no cover - best effort
                pass
            self._playwright = None

    # --- rate limiting ------------------------------------------------------

    async def polite_sleep(self, multiplier: float = 1.0) -> None:
        base = self.defaults.request_delay_seconds * multiplier
        if base <= 0:
            return
        await asyncio.sleep(base + random.uniform(0, base * 0.5))

    def _backoff(self, failed_attempt: int) -> float:
        return self.defaults.retry_backoff_seconds * (2 ** (failed_attempt - 1))

    # --- public API ---------------------------------------------------------

    async def fetch_page(self, url: str) -> str:
        """Fetch a search page and return HTML. Tries Playwright if httpx is blocked."""
        try:
            return await self._fetch_via_http(url)
        except ScraperError as exc:
            if not self.defaults.use_playwright_fallback:
                raise
            self._logger.warning(
                "httpx: %s (%s) — пробую Playwright: %s", type(exc).__name__, exc, url
            )
        return await self._fetch_via_playwright(url)

    # --- httpx --------------------------------------------------------------

    def _check_html(self, html: str) -> str:
        title = extract_title(html)
        text = visible_text(html)
        if is_blocked_page(title, text):
            raise BlockedError(f"Авито ограничил доступ: {title or 'blocked'}")
        if is_challenge_page(title, text):
            raise ChallengeError(f"Проверка браузера: {title or 'challenge'}")
        if ITEM_SELECTOR in html or is_empty_search_page(title, text):
            return html
        raise ParseError(f"На странице не найдено объявлений (title: {title!r})")

    async def _fetch_via_http(self, url: str) -> str:
        client = self._get_client()
        attempts = self.defaults.retries + 1
        last_error = ""
        for attempt in range(1, attempts + 1):
            try:
                response = await client.get(url)
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < attempts:
                    await asyncio.sleep(self._backoff(attempt))
                    continue
                raise ScraperError(f"Сетевая ошибка при запросе {url}: {last_error}") from exc

            if response.status_code in (403, 429, 439):
                # Let the classifier decide: block vs browser challenge.
                return self._check_html(response.text)
            if response.status_code >= 500 and attempt < attempts:
                await asyncio.sleep(self._backoff(attempt))
                continue
            if response.status_code >= 400:
                raise ScraperError(f"HTTP {response.status_code} для {url}")
            return self._check_html(response.text)

        raise ScraperError(f"Не удалось получить {url}: {last_error}")

    # --- Playwright ---------------------------------------------------------

    async def _ensure_browser(self) -> None:
        if self._context is not None:
            return
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise ScraperError(
                "Playwright не установлен. Установите: pip install playwright "
                "&& python -m playwright install chromium"
            ) from exc

        self._playwright = await async_playwright().start()
        launch_kwargs: dict = {
            "headless": self.defaults.playwright_headless,
            "args": ["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        }
        proxy = _playwright_proxy(self.defaults.proxy)
        if proxy:
            launch_kwargs["proxy"] = proxy
        try:
            self._browser = await self._playwright.chromium.launch(**launch_kwargs)
            self._context = await self._browser.new_context(
                locale="ru-RU",
                timezone_id="Europe/Moscow",
                user_agent=HEADERS["User-Agent"],
                viewport={"width": 1366, "height": 900},
                extra_http_headers={"Accept-Language": HEADERS["Accept-Language"]},
            )
            await self._context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
        except Exception as exc:
            await self.aclose()
            raise ScraperError(f"Не удалось запустить Chromium: {exc}") from exc

    async def _fetch_via_playwright(self, url: str) -> str:
        await self._ensure_browser()
        assert self._context is not None
        page = await self._context.new_page()
        try:
            try:
                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=self.defaults.timeout_seconds * 1000,
                )
            except Exception as exc:
                raise ScraperError(f"Playwright: ошибка навигации {url}: {exc}") from exc

            status = response.status if response is not None else 0
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.defaults.challenge_wait_seconds
            html = ""
            while True:
                html = await page.content()
                title = extract_title(html)
                text = visible_text(html)
                if (
                    ITEM_SELECTOR in html
                    or is_empty_search_page(title, text)
                    or is_blocked_page(title, text)
                ):
                    break
                if loop.time() >= deadline:
                    break
                await asyncio.sleep(1.0)

            title = extract_title(html)
            text = visible_text(html)
            if is_blocked_page(title, text):
                raise BlockedError(f"Авито ограничил доступ (Playwright): {title or 'blocked'}")
            if is_challenge_page(title, text) or status == 439:
                raise ChallengeError(f"Проверка браузера не пройдена: {title or 'challenge'}")
            if status >= 400:
                raise ScraperError(f"HTTP {status} для {url} (Playwright)")
            if ITEM_SELECTOR in html or is_empty_search_page(title, text):
                return html
            raise ParseError(f"На странице не найдено объявлений (Playwright, title: {title!r})")
        finally:
            try:
                await page.close()
            except Exception:  # pragma: no cover - best effort
                pass
