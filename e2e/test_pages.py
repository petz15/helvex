"""Opens the main pages and walks through the main steps like a user would (see e2e/README.md)."""

import pytest

from e2e.conftest import API_URL
from e2e.seed import OWNER, PASSWORD

PUBLIC = {"": "Landing page", "login": "Login", "register": "Sign-up"}
CUSTOMER = {
    "search": "Search",
    "companies": "Companies",
    "companies/2": "Company details",
    "companies?view=map": "Map",
    "explorer": "Explorer",
    "people": "People",
    "simap": "Public contracts",
    "account": "Account and team",
    "billing": "Billing",
}
ADMIN = {
    "collection": "Data collection",
    "jobs": "Jobs",
    "settings": "Settings",
    "admin/users": "Administration",
}


@pytest.mark.parametrize("path", PUBLIC)
def test_public_page(visitor, path):
    visitor.open(f"/de/{path}")
    visitor.shot(PUBLIC[path])


@pytest.mark.parametrize("path", CUSTOMER)
def test_customer_page(owner, path):
    page = owner.open(f"/de/app/{path}")
    assert page.url.endswith(f"/de/app/{path}")
    owner.shot(CUSTOMER[path])


@pytest.mark.parametrize("path", ADMIN)
def test_admin_page(admin, path):
    page = admin.open(f"/de/app/{path}")
    assert page.url.endswith(f"/de/app/{path}")
    admin.shot(ADMIN[path])


def test_log_in_search_and_open_a_company(visitor):
    page = visitor.open("/de/app/companies")
    page.locator("input[type=email]").fill(OWNER)
    page.locator("input[type=password]").fill(PASSWORD)
    page.locator("button[type=submit]").click()
    page.wait_for_url("**/de/app/companies")

    visitor.open("/de/app/companies?q=Edelweiss+Treuhand")
    page.get_by_text("Edelweiss Treuhand Zürich").first.wait_for()
    assert page.get_by_text("Alpina").count() == 0


def test_private_data_stays_in_the_organisation(owner, other_org):
    company = f"{API_URL}/api/v1/companies/1"
    for path in (company, f"{company}/notes"):
        mine = owner.page.context.request.get(path).text()
        theirs = other_org.page.context.request.get(path).text()
        assert "Privat" in mine
        assert "Privat" not in theirs
    owner.open("/de/app/companies/1").get_by_text("Private Notiz").first.wait_for()
    page = other_org.open("/de/app/companies/1")
    page.get_by_text("Alpina Informatik").first.wait_for()
    assert page.get_by_text("Privat").count() == 0
