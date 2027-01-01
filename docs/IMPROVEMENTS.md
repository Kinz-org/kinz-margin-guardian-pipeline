# Improvements

The repo's improvement list, worked top-down by the `kinz-polish` loop. Each open
item says what is wrong, why it matters, and how to check the fix. Only things
found in the code are listed.

- [x] **API tests never ran in CI (all 23 skipped as "fastapi not installed").** (done 2026-10-12)
  `api/database.py` and `api/main.py` hard-imported `astk.db` (the private toolkit,
  not installed in CI). The `client` fixture in `tests/conftest.py` caught the
  resulting `ImportError` and skipped every test in `tests/test_api.py` with a
  message blaming fastapi, which CI does install. Fixed: `api/database.py` now falls
  back to SQLAlchemy-only `make_engine`/`healthcheck` (same behaviour: cached per
  URL, `pool_pre_ping`, SQLite-safe; `SELECT 1` probe that never raises) and
  `api/main.py` takes `healthcheck` from there. The fixture now skips only when
  fastapi/httpx/PyJWT/slowapi are really missing. Check: `pytest -rs` shows 0
  skips in `tests/test_api.py`; `tests/test_api_without_astk.py` imports the app
  with astk blocked.

- [x] **`POST /auth/token` ignores `JWT_EXPIRE_MINUTES`.** (done 2026-10-17)
  `api/main.py`'s `login()` passes `expires_delta=timedelta(minutes=60)` to
  `create_access_token`, so the token lifetime is always 60 minutes. The setting
  is defined in `src/config.py`, documented in `.env.example`, and used as the
  default in `api/auth.py`, but the only caller overrides it. Changing it in
  `.env` has no effect. Fix: drop the explicit `expires_delta` (or pass
  `JWT_EXPIRE_MINUTES`). Check: a test that sets a different expiry and decodes
  the `exp` claim of a token from `/auth/token`.

- [x] **CORS allows any origin with credentials.** (done 2026-11-06)
  `api/main.py` configures `CORSMiddleware(allow_origins=["http://localhost:8501", "*"],
  allow_credentials=True)`. With `"*"` present the localhost entry is meaningless,
  and Starlette echoes back any requesting origin when credentials are allowed, so
  any website can make credentialed calls to the API from a visitor's browser.
  Fix: read allowed origins from config (defaulting to the dashboard URL) and drop
  `"*"`. Check: a TestClient preflight from an unlisted origin gets no
  `access-control-allow-origin` header.
  Fixed: `api/main.py` now takes `allow_origins` from `src.config.CORS_ALLOW_ORIGINS`
  (comma-separated `CORS_ALLOW_ORIGINS` env var, default `http://localhost:8501`,
  `"*"` always dropped by `parse_cors_origins`), documented in `.env.example`.
  Covered by `tests/test_cors.py`.

- [x] **Three margin/retention settings are undocumented in `.env.example`.** (done 2026-11-11)
  `src/config.py` reads `DEFAULT_ALERT_THRESHOLD_PCT` (40.0), `B2B_DISCOUNT_FACTOR`
  (0.85) and `PRICE_RETENTION_DAYS` (90) from the environment in both the astk and
  the fallback branch, but `.env.example` stops at the JWT, Slack, API and Airflow
  variables. These are the main business knobs of the pipeline. Check: every
  `os.getenv` name in `src/config.py` appears in `.env.example` (a small test can
  enforce it). Fixed: a "Margin rules & retention" section in `.env.example`;
  `tests/test_env_example.py` fails if a setting read in `src/config.py` is missing.

- [x] **No `.github/dependabot.yml`.** (done 2026-11-18)
  `.github/` holds only `ISSUE_TEMPLATE/` and `workflows/ci.yml`, so dependency
  updates are never surfaced. The requirements files use `>=` with no pins, so a
  breaking release lands silently on the next install. Check: the file exists and
  covers `pip` (the four `requirements*.txt`) and `github-actions`.
  Fixed: weekly `pip` and `github-actions` updates, minor/patch bumps grouped into
  one PR per ecosystem. `tests/test_dependabot_config.py` fails if a
  `requirements*.txt` directory is not covered.

- [x] **`PUT /thresholds/{id}` and `DELETE /products/{id}` report success for a product that does not exist.** (done 2026-11-20)
  `api/routes/thresholds.py::update_threshold` and `api/routes/products.py::deactivate_product`
  run their `UPDATE` and return `{"status": "updated"|"deactivated", ...}` with 200
  without checking that any row matched, so a typo'd id silently "succeeds" and the
  caller believes a margin threshold was changed when nothing was. `PUT /products/{id}`
  already returns 404 in that case. Fix: check the result's `rowcount` and raise 404
  when it is 0. Check: a test that calls both routes on an unknown id and expects 404.
  Fixed: both routes check `rowcount` (rows matched, so re-sending the same value or
  deactivating twice still returns 200), roll back and raise 404 when it is 0.
  Covered by four tests in `tests/test_api.py` (unknown id -> 404, same-value /
  repeat deactivation -> 200).

