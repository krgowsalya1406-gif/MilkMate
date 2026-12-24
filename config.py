"""Configuration read only from environment variables - no secrets in code."""
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv

load_dotenv()


def database_uri():
    url = os.environ.get("DB_URL", "").strip()
    if url:
        # accept mysql://user:pw@host:port/db
        return url.replace("mysql://", "mysql+pymysql://", 1) if url.startswith("mysql://") else url
    host = os.environ.get("DB_HOST", "").strip()
    name = os.environ.get("DB_NAME", "").strip()
    user = os.environ.get("DB_USER", "").strip()
    if not (host and name and user):
        raise RuntimeError(
            "Database not configured. Set DB_HOST, DB_USER, DB_PASSWORD, DB_NAME "
            "(and DB_PORT) or a single DB_URL.")
    pw = quote_plus(os.environ.get("DB_PASSWORD", ""))
    port = os.environ.get("DB_PORT", "3306")
    return f"mysql+pymysql://{quote_plus(user)}:{pw}@{host}:{port}/{name}?charset=utf8mb4"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "") == "1"
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024
    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "uploads")
    # optional integrations (features show "not configured" when missing)
    AI_API_KEY = os.environ.get("AI_API_KEY", "")
    AI_API_URL = os.environ.get("AI_API_URL", "")
    AI_MODEL = os.environ.get("AI_MODEL", "")
    SMTP_HOST = os.environ.get("SMTP_HOST", "")
    SMTP_USER = os.environ.get("SMTP_USER", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM = os.environ.get("SMTP_FROM", "")
