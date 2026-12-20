"""Pre-render the Mermaid diagrams in docs/arc42/*.md to SVG, so they show in any Markdown preview.

    pip install playwright && playwright install chromium   # once, dev only
    python scripts/render_diagrams.py

For every ```mermaid block the script writes docs/arc42/img/<doc>-<n>.svg and rewrites the block as:

    <!-- diagram: <doc>-<n> -->
    ![<section heading>](img/<doc>-<n>.svg)

    <details><summary>Diagram source (Mermaid)</summary>

    ```mermaid
    …
    ```

    </details>
    <!-- /diagram -->

Edit the Mermaid source inside the block and rerun; the image is regenerated. Idempotent. Mermaid is loaded from
cdnjs inside headless Chromium, so the machine needs network access. Labels are rendered as SVG text (no
foreignObject), with a white background so the images stay readable on dark previews.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "arc42"
IMG = DOCS / "img"
MERMAID_JS = "https://cdnjs.cloudflare.com/ajax/libs/mermaid/11.4.0/mermaid.min.js"

WRAPPED = re.compile(r"<!-- diagram: [\w-]+ -->\n!\[(?P<alt>[^\]]*)\].*?```mermaid\n(?P<src>.*?)```.*?<!-- /diagram -->", re.S)
# An optional `<!-- alt: … -->` line keeps a hand-written alt text across re-renders.
BARE = re.compile(r"(?:<!-- alt: (?P<alt>[^\n]*?) -->\n)?```mermaid\n(?P<src>.*?)```", re.S)

PAGE = f"""<!doctype html><html><head><meta charset="utf-8">
<script src="{MERMAID_JS}"></script></head><body>
<script>
mermaid.initialize({{ startOnLoad: false, securityLevel: "strict", theme: "default",
  fontFamily: "Segoe UI, Helvetica, Arial, sans-serif",
  flowchart: {{ htmlLabels: false, curve: "basis" }}, sequence: {{ mirrorActors: false }} }});
window.renderOne = async (id, src) => {{
  const {{ svg }} = await mermaid.render(id, src);
  // Mermaid's string isn't always well-formed XML; parse it as HTML, then serialise as XML.
  const host = document.createElement("div"); host.innerHTML = svg; document.body.appendChild(host);
  const el = host.querySelector("svg"), vb = el.viewBox.baseVal;
  el.setAttribute("width", Math.ceil(vb.width)); el.setAttribute("height", Math.ceil(vb.height));
  el.setAttribute("style", "background-color:#ffffff");
  const out = new XMLSerializer().serializeToString(el);
  host.remove();
  return out;
}};
</script></body></html>"""


def _heading_before(text: str, pos: int) -> str:
    heads = re.findall(r"^#{1,4}\s+(.+)$", text[:pos], re.M)
    return heads[-1].strip() if heads else "Diagram"


def _launch(p):
    """Playwright's own Chromium, else installed Chrome, else any Chromium already in the Playwright cache."""
    try:
        return p.chromium.launch()
    except Exception as first:
        try:
            return p.chromium.launch(channel="chrome")
        except Exception:
            cache = Path.home() / ("AppData/Local/ms-playwright" if sys.platform == "win32" else ".cache/ms-playwright")
            exe = "chrome.exe" if sys.platform == "win32" else "chrome"
            found = sorted(cache.glob(f"chromium-*/chrome-*/{exe}"))
            if not found:
                raise first
            return p.chromium.launch(executable_path=str(found[-1]))


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright is not installed: pip install playwright && playwright install chromium", file=sys.stderr)
        return 1
    IMG.mkdir(exist_ok=True)
    written: set[str] = set()
    failures: list[str] = []
    with sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_page()
        page.set_content(PAGE)
        page.wait_for_function("() => !!(window.mermaid && window.renderOne)")
        for md in sorted(DOCS.glob("*.md")):
            text = md.read_text(encoding="utf-8")
            # Normalise: unwrap previously rendered blocks back to bare fences, then wrap them all afresh.
            text = WRAPPED.sub(lambda m: f"<!-- alt: {m.group('alt')} -->\n```mermaid\n" + m.group("src") + "```", text)
            n = 0

            def wrap(m: re.Match) -> str:
                nonlocal n
                n += 1
                name = f"{md.stem}-{n}"
                try:
                    svg = page.evaluate("([id, src]) => window.renderOne(id, src)", [f"d{name.replace('-', '_')}", m.group("src")])
                    (IMG / f"{name}.svg").write_text(svg, encoding="utf-8")
                except Exception as exc:  # keep going: report every broken diagram, keep its old SVG
                    failures.append(f"{name}: {str(exc).splitlines()[0][:200]}")
                written.add(f"{name}.svg")
                alt = (m.group("alt") or _heading_before(m.string, m.start())).replace("[", "(").replace("]", ")")
                return (f"<!-- diagram: {name} -->\n![{alt}](img/{name}.svg)\n\n"
                        f"<details><summary>Diagram source (Mermaid)</summary>\n\n"
                        f"```mermaid\n{m.group('src')}```\n\n</details>\n<!-- /diagram -->")

            new = BARE.sub(wrap, text)
            if new != md.read_text(encoding="utf-8"):
                md.write_text(new, encoding="utf-8")
            if n:
                print(f"{md.name}: {n} diagram(s)")
        browser.close()
    if failures:
        print("\nDiagrams that failed to render (old SVG kept):", *failures, sep="\n  ", file=sys.stderr)
    for stale in IMG.glob("*.svg"):
        if stale.name not in written:
            stale.unlink()
            print(f"removed stale {stale.name}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
