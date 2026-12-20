"""FastAPI app factory: middleware (auth gate, security headers, metrics), router mounting, lifespan (migrations,
settings seed, job recovery, worker start) and the nightly schedulers that enqueue jobs.
"""

import asyncio
import logging
import os
import pathlib
import sys
import time
import traceback
from contextlib import asynccontextmanager

# Configure structured JSON logging (see app.logging_setup for details).
# We attach a stdout handler directly to the "app" logger rather than the root logger,
# because uvicorn calls logging.config.dictConfig() during server init which resets
# the root logger (level=WARNING, no handlers).
from app.logging_setup import setup_structured_logging
_LOG_LEVEL_NAME = (os.getenv("LOG_LEVEL") or "INFO").upper().strip()
_LOG_LEVEL = getattr(logging, _LOG_LEVEL_NAME, logging.INFO)
_app_logger = setup_structured_logging(_LOG_LEVEL_NAME)

# ── Python 3.12 compatibility patch ───────────────────────────────────────────
# pydantic.v1 (bundled inside pydantic v2) calls ForwardRef._evaluate() without
# the `recursive_guard` keyword argument required by Python 3.12.  Patch it once
# at startup so any library that uses pydantic.v1 (e.g. spaCy) works correctly.
if sys.version_info >= (3, 12):
    from typing import ForwardRef
    _orig_evaluate = ForwardRef._evaluate

    def _patched_evaluate(self, globalns, localns, *args, **kwargs):
        kwargs.setdefault("recursive_guard", frozenset())
        return _orig_evaluate(self, globalns, localns, *args, **kwargs)

    ForwardRef._evaluate = _patched_evaluate  # type: ignore[method-assign]
# ──────────────────────────────────────────────────────────────────────────────

from alembic import command as alembic_command  # noqa: E402
from alembic.config import Config as AlembicConfig  # noqa: E402
from fastapi import Depends, FastAPI, Request  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
from fastapi.responses import HTMLResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from sqlalchemy import inspect as sa_inspect  # noqa: E402

from app.auth import (  # noqa: E402
    COOKIE_NAME,
    _SESSION_MAX_AGE,
    _user_id_from_request,
    check_request_rate,
    note_api_access,
    create_session_cookie,
    decode_session_cookie,
    get_current_user,
    session_user_needing_refresh,
    set_session_cookie,
)
from app.config import settings  # noqa: E402
from app.database import Base, engine  # noqa: E402
from app.services.jobs.job_worker import kick_job_worker  # noqa: E402
from app.services.scoring.scoring import get_default_scoring_config  # noqa: E402
from app.api.routes import admin_router, auth_router, billing_router, clusters_router, companies_router, invites_router, jobs_router, map_router, notes_router, orgs_router, persons_router, search_router, settings_router, simap_router, views_router, workspace_router  # noqa: E402

# Paths that do NOT require authentication
_PUBLIC_PREFIXES = (
    "/static",
    "/health",
    "/api/v1/auth",
    "/api/v1/invites/preview",
    "/api/v1/companies/demo",
    "/api/v1/billing/webhooks",
)
_PUBLIC_EXACT = {"/", "/logout", "/health"}

_REPO_ROOT = pathlib.Path(__file__).parent.parent


def _read_version_info() -> tuple[str, str, str]:
    try:
        version = (_REPO_ROOT / "VERSION").read_text().strip()
    except FileNotFoundError:
        version = "dev"

    build_date = (os.getenv("APP_BUILD_DATE") or "").strip()
    if not build_date:
        try:
            build_date = (_REPO_ROOT / "BUILD_DATE").read_text().strip()
        except FileNotFoundError:
            build_date = "unknown"

    build_git_sha = (os.getenv("APP_GIT_SHA") or "unknown").strip() or "unknown"
    return version, build_date, build_git_sha


APP_VERSION, BUILD_DATE, BUILD_GIT_SHA = _read_version_info()

logger = logging.getLogger(__name__)
print(
    f"boot.logging level={_LOG_LEVEL_NAME} api_request_logging_enabled={getattr(settings, 'api_request_logging_enabled', True)}",
    flush=True,
)


# ── Startup helpers ───────────────────────────────────────────────────────────

def _database_has_tables() -> bool:
    with engine.connect() as conn:
        return bool(sa_inspect(conn).get_table_names())


