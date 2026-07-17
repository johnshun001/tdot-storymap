"""Authenticate to ArcGIS Online once and reuse that single connection.

Logging in is slow, so we memoize (cache) the connection: the first call to
``get_gis`` logs in; every later call returns the same ``GIS`` object.

The ``arcgis`` package is imported *inside* the function on purpose. It is a
large library that isn't needed for narrative-only runs, and importing it lazily
means the rest of the package can be imported (and unit-tested) even on a machine
where ``arcgis`` hasn't been installed yet.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from . import config as config_module

# Module-level cache. Key is a tuple that uniquely identifies the login so that,
# in the unlikely event you connect to two orgs, they don't collide.
_GIS_CACHE: Dict[tuple, Any] = {}


def get_gis(config: Dict[str, Any], logger: logging.Logger | None = None):
    """Return an authenticated ``arcgis.gis.GIS`` connection.

    Supports three auth styles, checked in this order:
      1. API key  (``arcgis.api_key`` / ``ARCGIS_API_KEY``)
      2. Username + password (``arcgis.username`` / ``arcgis.password``)
      3. Saved OAuth profile (``arcgis.profile`` / ``ARCGIS_PROFILE``)

    Args:
        config: The loaded configuration dictionary.
        logger: Optional logger for a "connected as ..." confirmation line.

    Returns:
        A connected ``GIS`` instance.

    Raises:
        ImportError: If the ``arcgis`` package isn't installed.
        ValueError: If no usable credentials are available.
    """
    arc = config["arcgis"]
    url = arc.get("url") or "https://www.arcgis.com"
    api_key = arc.get("api_key")
    username = arc.get("username")
    password = arc.get("password")
    profile = arc.get("profile")

    # Build a cache key from whichever credential we'll use.
    cache_key = (url, api_key or username or profile)
    if cache_key in _GIS_CACHE:
        return _GIS_CACHE[cache_key]

    try:
        from arcgis.gis import GIS
    except ImportError as error:  # pragma: no cover - depends on environment
        raise ImportError(
            "The 'arcgis' package is required for ArcGIS operations. "
            "Install it with:  pip install arcgis"
        ) from error

    if not config_module.is_placeholder(api_key):
        gis = GIS(url, api_key=api_key)
    elif not config_module.is_placeholder(username) and not config_module.is_placeholder(password):
        gis = GIS(url, username, password)
    elif not config_module.is_placeholder(profile):
        gis = GIS(profile=profile)
    else:
        raise ValueError(
            "No ArcGIS credentials found. Set either:\n"
            "  - arcgis.api_key  (or the ARCGIS_API_KEY env var), or\n"
            "  - arcgis.username + arcgis.password "
            "(or ARCGIS_USERNAME + ARCGIS_PASSWORD env vars), or\n"
            "  - arcgis.profile (or the ARCGIS_PROFILE env var)."
        )

    if logger:
        try:
            who = gis.users.me.username if gis.users.me else "anonymous"
        except Exception:  # noqa: BLE001 - cosmetic only
            who = "(unknown)"
        logger.info("Connected to ArcGIS Online at %s as %s", url, who)

    _GIS_CACHE[cache_key] = gis
    return gis
