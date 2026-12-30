from __future__ import annotations

from datetime import datetime

from avito_scanner.models import Listing
from avito_scanner.storage import Storage
from bot.handlers import handle_command
from bot.templates import escape_html, format_listing, format_price


def make_listing(**overrides) -> Listing:
    data = dict(
        id="123",
        title="iPhone 15 <128 ГБ> & чехол",
        url="https://www.avito.ru/moskva/telefony/iphone_15_123?context=abc",
        price=70000,
        price_text="70 000 ₽",
        location="Москва",
        seller_name="Иван",
        seller_type="private",
        published_text="2 часа назад",
        published_at=datetime(2026, 12, 30, 13, 0, 0),
        search_name="iPhone 15 Москва",
    )
    data.update(overrides)
    return Listing(**data)


def test_format_price():
    assert format_price(70000) == "70 000 ₽"
    assert format_price(0) == "Бесплатно"
    assert format_price(1500000) == "1 500 000 ₽"


def test_format_listing_escapes_html():
    text = format_listing(make_listing())
    assert "iPhone 15 &lt;128 ГБ&gt; &amp; чехол" in text
    assert 'href="https://www.avito.ru/moskva/telefony/iphone_15_123?context=abc"' in text
    assert "💰 <b>70 000 ₽</b>" in text
    assert "📍 Москва" in text
    assert "👤 Частное лицо · Иван" in text
    assert "🕒 2 часа назад" in text
    assert "🔎 Профиль: iPhone 15 Москва" in text
    assert escape_html("<script>") == "&lt;script&gt;"


def test_format_listing_without_price_and_seller():
    text = format_listing(make_listing(price=None, price_text="Цена не указана", seller_type=None, seller_name=""))
    assert "💰 Цена не указана" in text
    assert "👤" not in text


def test_bot_commands(tmp_path):
    storage = Storage(tmp_path / "avito.db")
    try:
        assert "Avito Scanner" in handle_command("/start", storage)
        assert "/status" in handle_command("/help", storage)
        assert "приостановлен" in handle_command("/pause", storage)
        assert storage.get_meta("paused") == "1"
        assert "возобновлён" in handle_command("/resume", storage)
        assert storage.get_meta("paused") is None

        assert "Пока нет" in handle_command("/last", storage)
        storage.filter_new("p1", [make_listing()])
        status = handle_command("/status", storage)
        assert "p1" in status
        assert "iPhone 15 Москва" not in status  # profile name in listing differs from storage key

        last = handle_command("/last 5", storage)
        assert "iPhone 15 &lt;128 ГБ&gt; &amp; чехол" in last
        assert "70 000 ₽" in last

        found = handle_command("/find iphone", storage)
        assert "Найдено 1" in found
        assert "ничего не найдено" in handle_command("/find zzzzz", storage).lower()

        assert "Неизвестная" in handle_command("/foo", storage)
        assert "только команды" in handle_command("привет", storage)
    finally:
        storage.close()
