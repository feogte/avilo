"""Configuration for Avilo shop. Secrets stay in environment."""
import os
from dataclasses import dataclass
from urllib.parse import urlparse


def https_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("APP_URL must be a root HTTPS URL without credentials, query or fragment")
    return value.rstrip("/")


@dataclass(frozen=True)
class Settings:
    token: str
    app_url: str
    admin_id: int
    support: str
    host: str
    port: int
    database: str

    @classmethod
    def from_env(cls):
        token = os.environ.get("BOT_TOKEN", "").strip()
        app = os.environ.get("APP_URL", "").strip()
        return cls(
            token=token,
            app_url=https_url(app) if app else "",
            admin_id=int(os.environ.get("ADMIN_ID", "0")),
            support=os.environ.get("SUPPORT_USERNAME", "").lstrip("@"),
            host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8080")),
            database=os.environ.get("DB_PATH", "data/avilo.sqlite3"),
        )


def environment_token():
    return os.environ.get("BOT_TOKEN", "").strip()
