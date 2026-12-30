"""Browser fixtures for the test copy (see e2e/README.md)."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, Page, Request, Response, sync_playwright

from e2e.seed import ADMIN, NOW, OTHER_ORG, OWNER, PASSWORD

BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:3000")
API_URL = os.environ.get("E2E_API_URL", "http://localhost:8000")
SHOTS = Path(os.environ.get("E2E_SHOTS", "e2e/shots"))
CONSENT = '{"essential": true, "analytics": false, "updatedAt": "2026-12-01"}'
EXPECTED = re.compile(
    r"ERR_FAILED"  # requests to other sites are blocked on purpose
    r"|401 from GET /api/v1/auth/me"  # how pages find out that nobody is logged in
    # Server and browser write 20'000 with different apostrophes; React then redraws the page.
    r"|React error #418"
)


class App:
    """One browser tab. Collects everything that went wrong on the pages it opened."""

    def __init__(self, page: Page):
        self.page = page
        self.problems: list[str] = []
        self._loading: set[Request] = set()
        self._last_change = time.monotonic()
        page.on("request", lambda r: self._track(r, started=True))
        page.on("requestfinished", lambda r: self._track(r, started=False))
        page.on("requestfailed", lambda r: self._track(r, started=False))
        page.on("pageerror", lambda e: self.problems.append(f"page crashed: {e}"))
        page.on("console", self._on_console)
        page.on("response", self._on_response)

    def _track(self, request: Request, started: bool) -> None:
        if request.resource_type != "eventsource":  # live progress, never finishes
            (self._loading.add if started else self._loading.discard)(request)
            self._last_change = time.monotonic()

    def _on_console(self, message) -> None:
        # Failed requests are reported by _on_response, with their address.
        if message.type == "error" and "Failed to load resource" not in message.text:
            self.problems.append(f"browser error: {message.text[:500]}")

    def _on_response(self, response: Response) -> None:
        if response.status >= 400:
            path = urlsplit(response.url).path
            self.problems.append(
                f"{response.status} from {response.request.method} {path}"
            )

    def open(self, path: str) -> Page:
        self.page.goto(f"{BASE_URL}{path}", wait_until="load")
        self.settle()
        return self.page

    def settle(self) -> None:
        """Wait until the page has finished loading its data."""
        deadline = time.monotonic() + 15
        while self._loading or time.monotonic() - self._last_change < 0.5:
            waiting = ", ".join(r.url for r in self._loading)
            assert time.monotonic() < deadline, f"Still loading: {waiting}"
            self.page.wait_for_timeout(50)

    def shot(self, name: str) -> None:
        """Take a screenshot for the pull request. `name` is what the product manager reads."""
        self.settle()
        SHOTS.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(
            path=SHOTS / f"{name}.png", animations="disabled", caret="hide"
        )


def _route(route, request: Request) -> None:
    """Send requests where production's ingress sends them, and nothing to other sites."""
    if not request.url.startswith(BASE_URL):
        route.abort()
    elif urlsplit(request.url).path.startswith(("/api/", "/health", "/static/")):
        route.continue_(url=request.url.replace(BASE_URL, API_URL, 1))
    else:
        route.continue_()


def _new_app(browser: Browser, email: str | None, **options) -> App:
    context = browser.new_context(
        viewport={"width": 1440, "height": 900}, locale="de-CH", **options
    )
    context.set_default_timeout(15_000)
    context.route(re.compile("^https?://"), _route)
    context.add_init_script(
        f"localStorage.setItem('helvex_cookie_consent_v3', '{CONSENT}')"
    )
    page = context.new_page()
    page.clock.set_fixed_time(NOW)
    if email:
        login = context.request.post(
            f"{BASE_URL}/api/v1/auth/login",
            data={"email": email, "password": PASSWORD},
        )
        assert login.ok, f"Login failed: {login.status} {login.text()[:200]}"
    return App(page)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


def _fixture(email: str | None):
    @pytest.fixture
    def app_fixture(browser: Browser) -> Iterator[App]:
        app = _new_app(browser, email)
        yield app
        app.page.context.close()
        problems = [p for p in app.problems if not EXPECTED.search(p)]
        assert not problems, "\n".join(dict.fromkeys(problems))

    return app_fixture


visitor = _fixture(None)  # not logged in
owner = _fixture(OWNER)  # runs an organisation with the top plan
other_org = _fixture(OTHER_ORG)  # a different organisation, free plan
admin = _fixture(ADMIN)
