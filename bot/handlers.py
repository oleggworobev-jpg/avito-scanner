"""Commands for the interactive Telegram bot."""

from __future__ import annotations

from avito_scanner.storage import Storage

from .templates import escape_html, format_price

HELP_TEXT = (
    "🤖 <b>Avito Scanner</b>\n\n"
    "Команды:\n"
    "/status — состояние мониторинга и профилей\n"
    "/last [N] — последние N найденных объявлений (по умолчанию 5)\n"
    "/find &lt;текст&gt; — поиск по сохранённым объявлениям\n"
    "/pause — приостановить мониторинг\n"
    "/resume — возобновить мониторинг\n"
    "/help — эта справка"
)


def _status(storage: Storage) -> str:
    lines = ["📊 <b>Статус мониторинга</b>"]
    paused = storage.get_meta("paused") == "1"
    lines.append(f"Пауза: {'да ⏸' if paused else 'нет ▶️'}")

    stats = storage.profile_stats()
    lines.append("")
    lines.append("<b>Профили (в базе):</b>")
    if not stats:
        lines.append("• пока нет сохранённых объявлений")
    for row in stats:
        lines.append(
            f"• {escape_html(row['search_name'])} — {row['total']} объявл., "
            f"посл. {escape_html(row['last_seen'] or '')}"
        )

    runs = storage.last_runs(limit=5)
    lines.append("")
    lines.append("<b>Последние проходы:</b>")
    if not runs:
        lines.append("• ещё не запускались")
    for run in runs:
        status = "✅ ok" if run["status"] == "ok" else "❌ ошибка"
        line = (
            f"• {escape_html(run['started_at'])} · {escape_html(run['search_name'])} · {status} · "
            f"найдено {run['found']}, новых {run['new_count']}, отправлено {run['notified']}"
        )
        if run["error"]:
            line += f"\n  <code>{escape_html(str(run['error'])[:300])}</code>"
        lines.append(line)
    return "\n".join(lines)[:4096]


def _last(storage: Storage, arg: str) -> str:
    try:
        limit = int(arg) if arg else 5
    except ValueError:
        limit = 5
    limit = max(1, min(limit, 20))
    rows = storage.recent_listings(limit=limit)
    if not rows:
        return "Пока нет сохранённых объявлений."
    lines = [f"🆕 <b>Последние {len(rows)} объявлений:</b>"]
    for row in rows:
        price = f" — {format_price(row['price'])}" if row["price"] is not None else ""
        lines.append(
            f'• <a href="{escape_html(row["url"])}">'
            f"{escape_html(row['title'][:120])}</a>{escape_html(price)} "
            f"<i>({escape_html(row['search_name'])})</i>"
        )
    return "\n".join(lines)[:4096]


def _find(storage: Storage, arg: str) -> str:
    if not arg:
        return "Использование: /find &lt;текст&gt;"
    rows = storage.find_listings(arg, limit=10)
    if not rows:
        return f"По запросу «{escape_html(arg)}» ничего не найдено."
    lines = [f"🔍 <b>Найдено {len(rows)}:</b>"]
    for row in rows:
        price = f" — {format_price(row['price'])}" if row["price"] is not None else ""
        lines.append(
            f'• <a href="{escape_html(row["url"])}">{escape_html(row["title"][:120])}</a>'
            f"{escape_html(price)}"
        )
    return "\n".join(lines)[:4096]


def handle_command(text: str, storage: Storage) -> str:
    """Return an HTML reply for a bot command (non-commands get help)."""
    stripped = (text or "").strip()
    if not stripped.startswith("/"):
        return "Я понимаю только команды. /help — список команд."
    parts = stripped.split(maxsplit=1)
    command = parts[0].lower().split("@")[0]
    arg = parts[1].strip() if len(parts) > 1 else ""

    if command in ("/start", "/help"):
        return HELP_TEXT
    if command == "/status":
        return _status(storage)
    if command == "/last":
        return _last(storage, arg)
    if command == "/find":
        return _find(storage, arg)
    if command == "/pause":
        storage.set_meta("paused", "1")
        return "⏸ Мониторинг приостановлен. Возобновить: /resume"
    if command == "/resume":
        storage.set_meta("paused", None)
        return "▶️ Мониторинг возобновлён."
    return "Неизвестная команда. /help — список команд."
