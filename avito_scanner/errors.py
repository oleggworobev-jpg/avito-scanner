"""Exceptions used across the scanner."""

from __future__ import annotations


class ScannerError(Exception):
    """Base error for the scanner."""


class ConfigError(ScannerError):
    """Invalid configuration."""


class ScraperError(ScannerError):
    """Failed to fetch or parse an Avito page."""


class BlockedError(ScraperError):
    """Avito blocked the request (IP / firewall)."""


class ChallengeError(ScraperError):
    """Avito showed a browser challenge that was not solved in time."""


class ParseError(ScraperError):
    """Page structure is not recognized."""


class NotifierError(ScannerError):
    """Telegram delivery failed."""
