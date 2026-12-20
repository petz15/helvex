"""Architecture guards: cross-cutting rules that fail silently in production.

Each test reuses the extraction in scripts/arch_data.py (the same code that feeds the architecture viewer):
- every `/api/v1/...` path the frontend calls matches a FastAPI route (otherwise it 404s)
- the hand-written arc42 docs name every module, job type, table and frontend page
- relative links between arc42 docs resolve, anchors included

Job ↔ pod whitelist drift is guarded separately by tests/test_job_whitelists.py.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import arch_data  # noqa: E402
import gen_arch_docs  # noqa: E402

ARC42 = ROOT / "docs" / "arc42"


@pytest.fixture(scope="module")
def arch():
    modules = gen_arch_docs.collect_modules()
    graph = gen_arch_docs.build_import_graph(modules)
    return arch_data.build_data(modules, graph, with_app=True)


def test_frontend_api_calls_match_backend_routes():
    routes = arch_data.collect_routes()
    unmatched = arch_data.match_frontend(routes, arch_data.frontend_calls())
    assert not unmatched, "Frontend calls with no backend route (would 404):\n" + "\n".join(
        f"  {u['path']}  ← {', '.join(u['files'])}" for u in unmatched
    )


def test_arc42_documents_all_code(arch):
    written = "\n".join(p.read_text(encoding="utf-8") for p in sorted(ARC42.glob("*.md")))
    coverage = arch_data.doc_coverage(arch, written)
    missing = {k: v["missing"] for k, v in coverage.items() if v["missing"]}
    assert not missing, (
        "Not yet named in docs/arc42 (add them to the matching §5.x chapter, see generated/coverage.md): "
        f"{missing}"
    )


def _slug(heading: str) -> str:
    """GitHub-style heading anchor."""
    return re.sub(r"[^\w\- ]+", "", heading.strip().lower()).replace(" ", "-")


def test_arc42_relative_links_resolve():
    broken = []
    docs = sorted(ARC42.glob("*.md")) + sorted((ARC42 / "generated").glob("*.md"))
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"^(https?:|mailto:)", target):
                continue
            path, _, anchor = target.partition("#")
            dest = (doc.parent / path).resolve() if path else doc
            if not dest.exists():
                broken.append(f"{doc.relative_to(ROOT)} → {target} (missing file)")
                continue
            if anchor and dest.suffix == ".md":
                slugs = {_slug(h) for h in re.findall(r"^#{1,6}\s+(.+)$", dest.read_text(encoding="utf-8"), re.M)}
                if anchor not in slugs:
                    broken.append(f"{doc.relative_to(ROOT)} → {target} (missing anchor)")
    assert not broken, "Broken links in docs/arc42:\n" + "\n".join(broken)
