"""Extraction for the interactive architecture viewer (docs/architecture/index.html).

Builds one JSON document from the code: modules + import edges, function complexity,
git churn, a light call graph used to attribute DB tables to jobs and routes, the FastAPI
route table matched against frontend fetch paths, the ERD, and a ranked findings list.
Called from scripts/gen_arch_docs.py; not meant to be run on its own.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import gen_arch_docs as g

ROOT = g.ROOT
NOISE_TABLES = {"job_runs", "job_run_events"}  # every handler reports progress; hides the signal
MAX_DEPTH = 4

LAYER_NAMES = {
    -1: "core", 0: "models", 1: "schemas / clients", 2: "crud",
    3: "services", 4: "web / routes", 5: "entrypoints",
}


# ── Churn & complexity ─────────────────────────────────────────────────────────


def git_churn(since: str = "12.months.ago") -> Counter[str]:
    try:
        out = subprocess.run(
            ["git", "log", f"--since={since}", "--name-only", "--pretty=format:"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return Counter()
    return Counter(line.strip() for line in out.splitlines() if line.strip())


def cyclomatic(fn: ast.AST) -> int:
    cc = 1
    for n in ast.walk(fn):
        if isinstance(n, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.Assert)):
            cc += 1
        elif isinstance(n, ast.BoolOp):
            cc += len(n.values) - 1
        elif isinstance(n, ast.comprehension):
            cc += 1 + len(n.ifs)
        elif isinstance(n, ast.match_case):
            cc += 1
    return cc


# ── Function index & light call graph ──────────────────────────────────────────


class Index:
    """Per-module import bindings and top-level functions, enough to follow
    `crud.x()`, `from m import f; f()` and `mod.f()` calls one module at a time."""

    def __init__(self, modules: dict[str, Path], model_tables: dict[str, str], table_names: set[str]):
        self.modules = modules
        self.model_tables = model_tables
        self.table_re = re.compile(
            r"\b(?:from|join|update|into|table)\s+\"?(" + "|".join(sorted(table_names, key=len, reverse=True)) + r")\b",
            re.I,
        ) if table_names else None
        self.trees: dict[str, ast.Module] = {}
        self.binds: dict[str, dict[str, tuple[str, str | None]]] = {}
        self.funcs: dict[str, dict[str, ast.AST]] = {}
        for mod, path in modules.items():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            self.trees[mod] = tree
            self.binds[mod] = self._bindings(mod, path, tree)
            fns: dict[str, ast.AST] = {}
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fns[node.name] = node
                elif isinstance(node, ast.ClassDef):
                    for sub in node.body:
                        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            fns[f"{node.name}.{sub.name}"] = sub
            self.funcs[mod] = fns

    def _bindings(self, mod: str, path: Path, tree: ast.Module) -> dict[str, tuple[str, str | None]]:
        out: dict[str, tuple[str, str | None]] = {}
        is_pkg = path.name == "__init__.py"
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    base = mod.split(".")
                    drop = node.level - (1 if is_pkg else 0)
                    base = base[: len(base) - drop] if drop else base
                    pkg = ".".join(base + ([node.module] if node.module else []))
                else:
                    pkg = node.module or ""
                for a in node.names:
                    local = a.asname or a.name
                    sub = f"{pkg}.{a.name}"
                    out[local] = (sub, None) if sub in self.modules else (pkg, a.name)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if a.asname and a.name in self.modules:
                        out[a.asname] = (a.name, None)
        return out

    def resolve(self, mod: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """Find where `mod.name` is defined, following re-exports."""
        if depth > 5 or mod not in self.funcs:
            return None
        if name in self.funcs[mod]:
            return (mod, name)
        b = self.binds[mod].get(name)
        if b and b[1]:
            return self.resolve(b[0], b[1], depth + 1)
        return None

    def calls(self, mod: str, fn: ast.AST) -> set[tuple[str, str]]:
        out: set[tuple[str, str]] = set()
        binds = self.binds.get(mod, {})
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            hit = None
            if isinstance(f, ast.Name):
                if f.id in self.funcs.get(mod, {}):
                    hit = (mod, f.id)
                elif f.id in binds and binds[f.id][1]:
                    hit = self.resolve(binds[f.id][0], binds[f.id][1])
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                b = binds.get(f.value.id)
                if b and b[1] is None:
                    hit = self.resolve(b[0], f.attr)
            if hit and hit[0].startswith("app."):
                out.add(hit)
        return out

    def direct_tables(self, mod: str, node: ast.AST) -> set[str]:
        out: set[str] = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in self.model_tables:
                out.add(self.model_tables[n.id])
            elif isinstance(n, ast.Attribute) and n.attr in self.model_tables and n.attr[:1].isupper():
                out.add(self.model_tables[n.attr])
            elif self.table_re and isinstance(n, ast.Constant) and isinstance(n.value, str):
                out.update(m.group(1).lower() for m in self.table_re.finditer(n.value))
        return out

    def reach_tables(self, mod: str, fname: str) -> dict[str, int]:
        """Tables referenced by a function and its callees, with the min call depth."""
        seen: dict[tuple[str, str], int] = {}
        frontier = [(mod, fname)]
        tables: dict[str, int] = {}
        for depth in range(MAX_DEPTH + 1):
            nxt = []
            for key in frontier:
                if key in seen:
                    continue
                seen[key] = depth
                node = self.funcs.get(key[0], {}).get(key[1])
                if node is None:
                    continue
                for t in self.direct_tables(key[0], node):
                    tables.setdefault(t, depth)
                nxt.extend(self.calls(key[0], node))
            frontier = nxt
        return {t: d for t, d in tables.items() if t not in NOISE_TABLES}


# ── Routes & frontend ──────────────────────────────────────────────────────────


def collect_routes() -> list[dict]:
    from app.main import app  # noqa: E402

    def walk(routes, pre=""):
        for r in routes:
            if type(r).__name__ == "_IncludedRouter":
                yield from walk(r.original_router.routes, pre + r.include_context.prefix)
            elif hasattr(r, "methods") and hasattr(r, "endpoint"):
                yield pre + r.path, sorted(m for m in r.methods if m != "HEAD"), r.endpoint.__module__, r.endpoint.__name__

    out = []
    for path, methods, mod, fn in walk(app.routes):
        if mod.startswith("app."):
            out.append({"path": path, "methods": methods, "module": mod, "func": fn})
    return out


FE_PATH = re.compile(r"[\"'`](?:\$\{[^}]*\})?(/api/v1/[^\"'`?#\s]*)")


def frontend_calls() -> dict[str, set[str]]:
    calls: dict[str, set[str]] = defaultdict(set)
    if not g.FRONTEND.exists():
        return calls
    for p, text in g._text_files(g.FRONTEND, (".ts", ".tsx")):
        rel = p.relative_to(ROOT / "frontend").as_posix()
        for m in FE_PATH.finditer(text):
            # `${qs}` glued to the end of a literal segment is a query string, not a path part.
            raw = re.sub(r"(?<=[\w-])\$\{[^}]*\}$", "", m.group(1))
            path = re.sub(r"\$\{[^}]*\}", "{}", raw).rstrip("/") or "/"
            calls[path].add(rel)
    return calls


def _route_regex(path: str) -> re.Pattern:
    parts = re.split(r"(\{[^}]+\})", path.rstrip("/"))
    body = "".join("[^/]+" if p.startswith("{") else re.escape(p).replace(r"\{\}", "[^/]+") for p in parts)
    return re.compile("^" + body + "$")


def _match_routes(path: str, regs: list[tuple[re.Pattern, dict]]) -> list[dict]:
    hits = [r for rx, r in regs if rx.match(path.replace("{}", "x1"))]
    # A template segment can also stand for a whole literal segment (`/jobs/${type}`).
    if not hits and "{}" in path:
        loose = re.compile("^" + re.escape(path).replace(r"\{\}", "[^/]+") + "$")
        hits = [r for _, r in regs if loose.match(r["path"])]
    return hits


def _fe_paths(text: str) -> set[str]:
    out = set()
    for m in FE_PATH.finditer(text):
        raw = re.sub(r"(?<=[\w-])\$\{[^}]*\}$", "", m.group(1))
        out.add(re.sub(r"\$\{[^}]*\}", "{}", raw).rstrip("/") or "/")
    return out


API_IMPORT = re.compile(r"import\s*(?:type\s*)?\{([^}]*)\}\s*from\s*[\"']@/lib/api[\"']")


def frontend_pages(routes: list[dict]) -> list[dict]:
    """Page directory → backend routers it calls, directly or through `src/lib/api.ts` helpers."""
    if not g.FRONTEND.exists():
        return []
    regs = [(_route_regex(r["path"]), r) for r in routes]
    api_ts = (g.FRONTEND / "lib" / "api.ts").read_text(encoding="utf-8", errors="ignore")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"export\s+(?:async\s+)?function\s+(\w+)", api_ts)]
    fn_routes: dict[str, set[tuple[str, str]]] = {}
    for i, (pos, name) in enumerate(starts):
        block = api_ts[pos: starts[i + 1][0] if i + 1 < len(starts) else len(api_ts)]
        fn_routes[name] = {(r["module"], r["path"]) for p in _fe_paths(block) for r in _match_routes(p, regs)}
    pages: dict[str, dict] = {}
    app_dir = g.FRONTEND / "app" / "[locale]"
    files = [p for p in app_dir.rglob("*.tsx")] + [p for p in (g.FRONTEND / "components").rglob("*.tsx")]
    for p in files:
        text = p.read_text(encoding="utf-8", errors="ignore")
        if p.is_relative_to(app_dir):
            key = "/" + p.parent.relative_to(app_dir).as_posix()
            key = "/" if key == "/." else key
        else:
            key = "components/" + p.stem
        hits = {(r["module"], r["path"]) for path in _fe_paths(text) for r in _match_routes(path, regs)}
        for m in API_IMPORT.finditer(text):
            for name in re.split(r"[,\s]+", m.group(1)):
                name = name.split(" as ")[0].strip()
                hits |= fn_routes.get(name, set())
        e = pages.setdefault(key, {"page": key, "endpoints": set(), "page_file": False})
        e["endpoints"] |= hits
        e["page_file"] |= p.name == "page.tsx"
    out = []
    for e in sorted(pages.values(), key=lambda e: e["page"]):
        if not e["endpoints"] and not e["page_file"]:
            continue
        routers = sorted({m.removeprefix("app.api.routes.") for m, _ in e["endpoints"]})
        out.append({"page": e["page"], "routers": routers, "endpoints": len(e["endpoints"]), "is_page": e["page_file"]})
    return out


def match_frontend(routes: list[dict], calls: dict[str, set[str]]) -> list[dict]:
    regs = [(_route_regex(r["path"]), r) for r in routes]
    for r in routes:
        r["fe"] = set()
    unmatched = []
    for path, files in sorted(calls.items()):
        hits = _match_routes(path, regs)
        for r in hits:
            r["fe"] |= files
        if not hits:
            unmatched.append({"path": path, "files": sorted(files)})
    for r in routes:
        r["fe"] = sorted(r["fe"])
    return unmatched


# ── Helm pods & arc42 ──────────────────────────────────────────────────────────

POD_VALUES = {  # chart template stem → values key
    "deployment": None, "api-worker": "apiWorker", "crawler-http": "crawlerHttpWorker",
    "ml-worker": "mlWorker", "frontend": "frontend",
}


def helm_pods(whitelists: dict[str, set[str]]) -> list[dict]:
    """Pod sizing from chart values overlaid with infra/environments/prod.yaml."""
    try:
        import yaml
    except ImportError:
        return []
    base = yaml.safe_load((ROOT / "infra/charts/helvex/values.yaml").read_text(encoding="utf-8")) or {}
    prod = yaml.safe_load((ROOT / "infra/environments/prod.yaml").read_text(encoding="utf-8")) or {}

    def val(key, field, default=None):
        for src in (prod, base):
            node = src.get(key) if key else src
            if isinstance(node, dict) and field in node:
                return node[field]
        return default

    out = []
    for stem, key in POD_VALUES.items():
        if key and val(key, "enabled", True) is False:
            continue
        res = (val(key, "resources") or {}) if key else (prod.get("resources") or base.get("resources") or {})
        out.append({
            "pod": "web (app)" if stem == "deployment" else stem,
            "image": "helvex-ml" if stem == "ml-worker" else ("helvex-frontend" if stem == "frontend" else "helvex-app"),
            "replicas": val(key, "replicaCount", 1),
            "concurrency": val(key, "concurrency") if key not in (None, "frontend") else None,
            "node": ", ".join(f"{k}={v}" for k, v in (val(key, "nodeSelector") or {}).items()) if key else "",
            "memory": (res.get("limits") or {}).get("memory", ""),
            "jobs": sorted(whitelists.get(stem, ())),
        })
    return out


def arc42_docs() -> list[dict]:
    d = ROOT / "docs" / "arc42"
    out = []
    top = sorted(d.glob("*.md"), key=lambda p: (p.name != "README.md", p.name))
    for p in top + sorted((d / "generated").glob("*.md")):
        rel = p.relative_to(d).as_posix()
        text = p.read_text(encoding="utf-8")
        m = re.search(r"^#\s+(.+)$", text, re.M)
        out.append({"id": rel, "title": m.group(1).strip() if m else rel, "md": text})
    return out


def render_generated_arc42(data: dict) -> dict[str, str]:
    """Markdown for docs/arc42/generated/ — the parts of arc42 that must not be hand-maintained."""
    head = "<!-- Generated by scripts/gen_arch_docs.py — do not edit by hand. -->\n\n"
    dep = [head, "# 7.2 Pods and job routing (generated)\n\n",
           f"From `infra/charts/helvex` + `infra/environments/prod.yaml` at commit `{data['generated']}`.\n\n",
           "| Pod | Image | Replicas | Jobs in parallel | Node selector | Memory limit | Job types |\n|---|---|---|---|---|---|---|\n"]
    for p in data["pods_cfg"]:
        jobs = ", ".join(f"`{j}`" for j in p["jobs"]) or ("— (`DISABLE_JOB_WORKER` in prod)" if p["pod"] == "web (app)" else "—")
        dep.append(f"| {p['pod']} | `{p['image']}` | {p['replicas']} | {p['concurrency'] or '—'} | {p['node'] or '—'} | {p['memory'] or '—'} | {jobs} |\n")
    nopod = [j["id"] for j in data["jobs"] if not j["pods"]]
    multi = [f"`{j['id']}` ({', '.join(j['pods'])})" for j in data["jobs"] if len(j["pods"]) > 1]
    dep.append(f"\n**Job types on no pod:** {', '.join(nopod) or 'none'}.\n\n")
    dep.append(f"**Job types on several pods** (any free slot may claim them): {', '.join(multi) or 'none'}.\n")

    risks = [head, "# 11.1 Code-level findings (generated)\n\n",
             f"{len(data['findings'])} findings at commit `{data['generated']}`. Interactive version: the Overview tab of the architecture viewer.\n\n",
             "| Severity | Finding | Detail |\n|---|---|---|\n"]
    for f in data["findings"]:
        detail = f["detail"].replace("|", "\\|")
        risks.append(f"| {f['sev']} | {f['title']} | {detail} |\n")
    fe = [head, "# 5.9.1 Frontend pages → API (generated)\n\n",
          "Which backend routers each page calls, directly or through `src/lib/api.ts` helpers it imports. "
          "Shared components are listed separately.\n\n",
          "| Page / component | Endpoints | Routers |\n|---|---|---|\n"]
    for p in data.get("fe_pages", []):
        fe.append(f"| `{p['page']}` | {p['endpoints'] or '—'} | {', '.join(f'`{r}`' for r in p['routers']) or 'static, no API calls'} |\n")

    # Coverage of the hand-written arc42 sections over the code.
    arc = ROOT / "docs" / "arc42"
    written = "\n".join(p.read_text(encoding="utf-8") for p in sorted(arc.glob("*.md")))
    cov = data["doc_coverage"] = doc_coverage(data, written)
    cv = [head, "# Documentation coverage (generated)\n\n",
          "How much of the code the hand-written arc42 sections mention by name. A module counts when its "
          "dotted path, file path, or (if unambiguous) bare module name appears. Models count through their table.\n\n",
          "| Item | Covered | Share |\n|---|---|---|\n"]
    for k, v in cov.items():
        extra = f" ({v['loc_pct']} % of lines)" if v["loc_pct"] is not None else ""
        cv.append(f"| {k} | {v['covered']} / {v['total']} | {v['pct']} %{extra} |\n")
    for k, v in cov.items():
        if v["missing"]:
            cv.append(f"\n## Not yet documented: {k} ({len(v['missing'])})\n\n" + ", ".join(f"`{n}`" for n in v["missing"]) + "\n")

    # In-code documentation and tests, per module.
    code = [m for m in data["modules"] if not m["init"] or m["loc"] >= 30]
    logic = [m for m in code if not m["id"].startswith(("app.models", "app.schemas")) and m["id"] != "app"]
    with_doc = sum(1 for m in code if m.get("doc"))
    tested = [m for m in logic if m.get("tests")]
    cv.append("\n## In the code\n\n| Item | Share |\n|---|---|\n")
    cv.append(f"| Modules with a module docstring | {with_doc} / {len(code)} ({round(100 * with_doc / max(1, len(code)))} %) |\n")
    cv.append(f"| Logic modules referenced by at least one test | {len(tested)} / {len(logic)} "
              f"({round(100 * len(tested) / max(1, len(logic)))} %, "
              f"{round(100 * sum(m['loc'] for m in tested) / max(1, sum(m['loc'] for m in logic)))} % of lines) |\n")
    cv.append("\nA module counts as referenced when a test imports it, patches `app.…` inside it, or calls an "
              "`/api/v1` URL it serves. Calls through the `crud` facade count for `app.crud` only, so this is a lower bound. "
              "Line coverage needs `pytest --cov=app`.\n")
    untested = sorted((m for m in logic if not m.get("tests")), key=lambda m: -m["loc"])
    if untested:
        cv.append("\n### Largest modules no test references\n\n| Module | Lines | Commits (12 mo) | Worst cc |\n|---|---|---|---|\n")
        for m in untested[:40]:
            cv.append(f"| `{m['id'].removeprefix('app.')}` | {m['loc']} | {m['churn']} | {m['max_cc']} |\n")
    return {"generated/deployment.md": "".join(dep), "generated/risks.md": "".join(risks),
            "generated/frontend.md": "".join(fe), "generated/coverage.md": "".join(cv)}


# ── Test map ───────────────────────────────────────────────────────────────────


def _str_value(node: ast.AST) -> str | None:
    """A string constant, or an f-string with its holes replaced by `{}`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def test_map(modules: dict[str, Path], routes: list[dict]) -> dict[str, list[str]]:
    """Module → test files that reference it: imports, patch("app.…") targets, and /api/v1 URLs (via the route's module).

    A lower bound: calls made through the `crud` facade (`crud.fn()`) count for `app.crud`, not the submodule.
    """
    regs = [(_route_regex(r["path"]), r) for r in routes]
    # Re-export shims (`from app.x import *`): a test importing the shim exercises the target too.
    star: dict[str, set[str]] = defaultdict(set)
    for mod, path in modules.items():
        for m in re.finditer(r"^from (app[\w.]*) import \*", path.read_text(encoding="utf-8"), re.M):
            star[mod].add(m.group(1))
    out: dict[str, set[str]] = defaultdict(set)
    for p in sorted((ROOT / "tests").rglob("test_*.py")):
        rel = p.relative_to(ROOT).as_posix()
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                targets = [f"{node.module}.{a.name}" for a in node.names] + [node.module]
            else:
                s = _str_value(node)
                if s and s.startswith("app."):
                    targets = [s]
                elif s and "/api/v1/" in s:
                    path = s[s.index("/api/v1/"):].split("?")[0].rstrip("/")
                    for r in _match_routes(path, regs):
                        out[r["module"]].add(rel)
            for t in targets:
                if t.startswith("app"):
                    mod = g._resolve(t, modules)
                    if mod:
                        out[mod].add(rel)
                        for target in star.get(mod, ()):
                            out[target].add(rel)
    return {m: sorted(v) for m, v in out.items()}


