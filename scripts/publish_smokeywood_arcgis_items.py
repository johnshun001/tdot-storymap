"""Publish Smokeywood generated outputs as ArcGIS Online draft items.

This script is intentionally credential-aware:

- Without ArcGIS credentials, use ``--dry-run`` to write a publish plan.
- With credentials and template IDs, it creates or updates draft Web Map items.
- With ``--create-storymap``, it also clones/updates the StoryMap template using
  the existing placeholder replacement workflow.

The generated Web Maps use feature-collection layers so the demo can publish
without first creating hosted feature layers.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tdot_storymap.arcgis_client import get_gis
from tdot_storymap.config import load_config, resolve_path
from tdot_storymap.storymap_builder import build_county_storymap, load_county_config
from tdot_storymap.storymap_factory import load_project_spec
from tdot_storymap.utils import setup_logger, update_item_json, with_retry


PROJECT_SPEC = "storymap_projects/smokeywood_gatlinburg.json"
OUTPUT_DIR = ROOT / "output" / "storymap_factory" / "smokeywood_gatlinburg"
DATA_DIR = ROOT / "data" / "smokeywood"
UNIFIED_MAP_ID = "unified_wildfire_prevention"
UNIFIED_MAP_TITLE = "Smokeywood - Unified Wildfire Risk and Tank Infrastructure Map"

MAP_LAYER_PLAN = {
    "locator_context": ["context", "tanks"],
    "historical_wildfires": ["context", "fires"],
    "drought_trend": ["context"],
    "wind_spread_risk": ["context", "risk", "access"],
    "road_access": ["context", "access", "tanks"],
    "runoff_dryness": ["context", "risk"],
    "evaporation_dryness": ["context", "risk"],
    "combined_risk_index": ["context", "risk"],
    "tank_recommendations": ["context", "risk", "access", "tanks"],
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Publish Smokeywood draft ArcGIS Web Maps and StoryMap.")
    parser.add_argument("--spec", default=PROJECT_SPEC, help="StoryMap factory project spec JSON.")
    parser.add_argument("--config", default="config.yaml", help="Config file with ArcGIS credentials/templates.")
    parser.add_argument("--folder", default="Smokeywood StoryMap Drafts", help="ArcGIS folder name for created draft items.")
    parser.add_argument("--dry-run", action="store_true", help="Write a publish plan without connecting to ArcGIS.")
    parser.add_argument("--force", action="store_true", help="Update matching existing draft items in place.")
    parser.add_argument("--create-storymap", action="store_true", help="Clone/update the configured StoryMap template after Web Maps are created.")
    parser.add_argument("--output", default=str(OUTPUT_DIR / "arcgis_publish_results.json"), help="Publish result JSON.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    spec_path = resolve(args.spec)
    spec = load_project_spec(spec_path)
    output_path = resolve(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    webmap_defs = build_webmap_definitions(spec)
    publish_plan = {
        "project_id": spec.get("project_id"),
        "title": spec.get("title"),
        "dry_run": args.dry_run,
        "webmaps": [
            {
                "map_id": item["map_id"],
                "title": item["title"],
                "layers": [layer.get("title") for layer in item["definition"].get("operationalLayers", [])],
            }
            for item in webmap_defs
        ],
    }

    if args.dry_run:
        publish_plan["status"] = "dry_run_ready"
        output_path.write_text(json.dumps(publish_plan, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "dry_run_ready", "webmaps": len(webmap_defs)}, indent=2))
        return 0

    config = load_config(str(resolve(args.config)))
    logger = setup_logger(str(resolve_path(config, "counties_log.txt")))
    gis = get_gis(config, logger=logger)
    folder_id = ensure_folder(gis, args.folder)

    created_items = []
    for webmap in webmap_defs:
        item = publish_webmap(
            gis,
            webmap["title"],
            webmap["map_id"],
            webmap["definition"],
            folder=folder_id,
            force=args.force,
            logger=logger,
        )
        created_items.append(
            {
                "map_id": webmap["map_id"],
                "title": getattr(item, "title", webmap["title"]),
                "item_id": getattr(item, "id", ""),
                "url": getattr(item, "homepage", None) or getattr(item, "url", None),
            }
        )

    storymap_result = None
    if args.create_storymap:
        first_webmap = next(
            (item for item in created_items if item["map_id"] == UNIFIED_MAP_ID),
            next((item for item in created_items if item["map_id"] == "tank_recommendations"), created_items[0]),
        )
        webmap_item = gis.content.get(first_webmap["item_id"])
        storymap_result = publish_storymap(gis, config, spec, webmap_item, args.force, logger)

    result = {
        "status": "published",
        "project_id": spec.get("project_id"),
        "folder": args.folder,
        "folder_id": folder_id,
        "webmaps": created_items,
        "storymap": storymap_result,
    }
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    write_placeholder_results(created_items)
    print(json.dumps({"status": "published", "webmaps": len(created_items), "storymap": bool(storymap_result)}, indent=2))
    return 0


def build_webmap_definitions(spec: Mapping[str, Any]) -> list[dict[str, Any]]:
    maps = [item for item in spec.get("maps", []) if isinstance(item, Mapping)]
    layers = build_feature_layers()
    extent = spec.get("geography", {}) if isinstance(spec.get("geography"), Mapping) else {}
    definitions = []
    for map_spec in maps:
        map_id = str(map_spec.get("id"))
        layer_keys = MAP_LAYER_PLAN.get(map_id, ["context", "risk", "tanks"])
        operational_layers = []
        for key in layer_keys:
            layer = layers.get(key)
            if layer:
                operational_layers.append(json.loads(json.dumps(layer)))
        definitions.append(
            {
                "map_id": map_id,
                "title": f"Smokeywood - {map_spec.get('title')}",
                "definition": {
                    "operationalLayers": operational_layers,
                    "baseMap": topo_basemap(),
                    "spatialReference": {"wkid": 4326},
                    "authoringApp": "tdot_storymap_automation",
                    "authoringAppVersion": "1.0",
                    "version": "2.31",
                    "initialState": {
                        "viewpoint": {
                            "targetGeometry": {
                                "xmin": extent.get("extent_west", -83.72),
                                "ymin": extent.get("extent_south", 35.58),
                                "xmax": extent.get("extent_east", -83.25),
                                "ymax": extent.get("extent_north", 35.90),
                                "spatialReference": {"wkid": 4326},
                            }
                        }
                    },
                },
            }
        )
    definitions.append(build_unified_webmap_definition(layers, extent))
    return definitions


def build_unified_webmap_definition(layers: Mapping[str, dict[str, Any]], extent: Mapping[str, Any]) -> dict[str, Any]:
    layer_order = ["risk", "access", "fires", "context", "tanks"]
    operational_layers = [json.loads(json.dumps(layers[key])) for key in layer_order if key in layers]
    return {
        "map_id": UNIFIED_MAP_ID,
        "title": UNIFIED_MAP_TITLE,
        "definition": {
            "operationalLayers": operational_layers,
            "baseMap": light_gray_basemap(),
            "spatialReference": {"wkid": 4326},
            "authoringApp": "tdot_storymap_automation",
            "authoringAppVersion": "1.0",
            "version": "2.31",
            "initialState": {
                "viewpoint": {
                    "targetGeometry": {
                        "xmin": extent.get("extent_west", -83.72),
                        "ymin": extent.get("extent_south", 35.58),
                        "xmax": extent.get("extent_east", -83.25),
                        "ymax": extent.get("extent_north", 35.90),
                        "spatialReference": {"wkid": 4326},
                    }
                }
            },
            "bookmarks": [
                {
                    "name": "Gatlinburg and Dollywood context",
                    "extent": {
                        "xmin": -83.62,
                        "ymin": 35.67,
                        "xmax": -83.45,
                        "ymax": 35.82,
                        "spatialReference": {"wkid": 4326},
                    },
                },
                {
                    "name": "Proposed tank ring",
                    "extent": {
                        "xmin": -83.56,
                        "ymin": 35.63,
                        "xmax": -83.31,
                        "ymax": 35.80,
                        "spatialReference": {"wkid": 4326},
                    },
                },
            ],
        },
    }


def build_feature_layers() -> dict[str, dict[str, Any]]:
    return {
        "risk": feature_collection_layer(
            "smokeywood_generated_risk_grid",
            "Draft wildfire risk surface",
            "esriGeometryPolygon",
            risk_features(),
            risk_fields(),
            renderer={
                "type": "classBreaks",
                "field": "combined_risk_score",
                "classificationMethod": "esriClassifyManual",
                "classBreakInfos": [
                    fill_break(0, 63.9, [62, 126, 112, 52], "Lower draft risk"),
                    fill_break(64, 73.9, [209, 153, 62, 92], "Moderate draft risk"),
                    fill_break(74, 100, [175, 71, 60, 132], "Higher draft risk"),
                ],
            },
            opacity=0.88,
            blend_mode="multiply",
            popup_info=popup_info(
                "Draft risk cell {cell_id}",
                [
                    popup_field("combined_risk_score", "Combined risk score"),
                    popup_field("fire_density_score", "Fire history score"),
                    popup_field("wind_score", "Wind score"),
                    popup_field("road_access_score", "Road access score"),
                    popup_field("runoff_score", "Runoff score"),
                    popup_field("evaporation_score", "Evaporation score"),
                ],
                "Generated demo overlay. Replace with verified public inputs before publication.",
            ),
        ),
        "tanks": feature_collection_layer(
            "smokeywood_generated_tank_sites",
            "Proposed rainwater harvesting tank sites",
            "esriGeometryPoint",
            point_features(read_csv(DATA_DIR / "tank_sites.csv"), "longitude", "latitude"),
            tank_fields(),
            renderer={
                "type": "uniqueValue",
                "field1": "priority",
                "uniqueValueInfos": [
                    marker_value("High", [175, 71, 60, 255], 15, "High priority", style="esriSMSCircle"),
                    marker_value("Medium", [37, 91, 134, 255], 12, "Medium priority", style="esriSMSDiamond"),
                    marker_value("Low", [106, 91, 147, 255], 11, "Low priority", style="esriSMSTriangle"),
                ],
            },
            popup_info=popup_info(
                "{site_id}: {site_name}",
                [
                    popup_field("priority", "Priority"),
                    popup_field("suitability_score", "Suitability score"),
                    popup_field("risk_score", "Risk score"),
                    popup_field("access_score", "Access score"),
                    popup_field("purpose", "Purpose"),
                    popup_field("rationale", "Rationale"),
                    popup_field("review_status", "Review status"),
                ],
                "Draft planning point. Requires field review before engineering or publication.",
            ),
        ),
        "fires": feature_collection_layer(
            "smokeywood_fire_history_context",
            "Wildfire history context",
            "esriGeometryPoint",
            fire_features(),
            fire_fields(),
            renderer={
                "type": "simple",
                "symbol": marker_symbol([191, 119, 46, 255], 12, style="esriSMSDiamond"),
            },
            popup_info=popup_info(
                "{event_name} ({year})",
                [
                    popup_field("reported_acres", "Reported acres"),
                    popup_field("reported_impacts", "Reported impacts"),
                    popup_field("verification_status", "Verification status"),
                ],
                "Fire-history context used to frame the Smokeywood prevention demo.",
            ),
        ),
        "access": feature_collection_layer(
            "smokeywood_access_corridors",
            "Conceptual response access corridors",
            "esriGeometryPolyline",
            access_features(),
            access_fields(),
            renderer={
                "type": "simple",
                "symbol": {
                    "type": "esriSLS",
                    "style": "esriSLSDash",
                    "color": [37, 91, 134, 220],
                    "width": 2.5,
                },
            },
            opacity=0.92,
            popup_info=popup_info(
                "{name}",
                [popup_field("source_mode", "Source mode")],
                "Conceptual corridor used to show where installation, maintenance, and emergency response access may be more feasible.",
            ),
        ),
        "context": feature_collection_layer(
            "smokeywood_key_places",
            "Key places and tourism anchors",
            "esriGeometryPoint",
            point_features(
                [
                    {"name": "Gatlinburg", "type": "City context", "longitude": -83.5102, "latitude": 35.7143},
                    {"name": "Pigeon Forge", "type": "Tourism corridor", "longitude": -83.5543, "latitude": 35.7884},
                    {"name": "Dollywood", "type": "Tourism asset context", "longitude": -83.5305, "latitude": 35.7947},
                    {"name": "Great Smoky Mountains", "type": "Park context", "longitude": -83.4895, "latitude": 35.6118},
                ],
                "longitude",
                "latitude",
            ),
            context_fields(),
            renderer={
                "type": "simple",
                "symbol": marker_symbol([24, 33, 31, 255], 9, style="esriSMSSquare"),
            },
            popup_info=popup_info(
                "{name}",
                [popup_field("type", "Place type")],
                "Reference place included for orientation only.",
            ),
        ),
    }


def publish_webmap(gis: Any, title: str, map_id: str, definition: Mapping[str, Any], *, folder: str | None, force: bool, logger: Any) -> Any:
    existing = find_existing_item(gis, title, "Web Map")
    if existing and not force:
        logger.info("Reusing existing ArcGIS web map %s (%s).", title, existing.id)
        return existing

    properties = webmap_item_properties(title, map_id)
    if existing and force:
        item = existing
        with_retry(item.update, item_properties=properties, logger=logger)
    else:
        kwargs = {"item_properties": properties, "logger": logger}
        if folder:
            kwargs["folder"] = folder
        item = with_retry(gis.content.add, **kwargs)
    update_item_json(item, dict(definition), logger=logger)
    logger.info("Published ArcGIS web map %s (%s).", title, item.id)
    return item


def publish_storymap(gis: Any, config: Mapping[str, Any], spec: Mapping[str, Any], webmap_item: Any, force: bool, logger: Any) -> dict[str, str]:
    story_label = "Smokeywood Gatlinburg"
    county_cfg = load_county_config(
        story_label,
        resolve("county_configs"),
        fallback_template="smokeywood_gatlinburg.json",
    )
    narrative_rows = read_csv(DATA_DIR / "storymap_row.csv")
    narrative = narrative_rows[0].get("narrative", spec.get("summary", "")) if narrative_rows else str(spec.get("summary", ""))
    row = narrative_rows[0] if narrative_rows else {"county": story_label}
    row["county"] = story_label
    item = build_county_storymap(
        gis,
        config,
        story_label,
        webmap_item,
        narrative,
        county_cfg,
        county_row=row,
        force=force,
        logger=logger,
    )
    item_id = getattr(item, "id", "")
    return {
        "title": getattr(item, "title", ""),
        "item_id": item_id,
        "url": getattr(item, "homepage", None) or f"https://www.arcgis.com/home/item.html?id={item_id}",
        "manual_review": "Open the StoryMap editor and confirm map embeds/placeholders because ArcGIS may not expose every StoryMap node through the Python API.",
    }


def webmap_item_properties(title: str, map_id: str) -> dict[str, str]:
    if map_id == UNIFIED_MAP_ID:
        return {
            "title": title,
            "type": "Web Map",
            "snippet": "Unified Smokeywood draft map with risk surface, fire history, access corridors, key places, and proposed tank sites.",
            "tags": "Smokeywood,StoryMap,wildfire,rainwater harvesting,automation,draft,unified map",
            "description": (
                "All-layer Smokeywood planning map generated by the TDOT StoryMap automation demo. "
                "Design follows ArcGIS guidance: quieter light-gray basemap, transparent risk surface, "
                "shape-plus-color point symbols, focused pop-ups, and layer ordering that keeps proposed "
                "tank sites visible above context layers. Draft planning data; review before publication."
            ),
        }
    return {
        "title": title,
        "type": "Web Map",
        "snippet": f"Smokeywood draft web map generated for {map_id}.",
        "tags": "Smokeywood,StoryMap,wildfire,rainwater harvesting,automation,draft",
        "description": "Generated by the TDOT StoryMap automation demo. Draft planning data; review before publication.",
    }


def feature_collection_layer(
    layer_id: str,
    title: str,
    geometry_type: str,
    features: list[dict[str, Any]],
    fields: list[dict[str, str]],
    renderer: Mapping[str, Any],
    *,
    opacity: float = 1,
    visibility: bool = True,
    popup_info: Mapping[str, Any] | None = None,
    blend_mode: str | None = None,
) -> dict[str, Any]:
    collection_layer = {
        "layerDefinition": {
            "name": title,
            "type": "Feature Layer",
            "geometryType": geometry_type,
            "objectIdField": "ObjectID",
            "fields": fields,
            "drawingInfo": {"renderer": renderer},
        },
        "featureSet": {
            "geometryType": geometry_type,
            "spatialReference": {"wkid": 4326},
            "features": features,
        },
    }
    layer = {
        "id": layer_id,
        "title": title,
        "opacity": opacity,
        "visibility": visibility,
        "layerType": "ArcGISFeatureLayer",
        "featureCollection": {
            "layers": [collection_layer]
        },
    }
    if blend_mode:
        layer["blendMode"] = blend_mode
    if popup_info:
        layer["popupInfo"] = dict(popup_info)
        collection_layer["popupInfo"] = dict(popup_info)
    return layer


def risk_features() -> list[dict[str, Any]]:
    payload = json.loads((DATA_DIR / "risk_grid.geojson").read_text(encoding="utf-8"))
    features = []
    for index, feature in enumerate(payload.get("features", []), start=1):
        rings = feature.get("geometry", {}).get("coordinates", [[]])
        attributes = {key: value for key, value in feature.get("properties", {}).items()}
        attributes["ObjectID"] = index
        features.append({"geometry": {"rings": rings, "spatialReference": {"wkid": 4326}}, "attributes": attributes})
    return features


def point_features(rows: list[dict[str, Any]], lon_field: str, lat_field: str) -> list[dict[str, Any]]:
    features = []
    for index, row in enumerate(rows, start=1):
        attributes = {key: coerce_attribute_value(value) for key, value in row.items()}
        attributes["ObjectID"] = index
        features.append(
            {
                "geometry": {
                    "x": float(row[lon_field]),
                    "y": float(row[lat_field]),
                    "spatialReference": {"wkid": 4326},
                },
                "attributes": attributes,
            }
        )
    return features


def fire_features() -> list[dict[str, Any]]:
    coordinates = [
        (-83.5102, 35.7143),
        (-83.6420, 35.7230),
        (-83.1700, 35.9300),
        (-83.4800, 35.7600),
    ]
    rows = read_csv(DATA_DIR / "fire_history_demo.csv")
    for index, row in enumerate(rows):
        row["longitude"], row["latitude"] = coordinates[index % len(coordinates)]
    return point_features(rows, "longitude", "latitude")


def access_features() -> list[dict[str, Any]]:
    corridors = [
        ("The Spur and Pigeon Forge access corridor", [[-83.57, 35.79], [-83.55, 35.75], [-83.52, 35.72], [-83.50, 35.71]]),
        ("Park-edge access route concept", [[-83.55, 35.70], [-83.50, 35.68], [-83.46, 35.67], [-83.41, 35.66]]),
        ("East-side staging corridor concept", [[-83.49, 35.72], [-83.43, 35.73], [-83.38, 35.73], [-83.31, 35.77]]),
    ]
    return [
        {
            "geometry": {"paths": [path], "spatialReference": {"wkid": 4326}},
            "attributes": {"ObjectID": index, "name": name, "source_mode": "generated_demo_model"},
        }
        for index, (name, path) in enumerate(corridors, start=1)
    ]


def risk_fields() -> list[dict[str, str]]:
    return [
        field("ObjectID", "ObjectID", "esriFieldTypeOID"),
        field("cell_id", "Cell ID"),
        field("fire_density_score", "Fire density", "esriFieldTypeDouble"),
        field("wind_score", "Wind", "esriFieldTypeDouble"),
        field("road_access_score", "Road access", "esriFieldTypeDouble"),
        field("runoff_score", "Runoff", "esriFieldTypeDouble"),
        field("evaporation_score", "Evaporation", "esriFieldTypeDouble"),
        field("combined_risk_score", "Combined risk", "esriFieldTypeDouble"),
    ]


def tank_fields() -> list[dict[str, str]]:
    return [
        field("ObjectID", "ObjectID", "esriFieldTypeOID"),
        field("site_id", "Site ID"),
        field("site_name", "Site name"),
        field("priority", "Priority"),
        field("risk_score", "Risk score", "esriFieldTypeDouble"),
        field("access_score", "Access score", "esriFieldTypeDouble"),
        field("suitability_score", "Suitability score", "esriFieldTypeDouble"),
        field("rationale", "Rationale"),
        field("purpose", "Purpose"),
        field("access_note", "Access note"),
        field("review_status", "Review status"),
        field("source_mode", "Source mode"),
    ]


def fire_fields() -> list[dict[str, str]]:
    return [
        field("ObjectID", "ObjectID", "esriFieldTypeOID"),
        field("event_name", "Event"),
        field("year", "Year"),
        field("reported_acres", "Reported acres"),
        field("reported_impacts", "Reported impacts"),
        field("verification_status", "Verification status"),
    ]


def access_fields() -> list[dict[str, str]]:
    return [field("ObjectID", "ObjectID", "esriFieldTypeOID"), field("name", "Name"), field("source_mode", "Source mode")]


def context_fields() -> list[dict[str, str]]:
    return [field("ObjectID", "ObjectID", "esriFieldTypeOID"), field("name", "Name"), field("type", "Type")]


def field(name: str, alias: str, field_type: str = "esriFieldTypeString") -> dict[str, str]:
    return {"name": name, "alias": alias, "type": field_type}


def fill_break(min_value: float, max_value: float, color: list[int], label: str) -> dict[str, Any]:
    return {
        "classMinValue": min_value,
        "classMaxValue": max_value,
        "label": label,
        "symbol": {
            "type": "esriSFS",
            "style": "esriSFSSolid",
            "color": color,
            "outline": {"type": "esriSLS", "style": "esriSLSSolid", "color": [80, 80, 80, 80], "width": 0.45},
        },
    }


def marker_value(value: str, color: list[int], size: int, label: str, *, style: str = "esriSMSCircle") -> dict[str, Any]:
    return {"value": value, "label": label, "symbol": marker_symbol(color, size, style=style)}


def marker_symbol(color: list[int], size: int, style: str = "esriSMSCircle") -> dict[str, Any]:
    return {
        "type": "esriSMS",
        "style": style,
        "color": color,
        "size": size,
        "outline": {"type": "esriSLS", "style": "esriSLSSolid", "color": [255, 255, 255, 255], "width": 1.4},
    }


def topo_basemap() -> dict[str, Any]:
    return {
        "title": "Topographic",
        "baseMapLayers": [
            {
                "id": "World_Topo_Map",
                "layerType": "ArcGISTiledMapServiceLayer",
                "url": "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer",
                "visibility": True,
                "opacity": 1,
                "title": "World Topographic Map",
            }
        ],
    }


def light_gray_basemap() -> dict[str, Any]:
    return {
        "title": "Light Gray Canvas",
        "baseMapLayers": [
            {
                "id": "World_Light_Gray_Base",
                "layerType": "ArcGISTiledMapServiceLayer",
                "url": "https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer",
                "visibility": True,
                "opacity": 1,
                "title": "World Light Gray Canvas Base",
            },
            {
                "id": "World_Light_Gray_Reference",
                "layerType": "ArcGISTiledMapServiceLayer",
                "url": "https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer",
                "visibility": True,
                "opacity": 1,
                "isReference": True,
                "title": "World Light Gray Canvas Reference",
            },
        ],
    }


def popup_info(title: str, fields: list[dict[str, Any]], description: str = "") -> dict[str, Any]:
    return {
        "title": title,
        "description": description,
        "fieldInfos": fields,
    }


def popup_field(field_name: str, label: str) -> dict[str, Any]:
    return {"fieldName": field_name, "label": label, "visible": True}


def coerce_attribute_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped:
        return ""
    try:
        if "." in stripped:
            return float(stripped)
        return int(stripped)
    except ValueError:
        return value


def ensure_folder(gis: Any, title: str) -> str | None:
    try:
        folders = gis.users.me.folders or []
        for folder in folders:
            if folder.get("title") == title:
                return folder.get("id") or folder.get("folderId")
        created = gis.content.create_folder(title)
        if isinstance(created, Mapping):
            return created.get("id") or created.get("folderId")
    except Exception:
        return None
    return None


def find_existing_item(gis: Any, title: str, item_type: str) -> Any | None:
    owner = gis.users.me.username if gis.users.me else None
    query = f'title:"{title}"'
    if owner:
        query += f" AND owner:{owner}"
    for item in gis.content.search(query=query, item_type=item_type, max_items=10):
        if getattr(item, "title", None) == title:
            return item
    return None


def write_placeholder_results(items: list[Mapping[str, Any]]) -> None:
    values = {
        f"MAP_{str(item['map_id']).upper()}_ITEM_ID": item.get("item_id", "")
        for item in items
    }
    (OUTPUT_DIR / "arcgis_published_placeholders.json").write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")


def read_csv(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def resolve(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    return ROOT / candidate


if __name__ == "__main__":
    raise SystemExit(main())
