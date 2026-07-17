"""Prepare a credential-aware ArcGIS publishing manifest for StoryMap factory specs."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tdot_storymap.storymap_factory import load_project_spec
from tdot_storymap.config import is_placeholder, load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create an ArcGIS publish-readiness manifest.")
    parser.add_argument(
        "--spec",
        default="storymap_projects/smokeywood_gatlinburg.json",
        help="StoryMap factory project spec JSON.",
    )
    parser.add_argument(
        "--output",
        default="output/storymap_factory/smokeywood_gatlinburg/arcgis_publish_manifest.json",
        help="Manifest path to write.",
    )
    parser.add_argument("--config", default="config.yaml", help="Config file to inspect for ArcGIS credentials/template IDs.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    spec_path = resolve(args.spec)
    output_path = resolve(args.output)
    spec = load_project_spec(spec_path)
    config = load_config(str(resolve(args.config)))
    automation = spec.get("automation", {}) if isinstance(spec.get("automation"), dict) else {}
    arcgis_cfg = config.get("arcgis", {}) if isinstance(config.get("arcgis"), dict) else {}
    template_cfg = config.get("templates", {}) if isinstance(config.get("templates"), dict) else {}
    maps = spec.get("maps", []) if isinstance(spec.get("maps"), list) else []
    production_slots = automation.get("production_map_slots", []) if isinstance(automation.get("production_map_slots"), list) else []

    credential_state = {
        "ARCGIS_API_KEY": bool(os.environ.get("ARCGIS_API_KEY")) or not is_placeholder(arcgis_cfg.get("api_key")),
        "ARCGIS_USERNAME": bool(os.environ.get("ARCGIS_USERNAME")) or not is_placeholder(arcgis_cfg.get("username")),
        "ARCGIS_PASSWORD": bool(os.environ.get("ARCGIS_PASSWORD")) or not is_placeholder(arcgis_cfg.get("password")),
        "ARCGIS_PROFILE": bool(os.environ.get("ARCGIS_PROFILE")) or not is_placeholder(arcgis_cfg.get("profile")),
    }
    has_credentials = credential_state["ARCGIS_API_KEY"] or credential_state["ARCGIS_PROFILE"] or (
        credential_state["ARCGIS_USERNAME"] and credential_state["ARCGIS_PASSWORD"]
    )
    storymap_template_id = (
        automation.get("storymap_template_item_id")
        if not is_placeholder(automation.get("storymap_template_item_id"))
        else template_cfg.get("storymap_id")
    )
    webmap_template_id = (
        automation.get("webmap_template_item_id")
        if not is_placeholder(automation.get("webmap_template_item_id"))
        else template_cfg.get("webmap_id")
    )
    missing = []
    if not has_credentials:
        missing.append("ArcGIS credentials: set ARCGIS_API_KEY, ARCGIS_PROFILE, or ARCGIS_USERNAME plus ARCGIS_PASSWORD.")
    if is_placeholder(storymap_template_id):
        missing.append("ArcGIS StoryMap template item ID.")
    if is_placeholder(webmap_template_id):
        missing.append("ArcGIS web map template item ID.")

    manifest = {
        "project_id": spec.get("project_id"),
        "title": spec.get("title"),
        "status": "ready_for_publish_script" if not missing else "blocked_by_missing_arcgis_inputs",
        "credential_state": credential_state,
        "missing_inputs": missing,
        "storymap_template_item_id": storymap_template_id,
        "webmap_template_item_id": webmap_template_id,
        "demo_webmaps_to_create": [
            {
                "map_id": item.get("id"),
                "title": item.get("title"),
                "source_mode": item.get("source_mode"),
                "alt_text": item.get("alt_text"),
                "caption": item.get("caption"),
            }
            for item in maps
        ]
        + [
            {
                "map_id": "unified_wildfire_prevention",
                "title": "Unified Wildfire Risk and Tank Infrastructure Map",
                "source_mode": "generated_all_layer_arcgis_webmap",
                "alt_text": (
                    "Unified ArcGIS web map showing the draft wildfire risk surface, conceptual response "
                    "access corridors, wildfire history context, key places, and 12 proposed rainwater "
                    "harvesting tank sites around Gatlinburg and Dollywood."
                ),
                "caption": "All-layer operational map for reviewing the Smokeywood wildfire-prevention recommendation in one ArcGIS view.",
            }
        ],
        "production_slots_to_create_per_county": [
            {
                "map_slot_id": slot,
                "expected_item_placeholder": f"MAP_{slot.upper()}_ITEM_ID",
                "expected_alt_text_placeholder": f"MAP_{slot.upper()}_ALT_TEXT",
            }
            for slot in production_slots
        ],
        "recommended_commands": [
            "python scripts/build_smokeywood_gis_outputs.py",
            "python scripts/build_storymap_factory_package.py --spec storymap_projects/smokeywood_gatlinburg.json",
            "python scripts/run_smokeywood_ada_check.py",
            "python scripts/publish_smokeywood_arcgis_items.py --dry-run",
            "python scripts/publish_smokeywood_arcgis_items.py --create-storymap",
            "python main.py --county \"Sevier\" --data data/smokeywood/storymap_row.csv --narrative-field narrative --county-config-template smokeywood_gatlinburg.json --skip-data-refresh --force",
        ],
        "note": (
            "This manifest intentionally does not publish without credentials and template item IDs. "
            "Once those are present, use the existing main.py ArcGIS path or extend this manifest into a publishing job."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": manifest["status"], "missing_inputs": missing}, indent=2))
    return 0


def resolve(path: str) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    return ROOT / candidate


if __name__ == "__main__":
    raise SystemExit(main())
