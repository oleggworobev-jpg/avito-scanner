"""Scanning passes and the monitoring loop."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from bot.templates import escape_html

from .filters import filter_listings
from .models import AppConfig, SearchProfile
from .parser import parse_html
from .scraper import Scraper, build_search_urls
from .storage import Storage


@dataclass(slots=True)
class ProfileResult:
    search_name: str
    status: str  # "ok" | "error"
    found: int = 0
    matched: int = 0
    new_count: int = 0
    notified: int = 0
    error: Optional[str] = None


async def run_profile(
    profile: SearchProfile,
    *,
    config: AppConfig,
    scraper: Scraper,
    storage: Storage,
    notifier=None,
    logger: Optional[logging.Logger] = None,
) -> ProfileResult:
    """Run one scan pass for one search profile."""
    logger = logger or logging.getLogger("avito_scanner.scheduler")
    started_at = datetime.now()
    result = ProfileResult(search_name=profile.name, status="ok")
    try:
        urls = build_search_urls(profile)
        by_id: dict[str, object] = {}
        for index, url in enumerate(urls):
            html = await scraper.fetch_page(url)
            page_listings = parse_html(html)
            logger.info(
                "«%s»: страница %d/%d — объявлений на странице: %d",
                profile.name,
                index + 1,
                len(urls),
                len(page_listings),
            )
            for listing in page_listings:
                listing.search_name = profile.name
                by_id.setdefault(listing.id, listing)
            if index < len(urls) - 1:
                await scraper.polite_sleep()

        result.found = len(by_id)
        matched = filter_listings(list(by_id.values()), profile)  # type: ignore[arg-type]
        result.matched = len(matched)

        first_run = not storage.has_profile_history(profile.name)
        new_listings = storage.filter_new(profile.name, matched)
        result.new_count = len(new_listings)

        should_notify = notifier is not None and (not first_run or profile.notify_on_first_run)
        if should_notify and new_listings:
            limit = config.defaults.max_notifications_per_run
            to_send = new_listings[:limit]
            await notifier.send_listings(to_send)
            result.notified = len(to_send)
            rest = len(new_listings) - len(to_send)
            if rest > 0:
                await notifier.send_text(
                    f"…и ещё <b>{rest}</b> новых объявлений по профилю "
                    f"«{escape_html(profile.name)}» (лимит уведомлений за проход: {limit})."
                )

        logger.info(
            "«%s»: найдено %d, прошло фильтры %d, новых %d, отправлено %d",
            profile.name,
            result.found,
            result.matched,
            result.new_count,
            result.notified,
        )
        if first_run and not profile.notify_on_first_run and new_listings:
            logger.info(
                "«%s»: первый проход — объявления сохранены без уведомлений "
                "(notify_on_first_run: false)",
                profile.name,
            )
    except Exception as exc:
        result.status = "error"
        result.error = str(exc)
        logger.exception("«%s»: ошибка прохода: %s", profile.name, exc)

    storage.record_run(
        profile.name,
        started_at,
        datetime.now(),
        result.status,
        found=result.found,
        matched=result.matched,
        new_count=result.new_count,
        notified=result.notified,
        error=result.error,
    )
    return result


async def scan_once(
    config: AppConfig,
    *,
    scraper: Scraper,
    storage: Storage,
    notifier=None,
    logger: Optional[logging.Logger] = None,
) -> list[ProfileResult]:
    """Run one pass over all profiles."""
    logger = logger or logging.getLogger("avito_scanner.scheduler")
    results: list[ProfileResult] = []
    for index, profile in enumerate(config.searches):
        results.append(
            await run_profile(
                profile,
                config=config,
                scraper=scraper,
                storage=storage,
                notifier=notifier,
                logger=logger,
            )
        )
        if index < len(config.searches) - 1:
            await scraper.polite_sleep()
    return results


async def _report_state_changes(
    results: list[ProfileResult],
    error_state: dict[str, Optional[str]],
    notifier,
    logger: logging.Logger,
) -> None:
    if notifier is None:
        return
    for result in results:
        previous = error_state.get(result.search_name)
        if result.status == "error":
            if previous != result.error:
                error_state[result.search_name] = result.error
                try:
                    await notifier.send_text(
                        f"⚠️ Ошибка мониторинга по профилю "
                        f"«{escape_html(result.search_name)}»:\n"
                        f"<code>{escape_html(result.error or 'неизвестная ошибка')}</code>"
                    )
                except Exception:
                    logger.exception("Не удалось отправить уведомление об ошибке")
        elif previous is not None:
            error_state[result.search_name] = None
            try:
                await notifier.send_text(
                    f"✅ Профиль «{escape_html(result.search_name)}» снова работает."
                )
            except Exception:
                logger.exception("Не удалось отправить уведомление о восстановлении")


async def run_forever(
    config: AppConfig,
    *,
    scraper: Scraper,
    storage: Storage,
    notifier=None,
    logger: Optional[logging.Logger] = None,
) -> None:
    """Endless monitoring loop with interval + jitter."""
    logger = logger or logging.getLogger("avito_scanner.scheduler")
    defaults = config.defaults
    error_state: dict[str, Optional[str]] = {profile.name: None for profile in config.searches}
    logger.info(
        "Мониторинг запущен: профилей %d, интервал %d с ± %d с",
        len(config.searches),
        defaults.interval_seconds,
        defaults.jitter_seconds,
    )
    while True:
        try:
            if storage.get_meta("paused") == "1":
                logger.info("Мониторинг на паузе (команда /resume в боте — продолжить)")
            else:
                results = await scan_once(
                    config, scraper=scraper, storage=storage, notifier=notifier, logger=logger
                )
                await _report_state_changes(results, error_state, notifier, logger)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Непредвиденная ошибка в цикле мониторинга")

        jitter = (
            random.randint(-defaults.jitter_seconds, defaults.jitter_seconds)
            if defaults.jitter_seconds
            else 0
        )
        delay = max(10, defaults.interval_seconds + jitter)
        logger.info("Следующий проход через %d с", delay)
        await asyncio.sleep(delay)
