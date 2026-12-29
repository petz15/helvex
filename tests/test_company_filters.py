"""Characterization tests for crud.company._apply_filters (arc42 §11 R7).

They pin today's behaviour, odd parts included, so the function can be split
safely. A failing test here after a refactor means the refactor changed what a
filter returns. Five companies are seeded; results are compared by name.
"""

from __future__ import annotations

import pytest

from app.crud import company as company_crud
from app.crud.company import _apply_filters
from app.models.company import Company
from app.models.company_purpose_keyword import CompanyPurposeKeyword
from app.models.company_search_result import CompanySearchResult
from app.models.company_tfidf_cluster import CompanyTfidfCluster

A, B, D, E, Z = "Alpha AG", "Beta GmbH", "Delta SA", "Epsilon AG", "Zeta Sarl"
ACTIVE = [A, B, E, Z]  # Delta is deleted, so the default active_only filter hides it

_COMPANIES = [
    dict(
        name=A,
        uid="CHE-111.222.333",
        status="aktiv",
        canton="ZH",
        website_url="https://alpha.ch",
        legal_form="AG",
        business_model="b2b",
        purpose_language="de",
        first_sogc_date="2020-01-01",
        sogc_date="2020-01-01",
        review_status="good",
        contact_status="contacted",
        web_score=80,
        flex_score=70,
        ai_score=60,
        combined_score=75.0,
        ai_category="Software",
        tags="vip,tech",
        tfidf_cluster="it|software",
        noga_code="620100",
        noga_path="62|6201|620100",
        noga_label="Programming",
        noga_level="subclass",
    ),
    dict(
        name=B,
        uid="CHE-444.555.666",
        status=None,
        canton="BE",
        legal_form="GmbH",
        business_model="b2c",
        purpose_language="fr",
        first_sogc_date="2015-05-05",
        sogc_date="2023-03-03",
        web_score=20,
        flex_score=30,
        combined_score=25.0,
        ai_category="Retail",
        tags="local",
        tfidf_cluster="retail",
        old_names='["Gamma Handel"]',
        noga_code="471100",
        noga_path="47|4711|471100",
        noga_label="Retail sale",
        noga_level="subclass",
    ),
    dict(
        name=D,
        uid="CHE-777.888.999",
        status="Gelöscht",
        canton="GE",
        website_url="https://delta.ch",
        legal_form="AG",
        purpose_language="de",
        first_sogc_date="2010-01-01",
        sogc_date="2024-01-01",
        review_status="bad",
        web_score=50,
        flex_score=50,
        ai_score=50,
        combined_score=50.0,
    ),
    dict(
        name=E,
        uid="CHE-123.456.789",
        status="aktiv",
        canton="ZH",
        legal_form="AG",
        business_model="b2b",
        purpose_language="it",
        review_status="good",
        flex_score=90,
        ai_score=90,
        ai_category="Software Services",
        tags="tech",
        tfidf_cluster="software",
        noga_code="62",
        noga_path="62",
        noga_label="Computer programming",
        noga_level="division",
    ),
    dict(
        name=Z,
        uid="CHE-999.000.111",
        status="aktiv",
        canton="VD",
        first_sogc_date="2018-01-01",
        sogc_date="2022-02-02",
    ),
]
_CLUSTERS = {A: ["it", "software"], B: ["retail"], E: ["software"]}
_KEYWORDS = {A: ["cloud", "erp"], B: ["food"], E: ["erp"]}
_SEARCHED = [A, B]

# _apply_filters has eight required keyword-only arguments.
_REQUIRED_NONE = dict(
    name_filter=None,
    canton=None,
    review_status=None,
    contact_status=None,
    google_searched=None,
    min_web_score=None,
    min_flex_score=None,
    tags=None,
)


@pytest.fixture
def seeded(db):
    ids = {}
    for row in _COMPANIES:
        c = Company(**row)
        db.add(c)
        db.flush()
        ids[c.name] = c.id
    for name, clusters in _CLUSTERS.items():
        db.add_all(
            CompanyTfidfCluster(company_id=ids[name], cluster=cl) for cl in clusters
        )
    for name, keywords in _KEYWORDS.items():
        db.add_all(
            CompanyPurposeKeyword(company_id=ids[name], keyword=kw) for kw in keywords
        )
    db.add_all(CompanySearchResult(company_id=ids[name]) for name in _SEARCHED)
    db.commit()
    return db