- [x] **Products created through the API ignore `DEFAULT_ALERT_THRESHOLD_PCT`.** (done 2026-12-04)
  `api/models.py::ProductBase.alert_threshold_pct` defaults to a literal `40.0`, so a
  `POST /products` without an explicit threshold always stores 40 even when
  `DEFAULT_ALERT_THRESHOLD_PCT` is set otherwise in `.env`; `src/margin_engine.py`
  does honour the setting, so the two disagree. Fix: default the field to
  `src.config.DEFAULT_ALERT_THRESHOLD_PCT`. Check: a test that patches the setting
  (or reloads the model) and posts a product without a threshold.
  Fixed: `ProductBase.alert_threshold_pct` uses a `default_factory` that reads
  `src.config.DEFAULT_ALERT_THRESHOLD_PCT` at validation time. Two tests in
  `tests/test_api.py` patch the setting and check the stored value (default and
  explicit override).

- [x] **`GET /products/margins/latest` returns 500 on SQLite whenever there is data, and its test accepts that.** (done 2026-11-26)
  `api/routes/products.py::get_latest_margins` selects `CAST(mh.calc_date AS TEXT)`
  with no alias. PostgreSQL happens to name that column `calc_date`, but SQLite names
  it `CAST(mh.calc_date AS TEXT)`, so `MarginResponse` validation fails with
  "calc_date: Field required" and the route answers 500 (verified with the test
  SQLite DB). `tests/test_api.py::test_get_latest_margins_with_data` asserts
  `status_code in (200, 500)`, so the only test of the dashboard's main margin view
  cannot fail. Fix: alias the column `AS calc_date`. Check: tighten that test to
  expect 200 and assert `calc_date == "2026-01-01"` and the margin values.
  Fixed: the column is aliased `AS calc_date`. The test now expects 200 and the
  exact row; it also takes the product id from the insert instead of assuming
  `1`, which was never true once earlier tests had used the `products` sequence.

- [x] **The API starts with publicly known credentials when the env vars are unset.** (done 2026-12-07)
  `src/config.py` defaults `JWT_SECRET` to `dev-only-change-me-in-production-please`
  (both branches), `api/auth.py` defaults `API_PASSWORD` to `change_me_in_prod`, and
  `docker-compose.yml` repeats both as `${VAR:-default}` fallbacks. A deployment that
  forgets either variable boots normally, and anyone who has read this repo can log in
  or forge an admin JWT signed with the default secret. `authenticate_user` also
  compares the password with `==` rather than `hmac.compare_digest`. Fix: refuse to
  start (or refuse `/auth/token` and all token checks) when the secret or password
  is still the shipped default, unless an explicit dev/test flag is set; use
  `hmac.compare_digest`. Check: a test that imports the app with the defaults and no
  dev flag and expects the startup/login failure.
  Fixed: `api/auth.py` answers 503 on `/auth/token` and on every token check while
  `JWT_SECRET` or `API_PASSWORD` is still a value published in this repo (or the
  password is empty), unless `ALLOW_INSECURE_DEFAULTS=1` is set for local dev.
  Credentials are compared with `hmac.compare_digest`. The API still boots, so
  `/health` keeps working and the error says which variable to set. Check:
  `tests/test_auth_defaults.py` (5 of its 6 tests fail on the old `auth.py`).

- [x] **`PUT /products/{id}` accepts an empty product name.** (done 2026-12-09)
  `ProductUpdate.name` now has the same `Field(None, min_length=1, max_length=255)`
  as `ProductBase.name`. Check: `tests/test_api.py::test_update_product_empty_name_returns_422`
  and `test_update_product_overlong_name_returns_422` (both fail on the old model).
  `ProductBase.name` has `min_length=1`, but `ProductUpdate.name` in `api/models.py`
  is a bare `Optional[str]`, so `PUT /products/1 {"name": ""}` stores an empty name
  that `POST /products` would have rejected with 422. The dashboard and Slack alerts
  then show a nameless product. Fix: give `ProductUpdate.name` the same
  `Field(None, min_length=1, max_length=255)`. Check: an API test expecting 422 for
  an empty name on PUT.

