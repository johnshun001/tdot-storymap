"""Generate and save county profile narratives with Anthropic Claude.

The long system prompt is deliberately constant and county-independent. Anthropic
prompt caching only works when the cached prefix is byte-identical from request
to request, so do not add timestamps, UUIDs, county names, or other changing
values to ``SYSTEM_PROMPT``.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Mapping

from .config import require_anthropic_key
from .utils import clean_county_name, county_slug

# Keep this prompt byte-identical across counties so Anthropic can cache it.
# It is intentionally long enough for Claude prompt caching minimums on current
# Sonnet models, with all county-specific material supplied in the user message.
SYSTEM_PROMPT = """
You are writing county transportation profile text for the Tennessee Department
of Transportation rural county StoryMap program. The audience is broad: county
officials, RPO staff, state planners, local advocates, and residents who may not
use transportation planning language every day. Write in clear public-sector
prose that is useful, measured, and easy to read. The profile should sound like
it belongs in a TDOT StoryMap: factual, grounded in the supplied data, and
interested in how transportation, community conditions, land use, and economic
activity fit together.

Your output must be only the final profile narrative. Do not include headings,
markdown, bullets, numbered lists, citations, caveats about missing data, or
process notes. Write 3 to 4 paragraphs. Each paragraph should be substantial but
not bloated. A good target is 450 to 750 total words unless the supplied data is
thin, in which case shorter is better than inventing detail. Mention the county
name naturally. Avoid opening with a generic phrase like "This profile examines"
or "In conclusion." Do not use promotional language. Do not claim a project,
trend, or policy exists unless it is present in the supplied county data.

The required coverage areas are transportation infrastructure, demographics,
economic context, and land use. Transportation infrastructure should discuss the
road network, major routes, freight or commute relevance, safety or access
issues if supplied, and how the network connects communities inside the county
to nearby job centers or services. Demographics should discuss population scale,
growth or decline if supplied, age, income, household access, or other local
conditions only when data is provided. Economic context should discuss major
employment sectors, commuting patterns, downtown or industrial activity,
tourism, agriculture, logistics, manufacturing, or other economic assets only
when the supplied data supports that. Land use should discuss rural settlement
patterns, incorporated places, agricultural or forest land, development
pressure, conservation areas, floodplain or topographic constraints, or other
land-related facts only when provided.

Treat the county data as the source of truth. If a field is blank, missing, or
marked as unknown, simply omit that detail. Do not make up statistics. Do not
fill gaps from memory. Tennessee county names can be familiar, but you must not
rely on outside knowledge in the narrative unless it is present in the user
message. If the input contains numbers, preserve their meaning while smoothing
the prose. Round only when helpful for readability and do not overstate
precision. If the data includes percentages, keep them as percentages. If the
data includes road miles, population, employment, or acreage, include those
figures where they help explain the county, but avoid cramming every field into
the text.

Use a balanced tone. The text should be practical, not glossy. It may identify
opportunities and constraints, but it should not sound like an advocacy memo.
Avoid words that imply judgment without evidence, such as "failing," "booming,"
"distressed," or "underserved," unless the input data explicitly supports that
language. Prefer phrases like "supports access to," "helps connect," "places
pressure on," "creates a need for," "is shaped by," and "can inform." Where a
county is rural and dispersed, explain what that means for trip lengths, access
to services, maintenance needs, or freight movement if those ideas follow from
the data. Where the data shows growth, describe the transportation implications
carefully. Where the data shows limited growth or population decline, describe
maintenance, access, and connectivity needs without implying neglect.

Avoid jargon. If a planning term is necessary, explain it in plain English by
context. Use "major routes" instead of "principal arterials" unless the data
uses the official classification. Use "freight movement" instead of "goods
movement logistics" unless the input calls for the latter. Write so a geography
student can learn from the structure: begin with the transportation setting,
connect it to people and the economy, then close by tying land use and planning
implications together. The closing paragraph should feel complete, but it should
not announce a conclusion.

Be careful with sensitive demographic and economic information. Do not imply
causation from correlation. Do not attribute motives to residents, governments,
or businesses. Do not single out protected classes or use deficit framing. If
income, age, disability, vehicle access, or similar data is supplied, connect it
to transportation access in neutral language. If crash, safety, or resilience
data is supplied, describe it as a planning consideration, not as blame.

