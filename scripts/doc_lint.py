"""Mechanical documentation checks: the cheap first pass before a human or AI review.

    python scripts/doc_lint.py                       # all of docs/arc42 + REVIEW_GUIDE.md
    python scripts/doc_lint.py docs/arc42/05b-*.md   # specific files
    python scripts/doc_lint.py --json                # machine-readable

Checks
  unknown-name    `backticked` identifiers that appear nowhere in the code, infra, tests or scripts, and paths
                  that don't exist on disk (likely renamed, misspelled or invented). Docs never vouch for names.
  long-sentence   prose sentences over 35 words
  long-paragraph  prose paragraphs over 120 words
  wide-table      tables with more than 6 columns
  long-cell       table cells over 200 characters (move detail to prose or a linked doc)
  undefined-term  ALL-CAPS acronyms not in the glossary and not expanded in the same doc
  no-lead         a document or ## section that starts with a table or diagram instead of a sentence

It reports; it never edits. Exit code is 0, since these are review inputs, not gates.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = sorted((ROOT / "docs" / "arc42").glob("*.md")) + [ROOT / "docs" / "REVIEW_GUIDE.md"]
CORPUS_DIRS = ["app", "frontend", "infra", "tests", "scripts", "alembic", ".github"]
CORPUS_EXT = {".py", ".ts", ".tsx", ".yaml", ".yml", ".tf", ".tpl", ".json", ".toml", ".sh", ".txt", ".ini", ".cfg"}

# Acronyms every reader of this repo knows; everything else must be in the glossary or expanded.
COMMON_ACRONYMS = {
    "API", "HTTP", "HTTPS", "URL", "UI", "DB", "SQL", "JSON", "CSV", "PDF", "HTML", "CSS", "JS", "CI", "CD", "PR",
    "ID", "UUID", "S3", "TLS", "SSE", "REST", "SOAP", "JWT", "OAuth", "CPU", "RAM", "OS", "LB", "DNS", "IP", "CLI",
    "ORM", "DTO", "AI", "LLM", "ML", "NER", "HA", "DR", "WAL", "CHF", "EN", "DE", "FR", "IT", "UTC", "SSR", "CORS",
    "SMTP", "SFTP", "ARM", "TODO", "AND", "OR", "NOT", "NULL", "AG", "GmbH", "SME", "SMEs", "GDPR", "FADP", "CVE",
    "CVEs", "ADR", "ADRs", "IO", "VAT", "PLZ", "HR", "TTL", "SKIP", "LOCKED", "UPDATE", "SELECT", "WHERE", "FOR",
    "RETURNING", "LIMIT", "OFFSET", "JSONB", "SSRF", "CRUD", "CNPG", "K3s", "GB", "MB", "KB", "GiB", "Gi", "PK", "FK",
    "GET", "POST", "PUT", "PATCH", "DELETE", "SIGTERM", "SIGKILL", "VS", "IPs", "URLs", "APIs", "RUNBOOK", "README", "ROADMAP", "C4", "UML", "TB", "LR",
}
ROW_ID = re.compile(r"^[A-Z]{1,2}\d+$")  # table row ids: R1, Q3, I12, F2, L2


def corpus_words(exclude: set[Path]) -> set[str]:
    words: set[str] = set()
    for d in CORPUS_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.suffix not in CORPUS_EXT or p in exclude or "node_modules" in p.parts or "__pycache__" in p.parts:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            words.add(p.stem)
            words.add(p.name)
            for tok in re.findall(r"[A-Za-z_][\w.\-/]*\w|[A-Za-z_]", text):
                words.add(tok)
                words.update(re.split(r"[./]", tok))  # `shab_import` lives inside `app.services.registry.shab_import`
    # Dotted module paths as written in docs (`crud.company`, `routes.ops_settings`): every suffix of a real module path.
    for py in (ROOT / "app").rglob("*.py"):
        parts = list(py.relative_to(ROOT).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        for k in range(len(parts)):
            words.add(".".join(parts[k:]))
            if parts[k] == "api" and k + 1 < len(parts):
                words.add(".".join(parts[k + 1:]))
    return words


def glossary_terms() -> set[str]:
    g = ROOT / "docs" / "arc42" / "12-glossary.md"
    if not g.exists():
        return set()
    terms: set[str] = set()
    text = g.read_text(encoding="utf-8")
    for t in re.findall(r"\*\*([^*]+)\*\*", text):
        terms.update(x.strip() for x in t.split("/"))
    terms.update(re.findall(r"[A-Z][A-Z_]{2,}", text))  # enum values listed in definitions (MATCH_UID, UNKNOWN …)
    return terms


def _strip_code(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def _known(token: str, words: set[str]) -> bool:
    """A backticked token is known if it, or each of its meaningful parts, occurs in the corpus."""
    t = token.strip().strip("()").rstrip(",.:")
    if not t or " " in t or len(t) < 3:
        return True
    if t.startswith(("/", "http", "#", "--", "[")) or any(c in t for c in "{}<>=*|$\\\"'"):
        return True  # URL paths, flags, templates, expressions: not names
    if "/" in t or re.search(r"\.(py|md|ts|tsx|yaml|yml|json|sh|html|svg|tf)$", t):
        p = t.lstrip("./")
        if any((ROOT / base / p).exists() for base in ("", "app", "docs", "docs/arc42", "frontend", "frontend/src")) \
                or any(ROOT.glob(f"**/{Path(p).name}")):
            return True
        # not a file: may still be a name with a slash (`PaymentPage/Initialize`, an API operation)
    if re.fullmatch(r"[\d.%,:x-]+", t):
        return True
    if t in words:
        return True
    parts = [p for p in re.split(r"[./]", t) if p and p not in {"py", "md", "ts", "tsx", "yaml", "app"}]
    return bool(parts) and all(p in words for p in parts)


def lint(path: Path, words: set[str], glossary: set[str]) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    rel = path.relative_to(ROOT).as_posix()
    issues: list[dict] = []

    def add(kind: str, line: int, msg: str):
        issues.append({"file": rel, "line": line, "check": kind, "message": msg})

    lines = text.splitlines()
    in_code = False
    for i, line in enumerate(lines, 1):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        for tok in re.findall(r"`([^`]+)`", line):
            if not _known(tok, words):
                add("unknown-name", i, f"`{tok}` appears nowhere in code, infra, tests or scripts")
        if line.startswith("|") and not re.match(r"^\|[\s|:-]+\|$", line):
            for cell in line.strip().strip("|").split("|"):
                if len(cell.strip()) > 200:
                    add("long-cell", i, f"{len(cell.strip())}-char table cell: \"{cell.strip()[:60]}…\"")
        if line.startswith("|") and line.count("|") - 1 > 6 and not re.match(r"^\|[\s|:-]+\|$", line):
            if i == 1 or not lines[i - 2].startswith("|"):
                add("wide-table", i, f"table with {line.count('|') - 1} columns; consider splitting")

    prose = _strip_code(text)
    paragraphs = re.split(r"\n\s*\n", prose)
    line_of = {}
    pos = 0
    for para in paragraphs:
        idx = text.find(para[:40], pos) if para.strip() else -1
        line_of[id(para)] = text.count("\n", 0, idx) + 1 if idx >= 0 else 0
        pos = max(pos, idx)
    for para in paragraphs:
        p = para.strip()
        if not p or p.startswith(("|", "#", "<", "!", ">", "- ", "* ", "1.", "```")):
            continue
        clean = re.sub(r"`[^`]*`", "X", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", p))
        n_words = len(clean.split())
        if n_words > 120:
            add("long-paragraph", line_of[id(para)], f"paragraph of {n_words} words; split it or use a list")
        for s in re.split(r"(?<=[.!?])\s+", clean):
            w = len(s.split())
            if w > 35:
                add("long-sentence", line_of[id(para)], f"{w}-word sentence: \"{s[:90]}…\"")

    expanded = set(re.findall(r"\(([A-Z][A-Za-z0-9]{1,8})\)", prose))
    for acro in sorted(set(re.findall(r"(?<![\w`/.-])([A-Z][A-Z0-9]{1,6}s?)(?![\w`/.-])", re.sub(r"`[^`]*`", "", prose)))):
        if ROW_ID.match(acro) or acro in COMMON_ACRONYMS or acro in glossary or acro.rstrip("s") in glossary or acro in expanded:
            continue
        ln = next((k for k, txt in enumerate(lines, 1) if re.search(rf"\b{re.escape(acro)}\b", txt)), 0)
        add("undefined-term", ln, f"{acro} is not in the glossary and not expanded in this doc")

    # Lead sentence: the doc title and each ## section should open with prose.
    for m in re.finditer(r"^(#{1,2}) .+$", text, re.M):
        after = text[m.end():].lstrip("\n")
        first = after.split("\n", 1)[0].strip()
        if first.startswith(("|", "<!-- diagram", "```mermaid", "![")):
            add("no-lead", text.count("\n", 0, m.start()) + 1, f"\"{m.group(0)[:60]}\" opens with a table or diagram; add one sentence saying what it shows")
    return issues


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    files = [Path(f).resolve() for f in args.files] if args.files else DEFAULT
    words = corpus_words(exclude=set())
    glossary = glossary_terms()
    all_issues = [i for f in files for i in lint(f, words, glossary)]
    if args.json:
        json.dump(all_issues, sys.stdout, indent=1, ensure_ascii=False)
        return 0
    by_file: dict[str, list[dict]] = {}
    for i in all_issues:
        by_file.setdefault(i["file"], []).append(i)
    for f in files:
        rel = f.relative_to(ROOT).as_posix()
        items = by_file.get(rel, [])
        print(f"\n{rel}: {len(items)} issue(s)")
        for i in sorted(items, key=lambda x: (x["check"], x["line"])):
            print(f"  {i['line']:>4}  {i['check']:<15} {i['message']}")
    counts: dict[str, int] = {}
    for i in all_issues:
        counts[i["check"]] = counts.get(i["check"], 0) + 1
    print("\nTotal:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
