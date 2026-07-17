"""Clone a county web map, zoom it to the county boundary, and add layers."""

from __future__ import annotations

import hashlib
import json
import logging
from copy import deepcopy
from typing import Any, Mapping

from .config import is_placeholder
from .utils import clean_county_name, county_slug, item_title, update_item_json, with_retry


def _owner_username(gis: Any) -> str | None:
    try:
        return gis.users.me.username if gis.users.me else None
    except Exception:  # noqa: BLE001 - cosmetic only
        return None


def find_existing_county_map(gis: Any, county: str) -> Any | None:
    """Return the existing county Web Map item, if one exists."""
    title = item_title(county)
    query = f'title:"{title}"'
    owner = _owner_username(gis)
    if owner:
        query += f" AND owner:{owner}"

    for item in gis.content.search(query=query, item_type="Web Map", max_items=20):
        if getattr(item, "title", None) == title and str(getattr(item, "type", "")).lower() == "web map":
            return item
    return None


def _clone_item(gis: Any, template_item: Any, title: str, logger: logging.Logger | None = None) -> Any:
    """Clone an ArcGIS item, using copy_item first and clone_items as fallback."""
    properties = {
        "title": title,
        "snippet": f"Automated TDOT county profile web map for {title}.",
        "tags": "TDOT,StoryMap,rural counties,county profile,automation",
    }
    try:
        cloned = template_item.copy_item(title=title, tags=properties["tags"])
        with_retry(cloned.update, item_properties=properties, logger=logger)
        return cloned
    except Exception as error:  # noqa: BLE001 - ArcGIS versions differ here
        if logger:
            logger.warning("template.copy_item failed for %s (%s); trying clone_items.", title, error)

    cloned_items = gis.content.clone_items([template_item], copy_data=True, search_existing_items=False)
    if not cloned_items:
        raise RuntimeError(f"ArcGIS clone_items returned no item for template {template_item.id}")
    cloned = cloned_items[0]
    with_retry(cloned.update, item_properties=properties, logger=logger)
    return cloned


def _county_name_and_fips(county: str, county_row: Mapping[str, Any] | None = None) -> tuple[str, str | None]:
    row = county_row or {}
    name = (
        row.get("county")
        or row.get("county_name")
        or row.get("name")
        or row.get("NAME")
        or county
    )
    fips = row.get("fips") or row.get("county_fips") or row.get("COUNTYFP") or row.get("GEOID")
    return clean_county_name(str(name)), str(fips).strip() if fips not in (None, "") else None


def _sql_escape(value: str) -> str:
    return value.replace("'", "''")


def _boundary_where_clauses(
    config: Mapping[str, Any],
    county: str,
    county_row: Mapping[str, Any] | None = None,
) -> list[str]:
    data_cfg = config.get("data", {})
    name_field = data_cfg.get("county_name_field", "NAME")
    fips_field = data_cfg.get("county_fips_field", "COUNTYFP")
    county_name, fips = _county_name_and_fips(county, county_row)

    clauses = [
        f"UPPER({name_field}) = '{_sql_escape(county_name.upper())}'",
        f"UPPER({name_field}) = '{_sql_escape((county_name + ' County').upper())}'",
        f"{name_field} LIKE '{_sql_escape(county_name)}%'",
    ]

    if fips:
        digits = "".join(ch for ch in fips if ch.isdigit())
        fips_candidates = [digits]
        if len(digits) == 5:
            fips_candidates.append(digits[-3:])
        for candidate in dict.fromkeys(fips_candidates):
            if candidate:
                clauses.insert(0, f"{fips_field} = '{_sql_escape(candidate)}'")

    custom_template = data_cfg.get("county_boundary_where_template")
    if custom_template:
        clauses.insert(
            0,
            str(custom_template).format(
                county_name=_sql_escape(county_name),
                county_name_upper=_sql_escape(county_name.upper()),
                fips=_sql_escape(fips or ""),
            ),
        )

    return clauses


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _walk_coordinates(value: Any, xs: list[float], ys: list[float]) -> None:
    if isinstance(value, Mapping):
        if _is_number(value.get("x")) and _is_number(value.get("y")):
            xs.append(float(value["x"]))
            ys.append(float(value["y"]))
        for child in value.values():
            _walk_coordinates(child, xs, ys)
        return

    if isinstance(value, (list, tuple)):
        if len(value) >= 2 and _is_number(value[0]) and _is_number(value[1]):
            xs.append(float(value[0]))
            ys.append(float(value[1]))
            return
        for child in value:
            _walk_coordinates(child, xs, ys)