def _query(db, **filters):
    return _apply_filters(db.query(Company), **{**_REQUIRED_NONE, **filters})


def _names(db, **filters):
    return sorted(c.name for c in _query(db, **filters).all())


CASES = [
    # ── status / lifecycle ──
    ({}, ACTIVE),
    ({"active_only": False}, [A, B, D, E, Z]),
    ({"zefix_status": "Gelöscht"}, [D]),  # zefix_status bypasses active_only
    ({"zefix_status": "aktiv"}, [A, E, Z]),
    ({"has_website": True}, [A]),
    ({"has_website": False}, [B, E, Z]),
    ({"legal_form": "AG"}, [A, E]),
    ({"business_model": "_none"}, [Z]),
    ({"business_model": "b2b"}, [A, E]),
    ({"business_model": "b2b, b2c"}, [A, B, E]),
    ({"purpose_language": "de"}, [A]),
    # ── SOGC dates (string comparison on ISO dates) ──
    ({"registered_after": "2016-01-01"}, [A, Z]),
    ({"registered_before": "2016-01-01"}, [B]),
    ({"sogc_after": "2021-01-01"}, [B, Z]),
    ({"sogc_before": "2021-01-01"}, [A]),
    ({"shab_type": "new"}, [A]),
    # Beta is a mutation too, but its NULL status fails `status NOT IN (...)`.
    ({"shab_type": "mutation"}, [Z]),
    ({"shab_type": "deleted"}, [D]),  # shab_type bypasses active_only
    # ── name / uid ──
    ({"name_filter": "alpha"}, [A]),
    ({"name_filter": "Gamma"}, [B]),  # matches old_names
    ({"name_filter": "che111222333"}, [A]),  # compact UID → uid match
    ({"uid_filter": "CHE111222333"}, [A]),
    ({"uid_filter": "CHE-444"}, [B]),
    # ── canton / review / contact ──
    ({"canton": "ZH"}, [A, E]),
    ({"canton": "ZH, BE"}, [A, B, E]),
    ({"review_status": "_none"}, [B, Z]),
    ({"review_status": "good"}, [A, E]),
    ({"contact_status": "_none"}, [B, E, Z]),
    ({"contact_status": "contacted"}, [A]),
    # ── search state ──
    ({"google_searched": "yes"}, [A, B]),
    ({"google_searched": "no"}, [E, Z]),
    ({"google_searched": "no_result"}, [B]),
    ({"google_searched": "maybe"}, ACTIVE),  # unknown values are ignored
    # ── score ranges (NULL scores never pass a bound) ──
    ({"min_web_score": 50}, [A]),
    ({"min_web_score": 0}, [A, B]),
    ({"max_web_score": 50}, [B]),
    ({"min_flex_score": 50}, [A, E]),
    ({"max_flex_score": 50}, [B]),
    ({"min_ai_score": 60}, [A, E]),
    ({"max_ai_score": 60}, [A]),
    ({"min_combined_score": 50}, [A]),
    ({"max_combined_score": 50}, [B]),
    # ── AI category / tags (substring matches) ──
    ({"ai_category": "_none"}, [Z]),
    ({"ai_category": "software"}, [A, E]),
    ({"ai_category": "retail, services"}, [B, E]),
    ({"tags": "tech"}, [A, E]),
    ({"tags": "loc"}, [B]),
    # ── TF-IDF clusters (include uses the junction table) ──
    ({"tfidf_cluster": "_none"}, [Z]),
    ({"tfidf_cluster": "_any"}, [A, B, E]),
    ({"tfidf_cluster": "software"}, [A, E]),
    ({"tfidf_cluster": "it, retail"}, [A, B]),
    # ── purpose keywords (junction table) ──
    ({"purpose_keywords": "erp"}, [A, E]),
    ({"purpose_keywords": "food, cloud"}, [A, B]),
    # ── NOGA ──
    ({"noga_code": "_none"}, [Z]),
    ({"noga_code": "_any"}, [A, B, E]),
    ({"noga_code": "62"}, [A, E]),  # code itself or anywhere in noga_path
    ({"noga_code": "6201"}, [A]),
    ({"noga_code": "620100"}, [A]),  # descendants only, never ancestors
    ({"noga_code": "47, 62"}, [A, B, E]),
    ({"noga_label": "program"}, [A, E]),
    ({"noga_label": "retail, computer"}, [B, E]),
    ({"noga_level": "division"}, [E]),
    ({"noga_level": "subclass, division"}, [A, B, E]),
    # ── excludes (NULL values are kept) ──
    ({"exclude_tags": "tech"}, [B, Z]),
    ({"exclude_tags": "tech, local"}, [Z]),
    ({"exclude_review_status": "_none"}, [A, E]),
    ({"exclude_review_status": "good"}, [B, Z]),
    ({"exclude_canton": "ZH"}, [B, Z]),
    ({"exclude_canton": "ZH,BE"}, ACTIVE),  # no comma split: compared as one value
    ({"exclude_contact_status": "_none"}, [A]),
    ({"exclude_contact_status": "contacted"}, [B, E, Z]),
    (
        {"exclude_tfidf_cluster": "software"},
        [B, Z],
    ),  # reads the pipe column, not the junction
    ({"exclude_tfidf_cluster": "it, retail"}, [E, Z]),
    ({"exclude_ai_category": "software"}, [B, Z]),
    ({"exclude_noga_code": "62"}, [B, Z]),  # substring, unlike the include filter
    ({"exclude_noga_code": "11"}, [A, E, Z]),  # "471100" contains "11"
    ({"exclude_noga_label": "program, retail"}, [Z]),
    ({"exclude_noga_level": "subclass"}, [E, Z]),
    # ── combined ──
    ({"canton": "ZH", "has_website": False}, [E]),
    ({"legal_form": "AG", "min_ai_score": 60, "exclude_tags": "vip"}, [E]),
    ({"active_only": False, "legal_form": "AG", "has_website": True}, [A, D]),
    ({"noga_code": "62", "tfidf_cluster": "software", "review_status": "good"}, [A, E]),
    ({"name_filter": "a", "google_searched": "yes", "max_web_score": 50}, [B]),
]


