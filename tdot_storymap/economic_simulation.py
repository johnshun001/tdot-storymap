"""Build StoryMap-ready assets from the Tennessee economic simulator outputs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Mapping

from .utils import clean_county_name, county_slug


DEFAULT_SIM_ROOT = Path("/Users/hunterjohnson/economic-simulation")
DEFAULT_IMPACT_REPORT = DEFAULT_SIM_ROOT / "validation" / "impact_report.json"
DEFAULT_BOUNDARIES_GEOJSON = DEFAULT_SIM_ROOT / "V1/data/processed/graph/tn_county_boundaries.geojson"


COUNTY_EXPORT_FIELDS = [
    "county_fips",
    "county_name",
    "simulation_preset",
    "scenario",
    "shock_file",
    "shock_firm_name",
    "shock_county_fips",
    "is_shock_county",
    "employment_multiplier",
    "total_direct_jobs",
    "total_induced_jobs",
    "active_direct_jobs_at_horizon",
    "state_tax_revenue_10yr",
    "jobs_located_count_baseline",
    "jobs_located_count_delta",
    "jobs_located_count_shocked",
    "resident_employed_count_delta",
    "resident_unemployed_count_delta",
    "labor_force_count_delta",
    "labor_force_participation_delta",
    "unemployment_rate_baseline",
    "unemployment_rate_delta",
    "unemployment_rate_shocked",
    "median_household_money_income_baseline",
    "median_household_money_income_delta",
    "median_household_money_income_shocked",
    "poverty_rate_proxy_baseline",
    "poverty_rate_proxy_delta",
    "poverty_rate_proxy_shocked",
    "resident_consumption_delta",
    "county_output_delta",
    "business_tax_receipts_delta",
    "state_sales_tax_receipts_estimate_delta",
    "local_sales_tax_receipts_estimate_delta",
    "property_tax_receipts_estimate_delta",
    "month_index",
    "year",
    "month",
    "population",
    "road_miles",
    "major_routes",
    "development_district",
    "economic_context",
    "land_use_notes",
    "impact_summary",
    "simulation_narrative",
]


def load_json(path: str | Path) -> dict[str, Any]:
    """Load a JSON object from disk."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object at {path}")
    return payload


