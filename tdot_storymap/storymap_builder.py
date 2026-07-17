"""Clone a StoryMap template and replace county placeholders where possible."""

from __future__ import annotations

import json
import logging
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

from .config import is_placeholder
from .utils import clean_county_name, county_slug, item_title, update_item_json, with_retry


PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def _owner_username(gis: Any) -> str | None:
    try:
        return gis.users.me.username if gis.users.me else None
    except Exception:  # noqa: BLE001 - cosmetic only
        return None


def find_existing_county_storymap(gis: Any, county: str) -> Any | None:
    """Return the existing county StoryMap item, if one exists."""
    title = item_title(county)
    query = f'title:"{title}"'
    owner = _owner_username(gis)
    if owner:
        query += f" AND owner:{owner}"

    for item in gis.content.search(query=query, max_items=30):
        if getattr(item, "title", None) != title:
            continue
        item_type = str(getattr(item, "type", "")).lower()
        if "story" in item_type:
            return item
    return None


def _deep_replace(value: Any, replacements: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        new_value = value
        for key, replacement in replacements.items():
            new_value = new_value.replace(f"{{{{{key}}}}}", str(replacement))
            new_value = new_value.replace(f"{{{{ {key} }}}}", str(replacement))
        return new_value
    if isinstance(value, list):
        return [_deep_replace(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: _deep_replace(item, replacements) for key, item in value.items()}
    return value


def _merge_placeholder_values_file(payload: dict[str, Any], directory: Path) -> None:
    reference = payload.get("placeholder_values_file")
    if not reference:
        return

    placeholder_path = Path(str(reference)).expanduser()
    candidates = [placeholder_path] if placeholder_path.is_absolute() else [
        directory.parent / placeholder_path,
        directory / placeholder_path,
    ]
    resolved = next((candidate for candidate in candidates if candidate.exists()), None)
    if resolved is None:
        payload["_placeholder_values_file_missing"] = str(reference)
        return

    external = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(external, Mapping):
        payload["_placeholder_values_file_error"] = f"Expected object in {resolved}"
        return

    merged = dict(external)
    merged.update(payload.get("placeholder_values") or {})
    payload["placeholder_values"] = merged
    payload["_placeholder_values_file"] = str(resolved)


def load_county_config(
    county: str,
    config_dir: str | Path = "county_configs",
    *,
    fallback_template: str = "_template.json",
) -> dict[str, Any]:
    """Load ``county_configs/<County>.json`` or fall back to ``_template.json``."""
    county_name = clean_county_name(county)
    slug = county_slug(county_name)
    directory = Path(config_dir)
    fallback = fallback_template or "_template.json"
    candidates = [
        directory / f"{slug}.json",
        directory / f"{county_name}.json",
        directory / fallback,
    ]
    if fallback != "_template.json":
        candidates.append(directory / "_template.json")

    path = next((candidate for candidate in candidates if candidate.exists()), None)
    if path is None:
        return {"county_name": county_name, "county_slug": slug}

    payload = json.loads(path.read_text(encoding="utf-8"))
    _merge_placeholder_values_file(payload, directory)
    replacements = {"COUNTY_NAME": county_name, "COUNTY_SLUG": slug}
    payload = _deep_replace(payload, replacements)
    payload.setdefault("county_name", county_name)
    payload.setdefault("county_slug", slug)
    payload["_source_config"] = str(path)
    return payload


def _clone_item(gis: Any, template_item: Any, title: str, logger: logging.Logger | None = None) -> Any:
    properties = {
        "title": title,
        "snippet": f"Automated TDOT county profile StoryMap for {title}.",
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


def _json_safe(value: Any) -> Any:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:  # noqa: BLE001 - non-scalar values can be odd
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:  # noqa: BLE001 - fall back below
            pass
    return value


def _flatten_values(prefix: str, value: Any, output: dict[str, str]) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key).startswith("_"):
                continue
            next_prefix = f"{prefix}_{key}" if prefix else str(key)
            _flatten_values(next_prefix, child, output)
        return
    if isinstance(value, (list, tuple)):
        output[prefix.upper()] = ", ".join(str(_json_safe(item)) for item in value if _json_safe(item) != "")
        return
    output[prefix.upper()] = str(_json_safe(value))


def _placeholder_values(
    county: str,
    webmap_item: Any,
    narrative_text: str,
    county_cfg: Mapping[str, Any],
    county_row: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    county_name = clean_county_name(county)
    values: dict[str, str] = {
        "COUNTY_NAME": county_name,
        "COUNTY_SLUG": county_slug(county_name),
        "NARRATIVE": narrative_text.strip(),
        "WEBMAP_ITEM_ID": getattr(webmap_item, "id", ""),
        "WEBMAP_TITLE": getattr(webmap_item, "title", ""),
    }

    row = county_row or {}
    for key, value in row.items():
        values[str(key).upper()] = str(_json_safe(value))

    _flatten_values("", county_cfg, values)
    for key, value in (county_cfg.get("placeholder_values") or {}).items():
        values[str(key).upper()] = str(_json_safe(value))
    values["COUNTY_NAME"] = county_name
    values["COUNTY_SLUG"] = county_slug(county_name)
    values["NARRATIVE"] = narrative_text.strip()
    values["WEBMAP_ITEM_ID"] = getattr(webmap_item, "id", "")
    return values


def _replace_placeholders(value: Any, replacements: Mapping[str, str]) -> tuple[Any, int]:
    count = 0

    def replace_string(text: str) -> str:
        nonlocal count

        def repl(match: re.Match[str]) -> str:
            nonlocal count
            key = match.group(1).upper()
            if key in replacements:
                count += 1
                return replacements[key]
            return match.group(0)

        return PLACEHOLDER_RE.sub(repl, text)

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            return replace_string(item)
        if isinstance(item, list):
            return [walk(child) for child in item]
        if isinstance(item, dict):
            return {key: walk(child) for key, child in item.items()}
        return item

    return walk(value), count


def _dict_looks_like_webmap_node(value: Mapping[str, Any]) -> bool:
    text_parts = []
    for key in ("type", "nodeType", "storyType", "resourceType", "subtype", "className"):
        if key in value:
            text_parts.append(str(value[key]).lower())
    text = " ".join(text_parts)
    return "webmap" in text or "web map" in text or text.strip() == "map"


def _replace_webmap_references(value: Any, template_webmap_id: str | None, webmap_item_id: str) -> tuple[Any, int]:
    count = 0

    def walk(item: Any) -> Any:
        nonlocal count
        if isinstance(item, list):
            return [walk(child) for child in item]
        if isinstance(item, dict):
            updated = {key: walk(child) for key, child in item.items()}
            if _dict_looks_like_webmap_node(updated):
                for key in ("itemId", "itemid", "item_id"):
                    if key in updated and updated[key] != webmap_item_id:
                        updated[key] = webmap_item_id
                        count += 1
            return updated
        if isinstance(item, str) and template_webmap_id and item == template_webmap_id:
            count += 1
            return webmap_item_id
        return item

    return walk(value), count


def _find_remaining_placeholders(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, str):
        found.update(match.group(0) for match in PLACEHOLDER_RE.finditer(value))
    elif isinstance(value, list):
        for item in value:
            found.update(_find_remaining_placeholders(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.update(_find_remaining_placeholders(item))
    return found


def _load_story_data(item: Any) -> dict[str, Any]:
    data = item.get_data() or {}
    if isinstance(data, str):
        return json.loads(data)
    return deepcopy(data)


def build_county_storymap(
    gis: Any,
    config: Mapping[str, Any],
    county: str,
    webmap_item: Any,
    narrative_text: str,
    county_cfg: Mapping[str, Any],
    *,
    county_row: Mapping[str, Any] | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> Any:
    """Clone or update a county StoryMap item and return it.

    StoryMaps automation support changes across ArcGIS API versions. This
    function performs the reliable generic work first: clone the template item,
    replace text placeholders in the item JSON, and replace embedded web map
    item IDs when they are visible to the API. Anything left over is logged as a
    manual touch-up item.
    """
    county_name = clean_county_name(county)
    title = item_title(county_name)

    existing = find_existing_county_storymap(gis, county_name)
    if existing and not force:
        if logger:
            logger.info("Reusing existing StoryMap item %s (%s).", existing.title, existing.id)
        return existing

    template_id = config.get("templates", {}).get("storymap_id")
    if is_placeholder(template_id):
        raise ValueError("templates.storymap_id is still a placeholder in config.yaml.")
    template = gis.content.get(template_id)
    if template is None:
        raise ValueError(f"Template StoryMap item not found: {template_id}")

    item = existing if existing and force else _clone_item(gis, template, title, logger)
    if logger and existing and force:
        logger.info("Updating existing StoryMap item in place because --force was used: %s", item.id)
    elif logger:
        logger.info("Created StoryMap item %s (%s).", item.title, item.id)

    story_data = _load_story_data(item)
    if not story_data and logger:
        logger.warning(
            "StoryMap item %s returned no editable JSON data. Manual StoryMap touch-up may be required.",
            item.id,
        )

    replacements = _placeholder_values(county_name, webmap_item, narrative_text, county_cfg, county_row)
    story_data, placeholder_count = _replace_placeholders(story_data, replacements)
    story_data, map_count = _replace_webmap_references(
        story_data,
        config.get("templates", {}).get("webmap_id"),
        getattr(webmap_item, "id", ""),
    )

    update_item_json(item, story_data, logger=logger)

    # Try a lightweight StoryMap API save as a compatibility check. If a local
    # ArcGIS version does not expose this cleanly, the item JSON update above has
    # still been attempted and we log the gap for the manual QA pass.
    try:
        from arcgis.apps.storymap import StoryMap

        story = StoryMap(item)
        if hasattr(story, "save"):
            story.save()
    except Exception as error:  # noqa: BLE001 - StoryMap API support is partial
        if logger:
            logger.warning(
                "StoryMap API save was not available for %s (%s). Review the item manually.",
                title,
                error,
            )

    if logger:
        logger.info(
            "StoryMap replacements for %s: placeholders=%d webmap_refs=%d",
            county_name,
            placeholder_count,
            map_count,
        )
        if map_count == 0:
            logger.warning(
                "No embedded web map reference was replaced for %s. The template may need a "
                "{{WEBMAP_ITEM_ID}} placeholder or manual map swap.",
                county_name,
            )
        for placeholder in sorted(_find_remaining_placeholders(story_data)):
            logger.warning(
                "Manual touch-up for %s: placeholder %s remains in the StoryMap template.",
                county_name,
                placeholder,
            )

    return item
