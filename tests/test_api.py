"""API route tests for the Kinz Margin Guardian backend.

Tests every route in api/routes/ + api/main.py using FastAPI's TestClient
against an isolated SQLite test database. Auth is exercised end-to-end:
requests without a valid JWT get 403.

Note: these tests need fastapi, httpx, and PyJWT installed. CI currently
installs only pandas/numpy/pytest/pydantic/SQLAlchemy - if fastapi is not
available, the entire file skips gracefully rather than failing collection.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

# Skip the entire module if fastapi isn't installed (CI lightweight install)
fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
jwt = pytest.importorskip("jwt")


# ─── Health + root ──────────────────────────────────────────────────

class TestHealthAndRoot:
    def test_root_returns_api_info(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Kinz Margin Guardian API"
        assert "version" in data

    def test_health_returns_ok_when_db_reachable(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "database": "ok"}

    def test_health_returns_503_when_db_unreachable(self, client):
        # /health actually probes the DB; simulate it being down.
        with patch("api.main.healthcheck", return_value=False):
            resp = client.get("/health")
        assert resp.status_code == 503
        assert resp.json() == {"status": "degraded", "database": "unreachable"}


# ─── Auth ───────────────────────────────────────────────────────────

class TestAuth:
    def test_login_with_valid_credentials(self, client):
        resp = client.post("/auth/token", json={
            "email": "test@kinzoils.com",
            "password": "testpass",
        })
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    def test_login_token_lifetime_follows_jwt_expire_minutes(self, client):
        from datetime import datetime, timezone

        with patch("api.auth.JWT_EXPIRE_MINUTES", 5):
            resp = client.post("/auth/token", json={
                "email": "test@kinzoils.com",
                "password": "testpass",
            })
        claims = jwt.decode(
            resp.json()["access_token"], options={"verify_signature": False}
        )
        remaining = claims["exp"] - datetime.now(timezone.utc).timestamp()
        assert 4 * 60 < remaining <= 5 * 60

    def test_login_with_invalid_credentials(self, client):
        resp = client.post("/auth/token", json={
            "email": "test@kinzoils.com",
            "password": "wrong",
        })
        assert resp.status_code == 401

    def test_protected_route_without_token_returns_401(self, client):
        """Without a Bearer token, FastAPI's HTTPBearer returns 401."""
        resp = client.get("/products")
        assert resp.status_code in (401, 403)  # 401 in newer FastAPI, 403 in older

    def test_protected_route_with_valid_token_succeeds(self, client, auth_headers):
        resp = client.get("/products", headers=auth_headers)
        assert resp.status_code == 200


# ─── Products ───────────────────────────────────────────────────────

