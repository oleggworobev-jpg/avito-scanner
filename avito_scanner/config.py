"""Loading and validating config.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .errors import ConfigError
from .models import AppConfig, Defaults, SearchProfile, TelegramConfig

SORT_CODES = {
    "date": "104",
    "price_asc": "1",
    "price_desc": "2",
}


def _require_mapping(value: Any, where: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: ожидается словарь (mapping)")
    return value


def _int(value: Any, where: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}: ожидается число, получено {value!r}")
    result = int(value)
    if minimum is not None and result < minimum:
        raise ConfigError(f"{where}: значение должно быть >= {minimum}, получено {result}")
    return result


def _float(value: Any, where: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}: ожидается число, получено {value!r}")
    result = float(value)
    if minimum is not None and result < minimum:
        raise ConfigError(f"{where}: значение должно быть >= {minimum}, получено {result}")
    return result


def _optional_int(value: Any, where: str, *, minimum: int | None = None) -> int | None:
    if value is None:
        return None
    return _int(value, where, minimum=minimum)


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: ожидается true/false, получено {value!r}")
    return value


def _str_list(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{where}: ожидается список строк")
    return [item.strip() for item in value if item.strip()]


def _validate_avito_url(url: str, where: str) -> str:
    try:
        parsed = urlsplit(url.strip())
    except ValueError as exc:
        raise ConfigError(f"{where}: некорректный URL {url!r}") from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        raise ConfigError(f"{where}: URL должен начинаться с http(s)://")
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        raise ConfigError(f"{where}: URL должен указывать на avito.ru, получено {host!r}")
    return url.strip()


def _parse_defaults(raw: Any) -> Defaults:
    data = _require_mapping(raw, "defaults")
    defaults = Defaults()
    if "interval_seconds" in data:
        defaults.interval_seconds = _int(data["interval_seconds"], "defaults.interval_seconds", minimum=10)
    if "jitter_seconds" in data:
        defaults.jitter_seconds = _int(data["jitter_seconds"], "defaults.jitter_seconds", minimum=0)
    if "max_pages" in data:
        defaults.max_pages = _int(data["max_pages"], "defaults.max_pages", minimum=1)
    if "request_delay_seconds" in data:
        defaults.request_delay_seconds = _float(
            data["request_delay_seconds"], "defaults.request_delay_seconds", minimum=0
        )
    if "timeout_seconds" in data:
        defaults.timeout_seconds = _float(
            data["timeout_seconds"], "defaults.timeout_seconds", minimum=1
        )
    if "retries" in data:
        defaults.retries = _int(data["retries"], "defaults.retries", minimum=0)
    if "retry_backoff_seconds" in data:
        defaults.retry_backoff_seconds = _float(
            data["retry_backoff_seconds"], "defaults.retry_backoff_seconds", minimum=0
        )
    if "challenge_wait_seconds" in data:
        defaults.challenge_wait_seconds = _float(
            data["challenge_wait_seconds"], "defaults.challenge_wait_seconds", minimum=0
        )
    if "max_notifications_per_run" in data:
        defaults.max_notifications_per_run = _int(
            data["max_notifications_per_run"], "defaults.max_notifications_per_run", minimum=1
        )
    for key in ("proxy", "db_path", "log_path", "log_level"):
        if key in data and data[key] is not None:
            if not isinstance(data[key], str):
                raise ConfigError(f"defaults.{key}: ожидается строка")
            setattr(defaults, key, data[key].strip())
    if defaults.proxy == "":
        defaults.proxy = None
    if "use_playwright_fallback" in data:
        defaults.use_playwright_fallback = _bool(
            data["use_playwright_fallback"], "defaults.use_playwright_fallback"
        )
    if "playwright_headless" in data:
        defaults.playwright_headless = _bool(
            data["playwright_headless"], "defaults.playwright_headless"
        )
    return defaults


def _parse_profile(raw: Any, index: int, defaults: Defaults) -> SearchProfile:
    where = f"searches[{index}]"
    data = _require_mapping(raw, where)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"{where}.name: обязательное непустое поле")
    url = data.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ConfigError(f"{where}.url: обязательное поле (URL поиска Авито)")
    url = _validate_avito_url(url, f"{where}.url")

    query = data.get("query", "")
    if query is None:
        query = ""
    if not isinstance(query, str):
        raise ConfigError(f"{where}.query: ожидается строка")

    sort = data.get("sort", "date")
    if sort not in SORT_CODES:
        raise ConfigError(
            f"{where}.sort: допустимые значения {', '.join(SORT_CODES)}, получено {sort!r}"
        )

    price_min = _optional_int(data.get("price_min"), f"{where}.price_min", minimum=0)
    price_max = _optional_int(data.get("price_max"), f"{where}.price_max", minimum=0)
    if price_min is not None and price_max is not None and price_min > price_max:
        raise ConfigError(f"{where}: price_min больше price_max")

    extra_params = data.get("extra_params") or {}
    if not isinstance(extra_params, dict):
        raise ConfigError(f"{where}.extra_params: ожидается словарь строк")
    extra_params = {str(key): str(value) for key, value in extra_params.items()}

    private_only = _bool(data.get("private_only", False), f"{where}.private_only")
    company_only = _bool(data.get("company_only", False), f"{where}.company_only")
    if private_only and company_only:
        raise ConfigError(f"{where}: private_only и company_only нельзя включать одновременно")

    return SearchProfile(
        name=name.strip(),
        url=url,
        query=query.strip(),
        price_min=price_min,
        price_max=price_max,
        sort=sort,
        max_pages=_int(data.get("max_pages", defaults.max_pages), f"{where}.max_pages", minimum=1),
        exclude_words=_str_list(data.get("exclude_words"), f"{where}.exclude_words"),
        require_words=_str_list(data.get("require_words"), f"{where}.require_words"),
        require_all_words=_bool(data.get("require_all_words", True), f"{where}.require_all_words"),
        private_only=private_only,
        company_only=company_only,
        min_published_minutes=_optional_int(
            data.get("min_published_minutes"), f"{where}.min_published_minutes", minimum=1
        ),
        notify_on_first_run=_bool(
            data.get("notify_on_first_run", True), f"{where}.notify_on_first_run"
        ),
        extra_params=extra_params,
    )


def load_config(path: str | Path) -> AppConfig:
    """Read and validate config.yaml. Raises ConfigError on any problem."""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"Файл конфигурации не найден: {config_path}")
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Ошибка синтаксиса YAML в {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("Корневой элемент config.yaml должен быть словарём")

    defaults = _parse_defaults(raw.get("defaults"))
    telegram_raw = _require_mapping(raw.get("telegram"), "telegram")
    telegram = TelegramConfig(
        disable_notification=_bool(
            telegram_raw.get("disable_notification", False), "telegram.disable_notification"
        )
    )

    searches_raw = raw.get("searches")
    if not isinstance(searches_raw, list) or not searches_raw:
        raise ConfigError("searches: нужен непустой список профилей поиска")
    searches = [_parse_profile(item, index, defaults) for index, item in enumerate(searches_raw)]
    names = [profile.name for profile in searches]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ConfigError(f"searches: имена профилей должны быть уникальными: {duplicates}")

    base_dir = str(config_path.resolve().parent)
    return AppConfig(defaults=defaults, telegram=telegram, searches=searches, base_dir=base_dir)


def resolve_path(config: AppConfig, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return Path(config.base_dir) / path