# ── Build ──────────────────────────────────────────────────────────────────────


def build_data(modules: dict[str, Path], graph: dict[str, set[str]], with_app: bool = True) -> dict:
    cg = g._cycle_graph(graph, modules)
    churn = git_churn()

    # Models & tables (needs app import)
    tables_out, fk_edges, model_tables = [], [], {}
    if with_app:
        sys.path.insert(0, str(ROOT))
        from app.database import Base  # noqa: E402

        for mapper in Base.registry.mappers:
            if mapper.local_table is not None:
                model_tables[mapper.class_.__name__] = mapper.local_table.name
        class_of = {v: k for k, v in model_tables.items()}
        for t in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
            tables_out.append({
                "name": t.name,
                "model": class_of.get(t.name),
                "columns": [
                    {"name": c.name, "type": str(c.type) if not repr(c.type).startswith("NullType") else "?",
                     "pk": c.primary_key, "fk": [f"{f.column.table.name}.{f.column.name}" for f in c.foreign_keys],
                     "null": bool(c.nullable)}
                    for c in t.columns
                ],
                "indexes": len(t.indexes),
            })
            for fk in t.foreign_keys:
                fk_edges.append({"from": t.name, "to": fk.column.table.name, "col": fk.parent.name})

    idx = Index(modules, model_tables, {t["name"] for t in tables_out})

    # Modules
    fan_in: Counter[str] = Counter()
    for deps in cg.values():
        fan_in.update(deps)
    mods_out, funcs_out = [], []
    mod_tables: dict[str, Counter[str]] = {}
    for m, p in sorted(modules.items()):
        rel = p.relative_to(ROOT).as_posix()
        text = p.read_text(encoding="utf-8")
        tree = idx.trees.get(m)
        ccs = []
        for name, fn in (idx.funcs.get(m) or {}).items():
            cc = cyclomatic(fn)
            loc = (fn.end_lineno or fn.lineno) - fn.lineno + 1
            ccs.append(cc)
            funcs_out.append({"module": m, "name": name, "line": fn.lineno, "cc": cc, "loc": loc})
        mod_tables[m] = Counter(idx.direct_tables(m, tree)) if tree else Counter()
        pkg = g.package_of(m)
        mods_out.append({
            "id": m, "path": rel, "pkg": pkg, "layer": g._layer(pkg),
            "loc": text.count("\n") + 1, "churn": churn.get(rel, 0),
            "fan_in": fan_in[m], "fan_out": len(cg.get(m, ())),
            "max_cc": max(ccs, default=0), "funcs": len(ccs),
            "init": p.name == "__init__.py",
        })

    edges_out = []
    for s, deps in cg.items():
        for d in deps:
            ls, ld = g._layer(g.package_of(s)), g._layer(g.package_of(d))
            edges_out.append({"s": s, "t": d, "up": ls is not None and ld is not None and ld > ls})

    pkg_edges: Counter[tuple[str, str]] = Counter()
    pkg_up: Counter[tuple[str, str]] = Counter()
    for e in edges_out:
        a, b = g.package_of(e["s"]), g.package_of(e["t"])
        if a != b:
            pkg_edges[(a, b)] += 1
            pkg_up[(a, b)] += e["up"]
    pkgs = sorted({m["pkg"] for m in mods_out})
    packages = [{
        "id": p, "layer": g._layer(p),
        "modules": sum(1 for m in mods_out if m["pkg"] == p),
        "loc": sum(m["loc"] for m in mods_out if m["pkg"] == p),
    } for p in pkgs]

    cycles = g.tarjan_scc(cg)

    # Jobs
    handlers = g.parse_job_handlers()
    whitelists, blacklists = g.parse_pods()
    registry_bind = idx.binds.get("app.services.jobs.job_handlers", {})
    py_routes = g._text_files(g.APP / "api" / "routes", (".py",))
    fe_files = g._text_files(g.FRONTEND, (".ts", ".tsx")) if g.FRONTEND.exists() else []
    jobs_out = []
    for job, h in sorted(handlers.items()):
        mod_alias, _, fname = h.partition(".")
        hmod = registry_bind.get(mod_alias, (None,))[0]
        pat = re.compile(rf"[\"']{re.escape(job)}[\"']")
        jobs_out.append({
            "id": job, "handler": h, "module": hmod,
            "line": getattr(idx.funcs.get(hmod, {}).get(fname), "lineno", None),
            "pods": sorted(p for p, wl in whitelists.items() if job in wl),
            "api": sorted({p.relative_to(ROOT).as_posix() for p, t in py_routes if pat.search(t)}),
            "ui": sorted({p.relative_to(ROOT / "frontend").as_posix() for p, t in fe_files if pat.search(t)}),
            "tables": idx.reach_tables(hmod, fname) if hmod else {},
        })

    # Routes
    routes_out, fe_unmatched = [], []
    if with_app:
        routes_out = collect_routes()
        fe_unmatched = match_frontend(routes_out, frontend_calls())
        for r in routes_out:
            r["tables"] = idx.reach_tables(r["module"], r["func"])

    data = {
        "generated": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                    capture_output=True, text=True).stdout.strip(),
        "layers": LAYER_NAMES,
        "packages": packages,
        "pkg_edges": [{"s": a, "t": b, "n": n, "up": pkg_up[(a, b)]} for (a, b), n in sorted(pkg_edges.items())],
        "modules": mods_out,
        "edges": edges_out,
        "cycles": cycles,
        "functions": sorted(funcs_out, key=lambda f: -f["cc"])[:400],
        "jobs": jobs_out,
        "pods": sorted(whitelists),
        "blacklists": [{"cond": c, "jobs": sorted(b)} for c, b in blacklists],
        "routes": routes_out,
        "fe_unmatched": fe_unmatched,
        "tables": tables_out,
        "fk_edges": fk_edges,
        "table_usage": {m: dict(c) for m, c in mod_tables.items() if c},
    }
    data["findings"] = findings(data, whitelists, blacklists, modules, graph)
    data["pods_cfg"] = helm_pods(whitelists)
    data["fe_pages"] = frontend_pages(routes_out) if with_app else []
    tmap = test_map(modules, routes_out)
    for m in mods_out:
        m["tests"] = tmap.get(m["id"], [])
        tree = idx.trees.get(m["id"])
        m["doc"] = (ast.get_docstring(tree) or "").strip().split("\n\n")[0].replace("\n", " ") if tree else ""
    for f in data["findings"]:
        sm = re.match(r"Shim `(.+)` has no app importer", f["title"])
        if sm and tmap.get(sm.group(1)):
            f["detail"] = ("Nothing in app/ imports it, but tests still do, so it is not unused yet: " + ", ".join(tmap[sm.group(1)])
                           + ". Point those tests at app.clients, then delete the shim.")
    untested_hot = [m for m in sorted(mods_out, key=lambda m: -(m["churn"] * m["max_cc"]))[:15]
                    if not m["tests"] and m["max_cc"] >= 20]
    for m in untested_hot:
        data["findings"].append({
            "sev": "warning", "title": f"Hotspot `{m['id']}` has no test that references it",
            "detail": f"{m['churn']} commits in 12 months, worst function cc={m['max_cc']}. Add characterization tests before refactoring.",
            "view": "hotspots", "target": m["id"]})
    order = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
    data["findings"].sort(key=lambda f: order[f["sev"]])
    return data


