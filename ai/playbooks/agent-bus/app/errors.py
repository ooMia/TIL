"""Shared error type mapped to JSON error responses by the HTTP layer."""
from __future__ import annotations


class BusError(Exception):
    """An error that maps directly to an HTTP JSON error response."""

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}
