"""Build reusable StoryMap automation packages from a project specification.

The ArcGIS publishing step still needs real template item IDs and credentials,
but this module handles the repeatable production work that should happen
before publishing: map inventory, content outline, alt text, QA checklists, and
placeholder wiring.
"""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any, Mapping


REQUIRED_TOP_LEVEL = ("project_id", "title", "geography", "story_sections", "maps")


def load_project_spec(path: str | Path) -> dict[str, Any]:
    """Load a StoryMap factory project spec from JSON."""
    spec_path = Path(path)
    payload = json.loads(spec_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object at {spec_path}")
    payload["_source_path"] = str(spec_path)
    return payload


def build_storymap_package(
    spec: Mapping[str, Any],
    output_root: str | Path = "output/storymap_factory",
) -> dict[str, Path]:
    """Create a StoryMap production package and return generated file paths."""
    validation = validate_project_spec(spec)
    project_id = _slug(spec.get("project_id") or "storymap_project")
    output_dir = Path(output_root) / project_id
    output_dir.mkdir(parents=True, exist_ok=True)

    outputs = {
        "manifest": output_dir / "manifest.json",
        "story_sections": output_dir / "storymap_sections.md",
        "map_inventory": output_dir / "map_inventory.csv",
        "alt_text": output_dir / "alt_text.csv",
        "production_slots": output_dir / "production_map_slots.csv",
        "ada_checklist": output_dir / "ada_review_checklist.md",
        "arcgis_handoff": output_dir / "arcgis_handoff.md",
        "placeholders": output_dir / "arcgis_placeholders.json",
        "preview_html": output_dir / "storymap_preview.html",
        "design_reference_board": output_dir / "design_reference_board.md",
        "visual_style_guide": output_dir / "visual_style_guide.md",
    }

    placeholders = build_placeholder_values(spec)
    _write_manifest(spec, validation, outputs["manifest"], placeholders)
    _write_story_sections(spec, outputs["story_sections"])
    _write_map_inventory(spec, outputs["map_inventory"])
    _write_alt_text(spec, outputs["alt_text"])
    _write_production_slots(spec, outputs["production_slots"])
    _write_ada_checklist(spec, outputs["ada_checklist"], validation)
    _write_arcgis_handoff(spec, outputs["arcgis_handoff"])
    _write_design_reference_board(spec, outputs["design_reference_board"])
    _write_visual_style_guide(spec, outputs["visual_style_guide"])
    _write_json(outputs["placeholders"], placeholders)
    preview_html = _build_storymap_preview_html(spec, validation)
    outputs["preview_html"].write_text(preview_html, encoding="utf-8")
    _write_optional_demo_preview(spec, preview_html)

    return outputs


def validate_project_spec(spec: Mapping[str, Any]) -> list[dict[str, str]]:
    """Return validation issues without preventing package generation."""
    issues: list[dict[str, str]] = []
    for key in REQUIRED_TOP_LEVEL:
        if key not in spec or spec.get(key) in (None, "", []):
            issues.append(_issue("error", key, "Missing required top-level field."))

    map_ids = _check_unique_items(spec.get("maps", []), "maps", issues)
    section_ids = _check_unique_items(spec.get("story_sections", []), "story_sections", issues)
    _check_unique_items(spec.get("charts", []), "charts", issues)
    _check_unique_items(spec.get("tables", []), "tables", issues)
    _check_unique_items(spec.get("assets", []), "assets", issues)

    for map_spec in _as_list(spec.get("maps")):
        map_id = str(map_spec.get("id") or "(missing map id)")
        if not map_spec.get("title"):
            issues.append(_issue("error", f"maps.{map_id}", "Map is missing a title."))
        if not map_spec.get("alt_text"):
            issues.append(_issue("error", f"maps.{map_id}", "Map is missing required alt text."))
        if not map_spec.get("data_inputs"):
            issues.append(_issue("warning", f"maps.{map_id}", "Map has no data inputs listed."))
        for section_id in _as_list(map_spec.get("story_section_ids")):
            if section_ids and section_id not in section_ids:
                issues.append(
                    _issue(
                        "warning",
                        f"maps.{map_id}",
                        f"References unknown story section {section_id!r}.",
                    )
                )

    for section in _as_list(spec.get("story_sections")):
        section_id = str(section.get("id") or "(missing section id)")
        if not section.get("heading"):
            issues.append(_issue("error", f"story_sections.{section_id}", "Section is missing a heading."))
        if not section.get("body"):
            issues.append(_issue("warning", f"story_sections.{section_id}", "Section has no draft body text."))
        for map_id in _as_list(section.get("map_ids")):
            if map_ids and map_id not in map_ids:
                issues.append(
                    _issue(
                        "warning",
                        f"story_sections.{section_id}",
                        f"References unknown map {map_id!r}.",
                    )
                )

    for asset in _as_list(spec.get("assets")):
        asset_id = str(asset.get("id") or "(missing asset id)")
        if asset.get("required") and not asset.get("path"):
            issues.append(_issue("warning", f"assets.{asset_id}", "Required asset has no file path yet."))
        if asset.get("type") in {"image", "photo", "figure"} and not asset.get("alt_text"):
            issues.append(_issue("warning", f"assets.{asset_id}", "Image asset needs alt text."))

    return issues


def build_placeholder_values(spec: Mapping[str, Any]) -> dict[str, str]:
    """Build placeholder values that can be copied into a StoryMap template."""
    values: dict[str, str] = {
        "PROJECT_ID": str(spec.get("project_id") or ""),
        "PROJECT_TITLE": str(spec.get("title") or ""),
        "PROJECT_SUBTITLE": str(spec.get("subtitle") or ""),
        "PROJECT_SUMMARY": str(spec.get("summary") or ""),
    }

    geography = spec.get("geography") if isinstance(spec.get("geography"), Mapping) else {}
    for key, value in geography.items():
        if isinstance(value, (str, int, float)):
            values[f"GEOGRAPHY_{str(key).upper()}"] = str(value)

    for section in _as_list(spec.get("story_sections")):
        section_id = _placeholder_token(str(section.get("id") or "section"))
        values[f"SECTION_{section_id}_HEADING"] = str(section.get("heading") or "")
        values[f"SECTION_{section_id}_BODY"] = str(section.get("body") or "")

    for map_spec in _as_list(spec.get("maps")):
        map_id = _placeholder_token(str(map_spec.get("id") or "map"))
        values[f"MAP_{map_id}_TITLE"] = str(map_spec.get("title") or "")
        values[f"MAP_{map_id}_ITEM_ID"] = str(map_spec.get("arcgis_item_id") or f"TODO_ARCGIS_ITEM_ID_{map_id}")
        values[f"MAP_{map_id}_ALT_TEXT"] = str(map_spec.get("alt_text") or "")
        values[f"MAP_{map_id}_CAPTION"] = str(map_spec.get("caption") or "")

    for chart in _as_list(spec.get("charts")):
        chart_id = _placeholder_token(str(chart.get("id") or "chart"))
        values[f"CHART_{chart_id}_TITLE"] = str(chart.get("title") or "")
        values[f"CHART_{chart_id}_DESCRIPTION"] = str(chart.get("description") or "")

    for table in _as_list(spec.get("tables")):
        table_id = _placeholder_token(str(table.get("id") or "table"))
        values[f"TABLE_{table_id}_TITLE"] = str(table.get("title") or "")
        values[f"TABLE_{table_id}_SUMMARY"] = str(table.get("summary") or "")

    return values


def _write_manifest(
    spec: Mapping[str, Any],
    validation: list[dict[str, str]],
    path: Path,
    placeholders: Mapping[str, str],
) -> None:
    manifest = {
        "project_id": spec.get("project_id"),
        "title": spec.get("title"),
        "source_spec": spec.get("_source_path"),
        "counts": {
            "story_sections": len(_as_list(spec.get("story_sections"))),
            "maps": len(_as_list(spec.get("maps"))),
            "charts": len(_as_list(spec.get("charts"))),
            "tables": len(_as_list(spec.get("tables"))),
            "assets": len(_as_list(spec.get("assets"))),
            "questions": len(_as_list(spec.get("questions"))),
            "validation_issues": len(validation),
        },
        "automation": spec.get("automation", {}),
        "validation": validation,
        "placeholder_count": len(placeholders),
        "next_steps": [
            "Create or confirm the ArcGIS StoryMap template.",
            "Create ArcGIS web maps for each row in map_inventory.csv.",
            "Replace TODO_ARCGIS_ITEM_ID placeholders once ArcGIS map item IDs exist.",
            "Run the ADA checklist before publishing.",
        ],
    }
    _write_json(path, manifest)


def _write_story_sections(spec: Mapping[str, Any], path: Path) -> None:
    lines = [
        f"# {spec.get('title', 'StoryMap Project')}",
        "",
        str(spec.get("subtitle") or "").strip(),
        "",
        "## Automation Purpose",
        "",
        str(spec.get("summary") or "Reusable StoryMap package generated from a project spec.").strip(),
        "",
        "## StoryMap Sections",
        "",
    ]

    maps_by_id = {str(item.get("id")): item for item in _as_list(spec.get("maps"))}
    charts_by_id = {str(item.get("id")): item for item in _as_list(spec.get("charts"))}
    tables_by_id = {str(item.get("id")): item for item in _as_list(spec.get("tables"))}

    for index, section in enumerate(_as_list(spec.get("story_sections")), start=1):
        lines.extend(
            [
                f"### {index}. {section.get('heading', '(Untitled section)')}",
                "",
                str(section.get("body") or "").strip(),
                "",
            ]
        )
        map_ids = [str(item) for item in _as_list(section.get("map_ids"))]
        if map_ids:
            lines.append("Maps to place in this section:")
            for map_id in map_ids:
                map_spec = maps_by_id.get(map_id, {})
                lines.append(f"- `{map_id}`: {map_spec.get('title', 'Unknown map')}")
            lines.append("")
        chart_ids = [str(item) for item in _as_list(section.get("chart_ids"))]
        if chart_ids:
            lines.append("Charts to place in this section:")
            for chart_id in chart_ids:
                chart = charts_by_id.get(chart_id, {})
                lines.append(f"- `{chart_id}`: {chart.get('title', 'Unknown chart')}")
            lines.append("")
        table_ids = [str(item) for item in _as_list(section.get("table_ids"))]
        if table_ids:
            lines.append("Tables to place in this section:")
            for table_id in table_ids:
                table = tables_by_id.get(table_id, {})
                lines.append(f"- `{table_id}`: {table.get('title', 'Unknown table')}")
            lines.append("")
        if section.get("accessibility_note"):
            lines.extend(["Accessibility note:", "", str(section["accessibility_note"]).strip(), ""])

    lines.extend(["## Sources And Caveats", ""])
    for citation in _as_list(spec.get("citations")):
        label = citation.get("label") or citation.get("title") or "Source"
        url = citation.get("url")
        caveat = citation.get("caveat")
        source_line = f"- {label}"
        if url:
            source_line += f": {url}"
        if caveat:
            source_line += f" ({caveat})"
        lines.append(source_line)
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_map_inventory(spec: Mapping[str, Any], path: Path) -> None:
    rows = []
    for index, map_spec in enumerate(_as_list(spec.get("maps")), start=1):
        rows.append(
            {
                "order": index,
                "map_id": map_spec.get("id", ""),
                "title": map_spec.get("title", ""),
                "status": map_spec.get("status", ""),
                "source_mode": map_spec.get("source_mode", ""),
                "story_sections": "; ".join(str(item) for item in _as_list(map_spec.get("story_section_ids"))),
                "data_inputs": _format_data_inputs(map_spec.get("data_inputs")),
                "layer_plan": "; ".join(str(item) for item in _as_list(map_spec.get("layer_plan"))),
                "caption": map_spec.get("caption", ""),
                "alt_text": map_spec.get("alt_text", ""),
                "manual_review": "; ".join(str(item) for item in _as_list(map_spec.get("manual_review"))),
                "arcgis_item_id": map_spec.get("arcgis_item_id", ""),
            }
        )
    _write_csv(path, rows)


def _write_alt_text(spec: Mapping[str, Any], path: Path) -> None:
    rows = []
    for map_spec in _as_list(spec.get("maps")):
        rows.append(
            {
                "asset_type": "map",
                "asset_id": map_spec.get("id", ""),
                "title": map_spec.get("title", ""),
                "alt_text": map_spec.get("alt_text", ""),
                "caption": map_spec.get("caption", ""),
                "source_mode": map_spec.get("source_mode", ""),
                "review_status": "draft_needs_human_review",
            }
        )
    for chart in _as_list(spec.get("charts")):
        rows.append(
            {
                "asset_type": "chart",
                "asset_id": chart.get("id", ""),
                "title": chart.get("title", ""),
                "alt_text": chart.get("description", ""),
                "caption": chart.get("caption", ""),
                "source_mode": chart.get("source_mode", ""),
                "review_status": "draft_needs_human_review",
            }
        )
    for table in _as_list(spec.get("tables")):
        rows.append(
            {
                "asset_type": "table",
                "asset_id": table.get("id", ""),
                "title": table.get("title", ""),
                "alt_text": table.get("summary", ""),
                "caption": table.get("caption", ""),
                "source_mode": table.get("source_mode", ""),
                "review_status": "draft_needs_human_review",
            }
        )
    for asset in _as_list(spec.get("assets")):
        rows.append(
            {
                "asset_type": asset.get("type", "asset"),
                "asset_id": asset.get("id", ""),
                "title": asset.get("title", ""),
                "alt_text": asset.get("alt_text", ""),
                "caption": asset.get("caption", ""),
                "source_mode": asset.get("source_mode", ""),
                "review_status": "draft_needs_human_review",
            }
        )
    _write_csv(path, rows)


def _write_production_slots(spec: Mapping[str, Any], path: Path) -> None:
    automation = spec.get("automation") if isinstance(spec.get("automation"), Mapping) else {}
    slots = [str(item) for item in _as_list(automation.get("production_map_slots"))]
    demo_maps = {str(item.get("id")) for item in _as_list(spec.get("maps")) if isinstance(item, Mapping)}
    rows = []
    for index, slot in enumerate(slots, start=1):
        rows.append(
            {
                "order": index,
                "map_slot_id": slot,
                "included_in_demo": "yes" if slot in demo_maps else "no",
                "production_expectation": "Create or clone this map for each county/project run.",
                "placeholder_item_id": f"MAP_{_placeholder_token(slot)}_ITEM_ID",
                "placeholder_alt_text": f"MAP_{_placeholder_token(slot)}_ALT_TEXT",
            }
        )
    _write_csv(path, rows)


def _write_ada_checklist(
    spec: Mapping[str, Any],
    path: Path,
    validation: list[dict[str, str]],
) -> None:
    lines = [
        f"# ADA Review Checklist - {spec.get('title', 'StoryMap Project')}",
        "",
        "This is a draft checklist for human review before publishing the ArcGIS StoryMap.",
        "",
        "## Automated Package Checks",
        "",
    ]
    if validation:
        for issue in validation:
            lines.append(f"- [ ] {issue['level'].upper()} {issue['item']}: {issue['message']}")
    else:
        lines.append("- [x] Project spec passed package validation.")
    lines.extend(
        [
            "",
            "## Map And Media Checks",
            "",
        ]
    )
    for map_spec in _as_list(spec.get("maps")):
        map_id = map_spec.get("id", "")
        lines.extend(
            [
                f"### {map_spec.get('title', map_id)}",
                "",
                f"- [ ] Confirm ArcGIS map item ID is set for `{map_id}`.",
                "- [ ] Confirm the map opens at the intended extent.",
                "- [ ] Confirm legend text is readable on desktop and mobile.",
                "- [ ] Confirm color scheme is distinguishable without relying only on red/green.",
                "- [ ] Confirm popups have clear field labels.",
                f"- [ ] Add or verify alt text: {map_spec.get('alt_text', '')}",
                "- [ ] Confirm the caption states whether the layer is verified, estimated, or demo data.",
                "",
            ]
        )
    lines.extend(
        [
            "## StoryMap-Level Checks",
            "",
            "- [ ] Headings are in logical order.",
            "- [ ] Links have descriptive labels.",
            "- [ ] Images and maps have alt text.",
            "- [ ] Charts and tables include plain-language summaries.",
            "- [ ] Color contrast passes the selected ADA checker.",
            "- [ ] Keyboard navigation works through the story.",
            "- [ ] Any simulated or AI-assisted data is labeled before publication.",
            "- [ ] A human reviewer signs off before publishing.",
            "",
            "## Open Questions",
            "",
        ]
    )
    questions = _as_list(spec.get("questions"))
    if questions:
        for question in questions:
            lines.append(f"- [ ] {question}")
    else:
        lines.append("- [ ] No project questions listed.")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_arcgis_handoff(spec: Mapping[str, Any], path: Path) -> None:
    project_id = spec.get("project_id", "storymap_project")
    lines = [
        f"# ArcGIS Handoff - {spec.get('title', project_id)}",
        "",
        "This file explains how the reusable package becomes an ArcGIS StoryMap draft.",
        "",
        "## Build The Review Package",
        "",
        "```bash",
        f"python scripts/build_storymap_factory_package.py --spec storymap_projects/{project_id}.json",
        "```",
        "",
        "## ArcGIS Template Setup",
        "",
        "- Create or duplicate one master StoryMap template.",
        "- Add placeholders for project-level text, section bodies, map item IDs, captions, and alt text.",
        "- Use the placeholder keys in `arcgis_placeholders.json`.",
        "- For production county runs, keep 30 map slots in the template even if a demo uses fewer.",
        "",
        "## Map Production Flow",
        "",
        "1. Use `map_inventory.csv` as the work order.",
        "2. Create or clone one ArcGIS web map per row.",
        "3. Add the listed data layers and apply the listed extent/filter.",
        "4. Paste the final ArcGIS item ID back into the project spec as `arcgis_item_id`.",
        "5. Rebuild this package so the placeholder file contains real item IDs.",
        "",
        "## Existing Repo Integration",
        "",
        "To create live ArcGIS Online draft Web Maps from the generated risk grid and tank-site outputs, run:",
        "",
        "```bash",
        "python scripts/publish_smokeywood_arcgis_items.py --create-storymap",
        "```",
        "",
        "Use `--dry-run` first to inspect the 9 focused draft Web Maps plus the unified all-layer review map that would be created.",
        "",
        "The current `main.py` workflow can already clone a StoryMap and replace placeholders exposed in item JSON. "
        "Use `county_configs/smokeywood_gatlinburg.json` as the Smokeywood template config once the ArcGIS template is ready.",
        "",
        "```bash",
        "python main.py \\",
        "  --county \"Sevier\" \\",
        "  --data data/smokeywood/storymap_row.csv \\",
        "  --narrative-field narrative \\",
        "  --county-config-template smokeywood_gatlinburg.json \\",
        "  --skip-data-refresh \\",
        "  --force",
        "```",
        "",
        "## Publishing Rule",
        "",
        "The automation creates a draft. Do not publish until the ADA checklist and data caveats are reviewed by a person.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_design_reference_board(spec: Mapping[str, Any], path: Path) -> None:
    lines = [
        f"# Design Reference Board - {spec.get('title', 'StoryMap Project')}",
        "",
        "Purpose: make the Smokeywood map feel like a public-sector emergency-planning and infrastructure proposal, not a colorful data dump.",
        "",
        "## References Used",
        "",
        "| Reference | What To Borrow | What To Avoid |",
        "| --- | --- | --- |",
        "| [Esri cartography design principles](https://www.esri.com/arcgis-blog/products/product/mapping/design-principles-for-cartography/) | Legibility, visual contrast, figure-ground, hierarchy, and balance as the design checklist. | Treating every layer as equally important. |",
        "| [Esri visual hierarchy for maps](https://www.esri.com/arcgis-blog/products/arcgis-online/education/visual-hierarchy-for-maps/) | Decide the intended first read before styling: tank recommendations first, risk surface second, context last. | Bright basemap or saturated risk surface competing with recommended sites. |",
        "| [ArcGIS Map Viewer pop-up configuration](https://doc.arcgis.com/en/arcgis-online/create-maps/configure-pop-ups-mv.htm) | Show selected fields and clear labels instead of dumping the whole attribute table. | Raw GIS field names, empty values, and long unformatted tables. |",
        "| [Wildfire Risk Reduction Project StoryMap](https://storymaps.arcgis.com/stories/e935ef213fc3445e83a4663e0310d73b) | Serious land-management tone, clear treatment categories, and map-backed planning narrative. | Overcrowded explanatory copy in the map viewport. |",
        "| [EPA Wildfire Conditions & Risk Map for Water Utilities](https://storymaps.arcgis.com/stories/54123fb6d09b49a49b91cbe4d64fdf66) | Utility/infrastructure framing: current conditions, history, risk, and planning questions. | Making the water-infrastructure recommendation feel decorative instead of operational. |",
        "| [Wildfire Risks StoryMap](https://storymaps.arcgis.com/stories/0d416e5c3b604b7786b9690a2f0b11ca) | Scientific risk-story tone and clear progression from hazard context to interpretation. | Letting narrative explanation overwhelm the map's first read. |",
        "| [Esri wildfire symbol tutorial](https://learn.arcgis.com/en/projects/design-custom-symbols-to-map-wildfires/) | Use symbol differences, scale, and contrast to make fire-related features readable. | Depending on red/orange alone to communicate priority. |",
        "",
        "## Design Takeaways",
        "",
        "- The first viewport should be the map, not a document.",
        "- Tank sites should be the strongest symbol layer because they are the recommendation.",
        "- The risk surface should support the recommendation with soft transparency.",
        "- Access corridors should read as operational feasibility, not as decorative lines.",
        "- Fire history and key places should orient the reader without taking over.",
        "- Every popup should answer one question: why does this feature matter?",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_visual_style_guide(spec: Mapping[str, Any], path: Path) -> None:
    lines = [
        f"# Visual Style Guide - {spec.get('title', 'StoryMap Project')}",
        "",
        "## Visual Thesis",
        "",
        "A restrained emergency-planning map: dark operations panel, quiet terrain/context, transparent risk field, and high-confidence tank markers.",
        "",
        "## Desktop Layout",
        "",
        "- Full-screen map is the first screen.",
        "- Left operations panel carries title, decision summary, key metrics, legend, and caveat.",
        "- Map remains visible edge-to-edge behind the panel.",
        "- No mobile-specific redesign in this pass.",
        "",
        "## Layer Hierarchy",
        "",
        "1. Proposed rainwater harvesting tank sites: highest visual priority, labeled and shaped by priority.",
        "2. Draft wildfire risk surface: transparent area layer, visible but not dominant.",
        "3. Conceptual access corridors: dashed blue operational lines.",
        "4. Wildfire history context: smaller amber markers.",
        "5. Key places and tourism anchors: subdued reference points.",
        "",
        "## Palette",
        "",
        "| Role | Color | Use |",
        "| --- | --- | --- |",
        "| Operations ink | `#111815` | Sidebar background and primary text in light contexts. |",
        "| Paper | `#f4efe4` | Non-map content background. |",
        "| Tank high priority | `#d45b3f` | Primary recommendation marker. |",
        "| Access blue | `#2f6f9f` | Response/access corridors. |",
        "| Fire amber | `#d39a3a` | Historical fire context. |",
        "| Risk low/medium/high | teal / amber / ember | Transparent risk surface only. |",
        "",
        "## Popup Rules",
        "",
        "- Use plain-language titles.",
        "- Show only decision fields.",
        "- Put caveats in the description, not buried in source tables.",
        "- For tank sites, show priority, suitability, risk, access, rationale, purpose, and review status.",
        "",
        "## ADA And Readability",
        "",
        "- Do not rely on color alone: tank priorities use color, size, and marker shape.",
        "- Keep the basemap muted for figure-ground contrast.",
        "- Maintain alt text and plain-language map summary in the sidebar.",
        "- Final StoryMap still requires external ADA/WCAG software review.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _build_storymap_preview_html(
    spec: Mapping[str, Any],
    validation: list[dict[str, str]],
) -> str:
    project_id = _slug(spec.get("project_id") or "storymap_project")
    root = _repo_root_from_spec(spec)
    tank_rows = _read_csv(root / "data/smokeywood/tank_sites.csv")
    drought_rows = _read_csv(root / "data/smokeywood/drought_index_demo.csv")
    fire_rows = _read_csv(root / "data/smokeywood/fire_history_demo.csv")
    source_rows = _read_csv(root / "data/smokeywood/source_catalog.csv")
    economics_rows = _read_csv(root / "data/smokeywood/economic_estimates.csv")
    risk_grid = _read_json(root / "data/smokeywood/risk_grid.geojson")
    publish_results = _read_json(root / "output/storymap_factory/smokeywood_gatlinburg/arcgis_publish_results.json")
    map_specs = [item for item in _as_list(spec.get("maps")) if isinstance(item, Mapping)]
    sections = [item for item in _as_list(spec.get("story_sections")) if isinstance(item, Mapping)]
    automation = spec.get("automation") if isinstance(spec.get("automation"), Mapping) else {}
    production_slots = [str(item) for item in _as_list(automation.get("production_map_slots"))]
    data_json = json.dumps(
        {
            "tankSites": tank_rows,
            "drought": drought_rows,
            "fireEvents": _fire_events_for_preview(fire_rows),
            "riskGrid": risk_grid,
            "mapSpecs": map_specs,
            "sections": sections,
            "sources": source_rows,
        }
    ).replace("</", "<\\/")
    drought_svg = _build_drought_svg(drought_rows)
    tank_table = _build_tank_table_html(tank_rows)
    economics_html = _build_economics_html(economics_rows)
    media_html = _build_media_html(spec)
    section_html = _build_preview_sections_html(sections, map_specs)
    map_inventory_html = _build_map_inventory_html(map_specs)
    source_html = _build_source_html(source_rows, spec)
    validation_html = _build_validation_html(validation)
    arcgis_items_html = _build_arcgis_items_html(publish_results)
    unified_arcgis_item = _published_webmap_item(publish_results, "unified_wildfire_prevention")
    unified_arcgis_item_id = str(unified_arcgis_item.get("item_id") or "")
    unified_arcgis_url = str(
        unified_arcgis_item.get("url")
        or (f"https://www.arcgis.com/home/item.html?id={unified_arcgis_item_id}" if unified_arcgis_item_id else "")
    )
    alt_count = sum(1 for item in map_specs if item.get("alt_text"))
    chart_count = len(_as_list(spec.get("charts")))
    table_count = len(_as_list(spec.get("tables")))
    production_count = len(production_slots)
    output_name = f"Generated from storymap_projects/{project_id}.json"

    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{_e(spec.get("title") or "StoryMap Preview")}</title>
    <link rel="stylesheet" href="https://js.arcgis.com/4.30/esri/themes/light/main.css" />
    <style>
      :root {{
        color-scheme: light;
        --ink: #18211f;
        --muted: #5b6863;
        --paper: #f5f1e8;
        --panel: rgba(250, 248, 241, 0.94);
        --line: rgba(24, 33, 31, 0.16);
        --accent: #b84e35;
        --teal: #2f746a;
        --blue: #255b86;
        --gold: #bb8a36;
        --violet: #6a5b93;
      }}

      * {{
        box-sizing: border-box;
      }}

      html {{
        scroll-behavior: smooth;
      }}

      body {{
        margin: 0;
        font-family:
          Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont,
          "Segoe UI", sans-serif;
        color: var(--ink);
        background: var(--paper);
      }}

      a {{
        color: inherit;
      }}

      .hero {{
        min-height: 100svh;
        display: grid;
        grid-template-columns: minmax(340px, 0.72fr) minmax(0, 1fr);
        border-bottom: 1px solid var(--line);
      }}

      .hero-copy {{
        position: relative;
        z-index: 4;
        padding: clamp(24px, 5vw, 56px);
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        gap: 32px;
        background:
          linear-gradient(135deg, rgba(245, 241, 232, 0.98), rgba(245, 241, 232, 0.83)),
          linear-gradient(180deg, rgba(184, 78, 53, 0.13), rgba(47, 116, 106, 0.08));
        border-right: 1px solid var(--line);
      }}

      .kicker {{
        margin: 0 0 12px;
        color: var(--accent);
        font-size: 12px;
        font-weight: 800;
        letter-spacing: 0;
        text-transform: uppercase;
      }}

      h1 {{
        margin: 0;
        max-width: 760px;
        font-size: clamp(42px, 8vw, 96px);
        line-height: 0.9;
        letter-spacing: 0;
      }}

      .subtitle {{
        max-width: 620px;
        margin: 20px 0 0;
        color: var(--muted);
        font-size: clamp(16px, 1.55vw, 21px);
        line-height: 1.42;
      }}

      .metrics {{
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 1px;
        background: var(--line);
        border: 1px solid var(--line);
      }}

      .metric {{
        min-height: 86px;
        padding: 16px;
        background: rgba(250, 248, 241, 0.82);
      }}

      .metric strong {{
        display: block;
        font-size: clamp(24px, 4vw, 42px);
        line-height: 1;
      }}

      .metric span {{
        display: block;
        margin-top: 6px;
        color: var(--muted);
        font-size: 12px;
        line-height: 1.3;
      }}

      .map-wrap {{
        position: relative;
        min-height: 100svh;
      }}

      #viewDiv {{
        position: absolute;
        inset: 0;
      }}

      .map-tools {{
        position: absolute;
        z-index: 5;
        top: 18px;
        right: 18px;
        display: flex;
        flex-wrap: wrap;
        justify-content: flex-end;
        gap: 8px;
        max-width: min(520px, calc(100vw - 36px));
      }}

      .mode-button {{
        appearance: none;
        border: 1px solid rgba(24, 33, 31, 0.2);
        background: rgba(250, 248, 241, 0.94);
        color: var(--ink);
        padding: 9px 12px;
        font: inherit;
        font-size: 12px;
        font-weight: 800;
        cursor: pointer;
        box-shadow: 0 12px 32px rgba(24, 33, 31, 0.12);
      }}

      .mode-button[aria-pressed="true"] {{
        color: white;
        background: var(--ink);
        border-color: var(--ink);
      }}

      .map-status {{
        position: absolute;
        z-index: 5;
        right: 18px;
        bottom: 18px;
        max-width: min(430px, calc(100vw - 36px));
        padding: 14px 16px;
        color: var(--muted);
        background: var(--panel);
        border: 1px solid var(--line);
        box-shadow: 0 18px 50px rgba(24, 33, 31, 0.15);
        font-size: 12px;
        line-height: 1.42;
      }}

      .map-status strong {{
        color: var(--ink);
      }}

      .section {{
        padding: clamp(42px, 7vw, 88px) clamp(20px, 6vw, 76px);
        border-bottom: 1px solid var(--line);
      }}

      .section.tight {{
        padding-top: clamp(34px, 5vw, 58px);
      }}

      .section-grid {{
        display: grid;
        grid-template-columns: minmax(220px, 0.34fr) minmax(0, 1fr);
        gap: clamp(28px, 5vw, 72px);
        align-items: start;
      }}

      h2 {{
        margin: 0;
        font-size: clamp(28px, 4vw, 52px);
        line-height: 0.98;
        letter-spacing: 0;
      }}

      h3 {{
        margin: 0;
        font-size: 20px;
        line-height: 1.1;
        letter-spacing: 0;
      }}

      p {{
        line-height: 1.58;
      }}

      .body-copy {{
        max-width: 860px;
        color: #293531;
        font-size: 17px;
      }}

      .body-copy p:first-child {{
        margin-top: 0;
      }}

      .split {{
        display: grid;
        grid-template-columns: minmax(0, 1fr) minmax(340px, 0.9fr);
        gap: clamp(24px, 4vw, 54px);
        align-items: start;
      }}

      .chart-box,
      .qa-box,
      .table-shell {{
        border: 1px solid var(--line);
        background: rgba(250, 248, 241, 0.68);
      }}

      .chart-box {{
        padding: clamp(18px, 3vw, 28px);
      }}

      .chart-title {{
        display: flex;
        justify-content: space-between;
        gap: 18px;
        align-items: baseline;
        margin-bottom: 18px;
      }}

      .chart-title span,
      .note {{
        color: var(--muted);
        font-size: 12px;
        line-height: 1.35;
      }}

      .map-inventory {{
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 1px;
        background: var(--line);
        border: 1px solid var(--line);
      }}

      .map-card {{
        min-height: 214px;
        padding: 18px;
        background: rgba(250, 248, 241, 0.82);
        display: flex;
        flex-direction: column;
        gap: 12px;
      }}

      .map-card p {{
        margin: 0;
        color: var(--muted);
        font-size: 13px;
        line-height: 1.42;
      }}

      .tag-row {{
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: auto;
      }}

      .tag {{
        display: inline-flex;
        border: 1px solid rgba(24, 33, 31, 0.18);
        padding: 5px 7px;
        font-size: 11px;
        color: var(--muted);
        background: rgba(255, 255, 255, 0.42);
      }}

      table {{
        width: 100%;
        border-collapse: collapse;
      }}

      th,
      td {{
        padding: 12px 14px;
        border-bottom: 1px solid var(--line);
        text-align: left;
        vertical-align: top;
        font-size: 13px;
        line-height: 1.35;
      }}

      th {{
        color: var(--ink);
        background: rgba(24, 33, 31, 0.06);
        font-size: 12px;
      }}

      td {{
        color: #303c38;
      }}

      .qa-grid {{
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 1px;
        background: var(--line);
        border: 1px solid var(--line);
      }}

      .qa-box {{
        padding: 18px;
        border: 0;
        min-height: 128px;
      }}

      .qa-box strong {{
        display: block;
        font-size: 34px;
        line-height: 1;
      }}

      .qa-box span {{
        display: block;
        margin-top: 8px;
        color: var(--muted);
        font-size: 13px;
        line-height: 1.35;
      }}

      .generated-list {{
        columns: 2;
        column-gap: clamp(28px, 4vw, 70px);
        margin: 20px 0 0;
        padding: 0;
        list-style: none;
      }}

      .generated-list li {{
        break-inside: avoid;
        margin: 0 0 11px;
        padding-left: 20px;
        position: relative;
        color: #303c38;
        font-size: 14px;
        line-height: 1.4;
      }}

      .generated-list li::before {{
        content: "";
        position: absolute;
        left: 0;
        top: 0.58em;
        width: 8px;
        height: 8px;
        background: var(--teal);
      }}

      .source-list {{
        margin: 0;
        padding: 0;
        list-style: none;
      }}

      .source-list li {{
        padding: 14px 0;
        border-bottom: 1px solid var(--line);
        color: #303c38;
        line-height: 1.45;
      }}

      .source-list strong {{
        display: block;
        color: var(--ink);
      }}

      .section-card {{
        padding: 22px 0;
        border-bottom: 1px solid var(--line);
      }}

      .section-card p {{
        max-width: 900px;
        color: #303c38;
      }}

      .section-card small {{
        display: block;
        color: var(--muted);
        line-height: 1.45;
      }}

      .footer {{
        padding: 28px clamp(20px, 6vw, 76px);
        color: var(--muted);
        font-size: 12px;
      }}

      .hero {{
        position: relative;
        min-height: 100vh;
        display: block;
        overflow: hidden;
        background: #111815;
        border-bottom: 1px solid rgba(244, 239, 228, 0.14);
      }}

      .map-wrap {{
        position: absolute;
        inset: 0;
        min-height: 100vh;
      }}

      #viewDiv {{
        position: absolute;
        inset: 0;
      }}

      .map-scrim {{
        position: absolute;
        inset: 0;
        z-index: 2;
        pointer-events: none;
        background:
          linear-gradient(90deg, rgba(11, 17, 15, 0.82) 0%, rgba(11, 17, 15, 0.48) 31%, rgba(11, 17, 15, 0.06) 61%),
          linear-gradient(180deg, rgba(11, 17, 15, 0.08), rgba(11, 17, 15, 0.26));
      }}

      .hero-panel {{
        position: relative;
        z-index: 4;
        width: min(455px, calc(100vw - 56px));
        min-height: 100vh;
        padding: 28px 30px 22px;
        color: #f6f0e5;
        background:
          linear-gradient(180deg, rgba(17, 24, 21, 0.96), rgba(17, 24, 21, 0.9)),
          rgba(17, 24, 21, 0.92);
        border-right: 1px solid rgba(244, 239, 228, 0.16);
        box-shadow: 28px 0 70px rgba(0, 0, 0, 0.28);
        display: flex;
        flex-direction: column;
        gap: 16px;
        overflow-y: auto;
      }}

      .hero-panel .kicker {{
        color: #d39a3a;
      }}

      .hero-panel h1 {{
        max-width: 390px;
        font-size: 40px;
        line-height: 0.96;
      }}

      .hero-panel .subtitle {{
        max-width: 370px;
        margin-top: 12px;
        color: rgba(246, 240, 229, 0.74);
        font-size: 14px;
        line-height: 1.48;
      }}

      .hero-actions {{
        display: flex;
        gap: 10px;
        align-items: center;
        flex-wrap: wrap;
      }}

      .primary-link,
      .secondary-link {{
        display: inline-flex;
        align-items: center;
        min-height: 38px;
        padding: 0 13px;
        border: 1px solid rgba(246, 240, 229, 0.22);
        color: #f6f0e5;
        text-decoration: none;
        font-size: 12px;
        font-weight: 800;
      }}

      .primary-link {{
        background: #d45b3f;
        border-color: #d45b3f;
        color: #fffaf2;
      }}

      .secondary-link {{
        background: rgba(246, 240, 229, 0.08);
      }}

      .decision-summary {{
        padding-top: 14px;
        border-top: 1px solid rgba(246, 240, 229, 0.16);
      }}

      .decision-summary h2 {{
        color: #f6f0e5;
        font-size: 20px;
        line-height: 1.08;
      }}

      .decision-summary p {{
        color: rgba(246, 240, 229, 0.72);
        font-size: 12px;
        line-height: 1.48;
      }}

      .hero-metrics {{
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 1px;
        background: rgba(246, 240, 229, 0.16);
        border: 1px solid rgba(246, 240, 229, 0.16);
      }}

      .hero-metric {{
        min-height: 62px;
        padding: 11px 13px;
        background: rgba(246, 240, 229, 0.07);
      }}

      .hero-metric strong {{
        display: block;
        color: #fffaf2;
        font-size: 25px;
        line-height: 1;
      }}

      .hero-metric span {{
        display: block;
        margin-top: 6px;
        color: rgba(246, 240, 229, 0.66);
        font-size: 11px;
        line-height: 1.3;
      }}

      .legend-stack {{
        margin: 0;
        padding: 0;
        list-style: none;
        display: grid;
        gap: 7px;
      }}

      .legend-row {{
        display: grid;
        grid-template-columns: 25px 1fr;
        gap: 10px;
        align-items: center;
        color: rgba(246, 240, 229, 0.76);
        font-size: 11px;
        line-height: 1.25;
      }}

      .legend-row strong {{
        display: block;
        color: #fffaf2;
        font-size: 11px;
      }}

      .legend-symbol {{
        width: 18px;
        height: 18px;
        justify-self: center;
        border: 2px solid rgba(255, 255, 255, 0.88);
        background: #d45b3f;
      }}

      .legend-symbol.medium {{
        width: 15px;
        height: 15px;
        transform: rotate(45deg);
        background: #2f6f9f;
      }}

      .legend-symbol.risk {{
        width: 22px;
        height: 14px;
        border: 1px solid rgba(255, 255, 255, 0.42);
        background: rgba(212, 91, 63, 0.42);
      }}

      .legend-symbol.access {{
        width: 24px;
        height: 0;
        border: 0;
        border-top: 3px dashed #4b9cc9;
        background: transparent;
      }}

      .legend-symbol.fire {{
        width: 15px;
        height: 15px;
        transform: rotate(45deg);
        background: #d39a3a;
      }}

      .caveat-strip {{
        margin-top: 0;
        padding-top: 12px;
        border-top: 1px solid rgba(246, 240, 229, 0.16);
        color: rgba(246, 240, 229, 0.62);
        font-size: 10.5px;
        line-height: 1.42;
      }}

      .map-tools {{
        top: 20px;
        right: 20px;
        z-index: 5;
      }}

      .mode-button {{
        border-color: rgba(17, 24, 21, 0.14);
        background: rgba(255, 250, 242, 0.92);
        box-shadow: 0 18px 46px rgba(0, 0, 0, 0.18);
      }}

      .mode-button[aria-pressed="true"] {{
        background: #111815;
        border-color: #111815;
      }}

      .map-status {{
        left: 485px;
        right: auto;
        bottom: 20px;
        z-index: 5;
        max-width: 450px;
        background: rgba(255, 250, 242, 0.92);
      }}

      @media (max-width: 980px) {{
        .hero,
        .section-grid,
        .split {{
          grid-template-columns: 1fr;
        }}

        .hero-copy,
        .map-wrap {{
          min-height: 62svh;
        }}

        .map-inventory,
        .qa-grid {{
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }}
      }}

      @media (max-width: 640px) {{
        .metrics,
        .map-inventory,
        .qa-grid {{
          grid-template-columns: 1fr;
        }}

        .generated-list {{
          columns: 1;
        }}

        .map-tools {{
          left: 10px;
          right: 10px;
          top: 10px;
          justify-content: flex-start;
        }}

        .map-status {{
          left: 10px;
          right: 10px;
          bottom: 10px;
          max-width: none;
        }}

        th,
        td {{
          padding: 10px;
        }}
      }}
    </style>
    <script src="https://js.arcgis.com/4.30/"></script>
  </head>
  <body>
    <main>
      <section class="hero" aria-label="Unified Smokeywood ArcGIS planning map">
        <div class="map-wrap">
          <div id="viewDiv" aria-label="Unified ArcGIS map showing wildfire risk, access corridors, fire history, key places, and proposed tank sites"></div>
          <div class="map-scrim" aria-hidden="true"></div>
          <nav class="map-tools" aria-label="Map focus controls">
            <button class="mode-button" type="button" data-mode="overview" aria-pressed="true">All layers</button>
            <button class="mode-button" type="button" data-mode="tanks" aria-pressed="false">Tank priority</button>
            <button class="mode-button" type="button" data-mode="risk" aria-pressed="false">Risk surface</button>
            <button class="mode-button" type="button" data-mode="access" aria-pressed="false">Access plan</button>
          </nav>
          <aside class="map-status" id="mapStatus">
            <strong>Loading unified planning map...</strong><br />
            The preview shows the same all-layer hierarchy as the ArcGIS draft without forcing a private-item sign-in.
          </aside>
        </div>
        <aside class="hero-panel" aria-label="Smokeywood map decision panel">
          <div>
            <p class="kicker">Emergency planning draft</p>
            <h1>{_e(spec.get("title") or "StoryMap Preview")}</h1>
            <p class="subtitle">{_e(spec.get("subtitle") or "")}</p>
            <div class="hero-actions">
              <a class="primary-link" href="{_e(unified_arcgis_url or '#arcgis-items')}" target="_blank" rel="noreferrer">Open ArcGIS map</a>
              <a class="secondary-link" href="#arcgis-items">View item IDs</a>
            </div>
          </div>
          <div class="decision-summary">
            <h2>What this map is trying to prove</h2>
            <p>Use a single operational map to compare draft wildfire risk, response access, known fire context, tourism anchors, and the 12 proposed rainwater-harvesting tank sites.</p>
          </div>
          <div class="hero-metrics" aria-label="Planning map metrics">
            <div class="hero-metric"><strong>{len(tank_rows)}</strong><span>proposed tank sites</span></div>
            <div class="hero-metric"><strong>5</strong><span>layer groups in one map</span></div>
            <div class="hero-metric"><strong>{len(_as_list(publish_results.get("webmaps") if isinstance(publish_results, Mapping) else []))}</strong><span>ArcGIS draft web maps</span></div>
            <div class="hero-metric"><strong>{production_count}</strong><span>production map slots</span></div>
          </div>
          <div>
            <p class="kicker">Layer hierarchy</p>
            <ul class="legend-stack" aria-label="Unified map legend summary">
              <li class="legend-row"><span class="legend-symbol"></span><span><strong>Tank sites</strong>Primary recommendation; strongest marker layer.</span></li>
              <li class="legend-row"><span class="legend-symbol risk"></span><span><strong>Risk surface</strong>Soft transparent overlay; supports the site logic.</span></li>
              <li class="legend-row"><span class="legend-symbol access"></span><span><strong>Access corridors</strong>Dashed blue lines for response and maintenance feasibility.</span></li>
              <li class="legend-row"><span class="legend-symbol fire"></span><span><strong>Fire history</strong>Smaller amber markers for context, not dominance.</span></li>
              <li class="legend-row"><span class="legend-symbol medium"></span><span><strong>Key places</strong>Subdued reference anchors for Gatlinburg, Dollywood, and the park edge.</span></li>
            </ul>
          </div>
          <p class="caveat-strip">Draft demo data. Final publication requires verified public GIS layers, ADA/WCAG review, and manual ArcGIS StoryMap QA. Unified item ID: {_e(unified_arcgis_item_id or "not published yet")}.</p>
        </aside>
      </section>

      <section class="section tight">
        <div class="section-grid">
          <div>
            <p class="kicker">What changed</p>
            <h2>From one map to a StoryMap factory demo</h2>
          </div>
          <div class="body-copy">
            <p>{_e(spec.get("summary") or "")}</p>
            <ul class="generated-list">
              <li>Multiple ArcGIS map modes now show locator, risk, fire history, access, and tank-site views.</li>
              <li>The visible page includes the generated StoryMap narrative structure, not only a standalone map.</li>
              <li>The drought trend and tank-site table make the time and recommendation pieces inspectable.</li>
              <li>The risk grid and tank sites are generated by a repeatable suitability model.</li>
              <li>The accessibility section surfaces alt text, source caveats, and ADA review tasks.</li>
              <li>The production checklist keeps the original 30-map-per-county automation requirement visible.</li>
            </ul>
          </div>
        </div>
      </section>

      <section class="section" id="media">
        <div class="section-grid">
          <div>
            <p class="kicker">Photos and media</p>
            <h2>Real media slots are now visible</h2>
            <p class="note">The preview uses an NPS fire-context image when available and keeps caption and alt text visible.</p>
          </div>
          <div>
            {media_html}
          </div>
        </div>
      </section>

      <section class="section" id="risk-time">
        <div class="split">
          <div>
            <p class="kicker">Risk over time</p>
            <h2>Drought context is now visible</h2>
            <p class="body-copy">The chart below is generated from the demo drought CSV. It is intentionally labeled as demo data so the final version can swap in NOAA Climate at a Glance values without changing the StoryMap structure.</p>
          </div>
          <div class="chart-box">
            <div class="chart-title">
              <h3>Palmer Drought Severity Index trend</h3>
              <span>Demo values. Replace with NOAA before publishing.</span>
            </div>
            {drought_svg}
          </div>
        </div>
      </section>

      <section class="section" id="maps">
        <div class="section-grid">
          <div>
            <p class="kicker">Automated maps</p>
            <h2>Demo slots plus production scale</h2>
            <p class="note">The visible demo uses {len(map_specs)} maps. The generated production file lists {production_count} slots for the original county workflow.</p>
          </div>
          <div class="map-inventory">
            {map_inventory_html}
          </div>
        </div>
      </section>

      <section class="section" id="arcgis-items">
        <div class="section-grid">
          <div>
            <p class="kicker">ArcGIS Online drafts</p>
            <h2>Live item handoff</h2>
            <p class="note">These links are generated from the latest ArcGIS publish result. Item access depends on the ArcGIS account's sharing settings.</p>
          </div>
          <div class="table-shell">
            {arcgis_items_html}
          </div>
        </div>
      </section>

      <section class="section" id="tank-table">
        <div class="section-grid">
          <div>
            <p class="kicker">Recommendation</p>
            <h2>Tank locations are now inspectable</h2>
            <p class="note">These are draft planning points for the demo, not final engineered locations.</p>
          </div>
          <div class="table-shell">
            {tank_table}
          </div>
        </div>
      </section>

      <section class="section" id="economics">
        <div class="section-grid">
          <div>
            <p class="kicker">Economic evidence</p>
            <h2>Cost and exposure table</h2>
            <p class="note">Planning numbers are separated from official context values so the demo does not overclaim.</p>
          </div>
          <div class="table-shell">
            {economics_html}
          </div>
        </div>
      </section>

      <section class="section" id="story">
        <div class="section-grid">
          <div>
            <p class="kicker">StoryMap sections</p>
            <h2>Narrative and content wiring</h2>
          </div>
          <div>
            {section_html}
          </div>
        </div>
      </section>

      <section class="section" id="ada">
        <div class="section-grid">
          <div>
            <p class="kicker">ADA and QA proof</p>
            <h2>Accessibility is now part of the demo</h2>
            <p class="note">Automation prepares the evidence. A human reviewer still signs off before publishing.</p>
          </div>
          <div>
            <div class="qa-grid" aria-label="Accessibility automation summary">
              <div class="qa-box"><strong>{alt_count}</strong><span>map alt-text drafts</span></div>
              <div class="qa-box"><strong>{chart_count}</strong><span>chart descriptions</span></div>
              <div class="qa-box"><strong>{table_count}</strong><span>table summaries</span></div>
              <div class="qa-box"><strong>{len(validation)}</strong><span>open package warnings</span></div>
            </div>
            <ul class="generated-list">
              <li>Every map slot has alt text in the generated `alt_text.csv` file.</li>
              <li>Every map row has a caption and manual review task.</li>
              <li>The page labels demo and simulated data before any publication use.</li>
              <li>The generated ADA checklist still requires final software review.</li>
            </ul>
            {validation_html}
          </div>
        </div>
      </section>

      <section class="section" id="sources">
        <div class="section-grid">
          <div>
            <p class="kicker">Sources and caveats</p>
            <h2>Data trust is visible</h2>
          </div>
          <ul class="source-list">
            {source_html}
          </ul>
        </div>
      </section>
    </main>
    <footer class="footer">{_e(output_name)}. Draft preview only. Do not publish until ArcGIS item IDs, final datasets, and ADA review are complete.</footer>

    <script>
      window.SMOKEYWOOD_PREVIEW_DATA = {data_json};
    </script>
    <script>
      require([
        "esri/WebMap",
        "esri/Map",
        "esri/views/MapView",
        "esri/Graphic",
        "esri/layers/GraphicsLayer",
        "esri/layers/FeatureLayer",
        "esri/widgets/Legend",
        "esri/widgets/Expand",
        "esri/widgets/Search",
        "esri/widgets/Home",
        "esri/widgets/LayerList",
        "esri/geometry/Extent"
      ], (WebMap, Map, MapView, Graphic, GraphicsLayer, FeatureLayer, Legend, Expand, Search, Home, LayerList, Extent) => {{
        const preview = window.SMOKEYWOOD_PREVIEW_DATA;
        const mapStatus = document.getElementById("mapStatus");
        const unifiedItemId = "";
        const unifiedItemUrl = "{_e(unified_arcgis_url)}";
        let riskLayer;
        let accessLayer;
        let contextLayer;
        let tankLayer;
        let fireLayer;
        let fallbackActivated = false;
        let map = unifiedItemId ? new WebMap({{ portalItem: {{ id: unifiedItemId }} }}) : createGeneratedMap();
        const view = new MapView({{
          container: "viewDiv",
          map,
          center: [-83.49, 35.73],
          zoom: 10,
          padding: {{ left: 480, top: 24, right: 24, bottom: 24 }},
          constraints: {{ minZoom: 7, maxZoom: 17 }},
          popup: {{
            dockEnabled: true,
            dockOptions: {{ buttonEnabled: true, breakpoint: false, position: "bottom-right" }}
          }}
        }});
        view.ui.move("zoom", "bottom-right");

        view.when(() => {{
          const mapReady = unifiedItemId ? map.when() : Promise.resolve(map);
          mapReady
            .then(() => {{
              if (unifiedItemId) {{
                wirePublishedLayers();
                mapStatus.innerHTML = `<strong>Unified ArcGIS Web Map loaded.</strong><br />All five planning layers are in one published map. <a href="${{unifiedItemUrl}}" target="_blank" rel="noreferrer">Open item details</a>.`;
              }}
              addMapWidgets();
              goToStudyArea();
              setMode("overview");
            }})
            .catch((error) => {{
              console.warn("Unified ArcGIS map failed to load; using generated local fallback.", error);
              activateGeneratedFallback();
            }});
        }});

        if (unifiedItemId) {{
          window.setTimeout(() => {{
            if (!tankLayer) activateGeneratedFallback();
          }}, 4200);
        }}

        document.querySelectorAll(".mode-button").forEach((button) => {{
          button.addEventListener("click", () => setMode(button.dataset.mode));
        }});

        function createGeneratedMap() {{
          const generatedMap = new Map({{ basemap: "gray-vector" }});
          riskLayer = new GraphicsLayer({{ title: "Draft wildfire risk surface", opacity: 0.88 }});
          accessLayer = new GraphicsLayer({{ title: "Conceptual response access corridors" }});
          contextLayer = new GraphicsLayer({{ title: "Key places and tourism anchors" }});
          generatedMap.addMany([riskLayer, accessLayer, contextLayer]);

          riskLayer.addMany(riskGridGraphics(preview.riskGrid));
          accessLayer.addMany([
            lineGraphic("The Spur and Pigeon Forge access corridor", [[-83.57,35.79],[-83.55,35.75],[-83.52,35.72],[-83.50,35.71]], "#2f6f9f"),
            lineGraphic("Park-edge access route concept", [[-83.55,35.70],[-83.50,35.68],[-83.46,35.67],[-83.41,35.66]], "#2f6f9f"),
            lineGraphic("East-side staging corridor concept", [[-83.49,35.72],[-83.43,35.73],[-83.38,35.73],[-83.31,35.77]], "#2f6f9f")
          ]);
          contextLayer.addMany(placeGraphics().concat([
            polygonGraphic("Dollywood and Pigeon Forge context corridor", [[[-83.61,35.74],[-83.49,35.75],[-83.45,35.83],[-83.58,35.84],[-83.64,35.79],[-83.61,35.74]]], [47,111,159,0.09], [47,111,159,0.45])
          ]));

          tankLayer = new FeatureLayer({{
            title: "Proposed rainwater harvesting tank sites",
            source: tankGraphics(preview.tankSites),
            objectIdField: "ObjectID",
            geometryType: "point",
            spatialReference: {{ wkid: 4326 }},
            fields: [
              {{ name: "ObjectID", alias: "ObjectID", type: "oid" }},
              {{ name: "site_id", alias: "Site ID", type: "string" }},
              {{ name: "site_name", alias: "Site name", type: "string" }},
              {{ name: "priority", alias: "Priority", type: "string" }},
              {{ name: "risk_score", alias: "Risk score", type: "double" }},
              {{ name: "access_score", alias: "Access score", type: "double" }},
              {{ name: "suitability_score", alias: "Suitability score", type: "double" }},
              {{ name: "rationale", alias: "Rationale", type: "string" }},
              {{ name: "purpose", alias: "Purpose", type: "string" }},
              {{ name: "access_note", alias: "Access note", type: "string" }},
              {{ name: "review_status", alias: "Review status", type: "string" }}
            ],
            renderer: {{
              type: "unique-value",
              field: "priority",
              defaultSymbol: siteSymbol("#6f629b", 11, "triangle"),
              uniqueValueInfos: [
                {{ value: "High", label: "High priority", symbol: siteSymbol("#d45b3f", 16, "circle") }},
                {{ value: "Medium", label: "Medium priority", symbol: siteSymbol("#2f6f9f", 13, "diamond") }},
                {{ value: "Low", label: "Low priority", symbol: siteSymbol("#6f629b", 11, "triangle") }}
              ]
            }},
            labelingInfo: [{{
              labelExpressionInfo: {{ expression: "$feature.site_id" }},
              symbol: {{ type: "text", color: "#111815", haloColor: "#fffaf2", haloSize: 1.4, font: {{ family: "Avenir Next", size: 10, weight: "bold" }} }},
              labelPlacement: "above-right"
            }}],
            popupTemplate: {{
              title: "{{site_id}}: {{site_name}}",
              content: [{{
                type: "fields",
                fieldInfos: [
                  {{ fieldName: "priority", label: "Priority" }},
                  {{ fieldName: "suitability_score", label: "Suitability score" }},
                  {{ fieldName: "risk_score", label: "Risk score" }},
                  {{ fieldName: "access_score", label: "Access score" }},
                  {{ fieldName: "rationale", label: "Rationale" }},
                  {{ fieldName: "purpose", label: "Purpose" }},
                  {{ fieldName: "review_status", label: "Review status" }}
                ]
              }}]
            }}
          }});

          fireLayer = new FeatureLayer({{
            title: "Wildfire history context",
            source: fireGraphics(preview.fireEvents),
            objectIdField: "ObjectID",
            geometryType: "point",
            spatialReference: {{ wkid: 4326 }},
            fields: [
              {{ name: "ObjectID", alias: "ObjectID", type: "oid" }},
              {{ name: "event_name", alias: "Event", type: "string" }},
              {{ name: "year", alias: "Year", type: "string" }},
              {{ name: "reported_acres", alias: "Reported acres", type: "string" }},
              {{ name: "verification_status", alias: "Verification", type: "string" }}
            ],
            renderer: {{ type: "simple", symbol: {{ type: "simple-marker", style: "diamond", color: "#d39a3a", size: 11, outline: {{ color: "#fffaf2", width: 1.4 }} }} }},
            popupTemplate: {{ title: "{{event_name}}", content: "Year: {{year}}<br>Reported acres: {{reported_acres}}<br>Verification: {{verification_status}}" }}
          }});

          generatedMap.addMany([fireLayer, tankLayer]);
          return generatedMap;
        }}

        function activateGeneratedFallback() {{
          if (fallbackActivated) return;
          fallbackActivated = true;
          map = createGeneratedMap();
          view.map = map;
          addMapWidgets();
          goToStudyArea();
          setMode("overview");
          mapStatus.innerHTML = `<strong>Generated fallback loaded.</strong><br />The published ArcGIS item may be private in this browser, so this preview is showing the same professional layer hierarchy from local generated data.`;
        }}

        function wirePublishedLayers() {{
          const layers = map.layers.toArray();
          riskLayer = findLayer(layers, "Draft wildfire risk surface");
          accessLayer = findLayer(layers, "Conceptual response access corridors");
          fireLayer = findLayer(layers, "Wildfire history context");
          contextLayer = findLayer(layers, "Key places and tourism anchors");
          tankLayer = findLayer(layers, "Proposed rainwater harvesting tank sites");
        }}

        function findLayer(layers, title) {{
          return layers.find((layer) => layer.title === title || String(layer.title || "").includes(title)) || null;
        }}

        function addMapWidgets() {{
          if (view.__smokeywoodWidgetsAdded) return;
          view.__smokeywoodWidgetsAdded = true;
          view.ui.add(new Home({{ view }}), "top-right");
          view.ui.add(new Search({{ view }}), "top-right");
          view.ui.add(new Expand({{ view, content: new Legend({{ view }}), expanded: false, group: "top-right" }}), "top-right");
          view.ui.add(new Expand({{ view, content: new LayerList({{ view }}), expanded: false, group: "top-right" }}), "top-right");
        }}

        function goToStudyArea() {{
          view.goTo({{
            target: new Extent({{ xmin: -83.72, ymin: 35.58, xmax: -83.25, ymax: 35.9, spatialReference: {{ wkid: 4326 }} }}),
            padding: {{ top: 54, left: 500, right: 42, bottom: 42 }}
          }}).catch(() => {{}});
        }}

        function setMode(mode) {{
          const states = {{
            overview: {{ risk: true, access: true, fire: true, tanks: true, context: true, text: "All layers are visible: tank recommendations lead, risk supports, and context stays quiet." }},
            tanks: {{ risk: true, access: true, fire: false, tanks: true, context: true, text: "Tank priority view keeps the recommended sites dominant while leaving risk and access visible for justification." }},
            risk: {{ risk: true, access: false, fire: false, tanks: false, context: true, text: "Risk surface view isolates the modeled planning surface. Final weights and public datasets still need review." }},
            access: {{ risk: false, access: true, fire: false, tanks: true, context: true, text: "Access plan view pairs corridors with tank locations so maintenance and response feasibility are readable." }}
          }};
          const state = states[mode] || states.overview;
          setLayerVisible(riskLayer, state.risk);
          setLayerVisible(accessLayer, state.access);
          setLayerVisible(fireLayer, state.fire);
          setLayerVisible(tankLayer, state.tanks);
          setLayerVisible(contextLayer, state.context);
          document.querySelectorAll(".mode-button").forEach((button) => {{
            button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
          }});
          mapStatus.innerHTML = `<strong>${{modeLabel(mode)}} ready.</strong><br />${{state.text}}`;
        }}

        function setLayerVisible(layer, visible) {{
          if (layer) layer.visible = visible;
        }}

        function modeLabel(mode) {{
          return {{ overview: "All layers", risk: "Risk surface", access: "Access plan", tanks: "Tank priority" }}[mode] || "All layers";
        }}

        function siteSymbol(color, size, style = "circle") {{
          return {{ type: "simple-marker", style, color, size, outline: {{ color: "#fffaf2", width: 1.7 }} }};
        }}

        function tankGraphics(rows) {{
          return rows.map((site, index) => new Graphic({{
            geometry: {{ type: "point", longitude: Number(site.longitude), latitude: Number(site.latitude) }},
            attributes: {{
              ObjectID: index + 1,
              site_id: site.site_id,
              site_name: site.site_name,
              priority: site.priority,
              risk_score: site.risk_score,
              access_score: site.access_score,
              suitability_score: site.suitability_score,
              rationale: site.rationale,
              purpose: site.purpose,
              access_note: site.access_note,
              review_status: site.review_status
            }}
          }}));
        }}

        function fireGraphics(rows) {{
          return rows.map((event, index) => new Graphic({{
            geometry: {{ type: "point", longitude: Number(event.longitude), latitude: Number(event.latitude) }},
            attributes: {{
              ObjectID: index + 1,
              event_name: event.event_name,
              year: event.year,
              reported_acres: event.reported_acres,
              verification_status: event.verification_status
            }}
          }}));
        }}

        function riskGridGraphics(collection) {{
          const features = (collection && collection.features) || [];
          return features.map((feature) => {{
            const properties = feature.properties || {{}};
            const score = Number(properties.combined_risk_score || 0);
            const fill = score >= 74 ? [212, 91, 63, 0.26] : score >= 64 ? [211, 154, 58, 0.17] : [47, 116, 106, 0.07];
            const outline = [17, 24, 21, 0.14];
            return new Graphic({{
              geometry: {{ type: "polygon", rings: feature.geometry.coordinates[0], spatialReference: {{ wkid: 4326 }} }},
              symbol: {{ type: "simple-fill", color: fill, outline: {{ color: outline, width: 0.25 }} }},
              attributes: properties,
              popupTemplate: {{
                title: `Risk cell ${{properties.cell_id}}`,
                content: `Combined risk: ${{properties.combined_risk_score}}<br>Fire density: ${{properties.fire_density_score}}<br>Wind: ${{properties.wind_score}}<br>Road access: ${{properties.road_access_score}}<br>Runoff: ${{properties.runoff_score}}<br>Evaporation: ${{properties.evaporation_score}}`
              }}
            }});
          }});
        }}

        function placeGraphics() {{
          const places = [
            {{ name: "Gatlinburg", type: "City context", latitude: 35.7143, longitude: -83.5102 }},
            {{ name: "Pigeon Forge", type: "Tourism corridor", latitude: 35.7884, longitude: -83.5543 }},
            {{ name: "Dollywood", type: "Tourism asset context", latitude: 35.7947, longitude: -83.5305 }},
            {{ name: "Great Smoky Mountains", type: "Park context", latitude: 35.6118, longitude: -83.4895 }}
          ];
          return places.map((place) => new Graphic({{
            geometry: {{ type: "point", longitude: place.longitude, latitude: place.latitude }},
            symbol: {{ type: "simple-marker", style: "square", color: "#18211f", size: 9, outline: {{ color: "#ffffff", width: 1.4 }} }},
            attributes: place,
            popupTemplate: {{ title: "{{name}}", content: "{{type}}" }}
          }}));
        }}

        function polygonGraphic(title, rings, color, outlineColor) {{
          return new Graphic({{
            geometry: {{ type: "polygon", rings, spatialReference: {{ wkid: 4326 }} }},
            symbol: {{ type: "simple-fill", color, outline: {{ color: outlineColor, width: 1.2 }} }},
            attributes: {{ title }},
            popupTemplate: {{ title, content: "Draft planning layer generated for StoryMap preview." }}
          }});
        }}

        function lineGraphic(title, paths, color) {{
          return new Graphic({{
            geometry: {{ type: "polyline", paths: [paths], spatialReference: {{ wkid: 4326 }} }},
            symbol: {{ type: "simple-line", color, width: 3, style: "short-dot" }},
            attributes: {{ title }},
            popupTemplate: {{ title, content: "Conceptual access corridor for demo review." }}
          }});
        }}
      }});
    </script>
  </body>
