"""The API must not accept the credentials published in this repository.

``src/config.py`` ships ``JWT_SECRET=dev-only-change-me-in-production-please`` and
``api/auth.py`` ships ``API_PASSWORD=change_me_in_prod``. A deployment that forgets
either env var must refuse to authenticate (503) rather than let anyone who read
the repo log in or forge an admin token. ``ALLOW_INSECURE_DEFAULTS=1`` is the
explicit opt-in for local development.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
jwt = pytest.importorskip("jwt")

SHIPPED_SECRET = "dev-only-change-me-in-production-please"
SHIPPED_PASSWORD = "change_me_in_prod"


@pytest.fixture(autouse=True)
def _no_dev_flag(monkeypatch):
    monkeypatch.delenv("ALLOW_INSECURE_DEFAULTS", raising=False)


def test_login_refused_with_shipped_password(client):
    with patch("api.auth.API_PASSWORD", SHIPPED_PASSWORD):
        resp = client.post(
            "/auth/token",
            json={"email": "test@kinzoils.com", "password": SHIPPED_PASSWORD},
        )
    assert resp.status_code == 503
    assert "API_PASSWORD" in resp.json()["detail"]


def test_login_refused_with_shipped_jwt_secret(client):
    with patch("api.auth.JWT_SECRET", SHIPPED_SECRET):
        resp = client.post(
            "/auth/token",
            json={"email": "test@kinzoils.com", "password": "testpass"},
        )
    assert resp.status_code == 503
    assert "JWT_SECRET" in resp.json()["detail"]


def test_token_forged_with_shipped_secret_is_rejected(client):
    forged = jwt.encode({"sub": "attacker@example.com", "role": "admin"}, SHIPPED_SECRET,
                        algorithm="HS256")
    with patch("api.auth.JWT_SECRET", SHIPPED_SECRET):
        resp = client.get("/products", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 503


def test_dev_flag_allows_shipped_defaults(client, monkeypatch):
    monkeypatch.setenv("ALLOW_INSECURE_DEFAULTS", "1")
    with patch("api.auth.API_PASSWORD", SHIPPED_PASSWORD), \
            patch("api.auth.JWT_SECRET", SHIPPED_SECRET):
        resp = client.post(
            "/auth/token",
            json={"email": "test@kinzoils.com", "password": SHIPPED_PASSWORD},
        )
    assert resp.status_code == 200


def test_empty_password_is_refused(client):
    with patch("api.auth.API_PASSWORD", ""):
        resp = client.post("/auth/token", json={"email": "test@kinzoils.com", "password": ""})
    assert resp.status_code == 503


def test_password_compared_in_constant_time():
    import api.auth as auth

    with patch.object(auth.hmac, "compare_digest", wraps=auth.hmac.compare_digest) as cd:
        assert auth.authenticate_user("test@kinzoils.com", "testpass") is True
        assert auth.authenticate_user("test@kinzoils.com", "wrong") is False
    assert cd.call_count >= 2
