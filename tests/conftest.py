"""Shared pytest fixtures for the test suite."""

import contextlib
import os
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import COOKIE_NAME, create_session_cookie, get_current_user
from app.database import Base, get_db
from app.main import app
from app.models.user import User as UserModel

_TEST_USER = UserModel(
    id=1,
    email="testuser@example.com",
    hashed_password="x",
    is_active=True,
    billing_address_json='{"first_name":"Test","last_name":"User","street":"Main Street","number":"1","postal_code":"8000","city":"Zurich","country":"CH","company_name":""}',
    email_verified=False,
    is_superadmin=True,
    created_at=datetime.now(timezone.utc),
)

# ---------------------------------------------------------------------------
# In-memory SQLite engine for tests (no real PostgreSQL needed)
# ---------------------------------------------------------------------------

# TEST_DATABASE_URL (e.g. postgresql+psycopg2://...) runs the suite against a real
# Postgres; used by .github/workflows/test-copy.yml. The database is emptied: never point it at real data.
SQLALCHEMY_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")

if SQLALCHEMY_TEST_DATABASE_URL.startswith("sqlite"):
    _engine = create_engine(
        SQLALCHEMY_TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
else:
    # Many tests use ids of users or companies they never create. SQLite doesn't check that, so
    # neither does this (session_replication_role turns foreign keys off).
    _engine = create_engine(
        SQLALCHEMY_TEST_DATABASE_URL, connect_args={"options": "-c session_replication_role=replica"}
    )
    if not (_engine.url.database or "").endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL must name a database ending in _test: the tests empty it")
    with _engine.begin() as _conn:
        _conn.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE EXTENSION vector")
    Base.metadata.create_all(bind=_engine)
    # Much faster than TRUNCATE or recreating the tables.
    _EMPTY_ALL = "".join(f"DELETE FROM {t};" for t in Base.metadata.tables) + (
        "SELECT setval(seqrelid::regclass, 1, false) FROM pg_sequence"
    )
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)


@pytest.fixture(autouse=True)
def setup_db():
    """Start each test with empty tables."""
    if _engine.dialect.name == "postgresql":
        with _engine.begin() as conn:
            conn.exec_driver_sql(_EMPTY_ALL)
        yield
        return
    Base.metadata.create_all(bind=_engine)
    yield
    Base.metadata.drop_all(bind=_engine)


@pytest.fixture
def db():
    """Yield a SQLAlchemy session connected to the in-memory test database."""
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


# Startup functions that hit the real PostgreSQL or start background schedulers —
# patch them all to no-ops so _startup() completes cleanly without a real DB.
_STARTUP_PATCHES = [
    patch("app.main._run_migrations"),
    patch("app.main._seed_settings"),
    patch("app.main._recover_jobs_and_start_worker"),
    patch("app.main._maybe_enqueue_geocode_upgrade"),
    patch("app.main._start_nightly_shab_scheduler"),
    patch("app.main._start_nightly_billing_scheduler"),
]


@pytest.fixture
def client(db):
    """Return a FastAPI TestClient with the DB dependency overridden and auth bypassed."""

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: _TEST_USER

    with contextlib.ExitStack() as stack:
        for p in _STARTUP_PATCHES:
            stack.enter_context(p)

        with TestClient(app) as c:
            # Avoid race with async startup gate during tests.
            app.state.ready = True
            app.state.startup_error = None
            app.state.startup_message = "Ready"
            # Prevent the in-process worker thread from starting.
            app.state.disable_job_worker = True
            # Disable the coarse per-user request rate limit so the shared test
            # user (id=1) isn't throttled across the many requests in the suite.
            from app.config import settings as _settings
            _settings.api_rate_limit_enabled = False
            # Provide a signed session cookie so the auth gate lets requests through.
            c.cookies.set(COOKIE_NAME, create_session_cookie(1))
            yield c

    app.dependency_overrides.clear()
