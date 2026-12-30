"""Fill the test copy with made-up companies, organisations and users (see e2e/README.md).

Everything is invented and always the same, so that screenshots of two versions can be compared.
Only runs on a local database whose name ends in `_e2e` and that has no companies yet.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import models as m
from app.crud.user import hash_password
from app.database import SessionLocal, engine
from app.models.company_purpose_keyword import CompanyPurposeKeyword
from app.models.company_tfidf_cluster import CompanyTfidfCluster

NOW = datetime(
    2026, 12, 1, 9, 0, tzinfo=timezone.utc
)  # the browser's clock shows the same time
PASSWORD = "made-up-password"
OWNER, OTHER_ORG, ADMIN = (
    "owner@example.com",
    "other@example.com",
    "admin@example.com",
)

# trade: (NOGA code, cluster, keywords, purpose)
TRADES = {
    "Informatik": (
        "62",
        "software",
        ["software", "cloud", "beratung"],
        "Entwicklung von Software und Beratung in der Informatik.",
    ),
    "Bau": (
        "43",
        "bau",
        ["bau", "renovation", "umbau"],
        "Ausführung von Bauarbeiten, Umbauten und Renovationen aller Art.",
    ),
    "Gastro": (
        "561",
        "gastronomie",
        ["restaurant", "catering"],
        "Betrieb von Restaurants und Erbringung von Catering-Dienstleistungen.",
    ),
    "Treuhand": (
        "692000",
        "treuhand",
        ["treuhand", "steuern", "beratung"],
        "Führung von Buchhaltungen, Steuerberatung und Treuhandgeschäfte.",
    ),
    "Reinigung": (
        "8121",
        "reinigung",
        ["reinigung", "unterhalt"],
        "Reinigung und Unterhalt von Gebäuden und Wohnungen.",
    ),
    "Bäckerei": (
        "107",
        "lebensmittel",
        ["bäckerei", "handel"],
        "Herstellung von und Handel mit Backwaren.",
    ),
}
# place: (canton, zip, lat, lon)
PLACES = {
    "Zürich": ("ZH", "8001", 47.3769, 8.5417),
    "Bern": ("BE", "3011", 46.9480, 7.4474),
    "Luzern": ("LU", "6003", 47.0502, 8.3093),
    "Lausanne": ("VD", "1003", 46.5197, 6.6323),
    "Lugano": ("TI", "6900", 46.0037, 8.9511),
}
NAMES = ["Alpina", "Muster", "Beispiel", "Seeblick", "Edelweiss", "Morgenrot"]
PEOPLE = [("Muster", "Anna"), ("Beispiel", "Beat"), ("Fiktiv", "Carla")]


def companies() -> list[m.Company]:
    lookup = Path(m.__file__).parents[1] / "data/noga_lookup.json"
    noga = json.loads(lookup.read_text(encoding="utf-8"))
    rows = []
    for i in range(60):
        trade = list(TRADES)[i % len(TRADES)]
        place = list(PLACES)[i % len(PLACES)]
        code, cluster, keywords, purpose = TRADES[trade]
        canton, zip_code, lat, lon = PLACES[place]
        name, short = NAMES[i // 10], ["AG", "GmbH"][i % 2]
        number = f"{900000000 + i:09d}"
        founded = (date(2005, 3, 1) + timedelta(days=120 * i)).isoformat()
        rows.append(
            m.Company(
                uid=f"CHE-{number[:3]}.{number[3:6]}.{number[6:]}",
                name=f"{name} {trade} {place} {i + 1} {short}",
                legal_form={
                    "AG": "Aktiengesellschaft",
                    "GmbH": "Gesellschaft mit beschränkter Haftung",
                }[short],
                legal_form_short_name=short,
                status="CANCELLED" if i % 20 == 19 else "ACTIVE",
                municipality=place,
                canton=canton,
                purpose=purpose,
                purpose_language="de",
                address=f"Beispielweg {i + 1}, {zip_code} {place}",
                address_city=place,
                address_zip=zip_code,
                lat=lat + (i % 7 - 3) / 100,
                lon=lon + (i % 5 - 2) / 100,
                capital_nominal=str(20000 * (i % 5 + 1)),
                capital_currency="CHF",
                first_sogc_date=founded,
                sogc_date=founded,
                # Every third company has no website and no scores, as most do in production.
                website_url=f"https://firma-{i + 1}.example" if i % 3 else None,
                website_status="ok" if i % 3 else None,
                web_score=40 + i if i % 3 else None,
                flex_score=30 + i if i % 3 else None,
                combined_score=35.0 + i if i % 3 else None,
                tfidf_cluster=cluster,
                purpose_keywords=", ".join(keywords),
                purpose_keywords_arr=keywords,
                noga_code=code,
                noga_label=noga[code]["name"]["de"],
                noga_level=noga[code]["level"],
                noga_confidence=0.6 + (i % 4) / 10,
                noga_classified_at=NOW,
                business_model=["b2b", "b2c", "mixed", None][i % 4],
                created_at=NOW - timedelta(days=i),
                updated_at=NOW - timedelta(hours=i),
            )
        )
    return rows


def organisation(name: str, tier: int, email: str, admin: bool = False):
    org = m.Organization(
        name=name,
        slug=name.lower().replace(" ", "-"),
        tier_id=tier,
        credits_balance=5000,
        created_at=NOW,
    )
    user = m.User(
        email=email,
        hashed_password=hash_password(PASSWORD),
        email_verified=True,
        is_superadmin=admin,
        org=org,
        org_role="owner",
        created_at=NOW,
    )
    return org, user, m.OrgMember(org=org, user=user, role="owner", joined_at=NOW)


def register_history(db, company: m.Company, i: int, person: m.SogcPersonEntity):
    """One founding notice in the commercial gazette, with one person in charge."""
    text = f"{company.name}, in {company.municipality}. {person.lastname}, {person.firstname}, mit Einzelunterschrift."
    pub = m.SogcPublication(
        sogc_id=f"e2e-{i}",
        company_id=company.id,
        company_uid=company.uid,
        pub_date=company.sogc_date,
        sub_rubric="HR01",
        text_de=text,
        detected_language="de",
        created_at=NOW,
    )
    db.add(pub)
    db.flush()
    change = m.SogcChange(
        sogc_publication_id=pub.id, change_type="person", raw_excerpt=text
    )
    db.add(change)
    db.flush()
    db.add(
        m.SogcPersonAppearance(
            person_entity_id=person.id,
            sogc_change_id=change.id,
            sogc_publication_id=pub.id,
            company_id=company.id,
            company_uid=company.uid,
            pub_date=company.sogc_date,
            change_type="person",
            change_subtype="new_appointment",
            role="Geschäftsführer/in",
            role_category="management",
            signature_type="Einzelunterschrift",
            residence_municipality=company.municipality,
            is_current=True,
            # The company page reads the name from the start of this text.
            raw_excerpt=f"{person.lastname}, {person.firstname}, von Bern, in {company.municipality}",
        )
    )


def seed() -> None:
    with SessionLocal() as db:
        if db.query(m.Company.id).first():
            sys.exit("This database already has companies.")
        rows = companies()
        org, owner, member = organisation("Muster Verkauf", 4, OWNER)
        other = organisation("Andere Firma", 0, OTHER_ORG)
        admin = organisation("Helvex Admin", 4, ADMIN, admin=True)
        people = [
            m.SogcPersonEntity(
                normalized_key=f"{last}|{first}|bern".lower(),
                lastname=last,
                firstname=first,
                hometown_municipality="Bern",
                confidence_level="high",
                appearance_count=10,
                active_company_count=10,
            )
            for last, first in PEOPLE
        ]
        db.add_all([*rows, org, owner, member, *other, *admin, *people])
        db.flush()

        for i, company in enumerate(rows):
            _, cluster, keywords, _ = list(TRADES.values())[i % len(TRADES)]
            db.add(CompanyTfidfCluster(company_id=company.id, cluster=cluster))
            db.add_all(
                CompanyPurposeKeyword(company_id=company.id, keyword=k)
                for k in keywords
            )
            if i % 3:
                db.add(
                    m.CompanyScore(
                        org_id=org.id,
                        company_id=company.id,
                        flex_score=30 + i,
                        web_score=40 + i,
                        combined_score=35.0 + i,
                        scored_at=NOW,
                    )
                )
            if i < 30:
                register_history(db, company, i, people[i % len(people)])

        for trade, (_, cluster, keywords, _) in TRADES.items():
            db.add(
                m.ClusterRegistry(
                    canonical_name=cluster, top_terms=json.dumps(keywords)
                )
            )

        # Private to one organisation. Tests check that the other one never sees it.
        statuses = ["interesting", "potential_proposal", "confirmed_proposal"]
        for i, company in enumerate(rows[:9]):
            db.add(
                m.OrgCompanyState(
                    org_id=org.id,
                    company_id=company.id,
                    review_status=statuses[i % 3],
                    contact_name="Privater Kontakt",
                    tags="vip" if i % 2 else None,
                    updated_at=NOW,
                )
            )
        db.add(
            m.Note(
                org_id=org.id,
                user_id=owner.id,
                company_id=rows[0].id,
                content="Private Notiz: im Januar anrufen.",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        db.commit()
        print(f"Added {len(rows)} made-up companies.")


if __name__ == "__main__":
    if engine.url.host not in ("localhost", "127.0.0.1") or not (
        engine.url.database or ""
    ).endswith("_e2e"):
        sys.exit("Refusing: this is not a local database whose name ends in _e2e.")
    seed()