def load_county_profile_rows(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load county profile rows keyed by 5-digit FIPS."""
    rows: dict[str, dict[str, Any]] = {}
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            fips = _format_fips(row.get("fips") or row.get("county_fips") or row.get("GEOID"))
            if not fips:
                continue
            rows[fips] = dict(row)
    return rows


def build_county_impact_rows(
    impact_report: Mapping[str, Any],
    county_profiles: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Flatten county impact summaries into StoryMap and ArcGIS friendly rows."""
    report = impact_report.get("report") or {}
    shock = report.get("shock") or {}
    shock_county = _format_fips(shock.get("county_fips"))
    common = {
        "simulation_preset": "economic_impact_storymap",
        "scenario": impact_report.get("scenario"),
        "shock_file": impact_report.get("shock_file"),
        "shock_firm_name": shock.get("firm_name"),
        "shock_county_fips": shock_county,
        "employment_multiplier": report.get("employment_multiplier"),
        "total_direct_jobs": report.get("total_direct_jobs"),
        "total_induced_jobs": report.get("total_induced_jobs"),
        "active_direct_jobs_at_horizon": report.get("active_direct_jobs_at_horizon"),
        "state_tax_revenue_10yr": report.get("state_tax_revenue_10yr"),
    }

    rows: list[dict[str, Any]] = []
    for county_summary in report.get("county_impact_summary") or []:
        if not isinstance(county_summary, Mapping):
            continue
        fips = _format_fips(county_summary.get("county_fips"))
        if not fips:
            continue
        profile = county_profiles.get(fips, {})
        county_name = clean_county_name(profile.get("county") or county_summary.get("county_name") or fips)
        row: dict[str, Any] = {
            "county_fips": fips,
            "county_name": county_name,
            **common,
            "is_shock_county": bool(county_summary.get("is_shock_county") or fips == shock_county),
        }
        for field in COUNTY_EXPORT_FIELDS:
            if field in row:
                continue
            if field in county_summary:
                row[field] = county_summary.get(field)
            elif field in profile:
                row[field] = profile.get(field)
            else:
                row[field] = ""
        row["impact_summary"] = build_impact_summary(row)
        row["simulation_narrative"] = build_simulation_narrative(row)
        rows.append(row)

    rows.sort(key=lambda item: str(item.get("county_fips") or ""))
    return rows


def build_impact_summary(row: Mapping[str, Any]) -> str:
    """Build a concise popup/dashboard summary for one county."""
    county = clean_county_name(row.get("county_name") or "This county")
    month_label = _month_label(row)
    jobs = _signed_int(row.get("jobs_located_count_delta"))
    employed = _signed_int(row.get("resident_employed_count_delta"))
    unemployment = _signed_percentage_points(row.get("unemployment_rate_delta"))
    output = _money_short(row.get("county_output_delta"), signed=True)
    consumption = _money_short(row.get("resident_consumption_delta"), signed=True)
    role = "shock county" if _as_bool(row.get("is_shock_county")) else "spillover county"
    return (
        f"{county} is modeled as a {role} at {month_label}. Located jobs change by {jobs}, "
        f"resident employment changes by {employed}, unemployment changes by {unemployment}, "
        f"county output changes by {output}, and resident consumption changes by {consumption}."
    )


def build_simulation_narrative(row: Mapping[str, Any]) -> str:
    """Build a StoryMap narrative that ties maps, dashboards, and model results together."""
    county = clean_county_name(row.get("county_name") or "This county")
    shock_name = row.get("shock_firm_name") or "the modeled development shock"
    month_label = _month_label(row)
    jobs_delta = _signed_int(row.get("jobs_located_count_delta"))
    employed_delta = _signed_int(row.get("resident_employed_count_delta"))
    unemployment_delta = _signed_percentage_points(row.get("unemployment_rate_delta"))
    income_delta = _money_short(row.get("median_household_money_income_delta"), signed=True)
    poverty_delta = _signed_percentage_points(row.get("poverty_rate_proxy_delta"))
    output_delta = _money_short(row.get("county_output_delta"), signed=True)
    consumption_delta = _money_short(row.get("resident_consumption_delta"), signed=True)
    state_sales_tax_delta = _money_short(row.get("state_sales_tax_receipts_estimate_delta"), signed=True)
    local_sales_tax_delta = _money_short(row.get("local_sales_tax_receipts_estimate_delta"), signed=True)
    routes = _clean_text(row.get("major_routes"))
    district = _clean_text(row.get("development_district"))
    role = "the direct shock county" if _as_bool(row.get("is_shock_county")) else "a spillover county"

    route_sentence = (
        f"The transportation context should keep {routes} visible because those routes frame how workers, "
        "freight, and local trips move through the county."
        if routes
        else "The transportation context should keep the county road network visible because access and trip length shape how a modeled job shock reaches residents."
    )
    district_sentence = (
        f"The {district} context also helps organize the county story for regional planning audiences."
        if district
        else "The regional planning context can be added as district and local project data are refined."
    )

    return "\n\n".join(
        [
            (
                f"This economic simulation preset positions {county} County as {role} in a statewide impact "
                f"StoryMap for {shock_name}. The web map should open with a simple county choropleth keyed by "
                "FIPS, using the modeled change in located jobs as the first layer and allowing the reader to "
                "switch to unemployment, output, consumption, and tax-receipt impacts."
            ),
            (
                f"At {month_label}, the model shows located jobs changing by {jobs_delta} and resident employment "
                f"changing by {employed_delta}. The unemployment-rate proxy changes by {unemployment_delta}, median "
                f"household money income changes by {income_delta}, and the poverty proxy changes by {poverty_delta}. "
                f"These values should be presented as modeled scenario results, not observed outcomes."
            ),
            (
                f"The dashboard preset should pair the map with cards for jobs, unemployment, income, output, and "
                f"tax receipts. For {county} County, modeled output changes by {output_delta}, resident consumption "
                f"changes by {consumption_delta}, estimated state sales-tax receipts change by {state_sales_tax_delta}, "
                f"and estimated local sales-tax receipts change by {local_sales_tax_delta}. {route_sentence}"
            ),
            (
                f"The narrative should help the reader move from map pattern to planning interpretation. {district_sentence} "
                "A useful StoryMap sequence is: baseline county context, modeled economic shock, county-level impact "
                "surface, dashboard detail, and a closing note on uncertainty, assumptions, and what local GIS layers "
                "should be reviewed before using the results for decisions."
            ),
        ]
    )


def join_rows_to_geojson(
    boundary_geojson: Mapping[str, Any],
    rows: list[Mapping[str, Any]],
) -> dict[str, Any]:
    """Join county impact rows onto county boundary features."""
    rows_by_fips = {str(row.get("county_fips")): row for row in rows}
    features = []
    for feature in boundary_geojson.get("features") or []:
        if not isinstance(feature, Mapping):
            continue
        updated = dict(feature)
        properties = dict(updated.get("properties") or {})
        fips = _feature_fips(properties)
        if fips in rows_by_fips:
            properties.update(rows_by_fips[fips])
        updated["properties"] = properties
        features.append(updated)
    return {
        "type": boundary_geojson.get("type", "FeatureCollection"),
        "features": features,
    }


def build_storymap_preset(impact_report: Mapping[str, Any], rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Describe how the generated assets should be wired into maps and dashboards."""
    report = impact_report.get("report") or {}
    shock = report.get("shock") or {}
    shock_county_row = next((row for row in rows if _as_bool(row.get("is_shock_county"))), {})
    return {
        "preset": "economic_impact_storymap",
        "purpose": (
            "Combine simple county GIS maps, ArcGIS Dashboard views, and AI-assisted narrative "
            "around Tennessee economic simulation results."
        ),
        "shock": {
            "firm_name": shock.get("firm_name"),
            "county_fips": _format_fips(shock.get("county_fips")),
            "naics_code": shock.get("naics_code"),
            "direct_jobs": report.get("total_direct_jobs"),
            "induced_jobs": report.get("total_induced_jobs"),
            "employment_multiplier": report.get("employment_multiplier"),
            "state_tax_revenue_10yr": report.get("state_tax_revenue_10yr"),
        },
        "map_layers": [
            {
                "name": "County impact surface",
                "source": "county_impacts.geojson",
                "join_key": "county_fips",
                "default_renderer": "jobs_located_count_delta",
                "alternate_renderers": [
                    "unemployment_rate_delta",
                    "county_output_delta",
                    "resident_consumption_delta",
                    "poverty_rate_proxy_delta",
                ],
            },
            {
                "name": "County boundaries",
                "source": "county boundary feature layer or county_impacts.geojson",
                "purpose": "Keep the map setup simple and stable for ArcGIS Online.",
            },
            {
                "name": "Transportation context",
                "source": "configured TDOT or ArcGIS road layer",
                "purpose": "Show the route network that frames access to the modeled impact.",
            },
        ],
        "dashboard_cards": [
            "total_direct_jobs",
            "total_induced_jobs",
            "employment_multiplier",
            "state_tax_revenue_10yr",
            "jobs_located_count_delta",
            "unemployment_rate_delta",
            "county_output_delta",
            "resident_consumption_delta",
        ],
        "dashboard_charts": [
            {
                "title": "State impact over time",
                "source": "monthly_state_impact.csv",
                "x": "month_index",
                "series": ["state_gdp_delta", "state_revenue_delta", "jobs_located_count_delta"],
            },
            {
                "title": "Shock county path",
                "source": "shock_county_monthly_impact.csv",
                "x": "month_index",
                "series": [
                    "jobs_located_count_delta",
                    "resident_employed_count_delta",
                    "unemployment_rate_delta",
                    "county_output_delta",
                ],
            },
        ],
        "story_sections": [
            "Baseline county and transportation context",
            "Modeled economic development shock",
            "County impact map",
            "Dashboard detail",
            "Interpretation, limitations, and next GIS layers to review",
        ],
        "primary_county": {
            "county_fips": shock_county_row.get("county_fips"),
            "county_name": shock_county_row.get("county_name"),
            "impact_summary": shock_county_row.get("impact_summary"),
        },
    }


def write_asset_bundle(
    *,
    impact_report_path: str | Path,
    county_data_path: str | Path,
    boundaries_geojson_path: str | Path,
    output_dir: str | Path,
) -> dict[str, str]:
    """Create the economic simulation StoryMap asset bundle."""
    output = Path(output_dir)
    narratives_dir = output / "narratives"
    output.mkdir(parents=True, exist_ok=True)
    narratives_dir.mkdir(parents=True, exist_ok=True)

    impact_report = load_json(impact_report_path)
    county_profiles = load_county_profile_rows(county_data_path)
    rows = build_county_impact_rows(impact_report, county_profiles)
    boundaries = load_json(boundaries_geojson_path)
    geojson = join_rows_to_geojson(boundaries, rows)
    preset = build_storymap_preset(impact_report, rows)

    county_csv = output / "county_impacts.csv"
    county_geojson = output / "county_impacts.geojson"
    monthly_state_csv = output / "monthly_state_impact.csv"
    shock_county_monthly_csv = output / "shock_county_monthly_impact.csv"
    preset_json = output / "storymap_preset.json"
    overview_md = output / "storymap_sections.md"
    manifest_json = output / "manifest.json"

    _write_csv(county_csv, rows, COUNTY_EXPORT_FIELDS)
    county_geojson.write_text(json.dumps(geojson, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _write_csv_from_dicts(monthly_state_csv, (impact_report.get("report") or {}).get("monthly_state_impact") or [])
    _write_csv_from_dicts(
        shock_county_monthly_csv,
        (impact_report.get("report") or {}).get("shock_county_monthly_impact") or [],
    )
    preset_json.write_text(json.dumps(preset, indent=2, ensure_ascii=False), encoding="utf-8")
    overview_md.write_text(_build_story_sections_markdown(preset, rows), encoding="utf-8")

    for row in rows:
        narrative_path = narratives_dir / f"{county_slug(str(row.get('county_name') or row.get('county_fips')))}.txt"
        narrative_path.write_text(str(row.get("simulation_narrative") or "").strip() + "\n", encoding="utf-8")

    manifest = {
        "source_report": str(Path(impact_report_path)),
        "county_data": str(Path(county_data_path)),
        "boundaries_geojson": str(Path(boundaries_geojson_path)),
        "outputs": {
            "county_csv": str(county_csv),
            "county_geojson": str(county_geojson),
            "monthly_state_csv": str(monthly_state_csv),
            "shock_county_monthly_csv": str(shock_county_monthly_csv),
            "storymap_preset_json": str(preset_json),
            "storymap_sections_markdown": str(overview_md),
            "narratives_dir": str(narratives_dir),
        },
        "next_main_command": (
            "python main.py --county Montgomery --data output/economic_simulation/county_impacts.csv "
            "--narrative-field simulation_narrative --county-config-template _economic_simulation.json "
            "--force --skip-data-refresh --with-dashboards"
        ),
    }
    manifest_json.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "county_csv": str(county_csv),
        "county_geojson": str(county_geojson),
        "monthly_state_csv": str(monthly_state_csv),
        "shock_county_monthly_csv": str(shock_county_monthly_csv),
        "storymap_preset_json": str(preset_json),
        "storymap_sections_markdown": str(overview_md),
        "narratives_dir": str(narratives_dir),
        "manifest_json": str(manifest_json),
    }


def _build_story_sections_markdown(preset: Mapping[str, Any], rows: list[Mapping[str, Any]]) -> str:
    primary = preset.get("primary_county") or {}
    top_positive = sorted(rows, key=lambda row: _as_float(row.get("jobs_located_count_delta")), reverse=True)[:10]
    top_negative = sorted(rows, key=lambda row: _as_float(row.get("jobs_located_count_delta")))[:10]
    lines = [
        "# Economic Simulation StoryMap Preset",
        "",
        "## Position",
        "",
        str(preset.get("purpose") or ""),
        "",
        "## Opening Narrative",
        "",
        (
            "This StoryMap uses a simple county web map, a small set of dashboard indicators, and "
            "county-level narrative text to explain a modeled economic development scenario. The "
            "map is not presented as an observed forecast; it is a decision-support view for comparing "
            "where modeled jobs, income, output, and tax effects concentrate across Tennessee counties."
        ),
        "",
        "## Primary County",
        "",
        f"- County: {primary.get('county_name')} ({primary.get('county_fips')})",
        f"- Summary: {primary.get('impact_summary')}",
        "",
        "## Top Positive Job Changes",
        "",
    ]
    lines.extend(
        f"- {row.get('county_name')}: {_signed_int(row.get('jobs_located_count_delta'))}"
        for row in top_positive
    )
    lines.extend(["", "## Top Negative Job Changes", ""])
    lines.extend(
        f"- {row.get('county_name')}: {_signed_int(row.get('jobs_located_count_delta'))}"
        for row in top_negative
    )
    lines.extend(
        [
            "",
            "## Dashboard Preset",
            "",
            "- KPI cards: direct jobs, induced jobs, multiplier, 10-year state tax revenue, county jobs, unemployment, output, consumption.",
            "- Charts: state impact over time and shock-county monthly path.",
            "- Table: ranked counties by located-job delta, output delta, unemployment-rate delta, and poverty-rate delta.",
            "",
            "## Automation Preset",
            "",
            "Use the generated county CSV or GeoJSON as the ArcGIS hosted Feature Layer source, then run the existing StoryMap automation with the economic simulation county config template.",
            "",
        ]
    )
    return "\n".join(lines)


def _write_csv(path: Path, rows: list[Mapping[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def _write_csv_from_dicts(path: Path, rows: list[Mapping[str, Any]]) -> None:
    fieldnames = sorted({str(key) for row in rows for key in row.keys()})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _format_fips(value: Any) -> str:
    if value is None:
        return ""
    digits = "".join(ch for ch in str(value).split(".")[0] if ch.isdigit())
    if not digits:
        return ""
    return digits.zfill(5) if len(digits) <= 5 else digits


def _feature_fips(properties: Mapping[str, Any]) -> str:
    geoid = _format_fips(properties.get("GEOID") or properties.get("GEO_ID"))
    if geoid and len(geoid) == 5:
        return geoid
    state = "".join(ch for ch in str(properties.get("STATE") or "47") if ch.isdigit()).zfill(2)
    county = "".join(ch for ch in str(properties.get("COUNTY") or properties.get("COUNTYFP") or "") if ch.isdigit())
    return f"{state}{county.zfill(3)}" if county else geoid


def _month_label(row: Mapping[str, Any]) -> str:
    year = row.get("year")
    month = row.get("month")
    month_index = row.get("month_index")
    if year and month:
        return f"{int(float(year)):04d}-{int(float(month)):02d}"
    if month_index:
        return f"month {int(float(month_index))}"
    return "the selected horizon"


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _as_float(value: Any) -> float:
    try:
        if value in (None, ""):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _signed_int(value: Any) -> str:
    number = int(round(_as_float(value)))
    return f"{number:+,d}"


def _signed_percentage_points(value: Any) -> str:
    number = _as_float(value) * 100.0
    return f"{number:+.1f} percentage points"


def _money_short(value: Any, *, signed: bool = False) -> str:
    number = _as_float(value)
    sign = "+" if signed and number > 0 else ""
    abs_number = abs(number)
    if abs_number >= 1_000_000_000:
        body = f"${abs_number / 1_000_000_000:.2f}B"
    elif abs_number >= 1_000_000:
        body = f"${abs_number / 1_000_000:.1f}M"
    elif abs_number >= 1_000:
        body = f"${abs_number / 1_000:.1f}K"
    else:
        body = f"${abs_number:.0f}"
    if number < 0:
        return f"-{body}"
    return f"{sign}{body}"
