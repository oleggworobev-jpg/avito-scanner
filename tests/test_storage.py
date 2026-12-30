from __future__ import annotations

from datetime import datetime

from avito_scanner.models import Listing
from avito_scanner.storage import Storage


def make_listing(listing_id: str, price: int = 1000) -> Listing:
    return Listing(
        id=listing_id,
        title=f"Объявление {listing_id}",
        url=f"https://www.avito.ru/moskva/item_{listing_id}",
        price=price,
        price_text=f"{price} ₽",
        seller_type="private",
        published_at=datetime(2026, 12, 30, 12, 0, 0),
        published_text="2 часа назад",
    )


def test_filter_new_deduplicates_per_profile(tmp_path):
    storage = Storage(tmp_path / "avito.db")
    try:
        assert not storage.has_profile_history("p1")
        first = storage.filter_new("p1", [make_listing("1"), make_listing("2")])
        assert [listing.id for listing in first] == ["1", "2"]
        assert storage.has_profile_history("p1")

        second = storage.filter_new("p1", [make_listing("2"), make_listing("3")])
        assert [listing.id for listing in second] == ["3"]

        # Same listing in another profile is independent.
        other = storage.filter_new("p2", [make_listing("1")])
        assert [listing.id for listing in other] == ["1"]

        rows = storage.recent_listings("p1", limit=10)
        assert {row["id"] for row in rows} == {"1", "2", "3"}
    finally:
        storage.close()


def test_duplicate_ids_in_same_batch(tmp_path):
    storage = Storage(tmp_path / "avito.db")
    try:
        new = storage.filter_new("p1", [make_listing("1"), make_listing("1", price=2000)])
        assert len(new) == 1
        assert new[0].price == 1000
    finally:
        storage.close()


def test_runs_and_meta(tmp_path):
    storage = Storage(tmp_path / "avito.db")
    try:
        started = datetime(2026, 12, 30, 12, 0, 0)
        storage.record_run("p1", started, started, "ok", found=10, matched=5, new_count=2, notified=2)
        storage.record_run("p1", started, started, "error", error="boom")
        runs = storage.last_runs(limit=5)
        assert len(runs) == 2
        assert runs[0]["status"] == "error"
        assert runs[0]["error"] == "boom"
        assert storage.last_run_for("p1")["status"] == "error"

        assert storage.get_meta("paused") is None
        storage.set_meta("paused", "1")
        assert storage.get_meta("paused") == "1"
        storage.set_meta("paused", None)
        assert storage.get_meta("paused") is None
    finally:
        storage.close()


def test_profile_stats_and_find(tmp_path):
    storage = Storage(tmp_path / "avito.db")
    try:
        storage.filter_new("p1", [make_listing("1"), make_listing("2")])
        stats = storage.profile_stats()
        assert len(stats) == 1
        assert stats[0]["search_name"] == "p1"
        assert stats[0]["total"] == 2
        assert [row["id"] for row in storage.find_listings("Объявление 2")] == ["2"]
        assert storage.find_listings("нет такого") == []
    finally:
        storage.close()
