"""Command line interface for the Avito scanner."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

from bot.config import load_dotenv_files, load_telegram_settings
from bot.notifier import TelegramNotifier

from .config import load_config, resolve_path
from .errors import ConfigError, NotifierError
from .logging_setup import setup_logging
from .models import AppConfig
from .scheduler import ProfileResult, run_forever, scan_once
from .scraper import Scraper
from .storage import Storage


def _print_results(results: list[ProfileResult]) -> None:
    print()
    print(f"{'Профиль':<32} {'Статус':<8} {'Найдено':>8} {'Фильтр':>7} {'Новых':>6} {'Отправлено':>10}")
    print("-" * 78)
    for result in results:
        print(
            f"{result.search_name[:32]:<32} {result.status:<8} {result.found:>8} "
            f"{result.matched:>7} {result.new_count:>6} {result.notified:>10}"
        )
        if result.error:
            print(f"    ошибка: {result.error}")
    print()


def _build_notifier(config: AppConfig) -> TelegramNotifier:
    settings = load_telegram_settings(
        disable_notification=config.telegram.disable_notification,
        base_dir=config.base_dir,
    )
    return TelegramNotifier(settings)


async def _cmd_once(config: AppConfig, args: argparse.Namespace, logger: logging.Logger) -> int:
    storage = Storage(resolve_path(config, config.defaults.db_path))
    scraper = Scraper(config.defaults, logger=logging.getLogger("avito_scanner.scraper"))
    notifier: TelegramNotifier | None = None
    try:
        if not args.no_notify:
            notifier = _build_notifier(config)
        results = await scan_once(
            config,
            scraper=scraper,
            storage=storage,
            notifier=notifier,
            logger=logging.getLogger("avito_scanner.scheduler"),
        )
    finally:
        await scraper.aclose()
        if notifier is not None:
            await notifier.aclose()
        storage.close()

    _print_results(results)
    return 0 if any(result.status == "ok" for result in results) else 1


async def _cmd_run(config: AppConfig, logger: logging.Logger) -> int:
    storage = Storage(resolve_path(config, config.defaults.db_path))
    scraper = Scraper(config.defaults, logger=logging.getLogger("avito_scanner.scraper"))
    notifier = _build_notifier(config)
    try:
        await run_forever(
            config,
            scraper=scraper,
            storage=storage,
            notifier=notifier,
            logger=logging.getLogger("avito_scanner.scheduler"),
        )
    finally:
        await scraper.aclose()
        await notifier.aclose()
        storage.close()
    return 0


async def _cmd_test_notify(config: AppConfig) -> int:
    settings = load_telegram_settings(
        disable_notification=config.telegram.disable_notification,
        base_dir=config.base_dir,
    )
    notifier = TelegramNotifier(settings)
    try:
        me = await notifier.get_me()
        print(f"Бот: @{me.get('username', '?')} ({me.get('first_name', '')})")
        await notifier.send_text(
            "✅ <b>Avito Scanner</b>: тестовое сообщение. Уведомления настроены."
        )
        print(f"Тестовое сообщение отправлено в chat_id={settings.chat_id}")
    finally:
        await notifier.aclose()
    return 0


def _cmd_check_config(config: AppConfig) -> int:
    defaults = config.defaults
    print("Конфигурация корректна.")
    print(f"  Профилей: {len(config.searches)}")
    print(f"  БД: {resolve_path(config, defaults.db_path)}")
    print(f"  Лог: {resolve_path(config, defaults.log_path)}")
    print(
        f"  Интервал: {defaults.interval_seconds} с ± {defaults.jitter_seconds} с; "
        f"задержка запросов: {defaults.request_delay_seconds} с"
    )
    print(
        f"  Playwright fallback: {'вкл' if defaults.use_playwright_fallback else 'выкл'}; "
        f"прокси: {'задан' if defaults.proxy else 'нет'}"
    )
    for profile in config.searches:
        bounds = []
        if profile.price_min is not None or profile.price_max is not None:
            bounds.append(f"цена {profile.price_min or 0}–{profile.price_max or '∞'}")
        if profile.private_only:
            bounds.append("только частные")
        if profile.company_only:
            bounds.append("только компании")
        if profile.require_words:
            bounds.append(f"обязательно: {', '.join(profile.require_words)}")
        if profile.exclude_words:
            bounds.append(f"исключить: {', '.join(profile.exclude_words)}")
        extra = ("; ".join(bounds)) if bounds else "без доп. фильтров"
        print(f"  • {profile.name}: {profile.url} | q={profile.query!r} | {extra}")
    has_token, has_chat = bool((os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()), bool(
        (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    )
    if not (has_token and has_chat):
        print(
            "  ⚠ Telegram: не заданы TELEGRAM_BOT_TOKEN и/или TELEGRAM_CHAT_ID в .env "
            "(нужны для уведомлений)"
        )
    else:
        print("  Telegram: переменные окружения заданы")
    return 0


async def _dispatch(args: argparse.Namespace, config: AppConfig, logger: logging.Logger) -> int:
    if args.command == "check-config":
        return _cmd_check_config(config)
    if args.command == "test-notify":
        return await _cmd_test_notify(config)
    if args.command == "once":
        return await _cmd_once(config, args, logger)
    if args.command == "run":
        return await _cmd_run(config, logger)
    raise ConfigError(f"Неизвестная команда: {args.command}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="avito-scanner", description="Мониторинг объявлений Авито с уведомлениями в Telegram"
    )
    parser.add_argument("--config", default="config.yaml", help="путь к config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("run", help="запустить бесконечный мониторинг")
    once = sub.add_parser("once", help="один проход по всем профилям и выход")
    once.add_argument(
        "--no-notify", action="store_true", help="не отправлять уведомления (только проверка парсинга)"
    )
    sub.add_parser("check-config", help="проверить конфигурацию без запросов к Авито")
    sub.add_parser("test-notify", help="отправить тестовое сообщение в Telegram")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    load_dotenv_files()
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 2

    setup_logging(config.defaults.log_level, resolve_path(config, config.defaults.log_path))
    logger = logging.getLogger("avito_scanner.cli")
    try:
        return asyncio.run(_dispatch(args, config, logger))
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")
        return 130
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 2
    except NotifierError as exc:
        print(f"Ошибка Telegram: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
