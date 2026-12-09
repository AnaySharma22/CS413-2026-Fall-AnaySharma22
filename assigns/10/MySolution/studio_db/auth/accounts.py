"""Account registration, login, password change."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from ..config import AppConfig
from ..db import Database
from ..errors import auth_failed, authentication_required, invalid_request
from . import passwords
from .csrf import CsrfStore
from .rate_limit import RateLimiter
from .sessions import SessionInfo, SessionStore

# Fixed Argon2id verifier used only to keep unknown-username login work similar
# to a real verify. It is not a real account password.
_DUMMY_VERIFIER = passwords.hash_password("not-a-real-account!")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_id() -> str:
    return uuid.uuid4().hex


class AccountService:
    def __init__(
        self,
        db: Database,
        config: AppConfig,
        sessions: SessionStore,
        csrf: CsrfStore,
        limiter: RateLimiter,
    ):
        self.db = db
        self.config = config
        self.sessions = sessions
        self.csrf = csrf
        self.limiter = limiter

    def register(self, username, password, client_key: str) -> dict:
        """Create an account. Always returns a generic acknowledgement shape."""
        account_key = ""
        try:
            account_key = f"register:{passwords.normalize_username(username)[1]}"
        except Exception:
            pass
        self.limiter.check(client_key, account_key)
        try:
            display, normalized = passwords.normalize_username(username)
            verifier = passwords.hash_password(password)
        except Exception:
            self.limiter.record_failure(client_key, account_key)
            raise
        account_id = new_id()
        now = utc_now()
        with self.db.lock():
            existing = self.db.execute(
                "SELECT 1 FROM accounts WHERE username_normalized = ?",
                (normalized,),
            ).fetchone()
            if existing:
                # Generic response: do not reveal that the username is taken.
                self.limiter.record_failure(client_key, account_key)
                return {"status": "ok", "message": "If the username is available, the account was created."}
            self.db.execute(
                "INSERT INTO accounts(id, username_normalized, username_display, "
                "password_verifier, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (account_id, normalized, display, verifier, now, now),
            )
        self.limiter.clear(client_key)
        return {"status": "ok", "message": "If the username is available, the account was created."}

    def login(self, username, password, client_key: str) -> tuple[SessionInfo, str]:
        """Verify credentials and return (session, csrf_token). Always generic on failure."""
        account_key = None
        normalized = None
        try:
            _, normalized = passwords.normalize_username(username)
            account_key = f"user:{normalized}"
        except Exception:
            normalized = None
        self.limiter.check(client_key, account_key or "")
        row = None
        if normalized is not None:
            with self.db.lock():
                row = self.db.execute(
                    "SELECT id, password_verifier, username_display FROM accounts "
                    "WHERE username_normalized = ?",
                    (normalized,),
                ).fetchone()
        if not passwords.verifiable(password):
            # Non-string or over the 256-code-point limit: no hashing work at all.
            self.limiter.record_failure(client_key, account_key or "")
            raise auth_failed()
        if row is None:
            # Spend similar verify work against a fixed dummy verifier.
            passwords.verify_password(password or "x" * 15, _DUMMY_VERIFIER)
            self.limiter.record_failure(client_key, account_key or "")
            raise auth_failed()

        ok, upgraded = passwords.verify_password(password, row["password_verifier"])
        if not ok:
            self.limiter.record_failure(client_key, account_key or "")
            raise auth_failed()

        with self.db.lock():
            if upgraded:
                self.db.execute(
                    "UPDATE accounts SET password_verifier = ?, updated_at = ? WHERE id = ?",
                    (upgraded, utc_now(), row["id"]),
                )
        session = self.sessions.create(row["id"])
        csrf_token = self.csrf.issue(account_id=row["id"], session_token=session.token)
        self.limiter.clear(client_key, account_key or "")
        return session, csrf_token

    def logout(self, raw_token: str | None) -> None:
        self.sessions.revoke(raw_token)
        self.csrf.invalidate_session(raw_token)

    def me(self, session: SessionInfo) -> dict:
        return {"user": {"id": session.account_id, "username": session.username}}

    def change_password(
        self, session: SessionInfo, current_password, new_password, client_key: str
    ) -> tuple[SessionInfo, str]:
        if not isinstance(current_password, str) or not isinstance(new_password, str):
            raise invalid_request("current_password and new_password must be strings")
        account_key = f"pwchange:{session.account_id}"
        self.limiter.check(client_key, account_key)
        if not passwords.verifiable(current_password):
            self.limiter.record_failure(client_key, account_key)
            raise auth_failed("Current password is incorrect.")
        with self.db.lock():
            row = self.db.execute(
                "SELECT password_verifier FROM accounts WHERE id = ?",
                (session.account_id,),
            ).fetchone()
        if row is None:
            raise authentication_required()
        ok, _ = passwords.verify_password(current_password, row["password_verifier"])
        if not ok:
            self.limiter.record_failure(client_key, account_key)
            raise auth_failed("Current password is incorrect.")
        new_verifier = passwords.hash_password(new_password)
        # One transaction: new verifier, every old session revoked, fresh session
        # and CSRF context. A crash leaves either the old state or all of this.
        with self.db.lock():
            self.db.begin()
            try:
                self.db.execute(
                    "UPDATE accounts SET password_verifier = ?, updated_at = ? WHERE id = ?",
                    (new_verifier, utc_now(), session.account_id),
                )
                self.sessions.revoke_all_for_account(session.account_id)
                self.csrf.invalidate_account(session.account_id)
                new_session = self.sessions.create(session.account_id)
                csrf_token = self.csrf.issue(
                    account_id=session.account_id, session_token=new_session.token
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
        self.limiter.clear(account_key)
        return new_session, csrf_token
