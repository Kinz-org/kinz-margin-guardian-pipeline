"""FastAPI entrypoint for the Kinz Margin Guardian backend."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from slowapi.middleware import SlowAPIMiddleware

from api.auth import create_access_token, authenticate_user
# healthcheck comes from astk.db when installed, else from api.database's
# SQLAlchemy-only fallback (see that module's docstring).
from api.database import engine, healthcheck
from api.models import Token, TokenRequest
from api.routes import products, thresholds, alerts
from src.config import CORS_ALLOW_ORIGINS, LOGIN_RATE_LIMIT

app = FastAPI(
    title="Kinz Margin Guardian API",
    description="Backend for managing KINZ product COGS, alert thresholds, and viewing margin alerts.",
    version="1.0.0",
)

# Rate limiting
limiter = Limiter(key_func=get_remote_address, default_limits=["120/minute"])
app.state.limiter = limiter
# Routes with their own @limiter.limit raise RateLimitExceeded from inside the
# endpoint, so the app needs the handler that turns it into a 429.
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# CORS: only the origins listed in CORS_ALLOW_ORIGINS (default: the Streamlit
# dashboard). Never "*" here: with allow_credentials=True Starlette would echo
# back any requesting origin, so every website could make credentialed calls.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {"name": "Kinz Margin Guardian API", "version": "1.0.0", "docs": "/docs"}


@app.get("/health")
def health():
    """Liveness + database readiness.

    A health endpoint that returns 200 while the database is unreachable is
    worse than useless - orchestrators and uptime checks would treat a
    half-dead service as healthy. So this actually probes the DB (astk's
    healthcheck runs a trivial ``SELECT 1``) and returns 503 when it can't be
    reached, 200 otherwise.
    """
    db_ok = healthcheck(engine)
    payload = {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "unreachable",
    }
    if not db_ok:
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload)
    return payload


@app.post("/auth/token", response_model=Token)
@limiter.limit(LOGIN_RATE_LIMIT)
def login(request: Request, req: TokenRequest):
    """Authenticate and return a JWT access token.

    Limited to ``LOGIN_RATE_LIMIT`` attempts per client address (default
    5/minute), counting successes and failures alike, against password guessing.
    ``request`` is unused here but slowapi needs it to key the limit.
    """
    if not authenticate_user(req.email, req.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    token = create_access_token(
        data={"sub": req.email, "role": "admin"},
    )
    return Token(access_token=token)


# Mount route modules
app.include_router(products.router, prefix="/products", tags=["products"])
app.include_router(thresholds.router, prefix="/thresholds", tags=["thresholds"])
app.include_router(alerts.router, prefix="/alerts", tags=["alerts"])
