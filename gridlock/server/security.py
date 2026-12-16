"""Security core (§9.1): allow-listed static shell, fragment-token exchange,
session cookie, Host/Origin checks, If-Match (v0.9 정정 5: state-changing only).
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Optional

ALLOWED_STATIC = {"index.html", "styles.css"}
ALLOWED_STATIC_PREFIX = "js/"
SESSION_TTL = 5 * 60  # bootstrap token validity (seconds)
RATE_LIMIT_WINDOW = 60.0
RATE_LIMIT_MAX = 10


@dataclass
class SecurityState:
    boot_token: str
    port: int
    sessions: dict[str, float] = field(default_factory=dict)   # sid -> expiry
    exchange_attempts: list[float] = field(default_factory=list)
    used_tokens: set[str] = field(default_factory=set)


class Security:
    def __init__(self, port: int):
        self.port = port
        self.boot_token = secrets.token_urlsafe(24)
        self.sessions: dict[str, float] = {}
        self.exchange_attempts: list[float] = []
        self.used_tokens: set[str] = set()

    # --- static allow-list ------------------------------------------------
    @staticmethod
    def is_static_allowed(rel_path: str) -> bool:
        if ".." in rel_path or rel_path.startswith("/") or "\\" in rel_path:
            return False
        if rel_path in ALLOWED_STATIC:
            return True
        return rel_path.startswith(ALLOWED_STATIC_PREFIX) and rel_path.endswith(".js") and rel_path.count("/") == 1

    # --- host / origin -----------------------------------------------------
    def host_ok(self, host: str | None) -> bool:
        if not host:
            return False
        return host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def origin_ok(self, origin: str | None, bearer: bool = False) -> bool:
        if bearer:
            return True  # non-browser clients are exempt from Origin
        if not origin:
            return False
        return origin in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}")

    # --- session ------------------------------------------------------------
    def _rate_ok(self) -> bool:
        now = time.time()
        self.exchange_attempts = [t for t in self.exchange_attempts if now - t < RATE_LIMIT_WINDOW]
        return len(self.exchange_attempts) < RATE_LIMIT_MAX

    def exchange(self, token: str) -> Optional[str]:
        """One-time bootstrap token -> session id; rate limited to 10/min."""
        if not self._rate_ok():
            return None
        self.exchange_attempts.append(time.time())
        if token != self.boot_token or token in self.used_tokens:
            return None
        self.used_tokens.add(token)
        sid = secrets.token_urlsafe(24)
        self.sessions[sid] = time.time() + 3600 * 8
        return sid

    def valid_session(self, sid: str | None) -> bool:
        if not sid:
            return False
        exp = self.sessions.get(sid)
        if exp is None:
            return False
        if time.time() > exp:
            self.sessions.pop(sid, None)
            return False
        return True

    def logout(self, sid: str | None) -> None:
        if sid:
            self.sessions.pop(sid, None)

    # --- conditional write ---------------------------------------------------
    @staticmethod
    def if_match_ok(if_match: str | None, current_revision: int) -> bool:
        """ETag is `"<revision>"` (quotes included), per v0.9 정정 5."""
        if if_match is None:
            return False
        expected = f'"{current_revision}"'
        return if_match.strip() == expected

    @staticmethod
    def etag(revision: int) -> str:
        return f'"{revision}"'