</html>
"""


def _write_optional_demo_preview(spec: Mapping[str, Any], preview_html: str) -> None:
    automation = spec.get("automation") if isinstance(spec.get("automation"), Mapping) else {}
    target = automation.get("demo_html_path")
    if not target:
        return
    root = _repo_root_from_spec(spec)
    target_path = Path(str(target)).expanduser()
    if not target_path.is_absolute():
        target_path = root / target_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(preview_html, encoding="utf-8")


def _build_drought_svg(rows: list[dict[str, str]]) -> str:
    points = []
    for row in rows:
        try:
            year = float(row.get("year", ""))
            value = float(row.get("pdsi_demo_value", ""))
        except ValueError:
            continue
        points.append((year, value, row.get("condition_label", "")))
    if not points:
        return '<p class="note">No drought rows found.</p>'
    min_year = min(year for year, _, _ in points)
    max_year = max(year for year, _, _ in points)
    min_val = min(-4.0, min(value for _, value, _ in points))
    max_val = max(2.0, max(value for _, value, _ in points))
    width = 720
    height = 300
    pad_l = 52
    pad_r = 22
    pad_t = 20
    pad_b = 44

    def x_for(year: float) -> float:
        span = max(max_year - min_year, 1)
        return pad_l + ((year - min_year) / span) * (width - pad_l - pad_r)

    def y_for(value: float) -> float:
        span = max(max_val - min_val, 1)
        return pad_t + ((max_val - value) / span) * (height - pad_t - pad_b)

    path_parts = []
    circles = []
    labels = []
    for index, (year, value, label) in enumerate(points):
        x = x_for(year)
        y = y_for(value)
        path_parts.append(("M" if index == 0 else "L") + f"{x:.1f},{y:.1f}")
        color = "#b84e35" if value <= -2 else "#bb8a36" if value < 0 else "#2f746a"
        circles.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{color}"><title>{int(year)}: {value:g} {html.escape(label)}</title></circle>')
        if year in {min_year, max_year, 2016.0, 2026.0}:
            labels.append(f'<text x="{x:.1f}" y="{height - 16}" text-anchor="middle">{int(year)}</text>')
    zero_y = y_for(0)
    drought_y = y_for(-2)
    return f"""
            <svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="droughtTitle droughtDesc">
              <title id="droughtTitle">Demo drought trend chart</title>
              <desc id="droughtDesc">Line chart of demo Palmer Drought Severity Index values. Negative values indicate drier conditions.</desc>
              <rect x="0" y="0" width="{width}" height="{height}" fill="transparent" />
              <line x1="{pad_l}" x2="{width - pad_r}" y1="{zero_y:.1f}" y2="{zero_y:.1f}" stroke="#8a948f" stroke-dasharray="4 5" />
              <line x1="{pad_l}" x2="{width - pad_r}" y1="{drought_y:.1f}" y2="{drought_y:.1f}" stroke="#b84e35" stroke-dasharray="3 6" />
              <path d="{' '.join(path_parts)}" fill="none" stroke="#18211f" stroke-width="3" stroke-linejoin="round" stroke-linecap="round" />
              {''.join(circles)}
              <text x="14" y="{zero_y - 4:.1f}">0</text>
              <text x="14" y="{drought_y - 4:.1f}">dry</text>
              {''.join(labels)}
            </svg>
            <p class="note">Negative values are the dry side of the index. The final StoryMap should replace these demo rows with verified NOAA values.</p>
