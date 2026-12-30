"""Compare the screenshots of two versions and write the comment for the pull request.

Usage: python e2e/report.py <before> <after> <out> <base url of the published pictures>

The pictures come from a pull request, so they are not trusted: only plain file names count, and
every picture is decoded and written again before it is published.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, ImageChops

MARKER = "<!-- test-copy -->"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{0,60}")
MAX_SHOWN = 20


def pictures(folder: Path) -> dict[str, Image.Image]:
    found = {}
    for path in sorted(folder.glob("*.png")):
        if NAME.fullmatch(path.stem):
            with Image.open(path, formats=["PNG"]) as image:
                found[path.stem] = image.convert("RGB")
    return found


def looks_different(before: Image.Image, after: Image.Image) -> bool:
    """Ignores the tiny differences that two runs of the same version have."""
    if before.size != after.size:
        return True
    histogram = ImageChops.difference(before, after).convert("L").histogram()
    return sum(histogram[24:]) >= 10


def write_report(before_dir: Path, after_dir: Path, out: Path, url: str) -> str:
    before, after = pictures(before_dir), pictures(after_dir)
    changed = [n for n in after if n in before and looks_different(before[n], after[n])]
    new = [n for n in after if n not in before]
    gone = [n for n in before if n not in after]
    same = len(after) - len(changed) - len(new)

    def picture(image: Image.Image, name: str, version: str) -> str:
        file = f"{name.replace(' ', '-').lower()}-{version}.png"
        image.save(out / file)
        return f'<a href="{url}/{file}"><img src="{url}/{file}" width="420"></a>'

    out.mkdir(parents=True, exist_ok=True)
    lines = [MARKER, "### What users will see", ""]
    if changed:
        lines += ["| Screen | Before | After |", "|---|---|---|"]
        for n in changed[:MAX_SHOWN]:
            old, now = (
                picture(before[n], n, "before"),
                picture(after[n], n, "after"),
            )
            lines.append(f"| {n} | {old} | {now} |")
        lines.append("")
    if new:
        lines += ["| New picture | |", "|---|---|"]
        lines += [f"| {n} | {picture(after[n], n, 'after')} |" for n in new[:MAX_SHOWN]]
        lines.append("")
    if max(len(changed), len(new)) > MAX_SHOWN:
        lines += [f"Only the first {MAX_SHOWN} are shown.", ""]
    if gone:
        lines += [f"No picture any more: {', '.join(gone)}.", ""]
    if not after:
        lines += ["There are no pictures, because the app copy did not get that far."]
    elif not (changed or new or gone):
        lines += [f"Nothing looks different on the {same} screens that were compared."]
    elif same:
        lines += [f"{same} other screens look the same as before."]
    lines += ["", "_Pictures of a temporary copy of the app with made-up companies._"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    _before, _after, _out, _url = sys.argv[1:]
    print(write_report(Path(_before), Path(_after), Path(_out), _url))
