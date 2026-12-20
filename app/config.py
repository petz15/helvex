"""Application settings (Pydantic Settings, read from env / .env), with strict validation in prod and staging."""

import secrets
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    api_request_logging_enabled: bool = True
    # Coarse per-user/org authenticated request rate limiting (anti-scraping).
    api_rate_limit_enabled: bool = True
    # Self-service password→JWT endpoint (POST /auth/token). Disabled by default:
    # it mints a portable bearer token any user could script the API with. The
    # frontend uses cookies only; re-enable when the sanctioned API-key lane exists.
    enable_password_token_endpoint: bool = False

    # PostgreSQL — set individual fields OR override with a full DATABASE_URL
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "zefix"
    postgres_password: str = "password"
    postgres_db: str = "zefix_analyzer"
    # Set this to bypass the individual fields above (optional)
    database_url: str = ""

    zefix_api_base_url: str = "https://www.zefix.admin.ch/ZefixPublicREST/api/v1"
    zefix_api_username: str = ""
    zefix_api_password: str = ""

    google_search_enabled: bool = True
    serper_api_key: str = ""
    scrapingdog_api_key: str = ""

    # Global URL exclusion: comma-separated keywords (case-insensitive) that, if present
    # anywhere in a candidate URL, force it to be excluded from scoring.
    # This is a simple substring match list (NOT a regex).
    google_url_exclude_keywords: str = ""

    # LLM API Keys (all optional — superadmin can configure via /admin/api-keys)
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    deepseek_api_key: str = ""
    groq_api_key: str = ""

    # Background worker
    # Set DISABLE_JOB_WORKER=true to prevent starting the in-process job worker thread.
    disable_job_worker: bool = False

    # SMTP — for email verification and transactional emails
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""          # e.g. "Helvex <noreply@helvex.dicy.ch>"
    app_base_url: str = "https://helvex.dicy.ch"   # used in email links

    # Invoice / receipt issuer details — shown on the HTML invoice at
    # GET /billing/payments/{id}/invoice. Overridable via env so the legal entity
    # isn't hardcoded in the template.
    invoice_brand_name: str = "Helvex"
    invoice_company_name: str = "Balogh Consulting"
    invoice_company_address: str = "Dorfstrasse 43, 3073 Gümligen, Switzerland"
    invoice_vat_id: str = "CHE-457.771.278 MWST"
    invoice_support_email: str = "support@helvex.dicy.ch"

    # S3 — for async CSV export file storage (Hetzner Object Storage, same region as DB backups)
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_endpoint_url: str = ""          # e.g. "https://nbg1.your-objectstorage.com"
    s3_bucket_exports: str = ""        # "helvex-exports"
    s3_bucket_models: str = ""         # bucket for ML model artifacts (embeddings, vectorizers)
    s3_bucket_crawl: str = ""          # bucket for raw crawled HTML pages

    # OAuth — Google and LinkedIn sign-in
    # In dev: set APP_BASE_URL=http://localhost:3000 and register
    # http://localhost:3000/api/v1/auth/google/callback (and linkedin) as dev redirect URIs.
    google_client_id: str = ""
    google_client_secret: str = ""
    linkedin_client_id: str = ""
    linkedin_client_secret: str = ""

    # Payments
    # worldline
    payment_provider_mode: str = "worldline"

    # Worldline
    worldline_api_base_url: str = "https://payment.preprod.direct.worldline-solutions.com"
    worldline_spec_version: str = "1.51"
    worldline_customer_id: str = ""
    worldline_terminal_id: str = ""
    worldline_api_username: str = ""
    worldline_api_password: str = ""
    # Debug toggle: emit raw Saferpay JSON request/response payloads to app logs.
    worldline_raw_api_logging_enabled: bool = False
    # Optional URL to a CSS file loaded inside the Saferpay iframe for custom styling.
    worldline_css_url: str = ""
    # Payment Page interface: hosted page that offers alternative payment methods
    # (TWINT, PayPal, Apple/Google Pay, ...) which the Transaction interface cannot show.
    # When enabled, fresh payments (no saved alias being charged) route through the
    # Payment Page; saved-alias one-click charges stay on the Transaction interface.
    worldline_payment_page_enabled: bool = False
    # Optional override: comma-separated allowlist restricting which methods appear on the
    # Payment Page (e.g. "VISA,MASTERCARD,TWINT,PAYPAL"). Default (unset) = show ALL methods
    # activated on the terminal. Valid values per Saferpay: VISA, MASTERCARD, AMEX, TWINT,
    # PAYPAL, KLARNA, POSTFINANCEPAY, DIRECTDEBIT, ...
    worldline_payment_methods: str = ""
    # Optional override: comma-separated wallet allowlist. Default (unset) = ALL wallets
    # (APPLEPAY, GOOGLEPAY, CLICKTOPAY) are offered.
    worldline_wallets: str = ""


    # Security — dev gets an ephemeral random key if unset; production must set a strong key.
    secret_key: str = Field(default_factory=lambda: secrets.token_hex(32))

    @model_validator(mode="after")
    def _validate_prod_security(self) -> "Settings":
        env = self.app_env.lower().strip()
        is_prod_like = env in {"prod", "production", "staging"}
        if not is_prod_like:
            return self

        weak_db_passwords = {"", "password", "changeme", "your_password_here"}
        if self.database_url.strip():
            parsed = urlparse(self.database_url)
            scheme = (parsed.scheme or "").lower()
            if not scheme.startswith("postgres"):
                raise ValueError("DATABASE_URL must be a postgres/postgresql URL in production-like environment")

            db_password = (parsed.password or "").strip().lower()
            if db_password in weak_db_passwords:
                raise ValueError("Unsafe DATABASE_URL password for production-like environment")
        else:
            if self.postgres_password.strip().lower() in weak_db_passwords:
                raise ValueError("Unsafe POSTGRES_PASSWORD for production-like environment")

        if len(self.secret_key.strip()) < 32:
            raise ValueError("SECRET_KEY must be set and at least 32 characters in production-like environment")

        if not self.smtp_host.strip() or not self.smtp_from.strip():
            raise ValueError("SMTP_HOST and SMTP_FROM must be set in production-like environment")

        if not self.app_base_url.strip():
            raise ValueError("APP_BASE_URL must be set in production-like environment")

        return self


settings = Settings()
