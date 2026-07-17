"""Run local accessibility/StoryMap QA checks for the Smokeywood preview."""

from __future__ import annotations

import csv
import json
import re
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "demo" / "smokeywood_arcgis_map.html"
OUTPUT_DIR = ROOT / "output" / "storymap_factory" / "smokeywood_gatlinburg"


class PreviewParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.images: list[dict[str, str]] = []
        self.buttons: list[dict[str, str]] = []
        self.tables = 0
        self.th_count = 0
        self.aria_labels = 0
        self.lang = ""
        self.title_text = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key: value or "" for key, value in attrs}
        if tag == "html":
            self.lang = attrs_dict.get("lang", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "img":
            self.images.append(attrs_dict)
        elif tag == "button":
            self.buttons.append(attrs_dict)
        elif tag == "table":
            self.tables += 1
        elif tag == "th":
            self.th_count += 1
        if "aria-label" in attrs_dict:
            self.aria_labels += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data.strip()


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html = PREVIEW.read_text(encoding="utf-8")
    parser = PreviewParser()
    parser.feed(html)

    alt_rows = read_csv(OUTPUT_DIR / "alt_text.csv")
    production_rows = read_csv(OUTPUT_DIR / "production_map_slots.csv")
    tank_rows = read_csv(ROOT / "data" / "smokeywood" / "tank_sites.csv")

    checks = [
        check("html_lang", bool(parser.lang), f"html lang={parser.lang!r}"),
        check("page_title", bool(parser.title_text), parser.title_text or "missing title"),
        check("image_alt_text", all(img.get("alt", "").strip() for img in parser.images), f"{len(parser.images)} images checked"),
        check("aria_labels_present", parser.aria_labels >= 2, f"{parser.aria_labels} aria-label attributes"),
        check("button_states", all("aria-pressed" in button for button in parser.buttons), f"{len(parser.buttons)} map-mode buttons"),
        check("table_headers", parser.tables >= 2 and parser.th_count >= 6, f"{parser.tables} tables, {parser.th_count} header cells"),
        check("alt_text_inventory", len(alt_rows) >= 10 and all(row.get("alt_text", "").strip() for row in alt_rows), f"{len(alt_rows)} rows"),
        check("production_30_slots", len(production_rows) == 30, f"{len(production_rows)} production slots"),
        check("tank_model_output", len(tank_rows) == 12 and all(row.get("suitability_score") for row in tank_rows), f"{len(tank_rows)} generated tank sites"),
        check("demo_data_caveats", "Draft preview only" in html and "demo" in html.lower(), "draft/demo language present"),
        check("inline_source_area", "Sources and caveats" in html, "sources section present"),
    ]

    report = {
        "preview": str(PREVIEW),
        "summary": {
            "passed": sum(1 for item in checks if item["passed"]),
            "failed": sum(1 for item in checks if not item["passed"]),
            "total": len(checks),
        },
        "checks": checks,
        "external_tools": [
            {
                "name": "WebAIM WAVE",
                "url": "https://wave.webaim.org/",
                "use": "Run against a public StoryMap URL, or use the browser extension for local/private drafts.",
            },
            {
                "name": "Esri ArcGIS StoryMaps accessibility guidance",
                "url": "https://doc.esri.com/en/arcgis-storymaps/latest/learn/accessibility-guidance.html",
                "use": "Manual review checklist for map alt text, media descriptions, and StoryMap structure.",
            },
        ],
        "manual_checks_required": [
            "Keyboard navigation through ArcGIS map widgets.",
            "Screen-reader reading order in the final ArcGIS StoryMap builder output.",
            "Color contrast in the final published StoryMap theme.",
            "Alt text entry inside ArcGIS item settings after real web maps are created.",
        ],
    }
    (OUTPUT_DIR / "ada_automation_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_markdown_report(report, OUTPUT_DIR / "ada_automation_report.md")
    print(json.dumps(report["summary"], indent=2))
    return 1 if report["summary"]["failed"] else 0


def check(name: str, passed: bool, detail: str) -> dict[str, object]:
    return {"name": name, "passed": passed, "detail": detail}


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_markdown_report(report: dict[str, object], path: Path) -> None:
    lines = [
        "# Smokeywood ADA Automation Report",
        "",
        f"Preview: `{report['preview']}`",
        "",
        "## Summary",
        "",
        f"- Passed: {report['summary']['passed']}",
        f"- Failed: {report['summary']['failed']}",
        f"- Total: {report['summary']['total']}",
        "",
        "## Automated Checks",
        "",
    ]
    for item in report["checks"]:
        marker = "x" if item["passed"] else " "
        lines.append(f"- [{marker}] `{item['name']}` - {item['detail']}")
    lines.extend(["", "## External Tools To Run", ""])
    for tool in report["external_tools"]:
        lines.append(f"- {tool['name']}: {tool['url']} - {tool['use']}")
    lines.extend(["", "## Manual Checks Required", ""])
    for item in report["manual_checks_required"]:
        lines.append(f"- [ ] {item}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
