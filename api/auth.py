"""JWT authentication for the FastAPI backend."""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from src.config import JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRE_MINUTES

security = HTTPBearer()

# Demo credentials (in production, use a proper user store)
API_USER = os.getenv("API_USER", "admin@kinzoils.com")
API_PASSWORD = os.getenv("API_PASSWORD", "change_me_in_prod")

# Values shipped in this repo (src/config.py, docker-compose.yml, .env.example).
# Anyone who has read the repo knows them, so a deployment still using one is
# open: the password logs anyone in, the secret lets anyone forge an admin JWT.
KNOWN_DEFAULT_JWT_SECRETS = frozenset({"dev-only-change-me-in-production-please"})
KNOWN_DEFAULT_PASSWORDS = frozenset({"", "change_me_in_prod"})


def insecure_defaults_allowed() -> bool:
    """True only when ALLOW_INSECURE_DEFAULTS is explicitly set (local dev)."""
    return os.getenv("ALLOW_INSECURE_DEFAULTS", "").strip().lower() in {"1", "true", "yes"}


def insecure_default_problems() -> list[str]:
    """Names of the auth settings still at a value published in this repo."""
    problems = []
    if JWT_SECRET in KNOWN_DEFAULT_JWT_SECRETS:
        problems.append("JWT_SECRET")
    if API_PASSWORD in KNOWN_DEFAULT_PASSWORDS:
        problems.append("API_PASSWORD")
    return problems


def ensure_secure_auth_config() -> None:
    """Refuse auth (503) while JWT_SECRET or API_PASSWORD is a shipped default.

    Set both env vars to real values, or ALLOW_INSECURE_DEFAULTS=1 for local dev.
    """
    problems = insecure_default_problems()
    if problems and not insecure_defaults_allowed():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Authentication disabled: {', '.join(problems)} still set to the "
                "default published in this repository. Set a real value "
                "(or ALLOW_INSECURE_DEFAULTS=1 for local development)."
            ),
        )


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=JWT_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> dict:
    """Verify a JWT token and return its claims."""
    ensure_secure_auth_config()
    try:
        # A signed token without exp would never expire, and one without sub
        # identifies nobody; PyJWT only checks exp when it is present.
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
        ) from None
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        ) from None


def authenticate_user(email: str, password: str) -> bool:
    """Check credentials against env vars (demo mode).

    Raises 503 while the configured secret or password is a shipped default.
    Comparisons are constant-time so response timing doesn't leak the password.
    """
    ensure_secure_auth_config()
    user_ok = hmac.compare_digest(email.encode(), API_USER.encode())
    password_ok = hmac.compare_digest(password.encode(), API_PASSWORD.encode())
    return user_ok and password_ok


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """FastAPI dependency: verify JWT and return user info."""
    payload = verify_token(credentials.credentials)
    # No default role: a token that was not issued with one gets none, never admin.
    return {"email": payload["sub"], "role": payload.get("role")}
