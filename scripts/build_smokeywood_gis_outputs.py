"""Generate Smokeywood demo GIS/model outputs from repeatable inputs.

This does not claim to be a final wildfire model. It creates transparent,
auditable planning layers so the demo no longer depends on hand-placed dots.
Final publication still needs verified source layers and professional review.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "smokeywood"
OUTPUT_DIR = ROOT / "output" / "storymap_factory" / "smokeywood_gatlinburg"

EXTENT = {
    "west": -83.72,
    "south": 35.58,
    "east": -83.25,
    "north": 35.90,
}

FIRE_EVENTS = [
    ("Great Smoky Mountains and Gatlinburg wildfire", -83.5102, 35.7143, 1.0),
    ("Wears Valley Fire", -83.6420, 35.7230, 0.82),
    ("Cherokee National Forest fire context", -83.1700, 35.9300, 0.55),
    ("Tennessee 2016 fire season", -83.4800, 35.7600, 0.68),
]

CORRIDORS = [
    [(-83.57, 35.79), (-83.55, 35.75), (-83.52, 35.72), (-83.50, 35.71)],
    [(-83.55, 35.70), (-83.50, 35.68), (-83.46, 35.67), (-83.41, 35.66)],
    [(-83.49, 35.72), (-83.43, 35.73), (-83.38, 35.73), (-83.31, 35.77)],
]


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    grid = build_risk_grid()
    candidates = build_candidate_sites(grid)
    selected = select_tank_sites(candidates)

    write_geojson(DATA_DIR / "risk_grid.geojson", grid_to_features(grid))
    write_csv(DATA_DIR / "candidate_sites.csv", candidates)
    write_csv(DATA_DIR / "tank_sites.csv", selected)
    write_methodology(OUTPUT_DIR / "suitability_methodology.md", selected)

    print(f"Generated {len(grid)} risk cells")
    print(f"Generated {len(candidates)} candidate sites")
    print(f"Selected {len(selected)} tank sites")
    print(f"Wrote {DATA_DIR / 'risk_grid.geojson'}")
    print(f"Wrote {DATA_DIR / 'tank_sites.csv'}")
    return 0


def build_risk_grid() -> list[dict[str, object]]:
    cells: list[dict[str, object]] = []
    step = 0.035
    lat = EXTENT["south"]
    cell_id = 1
    while lat < EXTENT["north"]:
        lon = EXTENT["west"]
        while lon < EXTENT["east"]:
            center_lon = lon + step / 2
            center_lat = lat + step / 2
            scores = factor_scores(center_lon, center_lat)
            cells.append(
                {
                    "cell_id": f"R{cell_id:03d}",
                    "lon": round(center_lon, 6),
                    "lat": round(center_lat, 6),
                    "xmin": round(lon, 6),
                    "ymin": round(lat, 6),
                    "xmax": round(min(lon + step, EXTENT["east"]), 6),
                    "ymax": round(min(lat + step, EXTENT["north"]), 6),
                    **scores,
                }
            )
            lon += step
            cell_id += 1
        lat += step
    return cells


def build_candidate_sites(grid: list[dict[str, object]]) -> list[dict[str, object]]:
    rows = []
    for cell in grid:
        lon = float(cell["lon"])
        lat = float(cell["lat"])
        if not inside_candidate_zone(lon, lat):
            continue
        suitability = (
            0.34 * float(cell["combined_risk_score"])
            + 0.22 * float(cell["road_access_score"])
            + 0.16 * float(cell["fire_density_score"])
            + 0.12 * float(cell["runoff_score"])
            + 0.10 * float(cell["evaporation_score"])
            + 0.06 * float(cell["wind_score"])
        )
        rows.append(
            {
                "candidate_id": f"C{len(rows) + 1:03d}",
                "latitude": round(lat, 6),
                "longitude": round(lon, 6),
                "risk_score": round(float(cell["combined_risk_score"]), 1),
                "fire_density_score": round(float(cell["fire_density_score"]), 1),
                "wind_score": round(float(cell["wind_score"]), 1),
                "road_access_score": round(float(cell["road_access_score"]), 1),
                "runoff_score": round(float(cell["runoff_score"]), 1),
                "evaporation_score": round(float(cell["evaporation_score"]), 1),
                "suitability_score": round(suitability, 1),
                "rationale": rationale_for_scores(cell),
                "source_mode": "generated_demo_model",
            }
        )
    rows.sort(key=lambda row: float(row["suitability_score"]), reverse=True)
    return rows


def select_tank_sites(candidates: list[dict[str, object]]) -> list[dict[str, object]]:
    selected: list[dict[str, object]] = []
    for candidate in candidates:
        if all(distance_miles(float(candidate["longitude"]), float(candidate["latitude"]), float(site["longitude"]), float(site["latitude"])) >= 1.6 for site in selected):
            selected.append(candidate)
        if len(selected) == 12:
            break

    rows = []
    for index, candidate in enumerate(selected, start=1):
        score = float(candidate["suitability_score"])
        priority = "High" if score >= 79 else "Medium" if score >= 68 else "Low"
        rows.append(
            {
                "site_id": f"T{index:02d}",
                "site_name": generated_site_name(float(candidate["longitude"]), float(candidate["latitude"])),
                "latitude": candidate["latitude"],
                "longitude": candidate["longitude"],
                "priority": priority,
                "risk_score": candidate["risk_score"],
                "access_score": candidate["road_access_score"],
                "suitability_score": candidate["suitability_score"],
                "rationale": candidate["rationale"],
                "purpose": generated_purpose(priority, float(candidate["road_access_score"])),
                "access_note": generated_access_note(float(candidate["road_access_score"])),
                "review_status": "Generated by demo suitability model; field review required",
                "source_mode": "generated_demo_model",
            }
        )
    return rows


def factor_scores(lon: float, lat: float) -> dict[str, float]:
    fire_density = max(event_weight * decay(distance_miles(lon, lat, event_lon, event_lat), 8.0) for _, event_lon, event_lat, event_weight in FIRE_EVENTS)
    fire_density_score = clamp(fire_density * 100)

    road_distance = min(polyline_distance_miles(lon, lat, corridor) for corridor in CORRIDORS)
    road_access_score = clamp(100 - road_distance * 18)

    eastness = (lon - EXTENT["west"]) / (EXTENT["east"] - EXTENT["west"])
    southness = (EXTENT["north"] - lat) / (EXTENT["north"] - EXTENT["south"])
    valley = decay(abs(lat - 35.72) * 69, 5.0)
    wind_score = clamp(38 + 42 * valley + 15 * eastness)
    runoff_score = clamp(42 + 28 * southness + 18 * eastness + 8 * valley)
    evaporation_score = clamp(36 + 32 * southness + 15 * abs(eastness - 0.42))

    combined = (
        0.28 * fire_density_score
        + 0.22 * wind_score
        + 0.20 * road_access_score
        + 0.16 * runoff_score
        + 0.14 * evaporation_score
    )
    return {
        "fire_density_score": round(fire_density_score, 1),
        "wind_score": round(wind_score, 1),
        "road_access_score": round(road_access_score, 1),
        "runoff_score": round(runoff_score, 1),
        "evaporation_score": round(evaporation_score, 1),
        "combined_risk_score": round(clamp(combined), 1),
    }


def grid_to_features(grid: list[dict[str, object]]) -> dict[str, object]:
    features = []
    for cell in grid:
        xmin = float(cell["xmin"])
        ymin = float(cell["ymin"])
        xmax = float(cell["xmax"])
        ymax = float(cell["ymax"])
        properties = {key: value for key, value in cell.items() if key not in {"xmin", "ymin", "xmax", "ymax"}}
        features.append(
            {
                "type": "Feature",
                "properties": properties,
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [xmin, ymin],
                        [xmax, ymin],
                        [xmax, ymax],
                        [xmin, ymax],
                        [xmin, ymin],
                    ]],
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def write_methodology(path: Path, selected: list[dict[str, object]]) -> None:
    lines = [
        "# Smokeywood Demo Suitability Methodology",
        "",
        "This is an automated demo model, not a final engineering or wildfire science model.",
        "It exists so the StoryMap demo can show repeatable GIS logic instead of hand-placed points.",
        "",
        "## Factors",
        "",
        "- Fire density proxy: inverse-distance score from report-mentioned fire events.",
        "- Wind proxy: valley/corridor score around the Gatlinburg study area.",
        "- Road access proxy: distance to three conceptual response corridors.",
        "- Surface runoff proxy: south/east terrain-position score.",
        "- Evaporation proxy: south-facing/dryness-position score.",
        "",
        "## Weights",
        "",
        "Combined risk = 28% fire density + 22% wind + 20% road access + 16% runoff + 14% evaporation.",
        "Tank suitability = 34% combined risk + 22% road access + 16% fire density + 12% runoff + 10% evaporation + 6% wind.",
        "",
        "## Selection Rule",
        "",
        "Candidate grid cells are sorted by suitability. The script selects the top 12 sites while enforcing about 1.6 miles of spacing between selected points.",
        "",
        "## Selected Sites",
        "",
    ]
    for row in selected:
        lines.append(
            f"- {row['site_id']} {row['site_name']}: suitability {row['suitability_score']}, "
            f"risk {row['risk_score']}, access {row['access_score']}. {row['rationale']}"
        )
    lines.extend(
        [
            "",
            "## Publication Caveat",
            "",
            "Before publication, replace proxy inputs with verified GIS layers, confirm land ownership and access, and have a qualified reviewer approve the model.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def inside_candidate_zone(lon: float, lat: float) -> bool:
    return -83.66 <= lon <= -83.32 and 35.62 <= lat <= 35.84


def rationale_for_scores(cell: dict[str, object]) -> str:
    parts = []
    if float(cell["combined_risk_score"]) >= 75:
        parts.append("high combined risk")
    if float(cell["road_access_score"]) >= 75:
        parts.append("strong access")
    if float(cell["fire_density_score"]) >= 70:
        parts.append("close to fire-history context")
    if float(cell["runoff_score"]) >= 70:
        parts.append("elevated runoff/dryness proxy")
    if not parts:
        parts.append("balanced coverage for comparison")
    return ", ".join(parts).capitalize() + "."


def generated_site_name(lon: float, lat: float) -> str:
    if lon < -83.58:
        return "Wears Valley Edge"
    if lon < -83.53 and lat > 35.75:
        return "Pigeon Forge South"
    if lon < -83.53:
        return "Gatlinburg West Access"
    if lon < -83.47 and lat < 35.69:
        return "Park Boundary South"
    if lon < -83.47:
        return "Roaring Fork Interface"
    if lon < -83.40:
        return "Cherokee Orchard Approach"
    return "Greenbrier Access"


def generated_purpose(priority: str, access_score: float) -> str:
    if priority == "High" and access_score >= 82:
        return "Main corridor emergency refill and helicopter support"
    if priority == "High":
        return "Forest-edge defensive water storage"
    if access_score >= 78:
        return "Road-corridor staging and maintenance access"
    return "Regional coverage and scenario comparison"


def generated_access_note(access_score: float) -> str:
    if access_score >= 82:
        return "Strong modeled corridor access; confirm right-of-way and traffic operations."
    if access_score >= 70:
        return "Moderate modeled access; verify grade, ownership, and vehicle approach."
    return "Access uncertainty remains high; field and ownership review required."


def decay(distance: float, scale: float) -> float:
    return math.exp(-distance / max(scale, 0.01))


def polyline_distance_miles(lon: float, lat: float, points: list[tuple[float, float]]) -> float:
    return min(
        point_segment_distance_miles(lon, lat, points[index][0], points[index][1], points[index + 1][0], points[index + 1][1])
        for index in range(len(points) - 1)
    )


def point_segment_distance_miles(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx = bx - ax
    dy = by - ay
    if dx == 0 and dy == 0:
        return distance_miles(px, py, ax, ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    cx = ax + t * dx
    cy = ay + t * dy
    return distance_miles(px, py, cx, cy)


def distance_miles(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    miles_per_lat = 69.0
    miles_per_lon = 69.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lon1 - lon2) * miles_per_lon, (lat1 - lat2) * miles_per_lat)


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def write_geojson(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
