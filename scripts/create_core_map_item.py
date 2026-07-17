"""Create or update one ArcGIS core web map with all profile counties.

This is optional. It requires ArcGIS login credentials, but it does not require
hosted Feature Layer publishing privileges because it references the public
Census TIGERweb county boundary layer directly.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tdot_storymap.arcgis_client import get_gis
from tdot_storymap.config import load_config
from tdot_storymap.utils import update_item_json


TITLE = "TDOT County Profile Core Map"


def simple_fill_renderer(fill: list[int], outline: list[int], width: float) -> dict:
    return {
        "type": "simple",
        "symbol": {
            "type": "esriSFS",
            "style": "esriSFSSolid",
            "color": fill,
            "outline": {
                "type": "esriSLS",
                "style": "esriSLSSolid",
                "color": outline,
                "width": width,
            },
        },
    }


def feature_layer(
    *,
    layer_id: str,
    title: str,
    url: str,
    where: str,
    renderer: dict,
    opacity: float,
    popup_description: str,
) -> dict:
    return {
        "id": layer_id,
        "title": title,
        "url": url,
        "layerType": "ArcGISFeatureLayer",
        "visibility": True,
        "opacity": opacity,
        "definitionExpression": where,
        "layerDefinition": {
            "definitionExpression": where,
            "drawingInfo": {
                "renderer": renderer,
            },
        },
        "popupInfo": {
            "title": "{NAME}",
            "description": popup_description,
            "fieldInfos": [
                {"fieldName": "NAME", "label": "County"},
                {"fieldName": "GEOID", "label": "FIPS"},
            ],
        },
    }


def exact_item(gis, title: str, item_type: str):
    owner = gis.users.me.username if gis.users.me else None
    query = f'title:"{title}"'
    if owner:
        query += f" AND owner:{owner}"
    for item in gis.content.search(query=query, item_type=item_type, max_items=20):
        if item.title == title and item.type.lower() == item_type.lower():
            return item
    return None


def build_webmap_json(config: dict, fips_values: list[str]) -> dict:
    where = "GEOID IN (" + ",".join(f"'{fips}'" for fips in fips_values) + ")"
    boundary_url = config["data"]["county_boundary_layer_url"]
    return {
        "operationalLayers": [
            feature_layer(
                layer_id="tdot_tennessee_county_lines",
                title="Tennessee county lines",
                url=boundary_url,
                where="STATE = '47'",
                opacity=0.78,
                renderer=simple_fill_renderer([255, 255, 255, 0], [47, 125, 99, 170], 1),
                popup_description="County boundary context from Census TIGERweb.",
            ),
            feature_layer(
                layer_id="tdot_profile_counties",
                title="TDOT profile counties",
                url=boundary_url,
                where=where,
                opacity=1,
                renderer=simple_fill_renderer([130, 194, 163, 88], [23, 34, 31, 255], 2),
                popup_description="County FIPS: {GEOID}",
            ),
        ],
        "baseMap": {
            "baseMapLayers": [
                {
                    "id": "World_Topo_Map_8427",
                    "layerType": "ArcGISTiledMapServiceLayer",
                    "url": "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer",
                    "visibility": True,
                    "opacity": 1,
                    "title": "World Topographic Map",
                }
            ],
            "title": "Topographic",
        },
        "spatialReference": {"wkid": 102100, "latestWkid": 3857},
        "initialState": {
            "extent": {
                "xmin": -1.01e7,
                "ymin": 4.0e6,
                "xmax": -9.0e6,
                "ymax": 4.5e6,
                "spatialReference": {"wkid": 102100, "latestWkid": 3857},
            }
        },
        "authoringApp": "TDOT StoryMap Automation",
        "authoringAppVersion": "1.0.0",
        "version": "2.31",
    }


def update_config(core_map_id: str) -> None:
    config_path = ROOT / "config.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    raw.setdefault("templates", {})["core_webmap_id"] = core_map_id
    config_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def main() -> None:
    config = load_config(ROOT / "config.yaml")
    gis = get_gis(config)
    df = pd.read_csv(ROOT / "data" / "tennessee_counties.csv", dtype={"fips": str})
    webmap_json = build_webmap_json(config, df["fips"].tolist())

    item = exact_item(gis, TITLE, "Web Map")
    if item is None:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", delete=False) as tmp:
            json.dump(webmap_json, tmp)
            tmp_path = tmp.name
        try:
            item = gis.content.add(
                item_properties={
                    "title": TITLE,
                    "type": "Web Map",
                    "tags": "TDOT,county profile,automation,core map",
                    "snippet": "Core TDOT county profile web map listing all 95 Tennessee counties.",
                },
                data=tmp_path,
            )
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    else:
        item.update(
            item_properties={
                "title": TITLE,
                "tags": "TDOT,county profile,automation,core map",
                "snippet": "Core TDOT county profile web map listing all 95 Tennessee counties.",
            }
        )
        update_item_json(item, webmap_json)

    update_config(item.id)
    print(f"Core map item: {item.title} ({item.id})")
    print(f"https://www.arcgis.com/home/item.html?id={item.id}")


if __name__ == "__main__":
    main()