- [x] **`/auth/token` has no limit of its own against password guessing.** (done 2026-12-14)
  `api/main.py` sets one `default_limits=["120/minute"]` for the whole app, and
  `login()` has no `@limiter.limit(...)`, so one address can try 120 passwords a
  minute (~170,000 a day) against the single `API_USER` account. Fix: decorate
  `login` with a tight limit (for example `5/minute`; slowapi needs the endpoint to
  take `request: Request`). Check: a test that posts six bad logins and expects the
  sixth to get 429.
  Fixed: `login()` carries `@limiter.limit(LOGIN_RATE_LIMIT)` (new setting, default
  `5/minute`, in `src/config.py` and `.env.example`), counting successes and failures
  alike, and the app now registers slowapi's `RateLimitExceeded` handler so the
  decorator answers 429 instead of 500. The test `client` fixture resets the limiter
  per test. Check: `tests/test_login_rate_limit.py` (the two 429 tests fail on the
  old `main.py`).

- [x] **`verify_token` accepts tokens with no expiry or subject.** (done 2026-12-16)
  `jwt.decode` now passes `options={"require": ["exp", "sub"]}` and
  `get_current_user` returns the token's own `role` (or `None`), never a default
  admin. Regression tests in `tests/test_token_claims.py` (3 of 5 fail against the
  pre-fix code; the other 2 pin that well-formed and login-issued tokens still pass).
  `jwt.decode(token, JWT_SECRET, algorithms=[...])` in `api/auth.py` does not require
  `exp`, so a validly-signed token without one never expires, and one without `sub`
  is accepted with `email=None`; `get_current_user` also falls back to
  `role="admin"` when the claim is missing. Fix: pass
  `options={"require": ["exp", "sub"]}` and stop defaulting the role to admin.
  Check: tests that sign tokens missing `exp` or `sub` with the test secret and
  expect 401.

- [x] **`PUT /thresholds/{id}` changes a product without touching `updated_at`.** (done 2026-12-21)
  Fixed: the `UPDATE` also sets `updated_at = _naive_utcnow()` (shared with the
  products routes). Check: `tests/test_api.py::TestThresholds::test_update_threshold_moves_updated_at`
  (fails on the old route: `updated_at` stays at the back-dated value).
  `api/routes/thresholds.py::update_threshold` runs
  `UPDATE products SET alert_threshold_pct = :thr WHERE id = :pid` only, while
  `PUT /products/{id}` and `DELETE /products/{id}` both set `updated_at`. A threshold
  changed through the dedicated route therefore leaves `updated_at` at its old value,
  so `GET /products` shows the product as unchanged since before the edit. Fix: set
  `updated_at` there too, with the same `_naive_utcnow()` the products routes use.
  Check: an API test that reads `updated_at`, calls `PUT /thresholds/{id}`, and
  expects `updated_at` to have moved.

- [x] **`GET /products/margins/latest` drops every product not priced on the newest date.** (done 2026-12-23)
  `api/routes/products.py::get_latest_margins` filters on
  `mh.calc_date = (SELECT MAX(calc_date) FROM margin_history)`, one date for the whole
  table. A product whose last margin row is older (no competitor price that day, or
  added after a partial run) disappears from the response, although the route says it
  returns "the latest margins for all products". Fix: take each product's own latest
  row (`MAX(calc_date)` per `product_id`). Check: an API test with product A priced on
  two days and product B only on the first, expecting both, each with its latest row.

- [x] **A product threshold of 0% is silently replaced by the 40% default in the DAG's alert check.** (done 2026-12-28)
  Fixed: `build_alert_data` falls back to `DEFAULT_ALERT_THRESHOLD_PCT` only when the
  threshold `is None`. Note that 0% does not mean "never alert": `check_margin_threshold`
  is a strict `<`, so a 0% threshold still alerts on a negative margin (a sale below
  cost), which is the intended reading. Check: three new cases in
  `tests/test_dag_logic.py::TestBuildAlertData` (`0.0` and `Decimal("0.00")` with
  positive margins give no alert; `0.0` with a -2.94% B2B margin gives one B2B alert at
  `threshold_pct == 0.0`); all three fail on the old line, the existing `None` test still
  pins the 40% fallback.
  `src/dag_logic.py::build_alert_data` reads the threshold as
  `float(row[4]) if row[4] else DEFAULT_ALERT_THRESHOLD_PCT`. `0.0` is falsy, so a
  product whose `alert_threshold_pct` is 0 (allowed by the API: `ge=0`, the way to say
  "never alert on this one") is checked against 40% instead and raises B2C/B2B alerts
  (and Slack notifications) for any margin under 40%. Verified:
  `build_alert_data([(1, "X", 30.0, 20.0, 0.0, 10, 20, 17)])` returns two alerts with
  `threshold_pct: 40.0`. Fix: fall back only when the value `is None`. Check: a
  `tests/` case with threshold `0.0` expecting no alerts, plus one with `None`
  still using the default.

