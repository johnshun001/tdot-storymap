"""Clone ArcGIS Dashboard templates and point them at county map outputs."""

from __future__ import annotations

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


def _dashboard_title(county: str, dashboard_name: str) -> str:
    return f"{item_title(county)}_{county_slug(dashboard_name)}_Dashboard"


def find_existing_dashboard(gis: Any, county: str, dashboard_name: str) -> Any | None:
    """Return an existing dashboard clone for this county/name, if present."""
    title = _dashboard_title(county, dashboard_name)
    query = f'title:"{title}"'
    owner = _owner_username(gis)
    if owner:
        query += f" AND owner:{owner}"
    for item in gis.content.search(query=query, max_items=30):
        if getattr(item, "title", None) == title and "dashboard" in str(getattr(item, "type", "")).lower():
            return item
    return None


def _clone_item(gis: Any, template_item: Any, title: str, logger: logging.Logger | None = None) -> Any:
    tags = "TDOT,Dashboard,county profile,automation"
    properties = {
        "title": title,
        "snippet": f"Automated TDOT dashboard for {title}.",
        "tags": tags,
    }
    try:
        cloned = template_item.copy_item(title=title, tags=tags)
        with_retry(cloned.update, item_properties=properties, logger=logger)
        return cloned
    except Exception as error:  # noqa: BLE001 - ArcGIS versions vary
        if logger:
            logger.warning("Dashboard copy_item failed for %s (%s); trying clone_items.", title, error)
    cloned_items = gis.content.clone_items([template_item], copy_data=True, search_existing_items=False)
    if not cloned_items:
        raise RuntimeError(f"ArcGIS clone_items returned no dashboard for template {template_item.id}")
    cloned = cloned_items[0]
    with_retry(cloned.update, item_properties=properties, logger=logger)
    return cloned


def _load_item_data(item: Any) -> dict[str, Any]:
    data = item.get_data() or {}
    if isinstance(data, str):
        return json.loads(data)
    return deepcopy(data)


def _replace_placeholders(value: Any, replacements: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        updated = value
        for key, replacement in replacements.items():
            updated = updated.replace(f"{{{{{key}}}}}", replacement)
            updated = updated.replace(f"{{{{ {key} }}}}", replacement)
        return updated
    if isinstance(value, list):
        return [_replace_placeholders(child, replacements) for child in value]
    if isinstance(value, dict):
        return {key: _replace_placeholders(child, replacements) for key, child in value.items()}
    return value


def _replacement_values(
    county: str,
    dashboard_name: str,
    webmap_item: Any,
    county_row: Mapping[str, Any] | None,
) -> dict[str, str]:
    county_name = clean_county_name(county)
    values = {
        "COUNTY_NAME": county_name,
        "COUNTY_SLUG": county_slug(county_name),
        "DASHBOARD_NAME": dashboard_name,
        "WEBMAP_ITEM_ID": getattr(webmap_item, "id", ""),
        "WEBMAP_TITLE": getattr(webmap_item, "title", ""),
    }
    for key, value in (county_row or {}).items():
        values[str(key).upper()] = "" if value is None else str(value)
    return values


def build_county_dashboards(
    gis: Any,
    config: Mapping[str, Any],
    county: str,
    webmap_item: Any,
    *,
    county_row: Mapping[str, Any] | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> list[Any]:
    """Clone configured dashboard templates for one county.

    ``config.yaml`` can define:

    dashboards:
      safety: "DASHBOARD_TEMPLATE_ITEM_ID"
      mobility: "DASHBOARD_TEMPLATE_ITEM_ID"
      economy: "DASHBOARD_TEMPLATE_ITEM_ID"
    """
    dashboard_templates = config.get("dashboards", {}) or {}
    created: list[Any] = []

    for dashboard_name, template_id in dashboard_templates.items():
        if is_placeholder(template_id):
            if logger:
                logger.warning("Dashboard template %s is still a placeholder; skipping.", dashboard_name)
            continue

        county_name = clean_county_name(county)
        title = _dashboard_title(county_name, str(dashboard_name))
        existing = find_existing_dashboard(gis, county_name, str(dashboard_name))
        if existing and not force:
            if logger:
                logger.info("Reusing existing dashboard %s (%s).", existing.title, existing.id)
            created.append(existing)
            continue

        template = gis.content.get(template_id)
        if template is None:
            raise ValueError(f"Dashboard template item not found for {dashboard_name}: {template_id}")

        dashboard_item = existing if existing and force else _clone_item(gis, template, title, logger)
        dashboard_data = _load_item_data(dashboard_item)
        if dashboard_data:
            dashboard_data = _replace_placeholders(
                dashboard_data,
                _replacement_values(county_name, str(dashboard_name), webmap_item, county_row),
            )
            update_item_json(dashboard_item, dashboard_data, logger=logger)
        elif logger:
            logger.warning(
                "Dashboard %s returned no editable JSON data. Manual dashboard review may be required.",
                title,
            )

        created.append(dashboard_item)
        if logger:
            logger.info("Prepared dashboard %s (%s).", dashboard_item.title, dashboard_item.id)

    return created
