"""Build ArcGIS and StoryMap assets from an economic simulation impact report."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tdot_storymap.economic_simulation import (  # noqa: E402
    DEFAULT_BOUNDARIES_GEOJSON,
    DEFAULT_IMPACT_REPORT,
    write_asset_bundle,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create StoryMap-ready economic simulation map, dashboard, and narrative assets.",
    )
    parser.add_argument(
        "--impact-report",
        default=str(DEFAULT_IMPACT_REPORT),
        help="Path to validation/impact_report.json from the economic simulator.",
    )
    parser.add_argument(
        "--county-data",
        default=str(ROOT / "data/tennessee_counties.csv"),
        help="County profile CSV used for names, routes, districts, and context fields.",
    )
    parser.add_argument(
        "--boundaries",
        default=str(DEFAULT_BOUNDARIES_GEOJSON),
        help="County boundary GeoJSON used to create the ArcGIS-ready impact surface.",
    )
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "output/economic_simulation"),
        help="Directory for generated CSV, GeoJSON, preset, and narrative files.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    outputs = write_asset_bundle(
        impact_report_path=args.impact_report,
        county_data_path=args.county_data,
        boundaries_geojson_path=args.boundaries,
        output_dir=args.out_dir,
    )
    for label, path in outputs.items():
        print(f"{label}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
