"""Standalone Telegram bot: python -m bot.main --config config.yaml"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from avito_scanner.config import load_config, resolve_path
from avito_scanner.errors import ConfigError, NotifierError
from avito_scanner.logging_setup import setup_logging
from avito_scanner.models import AppConfig
from avito_scanner.storage import Storage

from .config import load_telegram_settings
from .handlers import handle_command
from .notifier import TelegramNotifier


async def run_bot(config: AppConfig) -> None:
    logger = logging.getLogger("avito_scanner.bot")
    settings = load_telegram_settings(
        disable_notification=config.telegram.disable_notification,
        base_dir=config.base_dir,
    )
    storage = Storage(resolve_path(config, config.defaults.db_path))
    notifier = TelegramNotifier(settings, logger=logger)
    offset: int | None = None
    try:
        me = await notifier.get_me()
        logger.info(
            "Бот запущен: @%s (chat_id=%s). Ожидание команд…",
            me.get("username", "?"),
            settings.chat_id,
        )
        while True:
            try:
                updates = await notifier.get_updates(offset=offset, timeout=25)
            except NotifierError as exc:
                logger.warning("getUpdates: %s", exc)
                await asyncio.sleep(5)
                continue
            for update in updates:
                offset = int(update["update_id"]) + 1
                message = update.get("message") or update.get("edited_message") or {}
                chat_id = str((message.get("chat") or {}).get("id", ""))
                text = (message.get("text") or "").strip()
                if not text:
                    continue
                if chat_id != settings.chat_id:
                    logger.info("Игнорирую сообщение из чужого чата %s", chat_id)
                    continue
                logger.info("Команда: %s", text[:100])
                try:
                    reply = handle_command(text, storage)
                    await notifier.send_text(reply)
                except Exception:
                    logger.exception("Ошибка обработки команды %r", text)
    finally:
        await notifier.aclose()
        storage.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="avito-bot", description="Telegram-бот Avito Scanner: команды /status, /last, /pause…"
    )
    parser.add_argument("--config", default="config.yaml", help="путь к config.yaml")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 2

    setup_logging(config.defaults.log_level, resolve_path(config, config.defaults.log_path))
    try:
        asyncio.run(run_bot(config))
    except KeyboardInterrupt:
        logging.getLogger("avito_scanner.bot").info("Бот остановлен пользователем")
        return 0
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 2
    except NotifierError as exc:
        print(f"Ошибка Telegram: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
