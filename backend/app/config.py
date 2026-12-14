"""Application configuration loaded from environment variables / backend/.env."""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
APP_VERSION = "2.4.0"          # shown on the health dashboard and in diagnostic reports; bump on each release


# Verified against the model list of a free-tier key (Dec 2026): Flash-Lite models answer in 1-3 s while the full
# Flash models were returning 503 "high demand" / 504 deadline errors. Order = preference.
DEFAULT_GEMINI_CHAIN = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemma-4-26b-a4b-it")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Environment ---------------------------------------------------------
    app_env: str = Field("development", alias="APP_ENV")  # development | production | test
    app_name: str = "QR IntelliScan"

    # --- URLs ----------------------------------------------------------------
    # Public URL of the *frontend* that phones open when they scan a QR code.
    # Example LAN: http://192.168.1.20:5173   Production: https://intelliscan.example.com
    public_app_url: str = Field("", alias="PUBLIC_APP_URL")
    # Comma separated list of allowed browser origins for CORS.
    cors_origins: str = Field("", alias="CORS_ORIGINS")
    legacy_origins: str = Field("", alias="ORIGINS")  # backward compatibility with old .env

    # --- Database / storage --------------------------------------------------
    database_url: str = Field("", alias="DATABASE_URL")
    # Permanent file storage (Supabase Storage). Empty = local disk only.
    supabase_url: str = Field("", alias="SUPABASE_URL")
    supabase_service_role_key: str = Field("", alias="SUPABASE_SERVICE_ROLE_KEY")
    storage_bucket_public: str = Field("uploads", alias="STORAGE_BUCKET_PUBLIC")
    storage_bucket_private: str = Field("private-uploads", alias="STORAGE_BUCKET_PRIVATE")
    db_pool_size: int = Field(5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(3, alias="DB_MAX_OVERFLOW")
    legacy_db_path: str = Field("intelliscan.db", alias="LEGACY_DB_PATH")
    upload_dir: str = Field("uploads", alias="UPLOAD_DIR")
    # Photos waiting for approval. Never served by the static /uploads mount; only through admin endpoints.
    private_upload_dir: str = Field("private_uploads", alias="PRIVATE_UPLOAD_DIR")

    # --- Security ------------------------------------------------------------
    jwt_secret: str = Field("", alias="JWT_SECRET")
    jwt_expire_hours: int = Field(12, alias="JWT_EXPIRE_HOURS")
    demo_password: str = Field("Demo12345", alias="DEMO_PASSWORD")
    seed_demo_data: bool | None = Field(None, alias="SEED_DEMO_DATA")

    # --- Office / attendance -------------------------------------------------
    timezone: str = Field("Asia/Kolkata", alias="APP_TIMEZONE")
    office_lat: float | None = Field(None, alias="OFFICE_LAT")
    office_lon: float | None = Field(None, alias="OFFICE_LON")
    office_radius: float = Field(150, alias="OFFICE_RADIUS")

    # --- AI ------------------------------------------------------------------
    ai_provider: str = Field("", alias="AI_PROVIDER")  # gemini | openai | ollama | none
    ai_api_key: str = Field("", alias="AI_API_KEY")
    ai_model: str = Field("", alias="AI_MODEL")
    ai_base_url: str = Field("", alias="AI_BASE_URL")
    ai_timeout: float = Field(90, alias="AI_TIMEOUT")
    # Google Gemini (primary, free tier). The key lives only in backend/.env - never in the frontend.
    gemini_api_key: str = Field("", alias="GEMINI_API_KEY")
    gemini_model: str = Field("", alias="GEMINI_MODEL")
    gemini_timeout: float = Field(30, alias="GEMINI_TIMEOUT")
    # Other free-tier models tried in order when the primary is overloaded (503), slow (504) or out of quota (429).
    gemini_fallback_models: str | None = Field(None, alias="GEMINI_FALLBACK_MODELS")
    gemini_max_rpm: int = Field(8, alias="GEMINI_MAX_RPM")      # stay under the free-tier per-minute quota
    gemini_max_rpd: int = Field(200, alias="GEMINI_MAX_RPD")    # and the per-day quota (resets midnight PT)
    # Optional local fallback when Gemini is rate limited / offline: ollama | none
    ai_fallback_provider: str = Field("ollama", alias="AI_FALLBACK_PROVIDER")
    # Tasks that include private company data never go to a cloud API: ollama | none
    ai_private_provider: str = Field("ollama", alias="AI_PRIVATE_PROVIDER")
    ollama_model: str = Field("", alias="OLLAMA_MODEL")
    ollama_base_url: str = Field("", alias="OLLAMA_BASE_URL")

    # --- Google Sheets import (read-only service account; key file kept OUTSIDE the project) -------------------
    # Unset -> ~/.config/qr-intelliscan/service-account.json is used if it exists; empty string -> disabled.
    google_service_account_file: str | None = Field(None, alias="GOOGLE_SERVICE_ACCOUNT_FILE")

    # --- E-mail (welcome e-mails with activation links and ID cards) -------------------------------------------
    # gmail_api: Gmail API over HTTPS (works on Render's free plan, which blocks SMTP ports 25/465/587)
    # smtp: any SMTP server (local installs only on Render's free plan); outbox: write .eml files to MAIL_OUTBOX_DIR
    # (testing, nothing leaves the machine); none: e-mail off (deliveries are recorded as failed with the reason).
    mail_provider: str = Field("none", alias="MAIL_PROVIDER")
    mail_from: str = Field("", alias="MAIL_FROM")                       # sender address, e.g. the authorised Gmail
    mail_from_name: str = Field("AI SAMRAT · QR IntelliScan", alias="MAIL_FROM_NAME")
    mail_reply_to: str = Field("", alias="MAIL_REPLY_TO")
    # Safety net for testing: when set, e-mail is sent ONLY to these addresses or @domains (comma-separated).
    mail_allowed_recipients: str = Field("", alias="MAIL_ALLOWED_RECIPIENTS")
    mail_outbox_dir: str = Field("outbox", alias="MAIL_OUTBOX_DIR")
    mail_timeout: float = Field(20, alias="MAIL_TIMEOUT")
    gmail_client_id: str = Field("", alias="GMAIL_CLIENT_ID")
    gmail_client_secret: str = Field("", alias="GMAIL_CLIENT_SECRET")
    gmail_refresh_token: str = Field("", alias="GMAIL_REFRESH_TOKEN")
    smtp_host: str = Field("", alias="SMTP_HOST")
    smtp_port: int = Field(587, alias="SMTP_PORT")
    smtp_username: str = Field("", alias="SMTP_USERNAME")
    smtp_password: str = Field("", alias="SMTP_PASSWORD")
    smtp_starttls: bool = Field(True, alias="SMTP_STARTTLS")

    # --- Help desk, monitoring and diagnostics ----------------------------------------------------------------
    # Folder shared with the independent monitor (monitor/monitor.py). It is NOT the app database, so outages are
    # recorded even when the API or its database is down; the API imports the events once it is back.
    monitor_dir: str = Field("monitor_data", alias="MONITOR_DIR")
    log_dir: str = Field("logs", alias="LOG_DIR")                       # sanitized JSON logs (rotated)
    error_retention_days: int = Field(30, alias="ERROR_RETENTION_DAYS")
    attachment_retention_days: int = Field(180, alias="SUPPORT_ATTACHMENT_RETENTION_DAYS")  # after a ticket closes
    # Detailed monitoring events (page switches with times) are deleted this many days after an assessment ended.
    # Counts, warnings, terminations and decisions stay with the result. 0 = keep.
    proctor_retention_days: int = Field(180, alias="PROCTOR_RETENTION_DAYS")
    # Live camera (WebRTC). STUN only tells a browser its public address; the video goes directly between the phone and
    # the trainer. A TURN relay (your own coturn, for example) is optional: without one, networks that block direct
    # connections get a small still picture every few seconds over the existing WebSocket instead of video.
    webrtc_stun_urls: str = Field("stun:stun.cloudflare.com:3478,stun:stun.l.google.com:19302", alias="WEBRTC_STUN_URLS")
    webrtc_turn_urls: str = Field("", alias="WEBRTC_TURN_URLS")
    webrtc_turn_secret: str = Field("", alias="WEBRTC_TURN_SECRET")   # coturn static-auth-secret (short-lived logins)
    health_interval_s: int = Field(60, alias="HEALTH_CHECK_INTERVAL")
    # Optional address of the web frontend for the health check (defaults to PUBLIC_APP_URL).
    frontend_health_url: str = Field("", alias="FRONTEND_HEALTH_URL")

    @field_validator("office_lat", "office_lon", mode="before")
    @classmethod
    def _blank_float(cls, v):
        return None if v in ("", None) else v

    @field_validator("seed_demo_data", mode="before")
    @classmethod
    def _blank_bool(cls, v):
        return None if v in ("", None) else v

    # ------------------------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def should_seed_demo(self) -> bool:
        if self.seed_demo_data is not None:
            return self.seed_demo_data
        return not self.is_production

    @property
    def origins(self) -> list[str]:
        raw = ",".join(x for x in [self.cors_origins, self.legacy_origins] if x)
        items = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
        if self.public_app_url:
            items.append(self.public_app_url.rstrip("/"))
        if not self.is_production:
            items += ["http://localhost:5173", "http://127.0.0.1:5173",
                      "https://localhost:5173", "https://127.0.0.1:5173"]
        return sorted(set(items))

    @property
    def db_url(self) -> str:
        if self.database_url:
            url = self.database_url.strip()
            # Supabase/Render give postgres:// or postgresql:// URLs; use the psycopg 3 driver for both.
            for prefix in ("postgres://", "postgresql://"):
                if url.startswith(prefix):
                    return "postgresql+psycopg://" + url[len(prefix):]
            return url
        return f"sqlite:///{BACKEND_DIR / 'qr_intelliscan.db'}"

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def private_upload_path(self) -> Path:
        p = Path(self.private_upload_dir)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _dir(self, value: str) -> Path:
        p = Path(value)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def monitor_path(self) -> Path:
        return self._dir(self.monitor_dir)

    @property
    def log_path(self) -> Path:
        return self._dir(self.log_dir)

    @property
    def legacy_db(self) -> Path:
        p = Path(self.legacy_db_path)
        return p if p.is_absolute() else BACKEND_DIR / p

    # --- AI resolution (backward compatible with the old single-provider .env) ---
    @property
    def resolved_ai_provider(self) -> str:
        p = self.ai_provider.strip().lower()
        if p:
            return p
        if self.gemini_api_key:
            return "gemini"
        if self.ai_api_key:
            return "openai"
        return "none"

    @property
    def resolved_gemini_key(self) -> str:
        if self.gemini_api_key:
            return self.gemini_api_key.strip()
        return self.ai_api_key.strip() if self.resolved_ai_provider == "gemini" else ""

    @property
    def resolved_gemini_model(self) -> str:
        if self.gemini_model:
            return self.gemini_model.strip()
        if self.resolved_ai_provider == "gemini" and self.ai_model.lower().startswith(("gemini", "gemma")):
            return self.ai_model.strip()
        return DEFAULT_GEMINI_CHAIN[0]

    @property
    def resolved_gemini_models(self) -> list[str]:
        """Primary model first, then the fallbacks (deduplicated, order kept)."""
        # The whole default chain is the fallback list: when AI_MODEL overrides the primary, the default
        # primary (usually the least busy free-tier model) must stay in the chain, not be dropped.
        extra = DEFAULT_GEMINI_CHAIN if self.gemini_fallback_models is None else \
            [m.strip() for m in self.gemini_fallback_models.split(",") if m.strip()]
        out: list[str] = []
        for m in [self.resolved_gemini_model, *extra]:
            m = m.removeprefix("models/")
            if m and m not in out:
                out.append(m)
        return out

    @property
    def resolved_ollama_model(self) -> str:
        if self.ollama_model:
            return self.ollama_model.strip()
        if self.resolved_ai_provider == "ollama" and self.ai_model:
            return self.ai_model.strip()
        return "llama3.2"

    @property
    def resolved_ollama_url(self) -> str:
        if self.ollama_base_url:
            return self.ollama_base_url.rstrip("/")
        if self.resolved_ai_provider == "ollama" and self.ai_base_url:
            return self.ai_base_url.rstrip("/")
        return "http://localhost:11434"

    @property
    def resolved_ai_model(self) -> str:
        p = self.resolved_ai_provider
        if p == "gemini":
            return self.resolved_gemini_model
        if p == "ollama":
            return self.resolved_ollama_model
        if p == "openai":
            return self.ai_model or "gpt-4o-mini"
        return ""

    @property
    def resolved_ai_base_url(self) -> str:
        p = self.resolved_ai_provider
        if p == "ollama":
            return self.resolved_ollama_url
        if p == "openai":
            return (self.ai_base_url or "https://api.openai.com/v1").rstrip("/")
        return ""


def _load_jwt_secret(s: Settings) -> str:
    if s.jwt_secret:
        if s.is_production and len(s.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be at least 32 characters in production.")
        return s.jwt_secret
    if s.is_production:
        raise RuntimeError("JWT_SECRET must be set in production.")
    # Development: persist a random secret locally so tokens survive restarts.
    path = BACKEND_DIR / ".jwt_secret"
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_urlsafe(48)
    path.write_text(value)
    return value


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.jwt_secret = _load_jwt_secret(s)
    return s
