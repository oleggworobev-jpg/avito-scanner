from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from avito_scanner.models import Listing, SearchProfile
from avito_scanner.parser import (
    extract_item_id,
    extract_title,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    normalize_text,
    parse_html,
    parse_price,
    parse_relative_date,
    visible_text,
)

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 30, 15, 0, 0)


@pytest.fixture()
def search_html() -> str:
    return (FIXTURES / "search_page.html").read_text(encoding="utf-8")


def test_parse_html_extracts_listings(search_html: str):
    listings = parse_html(search_html, now=NOW)
    assert [listing.id for listing in listings] == ["1234567890", "9876543210", "5555555555"]

    first = listings[0]
    assert first.title == "iPhone 15 128 ГБ, как новый"
    assert first.price == 70000
    assert first.price_text == "70 000 ₽"
    assert first.url == "https://www.avito.ru/moskva/telefony/iphone_15_128_gb_1234567890"
    assert first.location == "Москва, м. Тверская"
    assert first.params == "128 ГБ, как новый"
    assert "полный комплект" in first.description
    assert first.seller_name == "Иван"
    assert first.seller_type == "private"
    assert first.published_text == "2 часа назад"
    assert first.published_at == datetime(2026, 12, 30, 13, 0, 0)
    assert first.image_url == "https://00.img.avito.st/image/1/abc.jpg"

    second = listings[1]
    assert second.title == "iPhone 15 Pro 256 ГБ"
    assert second.price == 65000
    assert second.url == (
        "https://www.avito.ru/moskva/telefony/iphone_15_pro_9876543210?context=abc"
    )
    assert second.seller_type == "company"
    assert second.seller_name == "Мир Техники"
    assert second.published_at == datetime(2026, 12, 29, 14, 30, 0)
    assert second.seller_label == "Компания · Мир Техники"

    third = listings[2]
    assert third.price is None
    assert third.price_text == "Цена не указана"
    assert third.seller_type == "private"
    assert third.published_at == datetime(2026, 12, 30, 0, 0, 0)


def test_parse_html_empty():
    assert parse_html("") == []
    assert parse_html("<html><body>нет карточек</body></html>") == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("70 000 ₽", 70000),
        ("50\u00a0000\u00a0₽", 50000),
        ("от 65 000 ₽", 65000),
        ("1 200 000 руб.", 1200000),
        ("1,5 млн ₽", 1500000),
        ("25 тыс. ₽", 25000),
        ("Бесплатно", 0),
        ("Цена не указана", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_price(raw, expected):
    assert parse_price(raw) == expected


def test_extract_item_id():
    assert extract_item_id("/moskva/telefony/iphone_15_128_gb_1234567890") == "1234567890"
    assert extract_item_id("/moskva/telefony/item_42?context=abc") == "42"
    assert extract_item_id("/moskva/telefony/no-id") is None
    assert extract_item_id("") is None


def test_normalize_text():
    assert normalize_text("  Ёлка\u00a0и   Подарок ") == "елка и подарок"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("только что", datetime(2026, 12, 30, 15, 0)),
        ("5 минут назад", datetime(2026, 12, 30, 14, 55)),
        ("2 часа назад", datetime(2026, 12, 30, 13, 0)),
        ("3 дня назад", datetime(2026, 12, 27, 15, 0)),
        ("Вчера в 14:30", datetime(2026, 12, 29, 14, 30)),
        ("Сегодня в 09:05", datetime(2026, 12, 30, 9, 5)),
        ("30 декабря", datetime(2026, 12, 30, 0, 0)),
        ("15 декабря в 10:20", datetime(2026, 12, 15, 10, 20)),
        ("31 декабря 2025", datetime(2025, 12, 31, 0, 0)),
        ("31 декабря", datetime(2025, 12, 31, 0, 0)),
        ("непонятно", None),
        ("", None),
    ],
)
def test_parse_relative_date(text, expected):
    assert parse_relative_date(text, now=NOW) == expected


def test_block_challenge_empty_markers():
    blocked_html = "<html><head><title>Доступ ограничен: проблема с IP</title></head><body>firewall</body></html>"
    assert is_blocked_page(extract_title(blocked_html), visible_text(blocked_html))
    assert not is_challenge_page(extract_title(blocked_html), visible_text(blocked_html))

    challenge_html = "<html><head><title>Проверка безопасности</title></head><body>Нужна небольшая проверка браузера</body></html>"
    assert is_challenge_page(extract_title(challenge_html), visible_text(challenge_html))
    assert not is_blocked_page(extract_title(challenge_html), visible_text(challenge_html))

    empty_html = "<html><head><title>Авито</title></head><body>Ничего не найдено</body></html>"
    assert is_empty_search_page(extract_title(empty_html), visible_text(empty_html))

    normal_html = "<html><head><title>iPhone — Авито</title></head><body><script>var captcha=1;</script>Объявления</body></html>"
    title, text = extract_title(normal_html), visible_text(normal_html)
    assert not is_blocked_page(title, text)
    assert not is_challenge_page(title, text)
    assert not is_empty_search_page(title, text)


def test_listing_text_for_search():
    listing = Listing(
        id="1",
        title="iPhone 15",
        url="https://www.avito.ru/x_1",
        description="Новый, 256 ГБ",
        params="Москва",
    )
    assert listing.text_for_search == "iPhone 15 Новый, 256 ГБ Москва"
    assert SearchProfile(name="p", url="https://www.avito.ru/rossiya")
