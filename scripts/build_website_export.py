"""Export the current demo as a standalone website folder."""

from __future__ import annotations

import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "demo"
SITE_DIR = ROOT / "output" / "site"


def main() -> None:
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "styles.css", "app.js", "demo-data.js"):
        shutil.copy2(DEMO_DIR / name, SITE_DIR / name)

    (SITE_DIR / "README.md").write_text(
        "# TDOT StoryMap Website Export\n\n"
        "Open `index.html` in a browser, or serve this folder from any static web host.\n\n"
        "This export ties together the core county map, narrative text, ArcGIS item links, "
        "and dashboard slots used in the screen-recording demo.\n",
        encoding="utf-8",
    )
    print(f"Wrote website export to {SITE_DIR}")


if __name__ == "__main__":
    main()
