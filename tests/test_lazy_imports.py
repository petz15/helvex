"""Function-local `from app.… import …` statements must resolve.

They only run when the function runs, so a typo or a deleted module stays hidden until a user hits that
code path. `GET /companies/export.csv` imported the non-existent `app.schemas.job` after charging credits.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _function_local_imports():
    for path in sorted((ROOT / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith("app"):
                    yield path.relative_to(ROOT).as_posix(), node.lineno, node.module, [a.name for a in node.names]


def test_function_local_app_imports_resolve():
    broken = []
    seen: set[tuple[str, str]] = set()
    for file, line, module, names in _function_local_imports():
        try:
            mod = importlib.import_module(module)
        except ImportError as exc:
            broken.append(f"{file}:{line} from {module} import … → {exc}")
            continue
        for name in names:
            if (module, name) in seen or name == "*":
                continue
            seen.add((module, name))
            if hasattr(mod, name):
                continue
            try:
                importlib.import_module(f"{module}.{name}")
            except ImportError:
                broken.append(f"{file}:{line} from {module} import {name} → no such name")
    assert not broken, "Function-local imports that would fail at runtime:\n" + "\n".join(broken)