def _run_migrations(app_state) -> None:
    cfg = AlembicConfig("alembic.ini")

    app_state.startup_message = "Connecting to database…"
    try:
        has_tables = _database_has_tables()
    except Exception as exc:
        raise RuntimeError(f"Cannot connect to database: {exc}") from exc

    if not has_tables:
        app_state.startup_message = "Empty database — creating schema…"
        try:
            Base.metadata.create_all(engine)
        except Exception as exc:
            raise RuntimeError(f"Failed to create schema: {exc}") from exc

        app_state.startup_message = "Schema created — stamping Alembic version…"
        try:
            alembic_command.stamp(cfg, "head")
        except Exception as exc:
            raise RuntimeError(f"Failed to stamp Alembic version: {exc}") from exc

        app_state.startup_message = "Database initialised ✓"
        return

    app_state.startup_message = "Applying pending migrations…"
    try:
        alembic_command.upgrade(cfg, "head")
    except Exception as exc:
        raise RuntimeError(f"Database migration failed: {exc}") from exc

    app_state.startup_message = "Database schema is up to date ✓"


def _seed_settings(app_state) -> None:
    app_state.startup_message = "Seeding application settings…"
    from app.crud import seed_defaults
    from app.database import SessionLocal

    # Google search is not seeded/limited here: availability is gated only by the
    # SERPER_API_KEY (see _google_search_ready) and per-action credits — there is no
    # daily search quota.
    defaults = dict(get_default_scoring_config())
    try:
        with SessionLocal() as db:
            seed_defaults(db, defaults)
    except Exception as exc:
        raise RuntimeError(f"Failed to seed settings: {exc}") from exc

    app_state.startup_message = "Seeding multilingual boilerplate patterns…"
    try:
        from app.services.ml.boilerplate_analysis import seed_multilang_boilerplate
        with SessionLocal() as db:
            result = seed_multilang_boilerplate(db)
        _app_logger.info("boilerplate seed: inserted=%d skipped=%d", result["inserted"], result["skipped"])
    except Exception as exc:
        _app_logger.warning("boilerplate seed failed (non-fatal): %s", exc)

    app_state.startup_message = "Loading NOGA hierarchy cache…"
    try:
        from app.services.ml.noga_lookup import load_noga_hierarchy
        load_noga_hierarchy()
    except Exception as exc:
        _app_logger.warning("NOGA hierarchy cache failed (non-fatal): %s", exc)


