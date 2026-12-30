from __future__ import annotations

from pathlib import Path

import pytest

from avito_scanner.config import load_config, resolve_path
from avito_scanner.errors import ConfigError
from avito_scanner.models import SearchProfile
from avito_scanner.scraper import build_search_urls

ROOT = Path(__file__).resolve().parents[1]


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_example_config():
    config = load_config(ROOT / "config.example.yaml")
    assert len(config.searches) == 1
    profile = config.searches[0]
    assert profile.name == "iPhone 15 Москва"
    assert profile.url == "https://www.avito.ru/moskva/telefony"
    assert profile.query == "iphone 15"
    assert profile.price_min == 50000
    assert profile.price_max == 90000
    assert profile.sort == "date"
    assert profile.exclude_words == ["обмен", "ремонт"]
    assert config.defaults.interval_seconds == 300
    assert config.defaults.max_pages == 1
    assert config.defaults.use_playwright_fallback is True
    assert config.defaults.proxy is None
    assert config.telegram.disable_notification is False
    assert resolve_path(config, "data/avito.db") == ROOT / "data" / "avito.db"


def test_defaults_applied_when_omitted(tmp_path):
    path = write_config(
        tmp_path,
        """
searches:
  - name: test
    url: https://www.avito.ru/rossiya
""",
    )
    config = load_config(path)
    assert config.defaults.interval_seconds == 300
    assert config.defaults.max_pages == 1
    profile = config.searches[0]
    assert profile.max_pages == 1
    assert profile.sort == "date"
    assert profile.notify_on_first_run is True
    assert profile.require_all_words is True


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("searches: []", "непустой список"),
        ("searches:\n  - url: https://www.avito.ru/rossiya", "name"),
        ("searches:\n  - name: x\n    url: https://example.com/rossiya", "avito.ru"),
        ("searches:\n  - name: x\n    url: not-a-url", "http"),
        (
            "searches:\n  - name: x\n    url: https://www.avito.ru/rossiya\n"
            "    price_min: 100\n    price_max: 50",
            "price_min",
        ),
        (
            "searches:\n  - name: x\n    url: https://www.avito.ru/rossiya\n    sort: popular",
            "sort",
        ),
        (
            "searches:\n  - name: x\n    url: https://www.avito.ru/rossiya\n"
            "    private_only: true\n    company_only: true",
            "private_only",
        ),
        (
            "searches:\n  - name: x\n    url: https://www.avito.ru/rossiya\n"
            "  - name: x\n    url: https://www.avito.ru/moskva",
            "уникальными",
        ),
        ("searches:\n  - name: x\n    url: https://www.avito.ru/rossiya\n    max_pages: 0", "max_pages"),
        ("defaults:\n  interval_seconds: 1\nsearches:\n  - name: x\n    url: https://www.avito.ru/rossiya", "interval_seconds"),
        ("searches: [", "YAML"),
    ],
)
def test_invalid_configs(tmp_path, text, fragment):
    path = write_config(tmp_path, text)
    with pytest.raises(ConfigError) as exc_info:
        load_config(path)
    assert fragment.lower() in str(exc_info.value).lower()


def test_missing_config():
    with pytest.raises(ConfigError):
        load_config("no-such-config.yaml")


def test_build_search_urls_pagination_and_params():
    profile = SearchProfile(
        name="p",
        url="https://www.avito.ru/moskva/telefony?existing=1",
        query="iphone 15",
        price_min=50000,
        price_max=90000,
        sort="date",
        max_pages=3,
        extra_params={"metro": "1", "q": "override"},
    )
    urls = build_search_urls(profile)
    assert urls == [
        "https://www.avito.ru/moskva/telefony?existing=1&pmin=50000&pmax=90000&s=104&metro=1&q=override",
        "https://www.avito.ru/moskva/telefony?existing=1&pmin=50000&pmax=90000&s=104&metro=1&q=override&p=2",
        "https://www.avito.ru/moskva/telefony?existing=1&pmin=50000&pmax=90000&s=104&metro=1&q=override&p=3",
    ]


def test_build_search_urls_minimal():
    profile = SearchProfile(name="p", url="https://www.avito.ru/rossiya")
    assert build_search_urls(profile) == ["https://www.avito.ru/rossiya?s=104"]
