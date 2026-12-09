"""Bounded auth attempt throttling by account key and client key."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..config import AppConfig
from ..db import Database
from ..errors import rate_limited


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class RateLimiter:
    def __init__(self, db: Database, config: AppConfig):
        self.db = db
        self.config = config

    def check(self, *keys: str) -> None:
        now = utc_now()
        delays = []
        with self.db.lock():
            for key in keys:
                if not key:
                    continue
                row = self.db.execute(
                    "SELECT failures, window_started, locked_until FROM auth_attempts WHERE key = ?",
                    (key,),
                ).fetchone()
                if row is None:
                    continue
                # An expired lock lets the attempt through but keeps the count,
                # so further failures in the same window get longer delays.
                if row["locked_until"]:
                    until = _parse(row["locked_until"])
                    if until > now:
                        delays.append(int((until - now).total_seconds()) + 1)
        if delays:
            raise rate_limited(retry_after=max(delays))

    def record_failure(self, *keys: str) -> None:
        now = utc_now()
        window = timedelta(seconds=self.config.auth_window_seconds)
        with self.db.lock():
            for key in keys:
                if not key:
                    continue
                row = self.db.execute(
                    "SELECT failures, window_started, locked_until FROM auth_attempts WHERE key = ?",
                    (key,),
                ).fetchone()
                if row is None:
                    self.db.execute(
                        "INSERT INTO auth_attempts(key, failures, window_started, locked_until) "
                        "VALUES (?, 1, ?, NULL)",
                        (key, _fmt(now)),
                    )
                    failures = 1
                else:
                    started = _parse(row["window_started"])
                    if now - started > window:
                        failures = 1
                        started = now
                    else:
                        failures = int(row["failures"]) + 1
                    locked_until = None
                    if failures >= self.config.auth_max_failures:
                        # Exponential-ish delay capped; never permanent.
                        over = failures - self.config.auth_max_failures + 1
                        delay = min(
                            self.config.auth_max_delay_seconds,
                            self.config.auth_base_delay_seconds * (2 ** (over - 1)),
                        )
                        locked_until = _fmt(now + timedelta(seconds=delay))
                    self.db.execute(
                        "UPDATE auth_attempts SET failures = ?, window_started = ?, locked_until = ? "
                        "WHERE key = ?",
                        (failures, _fmt(started), locked_until, key),
                    )

    def clear(self, *keys: str) -> None:
        with self.db.lock():
            for key in keys:
                if key:
                    self.db.execute("DELETE FROM auth_attempts WHERE key = ?", (key,))