def _maybe_enqueue_geocode_upgrade(app, app_state) -> None:
    from app.crud import create_event, create_job, get_setting, list_jobs
    from app.database import SessionLocal

    queued_job = False
    with SessionLocal() as db:
        if get_setting(db, "geocoding_building_level_done", "false") == "true":
            return

        already_queued = any(
            j.job_type == "re_geocode" and j.status in ("queued", "running", "paused")
            for j in list_jobs(db, limit=50)
        )
        if already_queued:
            return

        job = create_job(
            db,
            job_type="re_geocode",
            label="One-time re-geocode — upgrade to building-level coordinates",
            params={},
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by startup")
        queued_job = True

    if queued_job:
        kick_job_worker(app)
    app_state.startup_message = "Queued one-time geocoding upgrade"


def _start_nightly_billing_scheduler(app) -> None:
    """Start a background daemon thread that runs the billing_renewal job each night.

    Wakes up every 10 minutes.  Once the clock enters the 01:00–01:59 window
    in Europe/Zurich time, enqueues a billing_renewal job if one has not already
    run today (checked via the job history).
    """
    import threading
    import time

    def _scheduler_loop():
        while True:
            time.sleep(600)
            try:
                _maybe_enqueue_billing_renewal(app)
            except Exception:
                _app_logger.warning("billing renewal scheduler iteration failed", exc_info=True)

    t = threading.Thread(target=_scheduler_loop, daemon=True, name="billing-renewal-scheduler")
    t.start()


def _maybe_enqueue_billing_renewal(app) -> None:
    """Enqueue billing_renewal at 01:00–01:59 Zurich time if not already run today."""
    from datetime import datetime, timedelta, timezone

    try:
        from zoneinfo import ZoneInfo
        tz_zurich = ZoneInfo("Europe/Zurich")
    except Exception:  # noqa: BLE001
        tz_zurich = timezone(timedelta(hours=1))

    now_local = datetime.now(tz=tz_zurich)
    if now_local.hour != 1:
        return  # only run during the 01:00–01:59 window

    from app.crud import create_event, list_jobs
    from app.database import SessionLocal
    from app.services.jobs.job_worker import _enqueue_job_in_session, kick_job_worker

    with SessionLocal() as db:
        # Primary guard: fast exit if billing_renewal already ran today.
        today_start = datetime.now(tz=timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        recent = [
            j for j in list_jobs(db, limit=20)
            if j.job_type == "billing_renewal"
            and j.queued_at
            and j.queued_at >= today_start
        ]
        if recent:
            return

        job = _enqueue_job_in_session(
            db,
            job_type="billing_renewal",
            label="Nightly subscription billing renewal (auto)",
            params={},
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by billing renewal scheduler")

    kick_job_worker(app)
    logger.info("billing_renewal_scheduler: enqueued billing_renewal")


def _start_nightly_shab_scheduler(app) -> None:
    """Start a background daemon thread for nightly SHAB/SIMAP import and NOGA classification.

    Wakes every 10 minutes.
      02:00–02:59 Zurich → enqueues shab_daily for yesterday
      03:00–03:59 Zurich → enqueues reclassify_noga (missing + stale) on helvex-ml
      04:00–04:59 Zurich → enqueues simap_daily for yesterday
    """
    import threading
    import time

    def _scheduler_loop():
        while True:
            time.sleep(600)  # check every 10 minutes
            try:
                _maybe_enqueue_shab_daily(app)
            except Exception:
                _app_logger.warning("SHAB daily scheduler iteration failed", exc_info=True)
            try:
                _maybe_enqueue_noga_nightly(app)
            except Exception:
                _app_logger.warning("NOGA nightly scheduler iteration failed", exc_info=True)
            try:
                _maybe_enqueue_simap_daily(app)
            except Exception:
                _app_logger.warning("SIMAP daily scheduler iteration failed", exc_info=True)
            try:
                _maybe_enqueue_directory_discovery(app)
            except Exception:
                _app_logger.warning("Directory discovery scheduler iteration failed", exc_info=True)

    t = threading.Thread(target=_scheduler_loop, daemon=True, name="shab-nightly-scheduler")
    t.start()


def _maybe_enqueue_shab_daily(app) -> None:
    """Enqueue a shab_daily job for yesterday if it's 02:00–02:59 local time and not done yet."""
    from datetime import datetime, timedelta, timezone

    # Determine current hour in Europe/Zurich
    try:
        from zoneinfo import ZoneInfo
        tz_zurich = ZoneInfo("Europe/Zurich")
    except Exception:  # noqa: BLE001
        # Fallback: UTC+1 (CET) — close enough for scheduling purposes
        tz_zurich = timezone(timedelta(hours=1))

    now_local = datetime.now(tz=tz_zurich)
    if now_local.hour != 2:
        return  # only run during the 02:00–02:59 window

    from app.crud import create_event, has_shab_daily_run_today
    from app.database import SessionLocal
    from app.services.jobs.job_worker import _enqueue_job_in_session, kick_job_worker

    yesterday = (datetime.now(tz=timezone.utc) - timedelta(days=1)).date()

    with SessionLocal() as db:
        # Primary guard: fast exit if a shab_daily already ran/is running today.
        # _enqueue_job_in_session below also does a dedup-key check, but this
        # avoids the preflight overhead on most wakeups.
        if has_shab_daily_run_today(db):
            return

        # Use the dedup-aware enqueue so the dedup_key is stored in the new row.
        # A second pod that wakes up minutes later will find the row via
        # find_active_by_dedup_key and skip creating a duplicate.
        job = _enqueue_job_in_session(
            db,
            job_type="shab_daily",
            label=f"SHAB daily import — {yesterday.isoformat()} (auto)",
            params={"date": yesterday.isoformat(), "request_delay": 0.15},
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by nightly scheduler")

    kick_job_worker(app)
    logger.info("shab_nightly_scheduler: enqueued shab_daily for %s", yesterday)


def _maybe_enqueue_simap_daily(app) -> None:
    """Enqueue a simap_daily job for yesterday if it's 04:00–04:59 Zurich time and not done yet."""
    from datetime import datetime, timedelta, timezone

    try:
        from zoneinfo import ZoneInfo
        tz_zurich = ZoneInfo("Europe/Zurich")
    except Exception:  # noqa: BLE001
        tz_zurich = timezone(timedelta(hours=1))

    now_local = datetime.now(tz=tz_zurich)
    if now_local.hour != 4:
        return

    from app.crud import create_event, has_simap_daily_run_today
    from app.database import SessionLocal
    from app.services.jobs.job_worker import _enqueue_job_in_session, kick_job_worker

    yesterday = (datetime.now(tz=timezone.utc) - timedelta(days=1)).date()

    with SessionLocal() as db:
        if has_simap_daily_run_today(db):
            return

        job = _enqueue_job_in_session(
            db,
            job_type="simap_daily",
            label=f"SIMAP daily import — {yesterday.isoformat()} (auto)",
            params={"date": yesterday.isoformat(), "request_delay": 0.12},
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by nightly scheduler")

    kick_job_worker(app)
    logger.info("shab_nightly_scheduler: enqueued simap_daily for %s", yesterday)


def _maybe_enqueue_noga_nightly(app) -> None:
    """Enqueue a reclassify_noga job at 03:00–03:59 Zurich time if not already run today.

    Targets companies with no NOGA entry or a stale classification (updated_at
    is more than 5 minutes newer than noga_classified_at, e.g. after a SHAB
    mutation changed the purpose).  Runs on helvex-ml via the normal job routing.
    """
    from datetime import datetime, timedelta, timezone

    try:
        from zoneinfo import ZoneInfo
        tz_zurich = ZoneInfo("Europe/Zurich")
    except Exception:  # noqa: BLE001
        tz_zurich = timezone(timedelta(hours=1))

    now_local = datetime.now(tz=tz_zurich)
    if now_local.hour != 3:
        return

    from app.crud import create_event
    from app.crud.job_run import has_noga_nightly_run_today
    from app.database import SessionLocal
    from app.services.jobs.job_worker import _enqueue_job_in_session, kick_job_worker

    with SessionLocal() as db:
        if has_noga_nightly_run_today(db):
            return

        job = _enqueue_job_in_session(
            db,
            job_type="reclassify_noga",
            label="NOGA nightly classification — missing + stale (auto)",
            params={
                "only_missing_noga": True,
                "include_stale": True,
                "only_detailed_raw": True,
            },
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by nightly scheduler")

    kick_job_worker(app)
    logger.info("shab_nightly_scheduler: enqueued noga_nightly reclassify_noga")


def _maybe_enqueue_directory_discovery(app) -> None:
    """Enqueue discover_directory_domains at 04:00-04:59 Zurich, once per day.

    The job scans company_url_candidates for domains appearing across many
    distinct companies and queues the new ones as `pending_review`. It existed
    but nothing ever ran it, so the blocklist only grew when someone clicked the
    button — while every Serper batch kept adding fresh aggregator domains that
    were then eligible to be selected as a company's own website.

    Deliberately does NOT auto-approve: a false positive permanently hides a real
    company website, so the review queue keeps a human in the loop.
    """
    from datetime import datetime, timedelta, timezone

    try:
        from zoneinfo import ZoneInfo
        tz_zurich = ZoneInfo("Europe/Zurich")
    except Exception:  # noqa: BLE001
        tz_zurich = timezone(timedelta(hours=1))

    if datetime.now(tz=tz_zurich).hour != 4:
        return

    from app.crud import create_event, list_jobs
    from app.database import SessionLocal
    from app.services.jobs.job_worker import _enqueue_job_in_session, kick_job_worker

    with SessionLocal() as db:
        today_start = datetime.now(tz=timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if any(
            j.job_type == "discover_directory_domains"
            and j.queued_at and j.queued_at >= today_start
            for j in list_jobs(db, limit=50)
        ):
            return

        job = _enqueue_job_in_session(
            db,
            job_type="discover_directory_domains",
            label="Directory-domain discovery (auto, nightly)",
            params={"min_companies": 30, "limit": 200},
        )
        create_event(db, job_id=job.id, level="info", message="Auto-queued by nightly scheduler")

    kick_job_worker(app)
    logger.info("shab_nightly_scheduler: enqueued discover_directory_domains")


def _recover_jobs_and_start_worker(app, app_state) -> None:
    from app.crud import (
        cancel_zombie_queued_jobs,
        delete_old_finished_jobs,
        list_active_jobs,
        requeue_interrupted_jobs,
        resume_all_paused_jobs,
    )
    from app.database import SessionLocal

    app_state.startup_message = "Recovering background jobs…"
    try:
        with SessionLocal() as db:
            recovered = requeue_interrupted_jobs(db)
            # Before anything else reads the queue: clear rows stuck 'queued'
            # with a pending cancel. claim_next_job will never take them, but
            # "is work queued?" checks elsewhere still see them and can starve
            # real jobs into a preempt loop.
            zombies = cancel_zombie_queued_jobs(db)
            # Only 'shutdown'/'preempt' pauses resume here — a job paused from
            # the UI stays paused across restarts.
            resumed = resume_all_paused_jobs(db, min_heartbeat_age_seconds=120)
            active_count = len(list_active_jobs(db))
            pruned = delete_old_finished_jobs(db, keep_days=30)
        kick_job_worker(app)
        app_state.startup_message = (
            f"Background jobs ready — recovered {recovered} interrupted, "
            f"cancelled {zombies} zombie-queued, "
            f"resumed {resumed}, active {active_count}, pruned {pruned} old"
        )
    except Exception as exc:
        raise RuntimeError(f"Failed to recover background jobs: {exc}") from exc


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ready = False
    app.state.startup_message = "Initialising…"
    app.state.startup_error = None
    app.state.startup_started_at = time.time()
    app.state.disable_job_worker = bool(getattr(settings, "disable_job_worker", False))

    # The shutdown flag is module-level; clear it so a second lifespan in the
    # same process (tests, reload) does not start out already shutting down.
    from app.services.jobs.job_worker import reset_shutdown
    reset_shutdown()

    async def _startup() -> None:
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, _run_migrations, app.state)
            # Re-attach handler after _run_migrations, because alembic's fileConfig()
            # call in env.py resets existing loggers (disable_existing_loggers default).
            _app_logger.handlers.clear()
            _app_logger.setLevel(_LOG_LEVEL)
            _h = logging.StreamHandler(sys.stdout)
            _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s - %(message)s"))
            _app_logger.addHandler(_h)
            _app_logger.propagate = False
            await loop.run_in_executor(None, _seed_settings, app.state)
            await loop.run_in_executor(None, _recover_jobs_and_start_worker, app, app.state)
            await loop.run_in_executor(None, _maybe_enqueue_geocode_upgrade, app, app.state)
            _start_nightly_shab_scheduler(app)
            _start_nightly_billing_scheduler(app)
            app.state.ready = True
            app.state.startup_message = "Ready"
        except Exception as exc:  # noqa: BLE001
            app.state.startup_error = str(exc)
            _app_logger.exception("boot.startup_error: %s", exc)

    asyncio.create_task(_startup())
    yield

    # Graceful shutdown: ask any in-process jobs to pause at their next progress
    # checkpoint, then WAIT for them. Without the wait, uvicorn tore the process
    # down mid-batch and the jobs stayed "running" in the DB until the stale-job
    # sweep noticed the dead heartbeat minutes later.
    from app.services.jobs.job_worker import request_shutdown
    await asyncio.to_thread(request_shutdown)


# ── Application ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="Helvex",
    description=(
        "B2B company intelligence platform for Swiss registered companies via the Zefix API, "
        "Google Search enrichment, and AI scoring."
    ),
    version=APP_VERSION,
    lifespan=lifespan,
)

# Add response compression middleware for large JSON payloads (5-10x compression typical)
app.add_middleware(GZipMiddleware, minimum_size=1000)

_MAX_BODY_SIZE = 10 * 1024 * 1024  # 10 MB

app.mount("/static", StaticFiles(directory="app/static"), name="static")

from prometheus_fastapi_instrumentator import Instrumentator  # noqa: E402
import prometheus_fastapi_instrumentator.routing as _pfi_routing  # noqa: E402


def _safe_get_route_name(scope, routes, route_name=None):
    """Drop-in replacement for pfi's _get_route_name that handles _IncludedRouter objects.

    Starlette creates _IncludedRouter wrappers when include_router is called inside
    a sub-router (e.g. the companies package). These lack .path, causing an AttributeError
    in the original function. We recurse into their sub-routes instead.
    """
    from starlette.routing import Match, Mount
    for route in routes:
        if not hasattr(route, 'matches'):
            continue
        try:
            match, child_scope = route.matches(scope)
        except Exception:
            continue
        merged = {**scope, **child_scope}
        if match == Match.FULL:
            if not hasattr(route, 'path'):
                if hasattr(route, 'routes'):
                    return _safe_get_route_name(merged, route.routes, route_name)
                return route_name
            route_name = route.path
            if isinstance(route, Mount) and route.routes:
                child_name = _safe_get_route_name(merged, route.routes, route_name)
                route_name = (route_name + child_name) if child_name is not None else None
            return route_name
        elif match == Match.PARTIAL and route_name is None:
            route_name = getattr(route, 'path', None)
    return None


_pfi_routing._get_route_name = _safe_get_route_name
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

app.include_router(admin_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(clusters_router, prefix="/api/v1")
app.include_router(billing_router, prefix="/api/v1")
app.include_router(companies_router, prefix="/api/v1")
app.include_router(notes_router, prefix="/api/v1")
app.include_router(jobs_router, prefix="/api/v1")
app.include_router(persons_router, prefix="/api/v1")
app.include_router(search_router, prefix="/api/v1")
app.include_router(map_router, prefix="/api/v1")
app.include_router(settings_router, prefix="/api/v1")
app.include_router(orgs_router, prefix="/api/v1")
app.include_router(invites_router, prefix="/api/v1")
app.include_router(simap_router)
app.include_router(views_router, prefix="/api/v1")
app.include_router(workspace_router, prefix="/api/v1")


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    print(f"UNHANDLED EXCEPTION {request.method} {request.url.path}\n{tb}", file=sys.stderr, flush=True)
    from fastapi.responses import JSONResponse
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


@app.middleware("http")
async def refresh_session(request: Request, call_next):
    """Sliding session TTL — reissue the session cookie on every successful response.

    This resets the browser cookie's expiry to now+14d so active users are never
    logged out mid-session. The itsdangerous token is reissued with a fresh
    timestamp so it also passes the server-side max_age check.
    Only runs on authenticated requests that return 2xx — never on errors.
    """
    response = await call_next(request)

    if response.status_code >= 400:
        return response

    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token and decode_session_cookie(cookie_token) is not None:
        user_id = decode_session_cookie(cookie_token)
        forwarded_proto = request.headers.get("x-forwarded-proto", "")
        is_https = (
            request.url.scheme == "https"
            or forwarded_proto.split(",")[0].strip().lower() == "https"
        )
        response.set_cookie(
            key=COOKIE_NAME,
            value=create_session_cookie(user_id),
            httponly=True,
            samesite="strict",
            secure=is_https,
            max_age=_SESSION_MAX_AGE,
        )

    return response


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """Reject requests whose Content-Length exceeds the configured limit."""
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > _MAX_BODY_SIZE:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Request body too large"}, status_code=413)
    return await call_next(request)


# ── Startup gate middleware ───────────────────────────────────────────────────

_LOADING_HTML = """\
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="2">
  <title>Helvex — Starting</title>
  <style>
    body {{ font-family: ui-sans-serif, system-ui, sans-serif; margin: 0; background: #f1f5f9; color: #1e293b; }}
    .box {{ max-width: 520px; margin: 6rem auto; text-align: center; background: #fff; border-radius: 12px; padding: 2.5rem; box-shadow: 0 4px 24px rgba(0,0,0,.08); }}
    .spinner {{ width: 48px; height: 48px; border: 5px solid #dbeafe; border-top-color: #1d4ed8; border-radius: 50%; animation: spin 0.8s linear infinite; margin: 0 auto 1.5rem; }}
    @keyframes spin {{ to {{ transform: rotate(360deg); }} }}
    h2 {{ margin: 0 0 .5rem; font-size: 1.25rem; }}
    .msg {{ color: #475569; font-weight: 500; }}
    .elapsed {{ color: #94a3b8; font-size: .8rem; margin-top: 1rem; }}
  </style>
</head>
<body>
  <div class="box">
    <div class="spinner"></div>
    <h2>Starting up…</h2>
    <p class="msg">{message}</p>
    <p class="elapsed">Elapsed: {elapsed}s · refreshes every 2s</p>
  </div>
</body>
</html>
"""

_ERROR_HTML = """\
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Helvex — Startup failed</title>
  <style>
    body {{ font-family: ui-sans-serif, system-ui, sans-serif; margin: 0; background: #f1f5f9; color: #1e293b; }}
    .box {{ max-width: 600px; margin: 4rem auto; background: #fff; border-radius: 12px; padding: 2rem; box-shadow: 0 4px 24px rgba(0,0,0,.08); border: 2px solid #fca5a5; }}
    h2 {{ color: #b91c1c; margin-top: 0; }}
    pre {{ background: #fef2f2; border: 1px solid #fca5a5; color: #7f1d1d; padding: 1rem; border-radius: 8px; white-space: pre-wrap; word-break: break-word; font-size: .85rem; }}
    .elapsed {{ color: #94a3b8; font-size: .8rem; }}
  </style>
</head>
<body>
  <div class="box">
    <h2>Startup failed</h2>
    <p>Fix the error below and restart the container.</p>
    <pre>{error}</pre>
    <p class="elapsed">Elapsed before failure: {elapsed}s</p>
  </div>
</body>
</html>
"""


@app.middleware("http")
async def startup_gate(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static") or path == "/health":
        return await call_next(request)

    elapsed = int(time.time() - getattr(app.state, "startup_started_at", time.time()))
    error = getattr(app.state, "startup_error", None)

    if error:
        generic_error = "Service failed to start. Check server logs for details."
        return HTMLResponse(_ERROR_HTML.format(error=generic_error, elapsed=elapsed), status_code=500)

    if not getattr(app.state, "ready", False):
        message = getattr(app.state, "startup_message", "Initialising…")
        return HTMLResponse(_LOADING_HTML.format(message=message, elapsed=elapsed), status_code=503)

    return await call_next(request)


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    """Enforce authentication on all protected paths.

    - Public paths pass through unconditionally.
    - Authenticated requests (cookie session OR Bearer JWT) pass through.
    - Unauthenticated API requests → 401 JSON.
    - Unauthenticated browser requests → redirect to /login.
    """
    path = request.url.path

    if path in _PUBLIC_EXACT or any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        return await call_next(request)

    uid = _user_id_from_request(request)
    if uid is not None:
        # Coarse per-user/org request-rate ceiling on authenticated API calls
        # (anti-scraping). UI traffic is well under the cap; scripted bulk pulls hit it.
        if path.startswith("/api/"):
            allowed, retry_after = check_request_rate(uid)
            if not allowed:
                from fastapi.responses import JSONResponse
                logger.warning("api.rate_limited user_id=%s path=%s client=%s",
                               uid, path, request.client.host if request.client else "?")
                return JSONResponse(
                    {"detail": "Rate limit exceeded. Please slow down."},
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
            # Anomaly detection (cheap in-memory counters; DB write only on a flag).
            note_api_access(request, uid)
        response = await call_next(request)
        # Sliding session: re-issue the cookie once it is past the renew threshold so
        # active users stay logged in without ever re-entering credentials. lax (not
        # strict) so renewal also covers OAuth-initiated sessions; origin_gate already
        # enforces same-origin on API requests.
        refresh_uid = session_user_needing_refresh(request)
        if refresh_uid is not None:
            forwarded_proto = request.headers.get("x-forwarded-proto", "")
            is_https = request.url.scheme == "https" or forwarded_proto.split(",")[0].strip().lower() == "https"
            set_session_cookie(response, refresh_uid, is_https=is_https, samesite="lax")
        return response

    if path.startswith("/api/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Not authenticated"}, status_code=401)

    from urllib.parse import quote
    next_url = quote(path, safe="")
    return RedirectResponse(url=f"/login?next={next_url}", status_code=302)


@app.middleware("http")
async def origin_gate(request: Request, call_next):
    """Enforce same-origin policy for authenticated API requests.

    Primary check:  Sec-Fetch-Site (browsers mark this as a forbidden header —
                    scripts and curl cannot forge it).
    Fallback check: Origin header exact match (older browsers, mobile).

    Browsers do not reliably send Origin on same-origin GET requests, so missing
    headers are allowed through — but logged for monitoring.
    """
    path = request.url.path

    if path in _PUBLIC_EXACT or any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        return await call_next(request)

    user_id = _user_id_from_request(request)
    if not user_id or not path.startswith("/api/"):
        return await call_next(request)

    # Primary: Sec-Fetch-Site is unforgeable by scripts/bots (forbidden header).
    sec_fetch_site = request.headers.get("sec-fetch-site", "")
    if sec_fetch_site:
        if sec_fetch_site not in ("same-origin", "same-site", "none"):
            logger.warning(
                "api.origin_blocked sec_fetch_site=%s user_id=%s path=%s client=%s",
                sec_fetch_site,
                user_id,
                path,
                request.client.host if request.client else "unknown",
            )
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Request origin not allowed"}, status_code=403)
        return await call_next(request)

    # Fallback: check Origin header when Sec-Fetch-Site is absent.
    # Use exact match — startswith would allow prefix spoofing
    # (e.g. "https://helvex.dicy.ch.evil.com" would pass a startswith check).
    origin = request.headers.get("origin", "").lower().strip()
    allowed_origin = settings.app_base_url.lower().strip()

    if origin:
        if origin != allowed_origin:
            logger.warning(
                "api.origin_blocked origin=%s allowed=%s user_id=%s path=%s",
                origin,
                allowed_origin,
                user_id,
                path,
            )
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Request origin not allowed"}, status_code=403)
        return await call_next(request)

    # No Sec-Fetch-Site and no Origin — typical for same-origin GET requests
    # from browsers, which don't include either header. Allow through.
    logger.debug(
        "api.request_no_origin user_id=%s path=%s method=%s client=%s",
        user_id,
        path,
        request.method,
        request.client.host if request.client else "unknown",
    )
    return await call_next(request)


_SLOW_REQUEST_MS = 500.0
# Query params that are safe to log verbatim (not sensitive).
_LOGGABLE_PARAMS = frozenset({
    "q", "uid", "canton", "sort", "page", "page_size", "status",
    "review_status", "contact_status", "ai_category", "tfidf_cluster",
    "purpose_keywords", "noga_code", "noga_level", "business_model",
    "purpose_language", "has_website", "active_only", "google_searched",
    "min_web_score", "max_web_score", "min_flex_score", "max_flex_score",
    "min_ai_score", "max_ai_score", "min_combined_score", "max_combined_score",
})


def _safe_query_str(request: Request) -> str:
    """Return loggable query params, omitting any not in the allowlist."""
    pairs = [
        f"{k}={v}"
        for k, v in request.query_params.items()
        if k in _LOGGABLE_PARAMS and v
    ]
    return "&".join(pairs) if pairs else ""


@app.middleware("http")
async def api_request_logger(request: Request, call_next):
    """Emit concise request logs for API and diagnostics endpoints."""
    if not settings.api_request_logging_enabled:
        return await call_next(request)

    path = request.url.path
    should_log = path.startswith("/api/") or path in {"/health", "/metadata", "/docs"}
    if not should_log:
        return await call_next(request)

    started = time.perf_counter()
    client_host = request.client.host if request.client else "unknown"
    qs = _safe_query_str(request)
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        logger.exception(
            "http.request_error method=%s path=%s qs=%s client=%s duration_ms=%.1f",
            request.method,
            path,
            qs or "-",
            client_host,
            elapsed_ms,
        )
        raise

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    log_fn = logger.warning if elapsed_ms >= _SLOW_REQUEST_MS else logger.info
    log_fn(
        "http.request method=%s path=%s qs=%s status=%s client=%s duration_ms=%.1f",
        request.method,
        path,
        qs or "-",
        response.status_code,
        client_host,
        elapsed_ms,
    )
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    path = request.url.path

    # Worldline/Saferpay redirect-back endpoints are loaded *inside* the Saferpay
    # iframe hosted on a different domain.  They must be frameable so the inline
    # JS can execute `window.top.location.href = ...` to break out.
    # All other responses keep strict no-framing headers.
    if path.startswith("/api/v1/billing/webhooks/worldline/"):
        # Allow framing from any origin — these endpoints return nothing sensitive,
        # only a quick JS redirect that immediately leaves the iframe.
        # unsafe-inline is required for the inline <script> in _iframe_redirect().
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; "
            "script-src 'unsafe-inline'; "
            "frame-ancestors *;"
        )
        # Do NOT set X-Frame-Options here — CSP frame-ancestors takes precedence
        # in modern browsers, and setting DENY would conflict.
    else:
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "base-uri 'self'; "
            "object-src 'none'; "
            "form-action 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "connect-src 'self'; "
            "frame-ancestors 'none';"
        )

    response.headers["Permissions-Policy"] = (
        "geolocation=(), microphone=(), camera=(), payment=(), usb=(), "
        "interest-cohort=()"
    )
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

    # HSTS — only meaningful over HTTPS; omit on plain HTTP dev
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    is_https = request.url.scheme == "https" or forwarded_proto.split(",")[0].strip().lower() == "https"
    if is_https:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/health", tags=["health"])
def health():
    from fastapi.responses import JSONResponse
    ready = getattr(app.state, "ready", False)
    error = getattr(app.state, "startup_error", None)
    if error:
        return JSONResponse({"status": "error"}, status_code=500)
    if not ready:
        return JSONResponse({"status": "starting"}, status_code=503)
    return {"status": "ok"}


@app.get("/metadata", tags=["metadata"])
def metadata(current_user=Depends(get_current_user)):
    return {
        "version": APP_VERSION,
        "build_date": BUILD_DATE,
        "git_sha": BUILD_GIT_SHA,
        "ready": bool(getattr(app.state, "ready", False)),
    }