"""


def _build_tank_table_html(rows: list[dict[str, str]]) -> str:
    if not rows:
        return "<p>No tank rows found.</p>"
    lines = [
        "<table>",
        "<thead><tr><th>Site</th><th>Score</th><th>Rationale</th><th>Purpose</th><th>Review status</th></tr></thead>",
        "<tbody>",
    ]
    for row in rows:
        lines.append(
            "<tr>"
            f"<td><strong>{_e(row.get('site_id'))}</strong><br>{_e(row.get('site_name'))}</td>"
            f"<td><strong>{_e(row.get('suitability_score'))}</strong><br><span class=\"note\">{_e(row.get('priority'))} priority</span></td>"
            f"<td>{_e(row.get('rationale'))}<br><span class=\"note\">Risk {_e(row.get('risk_score'))} / Access {_e(row.get('access_score'))}</span></td>"
            f"<td>{_e(row.get('purpose'))}<br><span class=\"note\">{_e(row.get('access_note'))}</span></td>"
            f"<td>{_e(row.get('review_status'))}</td>"
            "</tr>"
        )
    lines.extend(["</tbody>", "</table>"])
    return "\n".join(lines)


def _build_economics_html(rows: list[dict[str, str]]) -> str:
    if not rows:
        return "<p>No economic rows found.</p>"
    lines = [
        "<table>",
        "<thead><tr><th>Metric</th><th>Value</th><th>Source status</th></tr></thead>",
        "<tbody>",
    ]
    for row in rows:
        value = _format_metric_value(row.get("value"), row.get("unit"))
        lines.append(
            "<tr>"
            f"<td><strong>{_e(row.get('metric'))}</strong><br><span class=\"note\">{_e(row.get('source_note'))}</span></td>"
            f"<td>{_e(value)}</td>"
            f"<td>{_e(row.get('publication_status'))}</td>"
            "</tr>"
        )
    lines.extend(["</tbody>", "</table>"])
    return "\n".join(lines)


def _build_media_html(spec: Mapping[str, Any]) -> str:
    root = _repo_root_from_spec(spec)
    image_path = root / "data/smokeywood/chimney_tops_fire_nps.jpg"
    if image_path.exists():
        image_src = "../data/smokeywood/chimney_tops_fire_nps.jpg"
        caption = "NPS fire-context image downloaded from the Chimney Tops 2 Fire page for demo media placement."
        alt = "NPS photograph of the Chimney Tops 2 wildfire area used as visual context for the Smokeywood wildfire resilience StoryMap preview."
    else:
        image_src = ""
        caption = "Hero/photo slot ready; add an approved Gatlinburg or Great Smoky Mountains image before publication."
        alt = "Photo placeholder for Gatlinburg and Great Smoky Mountains wildfire resilience context."

    image_html = (
        f'<img src="{_e(image_src)}" alt="{_e(alt)}" style="width:100%;display:block;aspect-ratio:16/9;object-fit:cover;" />'
        if image_src
        else '<div style="aspect-ratio:16/9;background:#d8d1c3;border:1px solid var(--line);"></div>'
    )
    return (
        '<figure class="chart-box" style="margin:0;">'
        f"{image_html}"
        f'<figcaption class="note" style="margin-top:12px;">{_e(caption)} Source: National Park Service Chimney Tops 2 Fire page.</figcaption>'
        "</figure>"
    )


def _build_preview_sections_html(
    sections: list[Mapping[str, Any]],
    map_specs: list[Mapping[str, Any]],
) -> str:
    maps_by_id = {str(item.get("id")): item for item in map_specs}
    lines = []
    for index, section in enumerate(sections, start=1):
        map_labels = []
        for map_id in _as_list(section.get("map_ids")):
            map_spec = maps_by_id.get(str(map_id), {})
            if map_spec:
                map_labels.append(str(map_spec.get("title") or map_id))
        meta = []
        if map_labels:
            meta.append("Maps: " + ", ".join(map_labels))
        if section.get("accessibility_note"):
            meta.append("Accessibility: " + str(section.get("accessibility_note")))
        lines.append(
            '<article class="section-card">'
            f"<p class=\"kicker\">Section {index}</p>"
            f"<h3>{_e(section.get('heading'))}</h3>"
            f"<p>{_e(section.get('body'))}</p>"
            f"<small>{_e(' | '.join(meta))}</small>"
            "</article>"
        )
    return "\n".join(lines)


def _build_map_inventory_html(map_specs: list[Mapping[str, Any]]) -> str:
    lines = []
    for item in map_specs:
        tags = [
            str(item.get("status") or "draft"),
            str(item.get("source_mode") or "source pending"),
        ]
        lines.append(
            '<article class="map-card">'
            f"<h3>{_e(item.get('title'))}</h3>"
            f"<p>{_e(item.get('caption'))}</p>"
            f"<p><strong>Alt text:</strong> {_e(item.get('alt_text'))}</p>"
            '<div class="tag-row">'
            + "".join(f'<span class="tag">{_e(tag)}</span>' for tag in tags if tag)
            + "</div>"
            "</article>"
        )
    return "\n".join(lines)


def _build_source_html(rows: list[dict[str, str]], spec: Mapping[str, Any]) -> str:
    if rows:
        return "\n".join(
            "<li>"
            f"<strong>{_e(row.get('source_name'))}</strong>"
            f"{_e(row.get('use_in_storymap'))}<br>"
            f"<span class=\"note\">Status: {_e(row.get('publication_status'))}. {_e(row.get('notes'))}</span>"
            "</li>"
            for row in rows
        )
    return "\n".join(
        "<li>"
        f"<strong>{_e(item.get('label') or item.get('title'))}</strong>"
        f"{_e(item.get('url'))}<br>"
        f"<span class=\"note\">{_e(item.get('caveat'))}</span>"
        "</li>"
        for item in _as_list(spec.get("citations"))
        if isinstance(item, Mapping)
    )


def _build_arcgis_items_html(results: Mapping[str, Any]) -> str:
    if not results or results.get("status") != "published":
        return (
            "<table><tbody><tr><td><strong>No live ArcGIS publish result yet.</strong><br>"
            "<span class=\"note\">Run <code>python scripts/publish_smokeywood_arcgis_items.py --create-storymap</code> after credentials are configured.</span>"
            "</td></tr></tbody></table>"
        )
    lines = [
        "<table>",
        "<thead><tr><th>ArcGIS item</th><th>Type</th><th>Item ID</th></tr></thead>",
        "<tbody>",
    ]
    for item in _as_list(results.get("webmaps")):
        if not isinstance(item, Mapping):
            continue
        url = item.get("url") or f"https://www.arcgis.com/home/item.html?id={item.get('item_id', '')}"
        lines.append(
            "<tr>"
            f"<td><a href=\"{_e(url)}\" target=\"_blank\" rel=\"noreferrer\">{_e(item.get('title'))}</a><br><span class=\"note\">Map slot: {_e(item.get('map_id'))}</span></td>"
            "<td>Web Map draft</td>"
            f"<td><code>{_e(item.get('item_id'))}</code></td>"
            "</tr>"
        )
    storymap = results.get("storymap") if isinstance(results.get("storymap"), Mapping) else {}
    if storymap:
        item_id = storymap.get("item_id", "")
        url = f"https://www.arcgis.com/home/item.html?id={item_id}"
        lines.append(
            "<tr>"
            f"<td><a href=\"{_e(url)}\" target=\"_blank\" rel=\"noreferrer\">{_e(storymap.get('title'))}</a><br><span class=\"note\">Template clone created; manual map placement may still be needed if the StoryMap API does not expose editable JSON.</span></td>"
            "<td>StoryMap draft</td>"
            f"<td><code>{_e(item_id)}</code></td>"
            "</tr>"
        )
    lines.extend(["</tbody>", "</table>"])
    return "\n".join(lines)


def _published_webmap_item(results: Mapping[str, Any], map_id: str) -> Mapping[str, Any]:
    for item in _as_list(results.get("webmaps") if isinstance(results, Mapping) else []):
        if isinstance(item, Mapping) and item.get("map_id") == map_id:
            return item
    return {}


def _build_validation_html(validation: list[dict[str, str]]) -> str:
    if not validation:
        return '<p class="note">No package validation warnings were generated.</p>'
    return (
        '<ul class="generated-list">'
        + "".join(
            f"<li>{_e(item.get('level', '').upper())} {_e(item.get('item'))}: {_e(item.get('message'))}</li>"
            for item in validation
        )
        + "</ul>"
    )


def _fire_events_for_preview(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    coordinates = [
        (-83.5102, 35.7143),
        (-83.6420, 35.7230),
        (-83.1700, 35.9300),
        (-83.4800, 35.7600),
    ]
    events = []
    for index, row in enumerate(rows):
        lon, lat = coordinates[index % len(coordinates)]
        event = dict(row)
        event["longitude"] = str(lon)
        event["latitude"] = str(lat)
        events.append(event)
    return events


def _repo_root_from_spec(spec: Mapping[str, Any]) -> Path:
    source = spec.get("_source_path")
    if source:
        return Path(str(source)).resolve().parent.parent
    return Path.cwd()


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _format_metric_value(value: Any, unit: Any) -> str:
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return str(value or "")
    unit_text = str(unit or "")
    if unit_text == "USD":
        return f"${number:,.0f}"
    if unit_text == "acres":
        return f"{number:,.0f} acres"
    return f"{number:,.0f} {unit_text}".strip()


def _write_csv(path: Path, rows: list[Mapping[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _format_data_inputs(value: Any) -> str:
    parts = []
    for item in _as_list(value):
        if isinstance(item, Mapping):
            label = item.get("name") or item.get("path") or item.get("source") or "data input"
            source = item.get("source") or item.get("path")
            parts.append(f"{label} ({source})" if source else str(label))
        else:
            parts.append(str(item))
    return "; ".join(parts)


def _check_unique_items(
    items: Any,
    label: str,
    issues: list[dict[str, str]],
) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for item in _as_list(items):
        if not isinstance(item, Mapping):
            issues.append(_issue("error", label, "Expected a list of objects."))
            continue
        item_id = item.get("id")
        if not item_id:
            issues.append(_issue("error", label, "Item is missing an id."))
            continue
        item_id = str(item_id)
        if item_id in seen:
            duplicates.add(item_id)
        seen.add(item_id)
    for duplicate in sorted(duplicates):
        issues.append(_issue("error", label, f"Duplicate id {duplicate!r}."))
    return seen


def _issue(level: str, item: str, message: str) -> dict[str, str]:
    return {"level": level, "item": item, "message": message}


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _slug(value: Any) -> str:
    text = str(value).strip().lower()
    return "".join(char if char.isalnum() else "_" for char in text).strip("_")


def _placeholder_token(value: str) -> str:
    return _slug(value).upper()


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)