# ── Documentation coverage ────────────────────────────────────────────────────

GENERIC_NAMES = {
    "list", "search", "detail", "info", "bulk", "org", "members", "notes", "map", "views", "export", "alerts",
    "billing", "maintenance", "auth", "email", "activity", "scoring", "metrics", "config", "database", "main",
    "jobs", "admin", "claude", "noga", "shab", "simap", "company", "user", "credits", "tiers", "payments",
    "transactions", "pricing", "_shared", "_types", "llm", "openai", "gemini", "groq", "deepseek", "rescore",
    "clustering", "stopwords", "checkout", "subscription", "webhooks", "persons", "invites", "clusters", "analytics",
    "orgs", "zefix", "crud", "models", "schemas", "note", "boilerplate", "embeddings", "providers", "api", "deps",
}


def _module_tokens(mid: str, last_counts: Counter) -> list[str]:
    """Strings that count as 'this module is documented'. Ambiguous last segments need their parent."""
    parts = mid.split(".")
    toks = [mid, "/".join(parts) + ".py", "app/" + "/".join(parts) + ".py"]
    if len(parts) >= 2:
        toks += [".".join(parts[-2:]), "/".join(parts[-2:]), "/".join(parts[-2:]) + ".py"]
    last = parts[-1]
    if last_counts[last] == 1 and last not in GENERIC_NAMES:
        toks += [last]
    return toks