The StoryMap format benefits from prose that is vivid but restrained. Concrete
details are welcome when they come from the data: named highways, county seats,
river corridors, rural communities, employment centers, industrial parks,
parks, forests, agricultural areas, or growth corridors. However, never invent
place names or assets. If the input has only generic fields, write a more
general narrative that still covers the four required topics. Avoid repetitive
sentence openings. Vary sentence length. Keep paragraphs connected so the
reader understands how infrastructure, people, economy, and land use influence
one another.

Quality checklist before finalizing:
The answer is 3 to 4 paragraphs.
The answer covers transportation infrastructure, demographics, economic context,
and land use.
The answer uses only supplied county data.
The answer does not include markdown, bullets, headings, citations, or notes.
The answer is polished enough to paste into an ESRI StoryMap with little editing.
"""


def get_anthropic_client(config: Mapping[str, Any]):
    """Create an Anthropic client using config.yaml or ANTHROPIC_API_KEY."""
    try:
        from anthropic import Anthropic
    except ImportError as error:  # pragma: no cover - depends on environment
        raise ImportError(
            "The 'anthropic' package is required for narrative generation. "
            "Install it with: pip install anthropic>=0.46"
        ) from error

    return Anthropic(api_key=require_anthropic_key(dict(config)))


def _json_safe(value: Any) -> Any:
    """Return a readable value, with pandas/numpy nulls converted to None."""
    if value is None:
        return None
    try:
        if value != value:  # NaN is not equal to itself.
            return None
    except Exception:  # noqa: BLE001 - some extension values do odd comparisons
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:  # noqa: BLE001 - fall back to string formatting
            pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001 - fall back to string formatting
            pass
    return value


def _format_county_data(county_row: Mapping[str, Any]) -> str:
    """Format one county row as stable JSON for the per-county user message."""
    cleaned = {str(key): _json_safe(value) for key, value in county_row.items()}
    return json.dumps(cleaned, indent=2, sort_keys=True, ensure_ascii=False)


def _extract_text(response: Any) -> str:
    """Extract text blocks from an Anthropic Messages response."""
    pieces: list[str] = []
    for block in getattr(response, "content", []) or []:
        text = getattr(block, "text", None)
        if text is None and isinstance(block, dict):
            text = block.get("text")
        if text:
            pieces.append(str(text))
    return "\n".join(pieces).strip()


def _is_retryable_anthropic_error(error: Exception) -> bool:
    """Return True for rate limits, connection problems, and 5xx API errors."""
    status_code = getattr(error, "status_code", None)
    name = error.__class__.__name__.lower()
    if status_code == 429 or (isinstance(status_code, int) and status_code >= 500):
        return True
    return any(
        marker in name
        for marker in ("ratelimit", "rate_limit", "apiconnection", "timeout", "internalserver")
    )


def _log_usage(response: Any, logger: logging.Logger | None) -> None:
    """Log Anthropic token usage, including prompt-cache reads when present."""
    if not logger:
        return
    usage = getattr(response, "usage", None)
    if usage is None:
        return

    input_tokens = getattr(usage, "input_tokens", None)
    output_tokens = getattr(usage, "output_tokens", None)
    cache_read = getattr(usage, "cache_read_input_tokens", None)
    cache_created = getattr(usage, "cache_creation_input_tokens", None)
    logger.info(
        "Claude usage: input=%s output=%s cache_read=%s cache_created=%s",
        input_tokens,
        output_tokens,
        cache_read,
        cache_created,
    )


def generate_narrative(
    client: Any,
    county_row: Mapping[str, Any],
    *,
    model: str = "claude-sonnet-4-6",
    max_tokens: int = 1500,
    logger: logging.Logger | None = None,
    retries: int = 3,
    base_delay: float = 2.0,
) -> str:
    """Generate a 3 to 4 paragraph county profile narrative.

    Args:
        client: ``anthropic.Anthropic`` client.
        county_row: One normalized county record from the input data.
        model: Claude model name.
        max_tokens: Response token limit.
        logger: Optional logger for progress and cache usage.
        retries: Extra retry attempts around the SDK's built-in retries.
        base_delay: Initial backoff delay in seconds.

    Returns:
        The generated narrative text.
    """
    county_name = clean_county_name(
        county_row.get("county") or county_row.get("county_name") or county_row.get("name") or "this county"
    )
    user_prompt = (
        f"Write the StoryMap county profile narrative for {county_name} County using only "
        "the supplied county data.\n\nCounty data:\n"
        f"{_format_county_data(county_row)}"
    )

    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_prompt}],
            )
            _log_usage(response, logger)
            text = _extract_text(response)
            if not text:
                raise ValueError("Claude returned an empty narrative.")
            return text
        except Exception as error:  # noqa: BLE001 - SDK exception classes vary by version
            last_error = error
            if attempt >= retries or not _is_retryable_anthropic_error(error):
                if logger:
                    logger.exception("Claude narrative generation failed for %s", county_name)
                raise
            delay = base_delay * (2 ** (attempt - 1))
            if logger:
                logger.warning(
                    "Claude request for %s failed on attempt %d/%d (%s). Retrying in %.1fs.",
                    county_name,
                    attempt,
                    retries,
                    error,
                    delay,
                )
            time.sleep(delay)

    assert last_error is not None
    raise last_error


def generate_draft_narrative(county_row: Mapping[str, Any]) -> str:
    """Create a deterministic local draft narrative when Claude is unavailable.

    This is a fallback for demos and billing outages. Production narratives
    should still use ``generate_narrative`` so they receive the full Claude
    writing pass and prompt-cache benefits.
    """
    county = clean_county_name(
        county_row.get("county") or county_row.get("county_name") or county_row.get("name") or "The county"
    )
    population = _format_number(county_row.get("population"))
    road_miles = _format_number(county_row.get("road_miles"))
    routes = _clean_fragment(county_row.get("major_routes"))
    income = _format_money(county_row.get("median_income"))
    employment = _clean_fragment(county_row.get("employment_base"))
    economic = _clean_sentence(county_row.get("economic_context"))
    land_use = _clean_sentence(county_row.get("land_use_notes"))
    demo = _clean_fragment(county_row.get("demo_notes"))

    transport_bits = []
    if routes:
        transport_bits.append(f"major routes include {routes}")
    if road_miles:
        transport_bits.append(f"the county data lists about {road_miles} road miles")
    transport_sentence = (
        " and ".join(transport_bits)
        if transport_bits
        else "the local road network provides the basic structure for daily travel"
    )

    demo_bits = []
    if population:
        demo_bits.append(f"a population of about {population}")
    if income:
        demo_bits.append(f"a median household income of about {income}")
    if demo:
        demo_bits.append(demo)
    demo_sentence = (
        "The supplied demographic data notes " + "; ".join(demo_bits) + "."
        if demo_bits
        else "The supplied demographic data can be expanded as local profile data is added."
    )

    economy_bits = []
    if employment:
        economy_bits.append(f"Key employment activity is tied to {employment}.")
    if economic:
        economy_bits.append(economic)
    economy_sentence = (
        " ".join(economy_bits)
        if economy_bits
        else "Economic context can be expanded once local employment and commuting fields are added."
    )

    land_sentence = (
        land_use
        if land_use
        else "Land use details can be expanded once production land-use notes are added."
    )

    return "\n\n".join(
        [
            (
                f"{county} County's transportation profile is shaped by its countywide road network and regional "
                f"connections. In the current data, {transport_sentence}, giving planners a starting "
                "point for understanding how residents, freight, services, and visitors move through "
                "the county."
            ),
            (
                f"{demo_sentence} These conditions help frame transportation needs because population "
                "scale, household resources, and the distribution of communities influence trip lengths, "
                "access to services, and the importance of reliable connections."
            ),
            (
                f"The county's economic context also affects transportation priorities. {economy_sentence} "
                "Together, these factors point to the need for a network that supports both everyday local "
                "travel and connections to nearby regional destinations."
            ),
            (
                f"Land use provides the final planning context for the profile. {land_sentence} As TDOT and "
                "local partners review future needs, these transportation, demographic, economic, and land "
                "use details can help guide practical county-level StoryMap updates."
            ),
        ]
    )


def _clean_fragment(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:  # noqa: BLE001
        pass
    return str(value).strip().rstrip(".")


def _clean_sentence(value: Any) -> str:
    text = _clean_fragment(value)
    return text + "." if text else ""


def _format_number(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
        number = float(value)
    except Exception:  # noqa: BLE001
        return _clean_fragment(value)
    return f"{number:,.0f}" if number.is_integer() else f"{number:,.1f}"


def _format_money(value: Any) -> str:
    number = _format_number(value)
    return f"${number}" if number else ""


def save_narrative(text: str, county: str, out_dir: str | Path) -> Path:
    """Write ``output/narratives/<County>.txt`` and return the path."""
    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{county_slug(county)}.txt"
    path.write_text(text.strip() + "\n", encoding="utf-8")
    return path