- [x] **`PUT /products/{id}` cannot clear an optional field and ignores the attempt silently.** (done 2027-01-01)
  Fixed: `update_product` now builds the `UPDATE` from `prod.model_dump(exclude_unset=True)`, so an
  explicit `null` clears `category`/`b2b_price_tnd`/`b2c_price_tnd`, and a `ProductUpdate` validator
  returns 422 for `null` on `name`/`cogs_tnd`/`alert_threshold_pct`/`active`. Check: five new cases in
  `tests/test_api.py::TestProducts` (clear-to-null read back as `None`, plus 422 per required field
  with nothing written); all five fail on the old code.
  `api/routes/products.py::update_product` builds the `UPDATE` from fields whose value
  `is not None`, so `{"name": "X", "b2b_price_tnd": null}` (or `"category": null`)
  updates the name, drops the null without a word, and answers 200 with the old B2B
  price still set. A caller removing a wrong price believes it is gone. Fix: use
  `prod.model_dump(exclude_unset=True)` so an explicit `null` is written for the
  nullable columns (`category`, `b2b_price_tnd`, `b2c_price_tnd`), and keep rejecting
  `null` for `name`, `cogs_tnd`, `alert_threshold_pct` and `active` with 422. Check: an
  API test that sets `b2b_price_tnd` to null and reads it back as `None`.

- [ ] **The DAG's Slack task almost never marks the alerts it sent as `notified`.**
  `airflow/dags/margin_guardian_dag.py::send_slack_alerts_task` takes `now_str` (UTC,
  truncated to the minute) *after* sending, then runs
  `UPDATE alerts SET notified = true WHERE notified = false AND alert_date >= :d`.
  But the alerts were inserted earlier, by `check_thresholds_task`, with
  `alert_date TIMESTAMP DEFAULT NOW()` (`scripts/init_db.sql`), so their timestamp is
  before `now_str` unless both tasks ran within the same clock minute (and `NOW()` is
  the server's timezone, not necessarily UTC). The alerts stay `notified = false`, so
  `GET /alerts` and the dashboard report delivered alerts as never sent. Fix: mark the
  alerts by the ids inserted in this run (pass them through XCom with `alert_data`), or
  capture the cutoff timestamp before the insert. Check: move the marking query into
  `src/dag_logic.py` (or a helper taking a connection) and test on SQLite that an alert
  inserted a minute before the marking call ends up `notified = 1`.

- [ ] **Re-running `check_thresholds` for a date duplicates its alerts.**
  `check_thresholds_task` appends to `alerts` with no prior delete, unlike
  `ingest_competitor_prices` and `calculate_margins_task`, which both delete the
  execution date's rows first "(idempotent re-run)". The DAG has `retries: 1`, and
  clearing the task in Airflow re-runs it, so one margin breach yields two (or more)
  rows in `alerts` and, through XCom, a second Slack message. Fix: delete that run's
  alerts first (alerts need a date key tied to the execution date, since `alert_date` is
  the insert time), or skip products already alerted for that date and type. Check:
  call the threshold step twice for the same date against SQLite and expect one alert
  per (product, type).

- [ ] **`validate_ingested_data` checks a window around today, not around the execution date.**
  Its two queries use `price_date >= CURRENT_DATE - INTERVAL '30 days'`, while the
  module docstring says all task callables use the execution date (`context['ds']`) and
  every other task does. On a backfill or a late catch-up run for a date more than 30
  days back, the window misses the prices task 1 just inserted for that date, so
  validation either short-circuits the run ("No prices found") or validates other days'
  data instead of the run's own. Fix: bind `:d = exec_date` and use
  `price_date BETWEEN :d - 30 days AND :d`. Check: grep shows no `CURRENT_DATE` in the
  DAG; ideally the window bounds come from a small `src/dag_logic.py` helper with a test.

- [ ] **Alert messages round the threshold to a whole percent, so some alerts read as if the margin were above it.**
  `src/alert_manager.py::format_alert_message` and `_build_alert` format
  `threshold_pct` with `:.0f`, while thresholds accept decimals (`NUMERIC(5,2)`, API
  `ge=0, le=100`). Verified: `format_alert_message("X", "B2C", 40.2, 40.4)` returns
  `"... dropped to 40.20% (threshold: 40%)"`, a margin that looks above its threshold,
  stored in `alerts.message` and sent to Slack. Fix: format the threshold like the
  margin (`:.2f`, or `:g`). Check: a test asserting that message contains `40.40%`.
