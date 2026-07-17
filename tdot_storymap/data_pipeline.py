"""Read county data and refresh the hosted Feature Layer used by the maps."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from .config import is_placeholder
from .utils import chunked, clean_county_name, with_retry


COLUMN_ALIASES = {
    "county": "county",
    "county_name": "county",
    "name": "county",
    "countyname": "county",
    "fips": "fips",
    "geoid": "fips",
    "county_fips": "fips",
    "countyfp": "countyfp",
    "population": "population",
    "pop": "population",
    "total_population": "population",
    "road_miles": "road_miles",
    "roadmile": "road_miles",
    "roadmiles": "road_miles",
    "centerline_miles": "road_miles",
    "median_income": "median_income",
    "median_household_income": "median_income",
    "major_routes": "major_routes",
    "routes": "major_routes",
    "employment_base": "employment_base",
    "economic_context": "economic_context",
    "land_use": "land_use_notes",
    "land_use_notes": "land_use_notes",
    "demographics": "demo_notes",
    "demographic_notes": "demo_notes",
}


def _normalize_column_name(name: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")
    compact = normalized.replace("_", "")
    return COLUMN_ALIASES.get(normalized) or COLUMN_ALIASES.get(compact) or normalized


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    renamed: dict[str, str] = {}
    used: set[str] = set()
    for column in df.columns:
        target = _normalize_column_name(column)
        if target in used:
            target = str(column).strip()
        renamed[column] = target
        used.add(target)
    df = df.rename(columns=renamed)

    if "county" in df.columns:
        df["county"] = df["county"].map(lambda value: clean_county_name(value) if pd.notna(value) else value)
    if "fips" in df.columns:
        df["fips"] = df["fips"].map(_format_fips)
    if "countyfp" in df.columns:
        df["countyfp"] = df["countyfp"].map(_format_countyfp)
    return df


def _format_fips(value: Any) -> str | None:
    if _is_missing(value):
        return None
    digits = re.sub(r"\D", "", str(value).split(".")[0])
    if not digits:
        return None
    return digits.zfill(5) if len(digits) <= 5 else digits


def _format_countyfp(value: Any) -> str | None:
    if _is_missing(value):
        return None
    digits = re.sub(r"\D", "", str(value).split(".")[0])
    if not digits:
        return None
    return digits.zfill(3) if len(digits) <= 3 else digits


def _load_geojson(path: Path) -> pd.DataFrame:
    payload = json.loads(path.read_text(encoding="utf-8"))
    features = payload.get("features", [])
    rows: list[dict[str, Any]] = []
    for feature in features:
        properties = dict(feature.get("properties") or {})
        geometry = feature.get("geometry")
        if geometry is not None:
            properties["geometry"] = geometry
        rows.append(properties)
    return pd.DataFrame(rows)


def load_county_data(path: str | Path) -> pd.DataFrame:
    """Load county data from CSV or GeoJSON and normalize common field names."""
    data_path = Path(path)
    if not data_path.exists():
        raise FileNotFoundError(f"County data file not found: {data_path}")

    suffix = data_path.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(data_path)
    elif suffix in {".geojson", ".json"}:
        df = _load_geojson(data_path)
    else:
        raise ValueError("County data must be a .csv, .geojson, or .json file.")

    df = _normalize_columns(df)
    df.attrs["source_path"] = str(data_path)
    return df


def _json_safe(value: Any) -> Any:
    if _is_missing(value):
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:  # noqa: BLE001 - fall back below
            pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001 - fall back below
            pass
    return value


def _coerce_geometry(value: Any) -> dict[str, Any] | None:
    if _is_missing(value):
        return None
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            payload = json.loads(value)
            return payload if isinstance(payload, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (dict, list, tuple, set)):
        return False
    try:
        result = pd.isna(value)
    except (TypeError, ValueError):
        return False
    if result is pd.NA:
        return True
    try:
        return bool(result)
    except (TypeError, ValueError):
        return False


def _rows_to_features(df: pd.DataFrame) -> list[dict[str, Any]]:
    features: list[dict[str, Any]] = []
    geometry_columns = {"geometry", "shape", "SHAPE"}
    for row in df.to_dict(orient="records"):
        attributes: dict[str, Any] = {}
        geometry: dict[str, Any] | None = None
        for key, value in row.items():
            if key in geometry_columns:
                geometry = _coerce_geometry(value)
                continue
            attributes[key] = _json_safe(value)
        feature = {"attributes": attributes}
        if geometry:
            feature["geometry"] = geometry
        features.append(feature)
    return features


def overwrite_feature_layer(
    gis: Any,
    config: Mapping[str, Any],
    df: pd.DataFrame,
    *,
    logger: logging.Logger | None = None,
    chunk_size: int = 1000,
) -> Any:
    """Overwrite the configured hosted Feature Layer with the supplied DataFrame.

    The preferred path is ArcGIS Online's item overwrite. If that fails, the code
    falls back to truncating the first layer and adding features in chunks.
    """
    layer_id = config.get("data", {}).get("feature_layer_id")
    if is_placeholder(layer_id):
        raise ValueError("data.feature_layer_id is still a placeholder in config.yaml.")

    item = gis.content.get(layer_id)
    if item is None:
        raise ValueError(f"Hosted Feature Layer item not found: {layer_id}")

    try:
        from arcgis.features import FeatureLayerCollection
    except ImportError as error:  # pragma: no cover - depends on environment
        raise ImportError("Install the 'arcgis' package before refreshing Feature Layers.") from error

    source_path = df.attrs.get("source_path")
    if source_path and Path(source_path).exists():
        try:
            collection = FeatureLayerCollection.fromitem(item)
            result = with_retry(collection.manager.overwrite, source_path, logger=logger)
            if logger:
                logger.info("Overwrote hosted Feature Layer %s from %s.", item.title, source_path)
            return result
        except Exception as error:  # noqa: BLE001 - overwrite is finicky about source names
            if logger:
                logger.warning(
                    "Feature Layer overwrite failed for %s (%s). Falling back to truncate + add.",
                    item.title,
                    error,
                )

    collection = FeatureLayerCollection.fromitem(item)
    editable_layers = (
        getattr(collection, "layers", None)
        or getattr(item, "layers", None)
        or getattr(collection, "tables", None)
        or getattr(item, "tables", None)
        or []
    )
    if not editable_layers:
        raise ValueError(f"Feature Layer item has no editable layers or tables: {layer_id}")
    layer = editable_layers[0]

    if hasattr(layer, "manager") and hasattr(layer.manager, "truncate"):
        with_retry(layer.manager.truncate, logger=logger)
    else:
        with_retry(layer.delete_features, where="1=1", logger=logger)

    features = _rows_to_features(df)
    for batch in chunked(features, chunk_size):
        with_retry(layer.edit_features, adds=batch, logger=logger)
    if logger:
        logger.info("Uploaded %d records to %s using truncate + add.", len(features), item.title)
    return item


def get_county_row(df: pd.DataFrame, county: str) -> dict[str, Any]:
    """Return one normalized county record for a county name or FIPS value."""
    if df.empty:
        raise ValueError("County data file is empty.")

    target_name = clean_county_name(county)
    digits = re.sub(r"\D", "", str(county))

    matches = pd.DataFrame()
    if "county" in df.columns:
        matches = df[df["county"].map(lambda value: clean_county_name(value) == target_name)]
    if matches.empty and digits and "fips" in df.columns:
        target_fips = digits.zfill(5) if len(digits) <= 5 else digits
        matches = df[df["fips"].astype(str) == target_fips]
    if matches.empty and digits and "countyfp" in df.columns:
        target_countyfp = digits[-3:].zfill(3)
        matches = df[df["countyfp"].astype(str) == target_countyfp]

    if matches.empty:
        raise ValueError(f"County not found in data file: {county}")

    record = matches.iloc[0].to_dict()
    return {key: _json_safe(value) for key, value in record.items()}
