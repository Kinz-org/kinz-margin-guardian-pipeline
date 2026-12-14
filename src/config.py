"""Kinz Margin Guardian Pipeline - shared configuration.

Settings flow through the shared toolkit's ``astk.settings.BaseServiceSettings``
instead of bare ``os.getenv`` calls: values are validated once, secrets are
redacted in ``repr()``, and a bad ``.env`` yields a readable "missing / invalid"
message instead of a traceback. db and alerting already sit on ``astk`` (see
``api/database.py`` and ``src/alert_manager.py``); this brings settings in line.

The module-level constants below (``DATABASE_URL``, ``JWT_SECRET`` ...) are kept as
thin aliases over the ``settings`` object so existing importers keep working
unchanged - they are now validated and env-overridable uniformly.

astk lives in the private ``analytics-service-toolkit`` repo. Production images
install it via a BuildKit secret, but the lightweight CI environment does not
(see ``src/alert_manager.py`` for the established pattern this module follows).
Unlike ``alert_manager``'s helpers, this module's constants are consumed eagerly
at import time by ``src/dag_logic.py``, ``src/margin_engine.py`` and
``dashboard/analysis.py`` - so the fallback below can't just leave names unset,
it has to actually populate them, using the exact bare ``os.getenv`` calls this
module used before the astk migration (same env var names, same defaults).
Every constant resolves to the same value either way; only the validation layer
is skipped in the astk-less case.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CORS_ALLOW_ORIGINS = "http://localhost:8501"

# POST /auth/token guards the single API_USER account, so it gets a limit far
# below the app-wide 120/minute: at 5/minute a guesser gets ~7,200 tries a day
# instead of ~170,000.
DEFAULT_LOGIN_RATE_LIMIT = "5/minute"


def parse_cors_origins(raw: str | None) -> list[str]:
    """Turn the comma-separated ``CORS_ALLOW_ORIGINS`` value into an origin list.

    Blank entries are dropped and so is ``"*"``: the API is served with
    ``allow_credentials=True``, and with a wildcard in the list Starlette echoes
    back whatever origin asks, which lets any website make credentialed calls to
    the API from a visitor's browser. Origins must be listed explicitly. An empty
    result means no cross-origin browser access at all (same-origin and
    server-side callers are unaffected).
    """
    if raw is None:
        raw = DEFAULT_CORS_ALLOW_ORIGINS
    return [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]


try:
    from astk.settings import BaseServiceSettings, load_settings

    class GuardianSettings(BaseServiceSettings):
        """Margin-guardian settings: the shared base plus this service's own fields.

        ``database_url`` is deliberately widened from the base's ``PostgresDsn`` back
        to ``str``: this service runs on Postgres in production but the test suite
        (``tests/conftest.py``) points ``DATABASE_URL`` at a SQLite file, and
        ``astk.db.make_engine`` is SQLite-safe by design. The stricter ``PostgresDsn``
        type would reject that test URL at load time, so ``str`` is the correct type
        for a service that must accept both.
        """

        app_name: str = "margin-guardian"

        # Postgres in prod, SQLite in tests - see class docstring.
        database_url: str | None = (
            "postgresql+psycopg2://kinz_guardian:change_me_in_prod@localhost:5432/margin_guardian"
        )

        # Auth
        jwt_secret: str = "dev-only-change-me-in-production-please"
        jwt_algorithm: str = "HS256"
        jwt_expire_minutes: int = 60

        # Margin defaults (now env-overridable; same values as before)
        default_alert_threshold_pct: float = 40.0
        b2b_discount_factor: float = 0.85  # B2B price = competitor price × 0.85

        # Data retention
        price_retention_days: int = 90

        # Browser origins allowed to call the API (comma-separated; "*" ignored)
        cors_allow_origins: str = DEFAULT_CORS_ALLOW_ORIGINS

        # Attempts per client address on POST /auth/token (slowapi syntax)
        login_rate_limit: str = DEFAULT_LOGIN_RATE_LIMIT

    settings = load_settings(GuardianSettings)

    # -----------------------------------------------------------------------
    # Backward-compatible module constants (thin aliases over ``settings``).
    # Existing imports like ``from src.config import DATABASE_URL`` keep working.
    # -----------------------------------------------------------------------
    DATABASE_URL = settings.database_url

    JWT_SECRET = settings.jwt_secret
    JWT_ALGORITHM = settings.jwt_algorithm
    JWT_EXPIRE_MINUTES = settings.jwt_expire_minutes

    SLACK_WEBHOOK_URL = settings.slack_webhook() or ""

    DEFAULT_ALERT_THRESHOLD_PCT = settings.default_alert_threshold_pct
    B2B_DISCOUNT_FACTOR = settings.b2b_discount_factor

    PRICE_RETENTION_DAYS = settings.price_retention_days

    CORS_ALLOW_ORIGINS = parse_cors_origins(settings.cors_allow_origins)

    LOGIN_RATE_LIMIT = settings.login_rate_limit

except ModuleNotFoundError:  # pragma: no cover - exercised only in the lightweight CI env
    settings = None

    DATABASE_URL = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://kinz_guardian:change_me_in_prod@localhost:5432/margin_guardian",
    )

    JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me-in-production-please")
    JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))

    SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")

    DEFAULT_ALERT_THRESHOLD_PCT = float(os.getenv("DEFAULT_ALERT_THRESHOLD_PCT", "40.0"))
    B2B_DISCOUNT_FACTOR = float(os.getenv("B2B_DISCOUNT_FACTOR", "0.85"))

    PRICE_RETENTION_DAYS = int(os.getenv("PRICE_RETENTION_DAYS", "90"))

    CORS_ALLOW_ORIGINS = parse_cors_origins(os.getenv("CORS_ALLOW_ORIGINS"))

    LOGIN_RATE_LIMIT = os.getenv("LOGIN_RATE_LIMIT", DEFAULT_LOGIN_RATE_LIMIT)
