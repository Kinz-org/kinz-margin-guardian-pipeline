"""``POST /auth/token`` has its own tight rate limit against password guessing.

Regression test: ``login()`` had no ``@limiter.limit``, so it only shared the
app-wide ``120/minute`` default and one address could try ~170,000 passwords a
day against the single ``API_USER`` account. The limit now comes from
``LOGIN_RATE_LIMIT`` (default ``5/minute``). The ``client`` fixture resets the
limiter before each test, so counts never leak between tests.
"""
from __future__ import annotations

BAD_LOGIN = {"email": "test@kinzoils.com", "password": "wrong-password"}
GOOD_LOGIN = {"email": "test@kinzoils.com", "password": "testpass"}


def _limit_count() -> int:
    from src.config import LOGIN_RATE_LIMIT

    return int(LOGIN_RATE_LIMIT.split("/")[0])


def test_default_login_limit_is_tight():
    from src.config import LOGIN_RATE_LIMIT

    assert LOGIN_RATE_LIMIT == "5/minute"


def test_bad_logins_beyond_limit_get_429(client):
    for _ in range(_limit_count()):
        assert client.post("/auth/token", json=BAD_LOGIN).status_code == 401
    resp = client.post("/auth/token", json=BAD_LOGIN)
    assert resp.status_code == 429


def test_correct_password_is_also_refused_once_limited(client):
    # Otherwise a guesser would learn the password by the one 200 among 429s.
    for _ in range(_limit_count()):
        client.post("/auth/token", json=BAD_LOGIN)
    assert client.post("/auth/token", json=GOOD_LOGIN).status_code == 429


def test_logins_within_limit_succeed(client):
    for _ in range(_limit_count()):
        assert client.post("/auth/token", json=GOOD_LOGIN).status_code == 200


def test_login_limit_does_not_block_other_routes(client):
    for _ in range(_limit_count() + 1):
        client.post("/auth/token", json=BAD_LOGIN)
    assert client.get("/").status_code == 200
