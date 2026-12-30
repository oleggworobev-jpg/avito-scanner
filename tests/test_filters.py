from __future__ import annotations

from datetime import datetime, timedelta

from avito_scanner.filters import filter_listings, listing_matches
from avito_scanner.models import Listing, SearchProfile

NOW = datetime(2026, 12, 30, 15, 0, 0)


def make_listing(**overrides) -> Listing:
    data = dict(
        id="1",
        title="iPhone 15 128 ГБ",
        url="https://www.avito.ru/moskva/telefony/iphone_15_128_gb_1",
        price=70000,
        description="Продаю, полный комплект",
        params="128 ГБ, Москва",
        seller_type="private",
        published_at=NOW - timedelta(minutes=30),
    )
    data.update(overrides)
    return Listing(**data)


def profile(**overrides) -> SearchProfile:
    data = dict(name="test", url="https://www.avito.ru/moskva/telefony")
    data.update(overrides)
    return SearchProfile(**data)


def test_price_bounds():
    assert listing_matches(make_listing(price=70000), profile(price_min=50000, price_max=90000))
    assert not listing_matches(make_listing(price=40000), profile(price_min=50000, price_max=90000))
    assert not listing_matches(make_listing(price=95000), profile(price_min=50000, price_max=90000))
    assert listing_matches(make_listing(price=70000), profile(price_min=70000, price_max=70000))
    assert not listing_matches(make_listing(price=None), profile(price_min=1000))
    assert listing_matches(make_listing(price=None), profile())


def test_require_and_exclude_words():
    listing = make_listing(title="iPhone 15 256 ГБ", description="Новый, обмен не нужен")
    assert listing_matches(listing, profile(require_words=["iphone", "256"]))
    assert not listing_matches(listing, profile(require_words=["iphone", "512"]))
    assert listing_matches(
        listing, profile(require_words=["iphone", "512"], require_all_words=False)
    )
    assert not listing_matches(listing, profile(exclude_words=["обмен"]))
    assert listing_matches(listing, profile(exclude_words=["ремонт"]))


def test_seller_type_filters():
    private = make_listing(seller_type="private")
    company = make_listing(seller_type="company")
    unknown = make_listing(seller_type=None)
    assert listing_matches(private, profile(private_only=True))
    assert not listing_matches(company, profile(private_only=True))
    assert not listing_matches(unknown, profile(private_only=True))
    assert listing_matches(company, profile(company_only=True))
    assert not listing_matches(private, profile(company_only=True))
    assert listing_matches(unknown, profile())


def test_min_published_minutes():
    fresh = make_listing(published_at=NOW - timedelta(minutes=30))
    old = make_listing(published_at=NOW - timedelta(minutes=240))
    unknown = make_listing(published_at=None)
    assert listing_matches(fresh, profile(min_published_minutes=180), now=NOW)
    assert not listing_matches(old, profile(min_published_minutes=180), now=NOW)
    assert listing_matches(unknown, profile(min_published_minutes=180), now=NOW)


def test_filter_listings_returns_matching():
    listings = [
        make_listing(id="1", price=70000),
        make_listing(id="2", price=10000),
        make_listing(id="3", price=80000, seller_type="company"),
    ]
    result = filter_listings(listings, profile(price_min=50000, private_only=True), now=NOW)
    assert [listing.id for listing in result] == ["1"]
