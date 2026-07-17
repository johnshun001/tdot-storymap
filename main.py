"""Command-line orchestrator for TDOT county StoryMap generation."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from tdot_storymap.arcgis_client import get_gis
from tdot_storymap.config import get_narratives_dir, load_config, resolve_path
from tdot_storymap.data_pipeline import get_county_row, load_county_data, overwrite_feature_layer
from tdot_storymap.dashboard_builder import build_county_dashboards
from tdot_storymap.map_generator import clone_county_map, find_existing_county_map
from tdot_storymap.narrative import (
    generate_draft_narrative,
    generate_narrative,
    get_anthropic_client,
    save_narrative,
)
from tdot_storymap.storymap_builder import (
    build_county_storymap,
    find_existing_county_storymap,
    load_county_config,
)
from tdot_storymap.utils import clean_county_name, county_slug, setup_logger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate TDOT rural county StoryMap profile assets.",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--county", help='Process one county, for example: --county "Bedford"')
    target.add_argument("--all", action="store_true", help="Process every county in the data file.")
    parser.add_argument(
        "--data",
        default="data/tennessee_counties.csv",
        help="County data file (.csv or .geojson). Defaults to data/tennessee_counties.csv.",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config.yaml. Defaults to ./config.yaml.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate narratives and update existing ArcGIS items in place.",
    )
    parser.add_argument(
        "--skip-storymap",
        action="store_true",
        help="Generate narratives only; skip ArcGIS Feature Layer, web map, and StoryMap work.",
    )
    parser.add_argument(
        "--skip-data-refresh",
        action="store_true",
        help="Skip hosted Feature Layer overwrite but still build web maps and StoryMaps.",
    )
    parser.add_argument(
        "--draft-narrative",
        action="store_true",
        help="Use the local deterministic draft writer instead of calling Claude.",
    )
    parser.add_argument(
        "--narrative-field",
        help=(
            "Use an existing data column as the narrative text, for example "
            "--narrative-field simulation_narrative for economic-simulation exports."
        ),
    )
    parser.add_argument(
        "--county-config-template",
        default="_template.json",
        help=(
            "Fallback county config template in county_configs/. Defaults to _template.json; "
            "use _economic_simulation.json for the economic simulation preset."
        ),
    )
    parser.add_argument(
        "--with-dashboards",
        action="store_true",
        help="Clone configured ArcGIS Dashboard templates for each processed county.",
    )
    return parser


def _county_name_from_row(requested: str, row: dict[str, Any]) -> str:
    return clean_county_name(row.get("county") or row.get("county_name") or requested)


def _narrative_path(out_dir: str | Path, county: str) -> Path:
    return Path(out_dir) / f"{county_slug(county)}.txt"


def _county_completed(
    *,
    gis: Any | None,
    county: str,
    narrative_path: Path,
    skip_storymap: bool,
) -> bool:
    if not narrative_path.exists():
        return False
    if skip_storymap:
        return True
    if gis is None:
        return False
    return bool(find_existing_county_map(gis, county) and find_existing_county_storymap(gis, county))


def _all_counties_from_data(df) -> list[str]:
    if "county" not in df.columns:
        raise ValueError("The data file must contain a county or county_name column when using --all.")
    counties = [clean_county_name(value) for value in df["county"].dropna().tolist()]
    return list(dict.fromkeys(counties))


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    try:
        if value != value:
            return True
    except Exception:  # noqa: BLE001
        pass
    return str(value).strip() == ""


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    config = load_config(args.config)
    log_path = resolve_path(config, "counties_log.txt")
    logger = setup_logger(str(log_path))

    data_path = resolve_path(config, args.data)
    df = load_county_data(data_path)
    narratives_dir = get_narratives_dir(config)

    counties = _all_counties_from_data(df) if args.all else [clean_county_name(args.county)]
    logger.info("Starting TDOT StoryMap run for %d county/counties.", len(counties))
    logger.info("Data file: %s", data_path)

    gis = None
    if not args.skip_storymap:
        gis = get_gis(config, logger=logger)
        if args.skip_data_refresh:
            logger.info("--skip-data-refresh set: hosted Feature Layer overwrite is skipped.")
        else:
            overwrite_feature_layer(gis, config, df, logger=logger)
    else:
        logger.info("--skip-storymap set: ArcGIS login, Feature Layer refresh, maps, and StoryMaps are skipped.")

    anthropic_client = None
    succeeded: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for requested_county in counties:
        try:
            row = get_county_row(df, requested_county)
            county_name = _county_name_from_row(requested_county, row)
            narrative_path = _narrative_path(narratives_dir, county_name)

            if not args.force and not args.narrative_field and _county_completed(
                gis=gis,
                county=county_name,
                narrative_path=narrative_path,
                skip_storymap=args.skip_storymap,
            ):
                logger.info("Skipping %s: outputs already exist. Use --force to rebuild.", county_name)
                skipped.append(county_name)
                continue

            if args.narrative_field:
                field_name = args.narrative_field.strip()
                if field_name not in row:
                    raise ValueError(f"--narrative-field {field_name!r} was not found in the data row.")
                if _is_blank(row.get(field_name)):
                    raise ValueError(f"--narrative-field {field_name!r} is blank for {county_name}.")
                narrative_text = str(row.get(field_name)).strip()
                narrative_path = save_narrative(narrative_text, county_name, narratives_dir)
                logger.info(
                    "Saved narrative for %s from data field %s: %s",
                    county_name,
                    field_name,
                    narrative_path,
                )
            elif narrative_path.exists() and not args.force:
                narrative_text = narrative_path.read_text(encoding="utf-8").strip()
                logger.info("Reusing existing narrative for %s: %s", county_name, narrative_path)
            elif args.draft_narrative:
                narrative_text = generate_draft_narrative(row)
                narrative_path = save_narrative(narrative_text, county_name, narratives_dir)
                logger.info("Saved local draft narrative for %s: %s", county_name, narrative_path)
            else:
                if anthropic_client is None:
                    anthropic_client = get_anthropic_client(config)
                narrative_text = generate_narrative(
                    anthropic_client,
                    row,
                    model=config["anthropic"].get("model", "claude-sonnet-4-6"),
                    logger=logger,
                )
                narrative_path = save_narrative(narrative_text, county_name, narratives_dir)
                logger.info("Saved narrative for %s: %s", county_name, narrative_path)

            if args.skip_storymap:
                succeeded.append(county_name)
                continue

            webmap_item = clone_county_map(
                gis,
                config,
                county_name,
                county_row=row,
                force=args.force,
                logger=logger,
            )
            dashboard_items = []
            if args.with_dashboards:
                dashboard_items = build_county_dashboards(
                    gis,
                    config,
                    county_name,
                    webmap_item,
                    county_row=row,
                    force=args.force,
                    logger=logger,
                )
            county_config_dir = resolve_path(config, "county_configs")
            county_cfg = load_county_config(
                county_name,
                county_config_dir,
                fallback_template=args.county_config_template,
            )
            storymap_item = build_county_storymap(
                gis,
                config,
                county_name,
                webmap_item,
                narrative_text,
                county_cfg,
                county_row=row,
                force=args.force,
                logger=logger,
            )
            logger.info(
                "Finished %s: web map=%s dashboards=%d StoryMap=%s",
                county_name,
                getattr(webmap_item, "id", "(unknown)"),
                len(dashboard_items),
                getattr(storymap_item, "id", "(unknown)"),
            )
            succeeded.append(county_name)
        except Exception:
            failed.append(requested_county)
            logger.exception("Failed while processing %s. Continuing with the next county.", requested_county)

    logger.info(
        "Final summary: succeeded=%d skipped=%d failed=%d",
        len(succeeded),
        len(skipped),
        len(failed),
    )
    if failed:
        logger.error("Failed counties: %s", ", ".join(failed))
    if skipped:
        logger.info("Skipped counties: %s", ", ".join(skipped))
    if succeeded:
        logger.info("Succeeded counties: %s", ", ".join(succeeded))

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
