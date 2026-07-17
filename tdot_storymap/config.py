"""Load and validate config.yaml, and resolve secrets from environment variables.

The golden rule: real secrets (passwords, API keys) should NOT be committed in
config.yaml. Leave the placeholder text in the file and instead set an
environment variable. This module reads the YAML, and wherever it finds a
leftover placeholder it falls back to the matching environment variable:

    config.yaml value left as placeholder   ->   environment variable used
    ----------------------------------------     ------------------------------
    arcgis.username                              ARCGIS_USERNAME
    arcgis.password                              ARCGIS_PASSWORD
    arcgis.api_key                               ARCGIS_API_KEY
    arcgis.profile                               ARCGIS_PROFILE
    anthropic.api_key                            ANTHROPIC_API_KEY

``load_config`` only checks that the structure of the file is complete. It does
NOT require real credentials, because some runs (e.g. ``--skip-storymap``) only
need the Anthropic key and never touch ArcGIS. Each component checks for its own
credentials when it actually needs them.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import yaml

# Top-level sections and the keys we expect inside each. Empty list = the
# section must exist but we don't require specific keys inside it.
REQUIRED_STRUCTURE: Dict[str, list] = {
    "arcgis": ["url"],
    "anthropic": ["api_key", "model"],
    "templates": ["webmap_id", "storymap_id"],
    "data": ["feature_layer_id", "county_boundary_layer_url"],
    "layers": [],
    "output": ["narratives_dir"],
}


def _is_placeholder(value: Any) -> bool:
    """True if ``value`` is missing or still the example/placeholder text.

    We treat empty strings, ``None``, and the ALL_CAPS placeholder tokens in the
    shipped config.yaml (e.g. ``YOUR_ARCGIS_PASSWORD``, ``TEMPLATE_WEBMAP_ITEM_ID``)
    as "not a real value yet".
    """
    if value is None:
        return True
    text = str(value).strip()
    if not text:
        return True
    # The placeholders in config.yaml all look like CAPITAL_SNAKE_CASE and start
    # with one of these prefixes, or end in a tell-tale suffix.
    if text.startswith(("YOUR_", "TEMPLATE_", "HOSTED_")):
        return True
    if text.endswith(("_ITEM_ID", "_OR_URL")):
        return True
    if "..." in text:
        return True
    return False


def _resolve(value: Any, env_var: str) -> str | None:
    """Return ``value`` if it's real, otherwise the environment variable."""
    if not _is_placeholder(value):
        return str(value)
    return os.environ.get(env_var)


def _load_local_env(base_dir: Path) -> None:
    """Load simple KEY=VALUE pairs from a local .env file if one exists.

    This keeps secrets out of config.yaml and out of screen recordings while
    still allowing ``python main.py ...`` to work from a normal terminal.
    Existing environment variables win over .env values.
    """
    env_path = base_dir / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(path: str = "config.yaml") -> Dict[str, Any]:
    """Read, validate, and return the configuration dictionary.

    Args:
        path: Path to the YAML config file.

    Returns:
        The parsed config as a nested dict, with credentials resolved from
        environment variables where the file still holds placeholders.

    Raises:
        FileNotFoundError: If ``path`` doesn't exist.
        ValueError: If required sections/keys are missing, with a clear,
            itemized list of exactly what's absent.
    """
    candidate_path = Path(path).expanduser()
    if not candidate_path.exists():
        raise FileNotFoundError(
            f"Config file not found: {path}\n"
            "Copy the shipped config.yaml and fill in your details."
        )

    config_path = candidate_path.resolve()
    with open(config_path, "r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    config["_config_path"] = str(config_path)
    config["_base_dir"] = str(config_path.parent)
    _load_local_env(config_path.parent)

    # --- Structural validation: collect everything that's missing, then report
    # it all at once so the user can fix it in a single pass. ---
    problems = []
    for section, keys in REQUIRED_STRUCTURE.items():
        if section not in config or config[section] is None:
            problems.append(f"  - missing section: '{section}'")
            continue
        for key in keys:
            if key not in config[section]:
                problems.append(f"  - missing key: '{section}.{key}'")

    if "arcgis" in config and isinstance(config["arcgis"], dict):
        arc = config["arcgis"]
        has_userpass_keys = "username" in arc and "password" in arc
        has_token_key = "api_key" in arc
        has_profile_key = "profile" in arc
        if not (has_userpass_keys or has_token_key or has_profile_key):
            problems.append(
                "  - missing ArcGIS credential keys: provide 'arcgis.api_key', "
                "'arcgis.profile', or both 'arcgis.username' and 'arcgis.password'"
            )

    if problems:
        raise ValueError(
            "config.yaml is incomplete. Please fix the following:\n"
            + "\n".join(problems)
        )

    # --- Resolve secrets from the environment where placeholders remain. ---
    arc = config["arcgis"]
    arc["username"] = _resolve(arc.get("username"), "ARCGIS_USERNAME")
    arc["password"] = _resolve(arc.get("password"), "ARCGIS_PASSWORD")
    arc["api_key"] = _resolve(arc.get("api_key"), "ARCGIS_API_KEY")
    arc["profile"] = _resolve(arc.get("profile"), "ARCGIS_PROFILE")

    ant = config["anthropic"]
    ant["api_key"] = _resolve(ant.get("api_key"), "ANTHROPIC_API_KEY")

    return config


def get_narratives_dir(config: Dict[str, Any]) -> str:
    """Return the narratives output directory, creating it if needed."""
    out_dir = resolve_path(config, config["output"]["narratives_dir"])
    os.makedirs(out_dir, exist_ok=True)
    return str(out_dir)


def resolve_path(config: Dict[str, Any], path: str | os.PathLike[str]) -> Path:
    """Resolve a config-relative path to an absolute ``Path``."""
    resolved = Path(path).expanduser()
    if resolved.is_absolute():
        return resolved
    return Path(config.get("_base_dir") or os.getcwd()) / resolved


def require_anthropic_key(config: Dict[str, Any]) -> str:
    """Return the Anthropic API key or raise a clear error if it's not set."""
    key = config["anthropic"].get("api_key")
    if _is_placeholder(key):
        raise ValueError(
            "No Anthropic API key found. Either set 'anthropic.api_key' in "
            "config.yaml or export the ANTHROPIC_API_KEY environment variable."
        )
    return str(key)


def is_placeholder(value: Any) -> bool:
    """Public alias of the placeholder check (used by other modules)."""
    return _is_placeholder(value)
