"""Tokens must carry an expiry and a subject, and get no role they weren't given.

Signing alone is not enough: a validly-signed token without ``exp`` never
expires, and one without ``sub`` authenticates nobody in particular. The tokens
here are signed with the test suite's own secret (see conftest.py), so the only
reason for a 401 is the missing claim.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
jwt = pytest.importorskip("jwt")


def _sign(claims: dict) -> str:
    return jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS256")


def _in_an_hour() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=1)


def test_well_formed_token_is_accepted(client):
    """Control: the same signing path with both claims gets through."""
    token = _sign({"sub": "test@kinzoils.com", "role": "admin", "exp": _in_an_hour()})
    resp = client.get("/products", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text


def test_token_without_expiry_is_rejected(client):
    token = _sign({"sub": "test@kinzoils.com", "role": "admin"})
    resp = client.get("/products", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_token_without_subject_is_rejected(client):
    token = _sign({"role": "admin", "exp": _in_an_hour()})
    resp = client.get("/products", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_missing_role_claim_is_not_promoted_to_admin():
    from api.auth import get_current_user
    from fastapi.security import HTTPAuthorizationCredentials

    token = _sign({"sub": "test@kinzoils.com", "exp": _in_an_hour()})
    user = get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    assert user["email"] == "test@kinzoils.com"
    assert user["role"] != "admin"


def test_login_token_still_works(client, auth_headers):
    """The token /auth/token issues carries exp and sub, so it passes."""
    resp = client.get("/products", headers=auth_headers)
    assert resp.status_code == 200, resp.text
