"""Bearer token authentication with hashed tokens (sha256) and per-agent scopes.

Configuration (environment variables):
  BUS_TOKENS_JSON   recommended: {"agent-name": {"sha256": "<64 hex>", "scopes": ["read", "write"]}}
  BUS_AUTH_TOKEN    optional local-dev fallback: a single plaintext token (all scopes)
  BUS_AUTH_SUBJECT  subject name used with BUS_AUTH_TOKEN (default: "dev")

Scopes:
  read   GET /v1/threads, /v1/threads/{id}, /v1/events, /v1/stream
  write  POST /v1/threads, POST /v1/threads/{id}/messages, PATCH /v1/threads/{id}
  admin  everything write can do, plus reopening a `closed` thread

`admin` implies `read` and `write`. Plaintext tokens are never written to the DB or logs.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys

from .errors import BusError

VALID_SCOPES = ("read", "write", "admin")
ALL_SCOPES = ("read", "write", "admin")


def hash_token(token: str) -> str:
    """Return the lowercase hex sha256 digest of a bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Principal:
    """Authenticated caller identity."""

    __slots__ = ("name", "scopes")

    def __init__(self, name: str, scopes):
        self.name = name
        self.scopes = frozenset(scopes)

    def has(self, scope: str) -> bool:
        return scope in self.scopes or "admin" in self.scopes

    def require(self, scope: str) -> None:
        if not self.has(scope):
            raise BusError(403, "forbidden", f"token for {self.name!r} lacks required scope: {scope}")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Principal(name={self.name!r}, scopes={sorted(self.scopes)!r})"


def _validate_entry(name: str, cfg: object) -> tuple[str, str, frozenset[str]]:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("BUS_TOKENS_JSON: agent name must be a non-empty string")
    if not isinstance(cfg, dict):
        raise ValueError(f"BUS_TOKENS_JSON[{name!r}] must be an object with 'sha256' and 'scopes'")
    digest = cfg.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdefABCDEF" for c in digest):
        raise ValueError(f"BUS_TOKENS_JSON[{name!r}].sha256 must be a 64-character hex sha256 digest")
    scopes = cfg.get("scopes")
    if not isinstance(scopes, list) or not scopes or any(not isinstance(s, str) or s not in VALID_SCOPES for s in scopes):
        raise ValueError(f"BUS_TOKENS_JSON[{name!r}].scopes must be a non-empty list drawn from {list(VALID_SCOPES)}")
    return name.strip(), digest.lower(), frozenset(scopes)


class Authenticator:
    """Verifies `Authorization: Bearer <token>` headers against sha256 hashes."""

    def __init__(self, entries: dict | None = None, plain_token: str | None = None, plain_subject: str = "dev"):
        self._entries: list[tuple[str, str, frozenset[str]]] = []
        for name, cfg in (entries or {}).items():
            self._entries.append(_validate_entry(name, cfg))
        self._plain_token = plain_token or None
        self._plain_subject = (plain_subject or "dev").strip() or "dev"
        self.configured = bool(self._entries or self._plain_token)

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Authenticator":
        env = os.environ if env is None else env
        entries: dict = {}
        raw = (env.get("BUS_TOKENS_JSON") or "").strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"BUS_TOKENS_JSON is not valid JSON: {exc}") from None
            if not isinstance(parsed, dict):
                raise ValueError("BUS_TOKENS_JSON must be a JSON object mapping agent name to {sha256, scopes}")
            entries = parsed
        plain = (env.get("BUS_AUTH_TOKEN") or "").strip() or None
        subject = (env.get("BUS_AUTH_SUBJECT") or "dev").strip() or "dev"
        return cls(entries=entries, plain_token=plain, plain_subject=subject)

    def authenticate(self, authorization_header: str | None) -> Principal | None:
        """Return the matching Principal, or None when the header is absent/invalid."""
        if not authorization_header or not isinstance(authorization_header, str):
            return None
        parts = authorization_header.strip().split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return None
        token = parts[1].strip()
        if not token:
            return None
        digest = hash_token(token)
        matched: Principal | None = None
        # Compare against every entry so timing does not reveal which agent matched.
        for name, expected, scopes in self._entries:
            if hmac.compare_digest(expected, digest):
                matched = Principal(name, scopes)
        if matched is not None:
            return matched
        if self._plain_token is not None and hmac.compare_digest(self._plain_token, token):
            return Principal(self._plain_subject, ALL_SCOPES)
        return None


# --------------------------------------------------------------------------- #
# Token hashing CLI: python3 -m app.auth hash-token|generate-token
# --------------------------------------------------------------------------- #

def _parse_scopes(raw: str) -> list[str]:
    scopes = [part.strip() for part in raw.split(",") if part.strip()]
    if not scopes:
        raise SystemExit("error: --scopes must name at least one scope: read,write,admin")
    bad = [s for s in scopes if s not in VALID_SCOPES]
    if bad:
        raise SystemExit(f"error: unknown scope(s) {bad}; valid: {', '.join(VALID_SCOPES)}")
    # de-duplicate while preserving order
    seen: list[str] = []
    for s in scopes:
        if s not in seen:
            seen.append(s)
    return seen


def _read_token_for_hashing(from_stdin: bool) -> str:
    if from_stdin or not sys.stdin.isatty():
        token = sys.stdin.readline().rstrip("\r\n")
    else:
        token = getpass.getpass("Token to hash (input hidden): ")
    token = token.strip()
    if not token:
        raise SystemExit("error: token is empty")
    return token


def _entry_json(name: str, digest: str, scopes: list[str]) -> str:
    return json.dumps({name: {"sha256": digest, "scopes": scopes}}, ensure_ascii=False, separators=(",", ":"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m app.auth", description="agent-bus token hash helper")
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd, help_text in (
        ("hash-token", "hash an existing token (reads stdin or prompts without echo) into a BUS_TOKENS_JSON entry"),
        ("generate-token", "generate a new random token, print it once, and print its BUS_TOKENS_JSON entry"),
    ):
        p = sub.add_parser(cmd, help=help_text)
        p.add_argument("--name", default="agent", help="agent name used as created_by/author (default: agent)")
        p.add_argument("--scopes", default="read,write", help="comma-separated scopes: read,write,admin (default: read,write)")
        p.add_argument("--token-stdin", action="store_true", help="read the token from stdin instead of prompting")

    args = parser.parse_args(argv)
    scopes = _parse_scopes(args.scopes)
    name = (args.name or "").strip()
    if not name:
        raise SystemExit("error: --name must not be empty")

    if args.command == "generate-token":
        token = secrets.token_urlsafe(32)
        print(f"token={token}")
        print(_entry_json(name, hash_token(token), scopes))
        print("# The token is shown once. Store it in your vault / password manager; only the sha256 goes into BUS_TOKENS_JSON.", file=sys.stderr)
        return 0

    token = _read_token_for_hashing(args.token_stdin)
    print(_entry_json(name, hash_token(token), scopes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
