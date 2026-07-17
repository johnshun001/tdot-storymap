"""Build a statewide Tennessee county profile CSV for the demo and CLI.

The generated CSV keeps the original hand-tuned demo rows for Bedford,
Hickman, and Van Buren, then fills the remaining Tennessee counties from public
sources:

* U.S. Census Bureau county population estimates, Vintage 2025
* UT CTAS county data table for county road miles and local context
* TNMap major-roads service for intersecting Interstate, U.S., and state routes
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
import requests


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_CSV = ROOT / "data" / "tennessee_counties.csv"

CENSUS_POP_URL = (
    "https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/"
    "counties/totals/co-est2025-alldata.csv"
)
CTAS_URL = "https://www.ctas.tennessee.edu/county-data"
TIGER_COUNTIES_QUERY = (
    "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
    "State_County/MapServer/1/query"
)
TNMAP_MAJOR_ROADS_QUERY = (
    "https://tnmap.tn.gov/arcgis/rest/services/TRANSPORTATION/"
    "MAJOR_ROADS/MapServer/0/query"
)

HAND_TUNED_ROWS: dict[str, dict[str, str]] = {
    "Bedford": {
        "population": "51000",
        "road_miles": "1180",
        "major_routes": "US 231; US 41A; SR 64",
        "median_income": "62000",
        "employment_base": "manufacturing, agriculture, health care, local services",
        "economic_context": (
            "Shelbyville anchors local employment while residents also travel to "
            "nearby regional job centers."
        ),
        "land_use_notes": (
            "A mix of small city development, farmland, rural residential areas, "
            "and stream corridors shapes travel patterns."
        ),
        "demo_notes": "Original demo row preserved for the screen-recording profile.",
    },
    "Hickman": {
        "population": "26000",
        "road_miles": "1010",
        "major_routes": "I-40; SR 46; SR 100",
        "median_income": "56000",
        "employment_base": "agriculture, forestry, small business, commuting",
        "economic_context": (
            "Interstate access and county-seat services support both through "
            "travel and daily local trips."
        ),
        "land_use_notes": (
            "Large rural parcels, forested areas, river corridors, and scattered "
            "communities create longer trips for services."
        ),
        "demo_notes": "Original demo row preserved for the screen-recording profile.",
    },
    "Van Buren": {
        "population": "6500",
        "road_miles": "390",
        "major_routes": "SR 30; SR 111",
        "median_income": "48000",
        "employment_base": "tourism, public services, small business, agriculture",
        "economic_context": (
            "Small population scale and recreation-oriented travel make reliable "
            "connections to nearby service centers important."
        ),
        "land_use_notes": (
            "Mountain and plateau terrain, parks, forests, and dispersed "
            "settlement affect route choices and maintenance needs."
        ),
        "demo_notes": "Original demo row preserved for the screen-recording profile.",
    },
}

FIELDNAMES = [
    "county",
    "fips",
    "population",
    "road_miles",
    "major_routes",
    "median_income",
    "employment_base",
    "economic_context",
    "land_use_notes",
    "demo_notes",
    "population_source",
    "road_miles_source",
    "major_routes_source",
    "development_district",
    "incorporated_places",
    "population_density_2020",
]

REGIONAL_CONTEXT = {
    "East Tennessee Development District": {
        "employment": "local services, public-sector activity, manufacturing, health care, tourism, and commuting",
        "land": (
            "Ridges, valleys, river corridors, small cities, and rural settlement "
            "patterns shape local access and route choices."
        ),
    },
    "First Tennessee Development District": {
        "employment": "health care, education, manufacturing, tourism, local services, and commuting",
        "land": (
            "Appalachian ridges, river valleys, older town centers, and dispersed "
            "rural communities influence travel distances and network redundancy."
        ),
    },
    "Greater Nashville Regional Council": {
        "employment": "regional commuting, logistics, local services, construction, health care, and small business",
        "land": (
            "A mix of suburban growth, small towns, farmland, and rural residential "
            "areas creates changing travel demand along regional corridors."
        ),
    },
    "Memphis Area Association of Governments": {
        "employment": "logistics, agriculture, manufacturing, local services, and regional commuting",
        "land": (
            "Delta lowlands, agricultural areas, river corridors, and growing edge "
            "communities shape freight movement and access to services."
        ),
    },
    "Northwest Tennessee Development District": {
        "employment": "agriculture, manufacturing, education, local services, and small business",
        "land": (
            "Agricultural landscapes, small towns, river bottoms, and dispersed "
            "settlement patterns create a broad rural road-maintenance context."
        ),
    },
    "South Central Tennessee Development District": {
        "employment": "manufacturing, agriculture, public services, local services, and regional commuting",
        "land": (
            "Small cities, farmland, stream corridors, and rural residential areas "
            "shape trips between local service centers and regional destinations."
        ),
    },
    "Southeast Tennessee Development District": {
        "employment": "manufacturing, tourism, public services, agriculture, and commuting",
        "land": (
            "Valley-and-ridge terrain, river corridors, foothills, and small-town "
            "settlement patterns affect route choices and infrastructure upkeep."
        ),
    },
    "Southwest Tennessee Development District": {
        "employment": "agriculture, manufacturing, health care, education, local services, and commuting",
        "land": (
            "Rural communities, agricultural land, forested areas, and river "
            "corridors shape longer trips to jobs, schools, health care, and shopping."
        ),
    },
    "Upper Cumberland Development District": {
        "employment": "public services, tourism, agriculture, manufacturing, small business, and commuting",
        "land": (
            "Plateau terrain, rural communities, forested land, recreation areas, "
            "and stream corridors influence route reliability and maintenance needs."
        ),
    },
}


def clean_county_name(value: str) -> str:
    return re.sub(r"\s+County$", "", str(value).strip(), flags=re.IGNORECASE)


def format_number(value: Any, *, decimals: int = 0) -> str:
    if pd.isna(value):
        return ""
    number = float(value)
    if decimals == 0:
        return str(int(round(number)))
    return f"{number:.{decimals}f}".rstrip("0").rstrip(".")


def fetch_population() -> dict[str, dict[str, str]]:
    df = pd.read_csv(CENSUS_POP_URL, dtype={"STATE": str, "COUNTY": str}, encoding="latin1")
    tn = df[(df["STATE"] == "47") & (df["COUNTY"] != "000")].copy()
    rows: dict[str, dict[str, str]] = {}
    for _, row in tn.iterrows():
        county = clean_county_name(row["CTYNAME"])
        fips = f"{row['STATE'].zfill(2)}{row['COUNTY'].zfill(3)}"
        rows[county] = {
            "county": county,
            "fips": fips,
            "population": format_number(row["POPESTIMATE2025"]),
            "population_source": "U.S. Census Bureau Vintage 2025 county population estimate",
        }
    return rows


def fetch_ctas() -> dict[str, dict[str, str]]:
    df = pd.read_html(CTAS_URL)[0]
    rows: dict[str, dict[str, str]] = {}
    for _, row in df.iterrows():
        county = clean_county_name(row["Title"])
        road_miles = format_number(row["County Road Miles"], decimals=2)
        density = format_number(row["2020 Population per Square Mile"], decimals=2)
        district = str(row.get("Development District") or "").strip()
        places = "" if pd.isna(row.get("Incorporated Cities or Towns")) else str(row["Incorporated Cities or Towns"])
        rows[county] = {
            "road_miles": road_miles,
            "road_miles_source": "UT CTAS County Road Miles",
            "development_district": district,
            "incorporated_places": places,
            "population_density_2020": density,
        }
    return rows


def fetch_county_geometry(fips: str) -> dict[str, Any]:
    response = requests.get(
        TIGER_COUNTIES_QUERY,
        params={
            "where": f"GEOID='{fips}'",
            "outFields": "GEOID,NAME",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "json",
        },
        timeout=45,
    )
    response.raise_for_status()
    payload = response.json()
    features = payload.get("features") or []
    if not features:
        raise RuntimeError(f"No Census TIGERweb geometry returned for {fips}.")
    return features[0]["geometry"]


def route_label(attributes: dict[str, Any]) -> str | None:
    route_type = str(attributes.get("SHIELD_TYP") or "").strip().upper()
    route_number = str(attributes.get("SHIELD_NUM") or "").strip().upper()
    if not route_type or not route_number:
        return None
    if route_type == "I":
        return f"I-{route_number}"
    if route_type in {"US", "SR"}:
        return f"{route_type} {route_number}"
    return f"{route_type} {route_number}"


def route_sort_key(item: tuple[str, int]) -> tuple[int, int, str]:
    label, count = item
    if label.startswith("I-"):
        priority = 0
    elif label.startswith("US "):
        priority = 1
    elif label.startswith("SR "):
        priority = 2
    else:
        priority = 3
    return (-count, priority, label)


def fetch_major_routes(fips: str) -> str:
    geometry = fetch_county_geometry(fips)
    response = requests.post(
        TNMAP_MAJOR_ROADS_QUERY,
        data={
            "where": "1=1",
            "geometry": json.dumps(geometry),
            "geometryType": "esriGeometryPolygon",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "returnGeometry": "false",
            "outFields": "SHIELD_TYP,SHIELD_NUM",
            "resultRecordCount": "2000",
            "f": "json",
        },
        timeout=45,
    )
    response.raise_for_status()
    payload = response.json()
    if "error" in payload:
        raise RuntimeError(f"TNMap route query failed for {fips}: {payload['error']}")

    counts: Counter[str] = Counter()
    for feature in payload.get("features") or []:
        label = route_label(feature.get("attributes") or {})
        if label:
            counts[label] += 1

    preferred = [item for item in counts.items() if item[1] >= 2]
    selected = preferred or list(counts.items())
    return "; ".join(label for label, _ in sorted(selected, key=route_sort_key)[:5])


def place_names(value: str, *, limit: int = 4) -> list[str]:
    matches = re.findall(r"([^,]+?)\s*\(([\d,]+)\)", value or "")
    parsed = [(name.strip(), int(pop.replace(",", ""))) for name, pop in matches]
    parsed.sort(key=lambda item: item[1], reverse=True)
    return [name for name, _ in parsed[:limit]]


def sentence_join(items: list[str]) -> str:
    if not items:
        return "local communities"
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def context_for_row(row: dict[str, str]) -> dict[str, str]:
    district = row.get("development_district") or ""
    context = REGIONAL_CONTEXT.get(
        district,
        {
            "employment": "local services, public-sector activity, small business, agriculture, and commuting",
            "land": "Rural settlement patterns, small towns, and regional corridors shape travel needs.",
        },
    )
    places = sentence_join(place_names(row.get("incorporated_places", "")))
    routes = row.get("major_routes") or "regional routes"
    density = row.get("population_density_2020")
    demo_note = f"CTAS lists a 2020 density of {density} residents per square mile" if density else ""
    return {
        "employment_base": context["employment"],
        "economic_context": (
            f"Incorporated places such as {places} anchor daily services, while {routes} "
            "support commuting, freight movement, and access to regional destinations."
        ),
        "land_use_notes": context["land"],
        "demo_notes": demo_note,
    }


def build_rows() -> list[dict[str, str]]:
    population_rows = fetch_population()
    ctas_rows = fetch_ctas()
    output_rows: list[dict[str, str]] = []

    for county in sorted(population_rows):
        row = {field: "" for field in FIELDNAMES}
        row.update(population_rows[county])
        row.update(ctas_rows.get(county, {}))
        row["major_routes"] = fetch_major_routes(row["fips"])
        row["major_routes_source"] = "TNMap TRANSPORTATION/MAJOR_ROADS spatial intersection"
        row.update(context_for_row(row))

        if county in HAND_TUNED_ROWS:
            row.update(HAND_TUNED_ROWS[county])
            row["population_source"] = "Original demo seed row"
            row["road_miles_source"] = "Original demo seed row"
            row["major_routes_source"] = "Original demo seed row"

        output_rows.append(row)
        print(f"{len(output_rows):02d}/95 {county}")

    if len(output_rows) != 95:
        raise RuntimeError(f"Expected 95 Tennessee counties, wrote {len(output_rows)}.")
    return output_rows


def main() -> None:
    rows = build_rows()
    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