def doc_coverage(data: dict, written: str) -> dict:
    def mentioned(tokens: list[str]) -> bool:
        return any(re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", written) for t in tokens)

    mods = [m for m in data["modules"]
            if not m["id"].startswith("app.models") and (not m["init"] or m["loc"] >= 30) and m["id"] != "app"]
    last_counts = Counter(m["id"].split(".")[-1] for m in mods)
    cats = {
        "modules": [(m["id"].removeprefix("app."), mentioned(_module_tokens(m["id"].removeprefix("app."), last_counts)), m["loc"]) for m in mods],
        "job types": [(j["id"], mentioned([j["id"]]), 1) for j in data["jobs"]],
        "tables": [(t["name"], mentioned([t["name"]]), 1) for t in data["tables"]],
        "frontend pages": [(p["page"], mentioned(["/app" + p["page"] if not p["page"].startswith("/app") else p["page"], p["page"]]), 1)
                           for p in data.get("fe_pages", []) if p["is_page"] and p["page"] != "/"],
    }
    out = {}
    for k, items in cats.items():
        total_w = sum(w for _, _, w in items) or 1
        out[k] = {
            "total": len(items), "covered": sum(1 for _, c, _ in items if c),
            "pct": round(100 * sum(1 for _, c, _ in items if c) / max(1, len(items))),
            "loc_pct": round(100 * sum(w for _, c, w in items if c) / total_w) if k == "modules" else None,
            "missing": sorted(n for n, c, _ in items if not c),
        }
    return out


def findings(d: dict, whitelists, blacklists, modules, graph) -> list[dict]:
    out: list[dict] = []

    def add(sev, title, detail, view, target=None):
        out.append({"sev": sev, "title": title, "detail": detail, "view": view, "target": target})

    for j in d["jobs"]:
        if not j["pods"]:
            add("critical", f"Job `{j['id']}` runs on no worker pod", "Registered in JOB_HANDLERS but on no JOB_TYPE_WHITELIST.", "jobs", j["id"])
    for u in d["fe_unmatched"]:
        add("critical", f"Frontend calls `{u['path']}` but no backend route matches",
            "Called from " + ", ".join(u["files"][:3]) + ("…" if len(u["files"]) > 3 else ""), "api", u["path"])
    branch_pod = {"mlWorker": "ml-worker", "apiWorker": "api-worker"}
    for c in d["blacklists"]:
        pod = next((v for k, v in branch_pod.items() if c["cond"].endswith(k + ".enabled")), None)
        if pod in whitelists and set(c["jobs"]) != whitelists[pod]:
            nowhere = sorted(set(c["jobs"]) - whitelists[pod])
            twice = sorted(whitelists[pod] - set(c["jobs"]))
            add("serious" if nowhere else "warning", f"Web-pod blacklist out of sync with {pod}",
                f"Applies when only {pod} is enabled. Would run nowhere: {', '.join(nowhere) or 'none'}. "
                f"Would also run on web: {', '.join(twice) or 'none'}.", "jobs", None)
    ups = defaultdict(list)
    for e in d["edges"]:
        if e["up"] and (e["s"], e["t"]) not in g.ALLOWED:
            ups[(g.package_of(e["s"]), g.package_of(e["t"]))].append(e)
    for (a, b), es in sorted(ups.items(), key=lambda x: -len(x[1])):
        add("serious", f"{a} imports up into {b}",
            "; ".join(f"{e['s'].removeprefix('app.')} → {e['t'].removeprefix('app.')}" for e in es), "modules", es[0]["s"])
    for c in d["cycles"]:
        add("serious", f"Import cycle across {len(c)} modules", ", ".join(m.removeprefix("app.") for m in c), "modules", c[0])
    for r in d["routes"]:
        r["dead"] = not r["fe"] and "/admin" not in r["path"] and not r["path"].startswith(("/health", "/metadata"))
    dead = [r for r in d["routes"] if r["dead"]]
    if dead:
        add("warning", f"{len(dead)} non-admin endpoints have no frontend caller",
            "Could be external API, webhooks, or dead code. Filter the API view by “No frontend caller”.", "api", "dead")
    for m in d["modules"]:
        if m["pkg"] == "web (deps/auth/shims)" and m["fan_in"] == 0 and m["loc"] < 15 and not m["init"]:
            add("warning", f"Shim `{m['id']}` has no app importer", "Nothing in app/ or tests/ imports it. Safe to delete.", "modules", m["id"])
    hot = sorted((m for m in d["modules"] if m["churn"] and m["max_cc"]), key=lambda m: -(m["churn"] * m["max_cc"]))[:5]
    for m in hot:
        add("info", f"Hotspot `{m['id']}`",
            f"{m['churn']} commits in 12 months, most complex function cc={m['max_cc']}, {m['loc']} lines.", "hotspots", m["id"])
    for t in d["tables"]:
        if len(t["columns"]) >= 40:
            add("info", f"Wide table `{t['name']}` ({len(t['columns'])} columns)", "Candidate for splitting by concern.", "data", t["name"])
    order = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
    return sorted(out, key=lambda f: order[f["sev"]])