class TestProducts:
    def test_list_products_empty(self, client, auth_headers):
        resp = client.get("/products", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_create_product(self, client, auth_headers, db_session):
        resp = client.post("/products", json={
            "name": "Test Product",
            "category": "cosmetics",
            "cogs_tnd": 10.0,
            "b2c_price_tnd": 20.0,
            "b2b_price_tnd": 15.0,
            "alert_threshold_pct": 35.0,
        }, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Test Product"
        assert data["cogs_tnd"] == 10.0
        assert data["active"] is True
        assert "id" in data

    def test_create_product_default_threshold_follows_setting(
        self, client, auth_headers, db_session, monkeypatch
    ):
        # Without an explicit threshold the API must store DEFAULT_ALERT_THRESHOLD_PCT,
        # the value margin_engine uses, not a second hard-coded 40.
        import src.config

        monkeypatch.setattr(src.config, "DEFAULT_ALERT_THRESHOLD_PCT", 25.0)
        resp = client.post("/products", json={
            "name": "Default Threshold Product",
            "cogs_tnd": 10.0,
            "b2c_price_tnd": 20.0,
        }, headers=auth_headers)
        assert resp.status_code == 201
        assert resp.json()["alert_threshold_pct"] == 25.0

    def test_create_product_explicit_threshold_wins_over_setting(
        self, client, auth_headers, db_session, monkeypatch
    ):
        import src.config

        monkeypatch.setattr(src.config, "DEFAULT_ALERT_THRESHOLD_PCT", 25.0)
        resp = client.post("/products", json={
            "name": "Explicit Threshold Product",
            "cogs_tnd": 10.0,
            "b2c_price_tnd": 20.0,
            "alert_threshold_pct": 55.0,
        }, headers=auth_headers)
        assert resp.status_code == 201
        assert resp.json()["alert_threshold_pct"] == 55.0

    def test_list_products_after_create(self, client, auth_headers):
        client.post("/products", json={
            "name": "Product A",
            "cogs_tnd": 5.0,
        }, headers=auth_headers)
        resp = client.get("/products", headers=auth_headers)
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_update_product_name(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Old Name",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={"name": "New Name"}, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["name"] == "New Name"

    def test_update_product_cogs(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Test",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={"cogs_tnd": 15.0}, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["cogs_tnd"] == 15.0

    def test_update_product_empty_name_returns_422(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Keeps Its Name",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={"name": ""}, headers=auth_headers)
        assert resp.status_code == 422
        listed = client.get("/products", headers=auth_headers).json()
        assert [p["name"] for p in listed if p["id"] == pid] == ["Keeps Its Name"]

    def test_update_product_overlong_name_returns_422(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Short",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={"name": "x" * 256}, headers=auth_headers)
        assert resp.status_code == 422

    def test_update_product_explicit_null_clears_nullable_fields(self, client, auth_headers):
        """An explicit null on a nullable column is written, not silently dropped."""
        create = client.post("/products", json={
            "name": "Has Prices",
            "category": "Huiles",
            "cogs_tnd": 10.0,
            "b2b_price_tnd": 18.0,
            "b2c_price_tnd": 25.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={
            "name": "Renamed",
            "b2b_price_tnd": None,
            "category": None,
        }, headers=auth_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["name"] == "Renamed"
        assert body["b2b_price_tnd"] is None
        assert body["category"] is None
        # Omitted fields are left alone.
        assert body["b2c_price_tnd"] == 25.0
        listed = [p for p in client.get("/products", headers=auth_headers).json() if p["id"] == pid]
        assert listed[0]["b2b_price_tnd"] is None
        assert listed[0]["category"] is None

    @pytest.mark.parametrize("field", ["name", "cogs_tnd", "alert_threshold_pct", "active"])
    def test_update_product_null_on_required_field_returns_422(self, client, auth_headers, field):
        """null on a NOT NULL / required field is refused, not silently ignored."""
        create = client.post("/products", json={
            "name": "Keeps Values",
            "cogs_tnd": 10.0,
            "b2b_price_tnd": 18.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        before = create.json()
        resp = client.put(f"/products/{pid}", json={field: None, "b2b_price_tnd": 20.0},
                          headers=auth_headers)
        assert resp.status_code == 422
        listed = [p for p in client.get("/products", headers=auth_headers).json() if p["id"] == pid]
        assert listed[0][field] == before[field]
        assert listed[0]["b2b_price_tnd"] == 18.0

    def test_update_nonexistent_product_returns_404(self, client, auth_headers):
        resp = client.put("/products/99999", json={"name": "Ghost"}, headers=auth_headers)
        assert resp.status_code == 404

    def test_update_with_no_fields_returns_400(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Test",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/products/{pid}", json={}, headers=auth_headers)
        assert resp.status_code == 400

    def test_deactivate_product(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "To Delete",
            "cogs_tnd": 10.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.delete(f"/products/{pid}", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == "deactivated"

    def test_deactivate_nonexistent_product_returns_404(self, client, auth_headers):
        resp = client.delete("/products/99999", headers=auth_headers)
        assert resp.status_code == 404

    def test_deactivate_already_inactive_product_still_succeeds(self, client, auth_headers):
        """Deactivating twice is idempotent: the row exists, so no 404."""
        pid = client.post("/products", json={
            "name": "Twice", "cogs_tnd": 10.0,
        }, headers=auth_headers).json()["id"]
        assert client.delete(f"/products/{pid}", headers=auth_headers).status_code == 200
        assert client.delete(f"/products/{pid}", headers=auth_headers).status_code == 200

    def test_get_latest_margins_empty(self, client, auth_headers):
        resp = client.get("/products/margins/latest", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_latest_margins_with_data(self, client, auth_headers, db_session):
        """Test that /margins/latest returns data when margin_history has rows."""
        from sqlalchemy import text
        # Create a product + margin history row
        product_id = db_session.execute(text(
            "INSERT INTO products (name, cogs_tnd, active) VALUES (:name, :cogs, 1)"
        ), {"name": "Margin Test", "cogs": 10.0}).lastrowid
        db_session.execute(text(
            "INSERT INTO margin_history (product_id, calc_date, b2c_margin_pct, b2b_margin_pct, "
            "b2c_price_tnd, b2b_price_tnd, cogs_tnd) VALUES "
            "(:pid, '2026-01-01', 50.0, 40.0, 20.0, 15.0, 10.0)"
        ), {"pid": product_id})
        db_session.commit()
        resp = client.get("/products/margins/latest", headers=auth_headers)
        # Used to accept 500: the unaliased CAST(mh.calc_date AS TEXT) is
        # named "CAST(mh.calc_date AS TEXT)" by SQLite, so MarginResponse
        # validation failed with "calc_date: Field required".
        assert resp.status_code == 200, resp.text
        assert resp.json() == [{
            "product_id": product_id,
            "product_name": "Margin Test",
            "calc_date": "2026-01-01",
            "b2c_margin_pct": 50.0,
            "b2b_margin_pct": 40.0,
            "b2c_price_tnd": 20.0,
            "b2b_price_tnd": 15.0,
            "cogs_tnd": 10.0,
        }]


    def test_get_latest_margins_uses_each_products_own_latest_date(
        self, client, auth_headers, db_session
    ):
        """A product not priced on the newest date still appears, with its latest row.

        Used to filter on one global MAX(calc_date), so product B (last priced
        2026-01-01) vanished once product A had a 2026-01-02 row.
        """
        from sqlalchemy import text
        pid_a = db_session.execute(text(
            "INSERT INTO products (name, cogs_tnd, active) VALUES ('A', 10.0, 1)"
        )).lastrowid
        pid_b = db_session.execute(text(
            "INSERT INTO products (name, cogs_tnd, active) VALUES ('B', 8.0, 1)"
        )).lastrowid
        insert = text(
            "INSERT INTO margin_history (product_id, calc_date, b2c_margin_pct, b2b_margin_pct, "
            "b2c_price_tnd, b2b_price_tnd, cogs_tnd) VALUES "
            "(:pid, :d, :c, :b, :cp, :bp, :cogs)"
        )
        db_session.execute(insert, {"pid": pid_a, "d": "2026-01-01", "c": 50.0, "b": 40.0,
                                    "cp": 20.0, "bp": 16.667, "cogs": 10.0})
        db_session.execute(insert, {"pid": pid_a, "d": "2026-01-02", "c": 60.0, "b": 50.0,
                                    "cp": 25.0, "bp": 20.0, "cogs": 10.0})
        db_session.execute(insert, {"pid": pid_b, "d": "2026-01-01", "c": 20.0, "b": 10.0,
                                    "cp": 10.0, "bp": 8.889, "cogs": 8.0})
        db_session.commit()
        resp = client.get("/products/margins/latest", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        # Ordered by b2c_margin_pct ascending: B (20%) before A (60%).
        assert resp.json() == [
            {"product_id": pid_b, "product_name": "B", "calc_date": "2026-01-01",
             "b2c_margin_pct": 20.0, "b2b_margin_pct": 10.0,
             "b2c_price_tnd": 10.0, "b2b_price_tnd": 8.889, "cogs_tnd": 8.0},
            {"product_id": pid_a, "product_name": "A", "calc_date": "2026-01-02",
             "b2c_margin_pct": 60.0, "b2b_margin_pct": 50.0,
             "b2c_price_tnd": 25.0, "b2b_price_tnd": 20.0, "cogs_tnd": 10.0},
        ]

# ─── Thresholds ─────────────────────────────────────────────────────

class TestThresholds:
    def test_list_thresholds_empty(self, client, auth_headers):
        resp = client.get("/thresholds", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_thresholds_with_active_product(self, client, auth_headers):
        client.post("/products", json={
            "name": "Threshold Test",
            "cogs_tnd": 10.0,
            "alert_threshold_pct": 30.0,
        }, headers=auth_headers)
        resp = client.get("/thresholds", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["name"] == "Threshold Test"
        assert data[0]["alert_threshold_pct"] == 30.0

    def test_update_threshold(self, client, auth_headers):
        create = client.post("/products", json={
            "name": "Threshold Update",
            "cogs_tnd": 10.0,
            "alert_threshold_pct": 40.0,
        }, headers=auth_headers)
        pid = create.json()["id"]
        resp = client.put(f"/thresholds/{pid}", json={"alert_threshold_pct": 25.0}, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["threshold_pct"] == 25.0

    def test_update_threshold_moves_updated_at(self, client, auth_headers, db_session):
        """PUT /thresholds changes the product, so it must bump updated_at like PUT /products."""
        from sqlalchemy import text

        pid = client.post("/products", json={
            "name": "Threshold Timestamp", "cogs_tnd": 10.0, "alert_threshold_pct": 40.0,
        }, headers=auth_headers).json()["id"]
        db_session.execute(
            text("UPDATE products SET updated_at = '2020-01-01 00:00:00' WHERE id = :pid"),
            {"pid": pid},
        )
        db_session.commit()

        resp = client.put(f"/thresholds/{pid}", json={"alert_threshold_pct": 25.0}, headers=auth_headers)
        assert resp.status_code == 200

        products = {p["id"]: p for p in client.get("/products", headers=auth_headers).json()}
        updated_at = products[pid]["updated_at"]
        assert updated_at is not None
        assert not str(updated_at).startswith("2020-01-01"), updated_at
        assert products[pid]["alert_threshold_pct"] == 25.0

    def test_update_threshold_nonexistent_product_returns_404(self, client, auth_headers):
        resp = client.put("/thresholds/99999", json={"alert_threshold_pct": 25.0}, headers=auth_headers)
        assert resp.status_code == 404

    def test_update_threshold_to_same_value_still_succeeds(self, client, auth_headers):
        """An unchanged value still matches the row, so it must not 404."""
        pid = client.post("/products", json={
            "name": "Same Threshold", "cogs_tnd": 10.0, "alert_threshold_pct": 30.0,
        }, headers=auth_headers).json()["id"]
        resp = client.put(f"/thresholds/{pid}", json={"alert_threshold_pct": 30.0}, headers=auth_headers)
        assert resp.status_code == 200


# ─── Alerts ─────────────────────────────────────────────────────────

class TestAlerts:
    def test_list_alerts_empty(self, client, auth_headers):
        resp = client.get("/alerts", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_alerts_with_data(self, client, auth_headers, db_session):
        from sqlalchemy import text
        db_session.execute(text(
            "INSERT INTO products (name, cogs_tnd, active) VALUES ('Alert Test', 10.0, 1)"
        ))
        db_session.execute(text(
            "INSERT INTO alerts (product_id, alert_type, margin_pct, threshold_pct, message, notified) "
            "VALUES (1, 'B2C_LOW', 25.0, 40.0, 'Margin below threshold', 0)"
        ))
        db_session.commit()
        resp = client.get("/alerts", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["alert_type"] == "B2C_LOW"
        assert data[0]["message"] == "Margin below threshold"

    def test_alert_limit_query_param(self, client, auth_headers, db_session):
        from sqlalchemy import text
        db_session.execute(text(
            "INSERT INTO products (name, cogs_tnd, active) VALUES ('Limit Test', 10.0, 1)"
        ))
        for i in range(5):
            db_session.execute(text(
                "INSERT INTO alerts (product_id, alert_type, margin_pct, threshold_pct, message, notified) "
                "VALUES (1, 'B2C_LOW', 25.0, 40.0, :msg, 0)"
            ), {"msg": f"Alert {i}"})
        db_session.commit()
        resp = client.get("/alerts?limit=3", headers=auth_headers)
        assert resp.status_code == 200
        assert len(resp.json()) == 3