@pytest.mark.parametrize(("filters", "expected"), CASES, ids=[str(f) for f, _ in CASES])
def test_filter_returns_expected_companies(seeded, filters, expected):
    assert _names(seeded, **filters) == expected


@pytest.mark.parametrize(
    "filters",
    [
        {"tfidf_cluster": "it, software"},
        {"purpose_keywords": "cloud, erp"},
        {"tfidf_cluster": "it, software", "purpose_keywords": "cloud, erp"},
        {
            "tfidf_cluster": "it, software",
            "purpose_keywords": "cloud, erp",
            "exclude_purpose_keywords": "food",
        },
    ],
    ids=str,
)
def test_junction_filters_count_each_company_once(seeded, filters):
    """Alpha matches both terms but is one company, in the total and across pages."""
    assert _query(seeded, **filters).count() == 2
    assert company_crud.count_companies(seeded, **filters) == 2
    pages = [
        company_crud.list_companies(
            seeded, page=p, page_size=1, sort="name", **filters
        )
        for p in (1, 2, 3)
    ]
    assert [[c.name for c in page] for page in pages] == [[A], [E], []]


def test_tfidf_cluster_without_junction_tables_matches_pipe_column(seeded, monkeypatch):
    monkeypatch.setattr(company_crud, "HAS_JUNCTION_TABLES", False)
    assert _names(seeded, tfidf_cluster="software") == [A, E]
    assert _names(seeded, tfidf_cluster="it") == [A]
    assert _names(seeded, tfidf_cluster="soft") == []  # whole segments only


@pytest.mark.parametrize("value, expected", [
    ("erp", [B, Z]),
    ("food, cloud", [E, Z]),
    ("er", ACTIVE),  # exact match only: "er" is a substring of "erp" but not a keyword
])
def test_exclude_purpose_keywords(seeded, value, expected):
    q = _query(seeded, exclude_purpose_keywords=value)
    assert sorted(c.name for c in q) == sorted(expected)
    assert q.count() == len(expected)


@pytest.mark.parametrize("include, exclude, expected", [
    ("erp", "cloud", [E]),
    ("cloud, erp", "food", [A, E]),
    ("erp", "erp", []),
])
def test_purpose_keywords_include_and_exclude(seeded, include, exclude, expected):
    q = _query(seeded, purpose_keywords=include, exclude_purpose_keywords=exclude)
    assert sorted({c.name for c in q}) == sorted(expected)
