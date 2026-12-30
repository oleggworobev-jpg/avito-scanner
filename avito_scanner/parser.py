"""HTML parsing helpers for Avito search pages."""

from __future__ import annotations

import html as html_lib
import re
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .models import Listing

BASE_URL = "https://www.avito.ru"
ITEM_SELECTOR = '[data-marker="item"]'

BLOCK_MARKERS = (
    "доступ ограничен",
    "подтвердите, что вы не робот",
    "проверка на робота",
    "вы не робот",
    "проблема с ip",
    "слишком много запросов",
    "captcha",
)

CHALLENGE_MARKERS = (
    "проверка безопасности",
    "нужна небольшая проверка браузера",
    "проверка браузера",
)

EMPTY_MARKERS = (
    "ничего не найдено",
    "объявления не найдены",
    "нет объявлений",
)

_ITEM_ID_RE = re.compile(r"_(\d+)(?:[/?#]|$)")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"\s+")
_AMOUNT_RE = re.compile(
    r"(\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?)\s*"
    r"(тыс[а-яё]*\.?|млн\.?|миллион[а-яё]*|млрд\.?|миллиард[а-яё]*|[kк])?",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\d+")

_MONTHS = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}
_DATE_RE = re.compile(
    r"(\d{1,2})\s+(" + "|".join(_MONTHS) + r")(?:\s+(\d{4}))?"
    r"(?:\s+в?\s*(\d{1,2}):(\d{2}))?"
)
_REL_MIN_RE = re.compile(r"(\d+)\s*мин(?:ут[уы]?|\.)?\s*назад")
_REL_HOUR_RE = re.compile(r"(\d+)\s*час(?:а|ов)?\s*назад")
_REL_DAY_RE = re.compile(r"(\d+)\s*(?:дн(?:я|ей)?|день)\s*назад")
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")


def normalize_text(value: str) -> str:
    """Lowercase, normalize spaces and ё, for robust substring matching."""
    text = value.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2009", " ")
    text = text.lower().replace("ё", "е")
    return _WS_RE.sub(" ", text).strip()


def parse_price(value: Optional[str]) -> Optional[int]:
    """Parse Russian price text like '50 000 ₽', '1,5 млн', 'от 10 000'."""
    if not value:
        return None
    text = normalize_text(value)
    if "бесплатно" in text or "даром" in text:
        return 0
    match = _AMOUNT_RE.search(text)
    if match is None:
        return None
    number = re.sub(r"[\s\u00a0\u202f]", "", match.group(1)).replace(",", ".")
    try:
        amount = float(number)
    except ValueError:
        return None
    multiplier = (match.group(2) or "").lower().replace(".", "")
    if multiplier.startswith("тыс") or multiplier in {"k", "к"}:
        amount *= 1_000
    elif multiplier.startswith(("млн", "миллион")):
        amount *= 1_000_000
    elif multiplier.startswith(("млрд", "миллиард")):
        amount *= 1_000_000_000
    return int(round(amount))


def extract_item_id(href: str) -> Optional[str]:
    """Return numeric listing id from an Avito item URL path."""
    if not href:
        return None
    matches = _ITEM_ID_RE.findall(urlsplit(href).path)
    return matches[-1] if matches else None


def extract_title(html: str) -> str:
    match = _TITLE_RE.search(html or "")
    if not match:
        return ""
    return _WS_RE.sub(" ", html_lib.unescape(match.group(1))).strip()


def visible_text(html: str) -> str:
    """Very rough visible-text extraction, used only for block/challenge checks."""
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return _WS_RE.sub(" ", html_lib.unescape(text)).strip()


def is_blocked_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in BLOCK_MARKERS)


def is_challenge_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in CHALLENGE_MARKERS)


def is_empty_search_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in EMPTY_MARKERS)


def parse_relative_date(text: str, *, now: Optional[datetime] = None) -> Optional[datetime]:
    """Best-effort parsing of Avito date labels ('2 часа назад', 'Вчера в 14:30', ...)."""
    if not text:
        return None
    raw = text.replace("\u00a0", " ").strip()
    low = normalize_text(raw)
    now = now or datetime.now()

    if "только что" in low:
        return now.replace(microsecond=0)

    match = _REL_MIN_RE.search(low)
    if match:
        return (now - timedelta(minutes=int(match.group(1)))).replace(microsecond=0)

    match = _REL_HOUR_RE.search(low)
    if match:
        return (now - timedelta(hours=int(match.group(1)))).replace(microsecond=0)

    match = _REL_DAY_RE.search(low)
    if match:
        return (now - timedelta(days=int(match.group(1)))).replace(microsecond=0)

    time_match = _TIME_RE.search(low)
    hour = int(time_match.group(1)) if time_match and int(time_match.group(1)) < 24 else 0
    minute = int(time_match.group(2)) if time_match and int(time_match.group(1)) < 24 else 0

    if low.startswith("вчера"):
        base = now - timedelta(days=1)
        return base.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if low.startswith("сегодня"):
        return now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    match = _DATE_RE.search(low)
    if match:
        day = int(match.group(1))
        month = _MONTHS[match.group(2)]
        year = int(match.group(3)) if match.group(3) else now.year
        hh = int(match.group(4)) if match.group(4) else 0
        mm = int(match.group(5)) if match.group(5) else 0
        try:
            result = datetime(year, month, day, hh, mm)
        except ValueError:
            return None
        if not match.group(3) and result.date() > now.date():
            try:
                result = result.replace(year=result.year - 1)
            except ValueError:
                return None
        return result

    return None


