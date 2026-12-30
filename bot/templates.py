"""Message formatting for Telegram."""

from __future__ import annotations

import html

from avito_scanner.models import Listing


def escape_html(value: object) -> str:
    return html.escape(str(value), quote=False)


def format_price(price: int) -> str:
    if price == 0:
        return "Бесплатно"
    return f"{price:,}".replace(",", " ") + " ₽"


def format_listing(listing: Listing) -> str:
    """HTML message card for one listing (Telegram parse_mode=HTML)."""
    url = html.escape(listing.url, quote=True)
    title = html.escape(listing.title[:250], quote=False)
    lines = [f'🏷 <a href="{url}">{title}</a>']

    if listing.price is not None:
        lines.append(f"💰 <b>{format_price(listing.price)}</b>")
    elif listing.price_text:
        lines.append(f"💰 {escape_html(listing.price_text[:100])}")

    if listing.location:
        lines.append(f"📍 {escape_html(listing.location[:150])}")

    seller = listing.seller_label
    if seller:
        lines.append(f"👤 {escape_html(seller[:150])}")

    if listing.published_text:
        lines.append(f"🕒 {escape_html(listing.published_text[:80])}")

    if listing.search_name:
        lines.append(f"🔎 Профиль: {escape_html(listing.search_name[:150])}")

    text = "\n".join(lines)
    return text[:4096]
