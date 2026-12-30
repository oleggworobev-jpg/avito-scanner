"""Local listing filters."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .models import Listing, SearchProfile
from .parser import normalize_text


def listing_matches(
    listing: Listing,
    profile: SearchProfile,
    *,
    now: Optional[datetime] = None,
) -> bool:
    """Return True if a listing satisfies all local profile filters."""
    text = normalize_text(listing.text_for_search)

    exclude = [normalize_text(word) for word in profile.exclude_words if word]
    if any(word in text for word in exclude):
        return False

    required = [normalize_text(word) for word in profile.require_words if word]
    if required:
        checks = [word in text for word in required]
        if profile.require_all_words and not all(checks):
            return False
        if not profile.require_all_words and not any(checks):
            return False

    if profile.price_min is not None or profile.price_max is not None:
        if listing.price is None:
            return False
        if profile.price_min is not None and listing.price < profile.price_min:
            return False
        if profile.price_max is not None and listing.price > profile.price_max:
            return False

    if profile.private_only and listing.seller_type != "private":
        return False
    if profile.company_only and listing.seller_type != "company":
        return False

    if profile.min_published_minutes is not None and listing.published_at is not None:
        age_minutes = ((now or datetime.now()) - listing.published_at).total_seconds() / 60.0
        if age_minutes > profile.min_published_minutes:
            return False

    return True


def filter_listings(
    listings: list[Listing],
    profile: SearchProfile,
    *,
    now: Optional[datetime] = None,
) -> list[Listing]:
    return [listing for listing in listings if listing_matches(listing, profile, now=now)]
