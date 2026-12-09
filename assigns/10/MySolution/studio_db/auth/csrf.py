"""Synchronizer-token CSRF. Token is returned to JS; only its hash is stored.

A context is either anonymous (register/login bootstrap) or bound to exactly
one session. A session-bound token is accepted only together with the session
cookie it was issued for, so rotating the session at sign-in or password
change leaves every previous token unusable.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..config import AppConfig
from ..db import Database
from ..errors import csrf_failed
from .tokens import hash_token, new_token


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class CsrfStore:
    def __init__(self, db: Database, config: AppConfig):
        self.db = db
        self.config = config

    def issue(self, account_id: str | None = None, session_token: str | None = None) -> str:
        """Create a CSRF context and return the raw token for X-CSRF-Token."""
        if (account_id is None) != (session_token is None):
            raise ValueError("session-bound CSRF needs both account_id and session_token")
        token = new_token(32)
        now = utc_now()
        expires = now + timedelta(seconds=self.config.csrf_ttl_seconds)
        session_hash = hash_token(session_token) if session_token else None
        with self.db.lock():
            self.db.execute(
                "DELETE FROM csrf_contexts WHERE expires_at <= ?", (fmt(now),)
            )
            self.db.execute(
                "INSERT INTO csrf_contexts(token_hash, account_id, session_hash, created_at, "
                "expires_at) VALUES (?, ?, ?, ?, ?)",
                (hash_token(token), account_id, session_hash, fmt(now), fmt(expires)),
            )
        return token

    def validate(self, raw_token: str | None, session=None) -> None:
        """Anonymous check when session is None; otherwise token must belong to it."""
        if not raw_token or not isinstance(raw_token, str):
            raise csrf_failed()
        token_hash = hash_token(raw_token)
        now = utc_now()
        with self.db.lock():
            row = self.db.execute(
                "SELECT account_id, session_hash, expires_at FROM csrf_contexts "
                "WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                raise csrf_failed()
            if parse(row["expires_at"]) <= now:
                self.db.execute("DELETE FROM csrf_contexts WHERE token_hash = ?", (token_hash,))
                raise csrf_failed()
            if session is None:
                if row["account_id"] is not None:
                    raise csrf_failed()
                return
            if row["account_id"] != session.account_id:
                raise csrf_failed()
            if row["session_hash"] != hash_token(session.token):
                raise csrf_failed()

    def invalidate_account(self, account_id: str) -> None:
        with self.db.lock():
            self.db.execute("DELETE FROM csrf_contexts WHERE account_id = ?", (account_id,))

    def invalidate_session(self, session_token: str | None) -> None:
        if not session_token:
            return
        with self.db.lock():
            self.db.execute(
                "DELETE FROM csrf_contexts WHERE session_hash = ?",
                (hash_token(session_token),),
            )

    def invalidate_anonymous_matching(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        with self.db.lock():
            self.db.execute(
                "DELETE FROM csrf_contexts WHERE token_hash = ? AND account_id IS NULL",
                (hash_token(raw_token),),
            )