def _absolute_url(href: str, *, keep_query: bool = True) -> Optional[str]:
    if not href:
        return None
    try:
        parsed = urlsplit(urljoin(BASE_URL, href))
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        return None
    query = parsed.query if keep_query else ""
    return urlunsplit(("https", host, parsed.path or "/", query, ""))


def _text(node) -> str:
    if node is None:
        return ""
    return _WS_RE.sub(" ", node.get_text(" ", strip=True)).strip()


def _seller_type_from(item, seller_link) -> Optional[str]:
    parts: list[str] = []
    for selector in (
        '[data-marker="seller-info/name"]',
        '[data-marker="seller-info/summary"]',
        '[data-marker^="badge-title-"]',
        '[data-marker="seller-info/label"]',
    ):
        for node in item.select(selector):
            parts.append(_text(node))
    if seller_link is not None:
        parts.append(_text(seller_link))
    haystack = normalize_text(" ".join(parts))
    if "частное лицо" in haystack or "частный продавец" in haystack:
        return "private"
    if "компания" in haystack or "магазин" in haystack or "дилер" in haystack:
        return "company"
    return None


def _extract_image(item) -> str:
    img = item.select_one('img[itemprop="image"]')
    if img is not None:
        src = (img.get("src") or "").strip()
        if src.startswith("https://"):
            return src
    for node in item.select('[data-marker^="slider-image/image-"]'):
        marker = node.get("data-marker") or ""
        value = marker[len("slider-image/image-"):]
        if value.startswith("https://"):
            return value
    return ""


def _extract_description(item) -> str:
    candidates = []
    for node in item.find_all("p"):
        text = _text(node)
        if not text:
            continue
        style = node.get("style") or ""
        lines = re.search(r"--module-max-lines-size:\s*(\d+)", style)
        score = int(lines.group(1)) if lines else 0
        candidates.append((score, len(text), text))
    if not candidates:
        return ""
    candidates.sort(key=lambda entry: (entry[0] >= 2, entry[1]), reverse=True)
    return candidates[0][2][:1000]


def parse_html(html: str, *, now: Optional[datetime] = None) -> list[Listing]:
    """Extract listings from an Avito search page HTML."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    listings: list[Listing] = []
    seen: set[str] = set()

    for item in soup.select(ITEM_SELECTOR):
        link = item.select_one('a[data-marker="item-title"]')
        if link is None:
            link = item.select_one('[data-marker="item-title"] a')
        if link is None:
            link = item.select_one('a[itemprop="url"]')
        title = _text(link)
        href = (link.get("href") or "").strip() if link is not None else ""
        url = _absolute_url(href)
        item_id = (item.get("data-item-id") or "").strip()
        if not item_id.isdigit():
            item_id = extract_item_id(href) or ""
        if not title or not url or not item_id or item_id in seen:
            continue
        seen.add(item_id)

        price_node = item.select_one('[data-marker="item-price"]')
        price_text = _text(price_node)
        if not price_text:
            meta = item.select_one('meta[itemprop="price"]')
            if meta is not None:
                price_text = (meta.get("content") or "").strip()

        seller_link = item.select_one('a[href*="src=search_seller_info"]')
        seller_name = _text(item.select_one('[data-marker="seller-info/name"]'))
        if not seller_name and seller_link is not None:
            lines = [line.strip() for line in seller_link.get_text("\n").splitlines() if line.strip()]
            if lines:
                seller_name = lines[0]

        date_text = _text(item.select_one('[data-marker="item-date"]'))
        published_at = parse_relative_date(date_text, now=now)

        listings.append(
            Listing(
                id=item_id,
                title=title,
                url=url,
                price=parse_price(price_text),
                price_text=price_text,
                location=_text(item.select_one('[data-marker="item-location"]'))
                or _text(item.select_one('[data-marker="item-address"]')),
                params=_text(item.select_one('[data-marker="item-specific-params"]')),
                description=_extract_description(item),
                seller_name=seller_name,
                seller_type=_seller_type_from(item, seller_link),
                seller_url=_absolute_url(seller_link.get("href") or "", keep_query=False)
                if seller_link is not None
                else "",
                published_at=published_at,
                published_text=date_text,
                image_url=_extract_image(item),
            )
        )
    return listings
