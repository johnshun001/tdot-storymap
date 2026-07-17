"""Small shared helpers: logging, county-name cleanup, and retry-with-backoff.

These are deliberately tiny and dependency-free so every other module can lean
on them. Nothing here talks to ArcGIS or Claude.
"""

from __future__ import annotations

import logging
import json
import os
import re
import tempfile
import time
from typing import Any, Callable, Iterator, List, TypeVar

T = TypeVar("T")

# A single logger name shared across the whole package. Calling setup_logger()
# more than once is safe — it won't add duplicate handlers.
LOGGER_NAME = "tdot_storymap"


def setup_logger(log_path: str = "counties_log.txt") -> logging.Logger:
    """Create (or fetch) the package logger.

    Logs go to BOTH the screen and ``log_path`` so you can watch progress live
    and still have a permanent record in counties_log.txt afterwards.

    Args:
        log_path: File to append log lines to.

    Returns:
        A configured ``logging.Logger``.
    """
    logger = logging.getLogger(LOGGER_NAME)

    # If we've already configured this logger in a previous call, reuse it.
    # (Without this guard, repeated calls would stack up duplicate handlers and
    # every line would print two, three, four... times.)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Handler 1: write to the log file.
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    # Handler 2: print to the console (stderr by default).
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    return logger


def clean_county_name(name: str) -> str:
    """Return a tidy, human-readable county name.

    Strips surrounding whitespace and a trailing word "County" (case
    insensitive) so "  Bedford County " and "bedford" both become "Bedford".
    """
    cleaned = str(name).strip()
    # Remove a trailing " County" if present (e.g. "Bedford County" -> "Bedford").
    cleaned = re.sub(r"\s+county$", "", cleaned, flags=re.IGNORECASE).strip()
    # Title-case so "VAN BUREN" -> "Van Buren", then restore Tennessee
    # county names whose internal capitalization is meaningful.
    titled = cleaned.title() if cleaned else cleaned
    special_cases = {
        "Dekalb": "DeKalb",
        "Mcminn": "McMinn",
        "Mcnairy": "McNairy",
    }
    return special_cases.get(titled, titled)


def normalize_county_name(name: str) -> str:
    """Public alias used by the project plan and README."""
    return clean_county_name(name)


def county_slug(name: str) -> str:
    """Turn a county name into a safe token for filenames and item titles.

    "Van Buren County" -> "Van_Buren". Only letters, numbers, and underscores
    survive, so it is safe to drop into a filename or an ArcGIS item title.
    """
    cleaned = clean_county_name(name)
    # Replace any run of non-alphanumeric characters with a single underscore.
    slug = re.sub(r"[^A-Za-z0-9]+", "_", cleaned).strip("_")
    return slug


def item_title(name: str) -> str:
    """Standard ArcGIS item title for a county, e.g. "County_Profile_Bedford"."""
    return f"County_Profile_{county_slug(name)}"


def chunked(items: List[T], size: int) -> Iterator[List[T]]:
    """Yield ``items`` in lists of at most ``size`` (used to batch uploads)."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def with_retry(
    func: Callable[..., T],
    *args,
    retries: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    logger: logging.Logger | None = None,
    **kwargs,
) -> T:
    """Call ``func(*args, **kwargs)``, retrying with exponential backoff.

    ArcGIS Online occasionally returns transient errors (HTTP 429 "too many
    requests", or 5xx server hiccups). Rather than crash, we wait a little
    longer after each failure (1s, 2s, 4s, 8s, ...) before trying again.

    Note: the Anthropic SDK already retries internally, so the narrative module
    does not need this — it is mainly for ArcGIS REST calls.

    Args:
        func: The function to call.
        retries: How many attempts to make before giving up.
        base_delay: Seconds to wait after the first failure.
        max_delay: Cap on the wait between attempts.
        logger: Optional logger for warning messages.

    Returns:
        Whatever ``func`` returns on success.

    Raises:
        The last exception raised by ``func`` if every attempt fails.
    """
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            return func(*args, **kwargs)
        except Exception as error:  # noqa: BLE001 - we genuinely want to retry anything transient
            last_error = error
            delay = min(base_delay * (2 ** attempt), max_delay)
            if logger:
                logger.warning(
                    "Attempt %d/%d failed (%s). Retrying in %.1fs...",
                    attempt + 1,
                    retries,
                    error,
                    delay,
                )
            # Don't sleep after the final attempt — we're about to re-raise.
            if attempt < retries - 1:
                time.sleep(delay)

    assert last_error is not None  # for type checkers; always set if we got here
    raise last_error


def update_item_json(item: Any, data: dict[str, Any], logger: logging.Logger | None = None) -> Any:
    """Update ArcGIS item JSON, falling back to a temporary JSON file if needed."""
    try:
        return item.update(data=data)
    except Exception as first_error:  # noqa: BLE001 - ArcGIS versions differ here
        if logger:
            logger.warning(
                "ArcGIS item.update(data=dict) failed for %s (%s). Retrying with a JSON file.",
                getattr(item, "id", "(unknown item)"),
                first_error,
            )

    fd, temp_path = tempfile.mkstemp(prefix="tdot_storymap_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return with_retry(item.update, data=temp_path, logger=logger)
    finally:
        try:
            os.remove(temp_path)
        except FileNotFoundError:
            pass
