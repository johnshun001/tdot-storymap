"""Build static assets for the screen-recording demo page.

The demo page should open directly from disk, so this script writes a JavaScript
file that assigns all data to ``window`` instead of requiring a local web server.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from textwrap import shorten

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tdot_storymap.narrative import generate_draft_narrative


COUNTIES_CSV = ROOT / "data" / "tennessee_counties.csv"
NARRATIVES_DIR = ROOT / "output" / "narratives"
DEMO_DATA = ROOT / "demo" / "demo-data.js"
TIGERWEB_COUNTIES = (
    "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query"
)

OUTPUT_LINKS = {
    "47003": {
        "webmap": "https://www.arcgis.com/home/item.html?id=68f6de439dcc43da9c84165d229bb31d",
        "storymap": "https://www.arcgis.com/home/item.html?id=8d48633de8294a63a8c4f139fdb7efee",
    },
    "47081": {
        "webmap": "https://www.arcgis.com/home/item.html?id=fb4b61f8dc044f8a81af92cdfa88d0e7",
        "storymap": "https://www.arcgis.com/home/item.html?id=8d2a31b508d84515bb17239f605361d9",
    },
    "47175": {
        "webmap": "https://www.arcgis.com/home/item.html?id=f63a7d8959f347949242ef74f816224a",
        "storymap": "https://www.arcgis.com/home/item.html?id=2ca754932d8342f998eac92ef072823b",
    },
}


def county_slug(name: str) -> str:
    return "_".join(str(name).strip().replace(" County", "").split())


def read_county_rows() -> list[dict[str, str]]:
    NARRATIVES_DIR.mkdir(parents=True, exist_ok=True)
    with COUNTIES_CSV.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        name = row["county"]
        narrative_path = NARRATIVES_DIR / f"{county_slug(name)}.txt"
        if narrative_path.exists():
            narrative = narrative_path.read_text(encoding="utf-8").strip()
        else:
            narrative = generate_draft_narrative(row)
            narrative_path.write_text(narrative.strip() + "\n", encoding="utf-8")
        row["narrative"] = narrative
        row["narrative_preview"] = shorten(narrative.replace("\n", " "), width=280, placeholder="...")
        row["links"] = OUTPUT_LINKS.get(row["fips"], {})
    return rows


def fetch_county_geojson(fips_values: list[str]) -> dict:
    quoted = ",".join(f"'{value}'" for value in fips_values)
    params = {
        "where": f"GEOID IN ({quoted})",
        "outFields": "GEOID,NAME,BASENAME",
        "returnGeometry": "true",
        "outSR": "4326",
        "geometryPrecision": "5",
        "f": "geojson",
    }
    response = requests.get(TIGERWEB_COUNTIES, params=params, timeout=30)
    response.raise_for_status()
    payload = response.json()
    if payload.get("type") != "FeatureCollection":
        raise RuntimeError(f"Unexpected TIGERweb response: {payload}")
    if len(payload.get("features") or []) != len(fips_values):
        raise RuntimeError(
            f"TIGERweb returned {len(payload.get('features') or [])} county geometries "
            f"for {len(fips_values)} rows."
        )
    return payload


def main() -> None:
    rows = read_county_rows()
    geojson = fetch_county_geojson([row["fips"] for row in rows])
    payload = {
        "counties": rows,
        "geojson": geojson,
        "generated": {
            "narratives": "output/narratives",
            "log": "counties_log.txt",
            "command": "python main.py --all --data data/tennessee_counties.csv --skip-data-refresh",
            "sources": {
                "population": "U.S. Census Bureau Vintage 2025 county population estimates",
                "boundaries": "Census TIGERweb State_County",
                "roads": "UT CTAS county road miles; TNMap major roads",
            },
        },
    }
    DEMO_DATA.write_text(
        "window.TDOT_DEMO = "
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
    print(f"Wrote {DEMO_DATA}")


if __name__ == "__main__":
    main()
