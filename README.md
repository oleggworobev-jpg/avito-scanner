# Avito Scanner

> 🚧 **Статус: в разработке (work in progress).** Проект заморожен: ядро сканера, Telegram-бот и тесты готовы, но запуск упирается в блокировку IP Авито — нужен чистый IP или прокси (см. раздел «Важно: блокировки Авито и прокси»).

Мониторинг объявлений Авито по заданным параметрам с уведомлениями в Telegram.

- Ищет по профилям из `config.yaml` (запрос, категория/регион, цена, сортировка, страницы).
- Локальные фильтры: обязательные/исключающие слова, цена, частные/компании, свежесть объявления.
- Не присылает повторы: история хранится в SQLite (дедупликация по `(профиль, id объявления)`).
- Отправляет в Telegram карточку: ссылка, цена, локация, продавец, время публикации.
- Обходит блокировки: сначала `httpx`, при ограничении доступа/проверке — Playwright (Chromium).
- Встроенный планировщик (интервал + джиттер) и отдельный Telegram-бот с командами.

## Структура

```
avito_scanner/        ядро сканера (config, parser, filters, storage, scraper, scheduler, cli)
bot/                  отдельная папка Telegram-бота (notifier, templates, handlers, main)
tests/                юнит-тесты + HTML-фикстура страницы поиска
config.yaml           рабочая конфигурация профилей
config.example.yaml   пример со всеми параметрами
.env                  секреты (не коммитится, в .gitignore)
scan.cmd / bot.cmd    запуск в Windows одной командой
```

## Установка

Требуется Python 3.11+ (на этой машине — 3.15, доступен через `py -3`).

```powershell
py -3 -m pip install -e .
py -3 -m pip install playwright
py -3 -m playwright install chromium
```

Зависимости: `httpx`, `beautifulsoup4`, `PyYAML`, `python-dotenv`; опционально `playwright`.

## Настройка Telegram

1. Создайте бота у [@BotFather](https://t.me/BotFather) и получите токен.
2. Нажмите **Start** у своего бота (иначе Telegram не даст ему писать вам первым).
3. Узнайте свой `chat_id` (например, через @userinfobot) и заполните `.env`:

```env
TELEGRAM_BOT_TOKEN=1234567890:your-token
TELEGRAM_CHAT_ID=8232811275
# Если api.telegram.org недоступен напрямую — укажите прокси:
# TELEGRAM_PROXY=http://user:pass@host:port
```

Проверка связки:

```powershell
.\scan.cmd test-notify
```

## Настройка поиска (`config.yaml`)

```yaml
defaults:
  interval_seconds: 300          # интервал между проходами
  jitter_seconds: 60             # случайный разброс ±
  max_pages: 1                   # страниц на профиль по умолчанию
  request_delay_seconds: 2.0     # пауза между запросами (+ джиттер)
  retries: 2
  max_notifications_per_run: 15  # лимит карточек за проход на профиль
  proxy: null                    # прокси для Авито: "http://user:pass@host:port"
  use_playwright_fallback: true
  playwright_headless: true
  db_path: "data/avito.db"
  log_path: "logs/avito-scanner.log"
  log_level: "INFO"

telegram:
  disable_notification: false

searches:
  - name: "iPhone 15 Москва"              # уникальное имя профиля
    url: "https://www.avito.ru/moskva/telefony"  # страница поиска Авито
    query: "iphone 15"
    price_min: 50000
    price_max: 90000
    sort: "date"                          # date | price_asc | price_desc
    max_pages: 1
    require_words: []                     # все слова обязательны (или любое при require_all_words: false)
    require_all_words: true
    exclude_words: ["обмен", "ремонт"]
    private_only: false                   # только частные продавцы
    company_only: false                   # только компании
    min_published_minutes: null           # только объявления не старше N минут
    notify_on_first_run: true             # false — первый проход только заполнит базу
    extra_params: {}                      # доп. параметры URL, напр. {"metro": "1"}
```

Как получить `url` для профиля: откройте нужный раздел/поиск на Авито, скопируйте адрес до `?`
(например, `https://www.avito.ru/moskva/telefony`), остальное (`q`, `pmin`, `pmax`, `s`, `p`) сканер добавит сам.

Особенности:
- `notify_on_first_run: false` удобно для нового профиля: первый проход запомнит текущие объявления без спама,
  дальше будут приходить только новые.
- Если новых больше `max_notifications_per_run`, отправляются первые N карточек и одно сообщение «…и ещё M».
- При сбое профиля бот присылает предупреждение (однократно), после восстановления — сообщение «снова работает».

## Команды

```powershell
.\scan.cmd check-config          # проверить config.yaml и .env без запросов к Авито
.\scan.cmd test-notify           # отправить тестовое сообщение в Telegram
.\scan.cmd once --no-notify      # один проход без Telegram (проверка парсинга)
.\scan.cmd once                  # один проход с уведомлениями
.\scan.cmd run                   # бесконечный мониторинг (Ctrl+C — остановка)
.\bot.cmd                        # отдельный Telegram-бот с командами
```

Без `.cmd` (если `py` не в PATH): `python -m avito_scanner.cli run` и `python -m bot.main`.
После `pip install -e .` доступны также entry-points `avito-scanner` и `avito-bot`.

## Команды бота (`.\bot.cmd`)

- `/status` — пауза, профили, количество сохранённых объявлений, последние проходы.
- `/last [N]` — последние N найденных объявлений со ссылками (по умолчанию 5).
- `/find <текст>` — поиск по сохранённым объявлениям.
- `/pause` / `/resume` — приостановить/возобновить мониторинг (флаг в БД, сканер его читает).
- `/help` — справка.

Бот отвечает только на `TELEGRAM_CHAT_ID` из `.env`; сообщения из чужих чатов игнорируются.
Сканер и бот можно запускать одновременно — они работают с одной SQLite-базой.

## Важно: блокировки Авито и прокси

У Авито нет публичного API поиска, а трафик с «серых»/датацентровых IP часто блокируется
страницей «Доступ ограничен: проблема с IP» (HTTP 429) — при этом не помогает даже браузер.
Если `once` возвращает такую ошибку:

1. Укажите в `config.yaml` рабочий прокси: `defaults.proxy: "http://user:pass@host:port"`
   (используется и в `httpx`, и в Playwright).
2. Либо запускайте сканер с обычного домашнего/мобильного IP.
3. Если `api.telegram.org` недоступен напрямую — задайте `TELEGRAM_PROXY` в `.env`.

Парсер ориентирован на текущую вёрстку (`data-marker="item"` и т.д.) и покрыт фикстурой
`tests/fixtures/search_page.html`; при изменении разметки Авито поправьте `avito_scanner/parser.py`
и обновите фикстуру.

## Тесты

```powershell
py -3 -m pip install pytest
py -3 -m pytest
```

## Ограничения

- Парсинг Авито может нарушать условия использования сайта; используйте умеренный темп запросов
  и соблюдайте применимое законодательство.
- Доставка уведомлений работает по принципу at-most-once: объявление помечается просмотренным
  при сохранении; если Telegram в этот момент недоступен, повторно оно не отправится (ошибка будет в логах).
- Дата публикации в относительных подписях («2 часа назад», «Вчера») вычисляется по локальному времени.
