"""SQLite storage with per-profile deduplication."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from .models import Listing

_SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    search_name TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    price INTEGER,
    price_text TEXT,
    url TEXT NOT NULL,
    location TEXT,
    params TEXT,
    description TEXT,
    seller_name TEXT,
    seller_type TEXT,
    seller_url TEXT,
    published_at TEXT,
    published_text TEXT,
    image_url TEXT,
    first_seen_at TEXT NOT NULL,
    raw_json TEXT,
    PRIMARY KEY (search_name, id)
);
CREATE INDEX IF NOT EXISTS idx_listings_first_seen ON listings(first_seen_at);

CREATE TABLE IF NOT EXISTS search_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    found INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    new_count INTEGER NOT NULL DEFAULT 0,
    notified INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_search ON search_runs(search_name, started_at);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


class Storage:
    """Thin wrapper around SQLite. Not thread-safe; use from one event loop."""

    def __init__(self, db_path: str | Path):
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self._conn = sqlite3.connect(str(path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- listings ---------------------------------------------------------

    def has_profile_history(self, search_name: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM listings WHERE search_name = ? LIMIT 1", (search_name,)
        ).fetchone()
        return row is not None

    def filter_new(self, search_name: str, listings: list[Listing]) -> list[Listing]:
        """Insert unseen listings for the profile and return those that were new."""
        now = datetime.now().isoformat(timespec="seconds")
        new_listings: list[Listing] = []
        with self._conn:
            for listing in listings:
                cursor = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO listings (
                        search_name, id, title, price, price_text, url, location, params,
                        description, seller_name, seller_type, seller_url, published_at,
                        published_text, image_url, first_seen_at, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        search_name,
                        listing.id,
                        listing.title,
                        listing.price,
                        listing.price_text,
                        listing.url,
                        listing.location,
                        listing.params,
                        listing.description,
                        listing.seller_name,
                        listing.seller_type,
                        listing.seller_url,
                        _iso(listing.published_at),
                        listing.published_text,
                        listing.image_url,
                        now,
                        json.dumps(listing.raw, ensure_ascii=False, default=str),
                    ),
                )
                if cursor.rowcount == 1:
                    new_listings.append(listing)
        return new_listings

    def recent_listings(self, search_name: Optional[str] = None, limit: int = 10) -> list[sqlite3.Row]:
        if search_name:
            return self._conn.execute(
                "SELECT * FROM listings WHERE search_name = ? ORDER BY first_seen_at DESC, rowid DESC LIMIT ?",
                (search_name, limit),
            ).fetchall()
        return self._conn.execute(
            "SELECT * FROM listings ORDER BY first_seen_at DESC, rowid DESC LIMIT ?", (limit,)
        ).fetchall()

    def find_listings(self, query: str, limit: int = 5) -> list[sqlite3.Row]:
        pattern = f"%{query.strip()}%"
        return self._conn.execute(
            "SELECT * FROM listings WHERE title LIKE ? OR description LIKE ? "
            "ORDER BY first_seen_at DESC, rowid DESC LIMIT ?",
            (pattern, pattern, limit),
        ).fetchall()

    def profile_stats(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT search_name, COUNT(*) AS total, MAX(first_seen_at) AS last_seen "
            "FROM listings GROUP BY search_name ORDER BY search_name"
        ).fetchall()

    # --- runs -------------------------------------------------------------

    def record_run(
        self,
        search_name: str,
        started_at: datetime,
        finished_at: datetime,
        status: str,
        *,
        found: int = 0,
        matched: int = 0,
        new_count: int = 0,
        notified: int = 0,
        error: Optional[str] = None,
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO search_runs (
                    search_name, started_at, finished_at, status, found, matched,
                    new_count, notified, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    search_name,
                    _iso(started_at),
                    _iso(finished_at),
                    status,
                    found,
                    matched,
                    new_count,
                    notified,
                    error,
                ),
            )

    def last_runs(self, limit: int = 10) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM search_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def last_run_for(self, search_name: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM search_runs WHERE search_name = ? ORDER BY id DESC LIMIT 1",
            (search_name,),
        ).fetchone()

    # --- meta -------------------------------------------------------------

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row is not None else default

    def set_meta(self, key: str, value: Optional[str]) -> None:
        with self._conn:
            if value is None:
                self._conn.execute("DELETE FROM meta WHERE key = ?", (key,))
            else:
                self._conn.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
