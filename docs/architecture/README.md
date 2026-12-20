# Current-state architecture views

Generated from the code by [`scripts/gen_arch_docs.py`](../../scripts/gen_arch_docs.py). **Do not edit the generated
files by hand.** Regenerate them instead:

```bash
python scripts/gen_arch_docs.py            # needs the venv: ERD and routes import app
python scripts/gen_arch_docs.py --no-erd   # stdlib only; skips ERD, routes and table attribution
```

## Interactive viewer: `index.html`

Open [index.html](index.html) in a browser. It is self-contained, with the data inlined, and loads Cytoscape and d3
from cdnjs. It has seven views:

| View | Shows | Use it to find |
|---|---|---|
| Overview | Totals and a ranked list of findings, each linking to its view | What to fix first |
| Layers | Package graph stacked by layer. Upward imports are red and dashed | Lower layers that know about higher ones |
| Modules | Ego graph: importers on the left, imports on the right. Also the import cycles | The blast radius of a module, and how to break a cycle |
| Hotspots | Commits (12 months) × worst function complexity per file, a LOC treemap, and the most complex functions | Where simplification pays off first |
| Jobs | Job type → handler → pods → API/UI references → tables reached. Also whitelist/blacklist drift | Jobs no pod runs, pod-config drift, what a job touches |
| API | Every FastAPI route matched to frontend `/api/v1/…` calls, with tables reached | Dead endpoints and frontend calls that 404 |
| Data | ERD (click a table for a focused view and full column list) and a table × package usage matrix | Wide tables, and tables that too many packages know about |

## Sources

| File | Source of truth |
|---|---|
| [layers.md](layers.md), [jobs.md](jobs.md), [erd.md](erd.md) | Grep-friendly text versions of the same facts |
| [data.json](data.json) | Everything the viewer shows, for scripts or LLMs |
| `scripts/arch_data.py` | Extraction for the viewer |
| `scripts/arch_viewer.html` | Viewer template (`__ARCH_DATA__` is replaced by `data.json`) |

## How the extraction works

- **Imports**: `ast` over `app/**/*.py`, including function-local imports. Edges out of `__init__` re-export facades are
  excluded from cycle and layer analysis. Otherwise `from app import crud` fuses everything into one cycle.
- **Layers** (low → high): core (`config`, `database`, `logging_setup`, `metrics`) < models < schemas/clients < crud <
  services < web (`api/deps`, `auth`, shims) / api.routes < entrypoints. Allowed exceptions are in `ALLOWED`.
- **Complexity**: cyclomatic per function/method from the AST. **Churn**: `git log --since=12.months.ago`.
- **Tables reached**: a light call graph that follows `crud.x()`, `from m import f; f()` and `mod.f()` up to 4 calls deep.
  A table counts as touched when a function names its model class or uses the table name in raw SQL. Method calls on
  objects are not followed, so treat this as a lower bound. `job_runs` and `job_run_events` are omitted from jobs.
- **Pods**: `JOB_TYPE_WHITELIST` / `JOB_TYPE_BLACKLIST` from `infra/charts/helvex/templates/`.
- **Routes**: walked from the live FastAPI app (nested `include_router` included). Frontend calls are string literals
  starting with `/api/v1/` in `frontend/src`. A `${…}` segment matches any path parameter, and a trailing `${qs}` is
  treated as a query string. Calls built entirely at runtime are missed.

## LLM review pass

Deterministic extraction gives the facts. Use an LLM to interpret them, not to discover edges. Suggested prompt:

> Read docs/architecture/data.json (findings, edges with up=true, cycles, functions). For each upward import and cycle,
> open the importing code and propose the smallest move that removes it. Rank the proposals by payoff and risk. Then list
> job types and routes that look like near-duplicates and could share a handler.
