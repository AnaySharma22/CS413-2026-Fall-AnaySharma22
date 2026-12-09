"""Server-side opaque sessions. Raw tokens never leave the cookie channel."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..config import AppConfig
from ..db import Database
from ..errors import authentication_required
from .tokens import hash_token, new_token


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class SessionInfo:
    account_id: str
    username: str
    token: str  # raw token, only for Set-Cookie; never serialize to JSON


class SessionStore:
    """Durable session verifiers in SQLite. Survive process restart until expiry."""

    def __init__(self, db: Database, config: AppConfig):
        self.db = db
        self.config = config

    def create(self, account_id: str) -> SessionInfo:
        token = new_token(32)
        now = utc_now()
        idle = now + timedelta(seconds=self.config.session_idle_seconds)
        absolute = now + timedelta(seconds=self.config.session_absolute_seconds)
        with self.db.lock():
            self.db.execute(
                "INSERT INTO sessions(token_hash, account_id, created_at, last_activity, "
                "idle_expires_at, absolute_expires_at, revoked) VALUES (?, ?, ?, ?, ?, ?, 0)",
                (hash_token(token), account_id, fmt(now), fmt(now), fmt(idle), fmt(absolute)),
            )
        username = self._username(account_id)
        return SessionInfo(account_id=account_id, username=username, token=token)

    def resolve(self, raw_token: str | None) -> SessionInfo:
        if not raw_token:
            raise authentication_required()
        token_hash = hash_token(raw_token)
        now = utc_now()
        with self.db.lock():
            row = self.db.execute(
                "SELECT s.account_id, s.idle_expires_at, s.absolute_expires_at, s.revoked, "
                "a.username_display AS username "
                "FROM sessions s JOIN accounts a ON a.id = s.account_id "
                "WHERE s.token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None or int(row["revoked"]):
                raise authentication_required()
            if parse(row["absolute_expires_at"]) <= now or parse(row["idle_expires_at"]) <= now:
                self.db.execute(
                    "UPDATE sessions SET revoked = 1 WHERE token_hash = ?", (token_hash,)
                )
                raise authentication_required()
            idle = now + timedelta(seconds=self.config.session_idle_seconds)
            # Idle cannot push past absolute.
            absolute = parse(row["absolute_expires_at"])
            if idle > absolute:
                idle = absolute
            self.db.execute(
                "UPDATE sessions SET last_activity = ?, idle_expires_at = ? WHERE token_hash = ?",
                (fmt(now), fmt(idle), token_hash),
            )
        return SessionInfo(
            account_id=row["account_id"], username=row["username"], token=raw_token
        )

    def revoke(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        with self.db.lock():
            self.db.execute(
                "UPDATE sessions SET revoked = 1 WHERE token_hash = ?",
                (hash_token(raw_token),),
            )

    def revoke_all_for_account(self, account_id: str, except_token: str | None = None) -> None:
        with self.db.lock():
            if except_token:
                self.db.execute(
                    "UPDATE sessions SET revoked = 1 WHERE account_id = ? AND token_hash != ?",
                    (account_id, hash_token(except_token)),
                )
            else:
                self.db.execute(
                    "UPDATE sessions SET revoked = 1 WHERE account_id = ?",
                    (account_id,),
                )

    def rotate(self, account_id: str, old_token: str | None) -> SessionInfo:
        """Revoke old session (if any) and issue a new one for the same account."""
        if old_token:
            self.revoke(old_token)
        return self.create(account_id)

    def _username(self, account_id: str) -> str:
        row = self.db.execute(
            "SELECT username_display FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        return row["username_display"] if row else ""
