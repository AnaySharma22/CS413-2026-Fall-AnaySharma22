"""Limits, security parameters, and API version for LAMBDA-studio."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

API_VERSION = "1.0"

# Argon2id at the brief's minimum: 19 MiB, 2 iterations, 1 lane. tools/bench_argon2.py
# measured ~29 ms per hash on the development machine; raise only after re-benchmarking.
ARGON2_TIME_COST = 2
ARGON2_MEMORY_COST_KIB = 19_456  # 19 MiB
ARGON2_PARALLELISM = 1
ARGON2_HASH_LEN = 32
ARGON2_SALT_LEN = 16

SESSION_IDLE_SECONDS = 30 * 60
SESSION_ABSOLUTE_SECONDS = 12 * 60 * 60
CSRF_TTL_SECONDS = 2 * 60 * 60

# Loopback HTTP development: no Secure flag. HTTPS / public deploy must set
# STUDIO_SECURE_COOKIES=1 (and prefer the __Host- cookie name).
SESSION_COOKIE_NAME = "studio_session"
CSRF_COOKIE_NAME = "studio_csrf"
SESSION_COOKIE_HOST_NAME = "__Host-studio_session"

PASSWORD_MIN = 15
PASSWORD_MAX = 256
USERNAME_MIN = 3
USERNAME_MAX = 32

PASSWORD_BLOCKLIST = frozenset(
    {
        "password",
        "passwordpassword",
        "password1234567",
        "123456789012345",
        "qwertyuiopasdfg",
        "letmeinletmein1",
        "iloveyouiloveyou",
        "adminadminadmin",
        "lambdalambdalambda",
        "studio_password1",
        "changemechangeme",
        "correcthorsebatterystaple",
    }
)


@dataclass(frozen=True)
class Limits:
    max_body_bytes: int = 1024 * 1024
    max_source_bytes: int = 65_536
    max_name_chars: int = 128
    max_description_chars: int = 1_024
    default_page_size: int = 50
    max_page_size: int = 100
    max_cases_per_collection: int = 100
    max_programs_per_user: int = 1_000
    max_collections_per_user: int = 1_000
    max_snapshots_per_user: int = 200


@dataclass
class AppConfig:
    """Runtime configuration. Secrets never go into source control."""

    data_dir: Path = field(default_factory=lambda: Path("data"))
    database_path: Path | None = None
    backup_dir: Path | None = None
    app_origin: str = "http://127.0.0.1:8001"
    allowed_origins: frozenset[str] = field(
        default_factory=lambda: frozenset({"http://127.0.0.1:8001", "http://localhost:8001"})
    )
    secure_cookies: bool = False
    # Honor CF-Connecting-IP / X-Forwarded-For for throttling keys. Only enable
    # behind a proxy that overwrites them (e.g. PythonAnywhere); never on a
    # directly exposed port, where clients could forge them.
    trust_proxy_headers: bool = False
    session_idle_seconds: int = SESSION_IDLE_SECONDS
    session_absolute_seconds: int = SESSION_ABSOLUTE_SECONDS
    csrf_ttl_seconds: int = CSRF_TTL_SECONDS
    # Rate limits: failures before delay, then base delay seconds, max delay.
    auth_max_failures: int = 5
    auth_base_delay_seconds: float = 1.0
    auth_max_delay_seconds: float = 30.0
    auth_window_seconds: int = 15 * 60
    limits: Limits = field(default_factory=Limits)

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if self.database_path is None:
            self.database_path = self.data_dir / "studio.db"
        else:
            self.database_path = Path(self.database_path)
        if self.backup_dir is None:
            self.backup_dir = self.data_dir / "backups"
        else:
            self.backup_dir = Path(self.backup_dir)

    @property
    def session_cookie_name(self) -> str:
        if self.secure_cookies:
            return SESSION_COOKIE_HOST_NAME
        return SESSION_COOKIE_NAME

    @classmethod
    def from_environ(cls, environ: dict | None = None) -> "AppConfig":
        import os

        env = environ or os.environ
        data_dir = Path(env.get("STUDIO_DATA_DIR", "data"))
        secure = env.get("STUDIO_SECURE_COOKIES", "").strip() in {"1", "true", "yes"}
        trust_proxy = env.get("STUDIO_TRUST_PROXY", "").strip() in {"1", "true", "yes"}
        origin = env.get("STUDIO_APP_ORIGIN", "http://127.0.0.1:8001").rstrip("/")
        extras = env.get("STUDIO_ALLOWED_ORIGINS", "")
        origins = {origin}
        for part in extras.split(","):
            part = part.strip().rstrip("/")
            if part:
                origins.add(part)
        return cls(
            data_dir=data_dir,
            database_path=Path(env["STUDIO_DATABASE"]) if env.get("STUDIO_DATABASE") else None,
            backup_dir=Path(env["STUDIO_BACKUP_DIR"]) if env.get("STUDIO_BACKUP_DIR") else None,
            app_origin=origin,
            allowed_origins=frozenset(origins),
            secure_cookies=secure,
            trust_proxy_headers=trust_proxy,
        )