def _geometry_to_extent(geometry: Mapping[str, Any]) -> dict[str, Any]:
    """Compute an ArcGIS envelope from polygon, polyline, point, or envelope geometry."""
    spatial_ref = geometry.get("spatialReference") or {"wkid": 4326}
    if all(key in geometry for key in ("xmin", "ymin", "xmax", "ymax")):
        return {
            "xmin": geometry["xmin"],
            "ymin": geometry["ymin"],
            "xmax": geometry["xmax"],
            "ymax": geometry["ymax"],
            "spatialReference": spatial_ref,
        }

    xs: list[float] = []
    ys: list[float] = []
    _walk_coordinates(geometry, xs, ys)
    if not xs or not ys:
        raise ValueError("County boundary geometry did not contain coordinates.")

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    width = max(xmax - xmin, 0.01)
    height = max(ymax - ymin, 0.01)
    pad_x = width * 0.05
    pad_y = height * 0.05
    return {
        "xmin": xmin - pad_x,
        "ymin": ymin - pad_y,
        "xmax": xmax + pad_x,
        "ymax": ymax + pad_y,
        "spatialReference": spatial_ref,
    }


def get_county_extent(
    gis: Any,
    config: Mapping[str, Any],
    county: str,
    county_row: Mapping[str, Any] | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Query the configured county-boundary Feature Layer and return an extent."""
    boundary_url = config.get("data", {}).get("county_boundary_layer_url")
    if is_placeholder(boundary_url):
        raise ValueError(
            "data.county_boundary_layer_url is still a placeholder. Add a real county "
            "boundary Feature Layer URL to config.yaml."
        )

    try:
        from arcgis.features import FeatureLayer
    except ImportError as error:  # pragma: no cover - depends on environment
        raise ImportError("Install the 'arcgis' package before generating web maps.") from error

    layer = FeatureLayer(boundary_url, gis=gis)
    attempted: list[str] = []
    for where in _boundary_where_clauses(config, county, county_row):
        attempted.append(where)
        result = with_retry(
            layer.query,
            where=where,
            out_fields="*",
            return_geometry=True,
            result_record_count=1,
            logger=logger,
        )
        features = getattr(result, "features", []) or []
        if not features:
            continue
        geometry = getattr(features[0], "geometry", None) or {}
        if logger:
            logger.info("Boundary query matched %s with where=%s", clean_county_name(county), where)
        return _geometry_to_extent(geometry)

    raise ValueError(
        "No county boundary matched for "
        f"{clean_county_name(county)}. Tried where clauses: {attempted}"
    )


def _layer_reference_is_url(reference: str) -> bool:
    return reference.lower().startswith(("http://", "https://"))


def _stable_layer_id(label: str, reference: str) -> str:
    digest = hashlib.sha1(reference.encode("utf-8")).hexdigest()[:10]
    return f"tdot_{county_slug(label)}_{digest}"


def _simple_fill_renderer(
    fill: list[int],
    outline: list[int],
    *,
    width: float,
) -> dict[str, Any]:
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


def _feature_layer_reference(
    *,
    layer_id: str,
    title: str,
    url: str,
    where: str,
    renderer: Mapping[str, Any],
    visibility: bool = True,
    opacity: float = 1,
    popup_title: str = "{NAME}",
    popup_description: str = "",
) -> dict[str, Any]:
    return {
        "id": layer_id,
        "title": title,
        "url": url,
        "layerType": "ArcGISFeatureLayer",
        "visibility": visibility,
        "opacity": opacity,
        "definitionExpression": where,
        "layerDefinition": {
            "definitionExpression": where,
            "drawingInfo": {
                "renderer": deepcopy(dict(renderer)),
            },
        },
        "popupInfo": {
            "title": popup_title,
            "description": popup_description,
            "fieldInfos": [
                {"fieldName": "NAME", "label": "County"},
                {"fieldName": "GEOID", "label": "FIPS"},
            ],
        },
    }


def add_county_reference_layers(
    webmap_definition: dict[str, Any],
    config: Mapping[str, Any],
    county: str,
    county_row: Mapping[str, Any] | None = None,
    *,
    logger: logging.Logger | None = None,
) -> int:
    """Add ArcGIS-operable county context and selected-boundary layers.

    These layers make the output useful when opened directly in ArcGIS Online:
    Map Viewer gets real layer-list toggles for Tennessee county lines and the
    selected county outline instead of relying on a separate demo wrapper.
    """
    boundary_url = config.get("data", {}).get("county_boundary_layer_url")
    if is_placeholder(boundary_url):
        if logger:
            logger.warning("County boundary layer URL is still a placeholder; skipping map context layers.")
        return 0

    county_name, fips = _county_name_and_fips(county, county_row)
    county_where = " OR ".join(f"({clause})" for clause in _boundary_where_clauses(config, county_name, county_row))

    data_cfg = config.get("data", {})
    state_field = data_cfg.get("county_state_field", "STATE")
    fips_digits = "".join(ch for ch in str(fips or data_cfg.get("state_fips", "47")) if ch.isdigit())
    state_fips = (fips_digits[:2] if len(fips_digits) >= 2 else str(data_cfg.get("state_fips", "47"))).strip()
    state_where = f"{state_field} = '{_sql_escape(state_fips or '47')}'"

    context_layer = _feature_layer_reference(
        layer_id="tdot_tennessee_county_lines",
        title="Tennessee county lines",
        url=str(boundary_url),
        where=state_where,
        visibility=True,
        opacity=0.78,
        renderer=_simple_fill_renderer(
            [255, 255, 255, 0],
            [47, 125, 99, 170],
            width=1,
        ),
        popup_description="County boundary context from Census TIGERweb.",
    )
    selected_layer = _feature_layer_reference(
        layer_id="tdot_selected_county_boundary",
        title=f"{county_name} county boundary",
        url=str(boundary_url),
        where=county_where,
        visibility=True,
        opacity=1,
        renderer=_simple_fill_renderer(
            [200, 117, 61, 96],
            [23, 34, 31, 255],
            width=2.25,
        ),
        popup_title=f"{county_name} County",
        popup_description="Selected county profile boundary.",
    )

    managed_ids = {context_layer["id"], selected_layer["id"]}
    operational_layers = webmap_definition.setdefault("operationalLayers", [])
    before_count = len(operational_layers)
    operational_layers[:] = [
        layer for layer in operational_layers if not (isinstance(layer, Mapping) and layer.get("id") in managed_ids)
    ]

    operational_layers.insert(0, context_layer)
    operational_layers.append(selected_layer)

    if logger:
        removed = before_count - len(operational_layers) + 2
        action = "Refreshed" if removed else "Added"
        logger.info("%s ArcGIS county boundary controls for %s.", action, county_name)

    return 2


def add_layers(
    webmap_definition: dict[str, Any],
    layers: Mapping[str, Any],
    *,
    gis: Any | None = None,
    logger: logging.Logger | None = None,
) -> int:
    """Add configured layer item IDs or service URLs to a web map JSON definition.

    Returns the number of new layers added.
    """
    operational_layers = webmap_definition.setdefault("operationalLayers", [])
    existing_refs = {
        str(layer.get("itemId") or layer.get("url") or layer.get("id"))
        for layer in operational_layers
        if isinstance(layer, Mapping)
    }

    added = 0
    for label, reference in (layers or {}).items():
        if is_placeholder(reference):
            if logger:
                logger.warning("Layer %s is still a placeholder; skipping.", label)
            continue

        ref = str(reference).strip()
        if ref in existing_refs:
            if logger:
                logger.info("Layer %s already exists in web map; skipping.", label)
            continue

        title = str(label).replace("_", " ").title()
        layer_def: dict[str, Any] = {
            "id": _stable_layer_id(str(label), ref),
            "title": title,
            "visibility": True,
            "opacity": 1,
        }

        if _layer_reference_is_url(ref):
            layer_def.update({"url": ref, "layerType": "ArcGISFeatureLayer"})
        else:
            layer_item = gis.content.get(ref) if gis is not None else None
            layer_def["itemId"] = ref
            if layer_item is not None:
                layer_def["title"] = getattr(layer_item, "title", title)
                url = getattr(layer_item, "url", None)
                if url:
                    layer_def["url"] = url

        operational_layers.append(layer_def)
        existing_refs.add(ref)
        added += 1
        if logger:
            logger.info("Added layer %s to web map.", layer_def["title"])

    return added


def _load_webmap_definition(item: Any) -> dict[str, Any]:
    """Load WebMap JSON, preferring arcgis.mapping.WebMap when available."""
    try:
        from arcgis.mapping import WebMap

        webmap = WebMap(item)
        definition = getattr(webmap, "definition", None)
        if isinstance(definition, dict):
            return deepcopy(definition)
    except Exception:  # noqa: BLE001 - fall back to raw item data
        pass

    data = item.get_data() or {}
    if isinstance(data, str):
        return json.loads(data)
    return deepcopy(data)


def _set_initial_extent(webmap_definition: dict[str, Any], extent: Mapping[str, Any]) -> None:
    initial_state = webmap_definition.setdefault("initialState", {})
    initial_state["extent"] = dict(extent)
    initial_state["viewpoint"] = {"targetGeometry": dict(extent)}
    webmap_definition["extent"] = dict(extent)


def clone_county_map(
    gis: Any,
    config: Mapping[str, Any],
    county: str,
    *,
    county_row: Mapping[str, Any] | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> Any:
    """Clone or update a county web map and return the ArcGIS item."""
    county_name, _ = _county_name_and_fips(county, county_row)
    title = item_title(county_name)

    existing = find_existing_county_map(gis, county_name)
    if existing and not force:
        if logger:
            logger.info("Reusing existing web map item %s (%s).", existing.title, existing.id)
        return existing

    template_id = config.get("templates", {}).get("webmap_id")
    if is_placeholder(template_id):
        raise ValueError("templates.webmap_id is still a placeholder in config.yaml.")
    template = gis.content.get(template_id)
    if template is None:
        raise ValueError(f"Template web map item not found: {template_id}")

    item = existing if existing and force else _clone_item(gis, template, title, logger)
    if logger and existing and force:
        logger.info("Updating existing web map item in place because --force was used: %s", item.id)
    elif logger:
        logger.info("Created web map item %s (%s).", item.title, item.id)

    extent = get_county_extent(gis, config, county_name, county_row, logger)
    definition = _load_webmap_definition(item)
    _set_initial_extent(definition, extent)
    add_layers(definition, config.get("layers", {}), gis=gis, logger=logger)
    add_county_reference_layers(definition, config, county_name, county_row, logger=logger)

    update_item_json(item, definition, logger=logger)
    if logger:
        logger.info("Saved web map %s with county extent.", item.title)
    return item
