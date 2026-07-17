# Smokeywood StoryMap Automation Framework

## What This System Proves

The original request is about repeatable StoryMap production:

1. Duplicate a StoryMap for the next county.
2. Create or swap about 30 maps for that county.
3. Fill in county-specific photos, tables, charts, narrative text, and GIS data.
4. Generate alt text and run an ADA/accessibility review.
5. Keep a person in the loop before publishing.

The Smokeywood demo uses the same framework, but with a Gatlinburg wildfire-risk project instead of a Tennessee county profile. This makes the demo concrete while still showing the reusable system that can scale to many counties.

## System Architecture

```mermaid
flowchart LR
  Spec["Project spec JSON"] --> Builder["StoryMap factory builder"]
  Data["Data folder"] --> Builder
  Templates["ArcGIS templates"] --> ArcGIS["ArcGIS draft build"]
  Builder --> Package["Review package"]
  Package --> Inventory["Map inventory"]
  Package --> Content["Story sections"]
  Package --> Alt["Alt text table"]
  Package --> ADA["ADA checklist"]
  Inventory --> ArcGIS
  Content --> ArcGIS
  Alt --> ArcGIS
  ADA --> Review["Human QA before publishing"]
  ArcGIS --> Review
```

## How Everything Connects

- `storymap_projects/smokeywood_gatlinburg.json` is the source of truth. It lists the theme, geography, sections, maps, charts, tables, assets, citations, open questions, and production rules.
- `data/smokeywood/` holds the demo data files that support the StoryMap package.
- `scripts/build_storymap_factory_package.py` reads the project spec and generates the reusable handoff package.
- `tdot_storymap/storymap_factory.py` contains the reusable builder logic. A future county or client project can use the same module with a different project spec.
- `county_configs/smokeywood_gatlinburg.json` connects the project package to the existing ArcGIS StoryMap placeholder replacement workflow.
- `tdot_storymap/storymap_builder.py` now accepts arbitrary `placeholder_values`, which lets the template use placeholders for many map IDs, captions, and alt text entries.

## Reusable Workflow

1. Create a project spec JSON.
   - For a county system, make one spec per county or one shared spec with county rows.
   - For Smokeywood, the spec is `storymap_projects/smokeywood_gatlinburg.json`.

2. Add project data.
   - Put CSV, GeoJSON, image, chart, and table inputs in a project folder.
   - For Smokeywood, the folder is `data/smokeywood/`.

3. Build the review package.

```bash
python scripts/build_smokeywood_gis_outputs.py
python scripts/build_storymap_factory_package.py --spec storymap_projects/smokeywood_gatlinburg.json
python scripts/run_smokeywood_ada_check.py
python scripts/prepare_arcgis_storymap_publish.py --spec storymap_projects/smokeywood_gatlinburg.json
```

When the manifest is ready, publish draft ArcGIS Online items:

```bash
python scripts/publish_smokeywood_arcgis_items.py --create-storymap
```

4. Review generated outputs.
   - `output/storymap_factory/smokeywood_gatlinburg/manifest.json`
   - `output/storymap_factory/smokeywood_gatlinburg/storymap_sections.md`
   - `output/storymap_factory/smokeywood_gatlinburg/map_inventory.csv`
   - `output/storymap_factory/smokeywood_gatlinburg/production_map_slots.csv`
   - `output/storymap_factory/smokeywood_gatlinburg/alt_text.csv`
   - `output/storymap_factory/smokeywood_gatlinburg/ada_review_checklist.md`
   - `output/storymap_factory/smokeywood_gatlinburg/arcgis_placeholders.json`
   - `output/storymap_factory/smokeywood_gatlinburg/arcgis_handoff.md`
   - `output/storymap_factory/smokeywood_gatlinburg/storymap_preview.html`
   - `demo/smokeywood_arcgis_map.html`, refreshed from the same generated preview
   - `output/storymap_factory/smokeywood_gatlinburg/suitability_methodology.md`
   - `output/storymap_factory/smokeywood_gatlinburg/ada_automation_report.md`
   - `output/storymap_factory/smokeywood_gatlinburg/arcgis_publish_manifest.json`
   - `output/storymap_factory/smokeywood_gatlinburg/arcgis_publish_results.json`
   - `output/storymap_factory/smokeywood_gatlinburg/arcgis_published_placeholders.json`
   - `output/storymap_factory/smokeywood_gatlinburg/design_reference_board.md`
   - `output/storymap_factory/smokeywood_gatlinburg/visual_style_guide.md`

5. Create or clone ArcGIS web maps.
   - Use `map_inventory.csv` as the work order.
   - Production county work should keep 30 map slots.
   - The Smokeywood proof of concept uses 9 demo maps.
   - For the demo, `scripts/publish_smokeywood_arcgis_items.py` creates the 9 focused draft ArcGIS Web Map items plus a 10th unified all-layer review map, then writes their item IDs back to the output package.

6. Fill ArcGIS StoryMap placeholders.
   - Use `arcgis_placeholders.json` as the placeholder dictionary.
   - Add placeholders such as `{{MAP_TANK_RECOMMENDATIONS_ITEM_ID}}` and `{{MAP_TANK_RECOMMENDATIONS_ALT_TEXT}}` to the StoryMap template.
   - Replace TODO item IDs after each ArcGIS web map exists.

7. Run accessibility and data review.
   - Use `ada_review_checklist.md`.
   - Run the selected ADA software.
   - Confirm every map has alt text.
   - Confirm simulated data is labeled or replaced.

8. Publish only after human review.

## Smokeywood Demo Story

Theme: The Smokeywood Initiative - Mapping wildfire risk and prevention around Gatlinburg.

Main sections:

- The Smokeywood Initiative
- Why Wildfire Risk Matters Here
- Risk Over Time
- GIS Method
- Where Risk Concentrates
- Recommended Tank Locations
- The Economic Case For Prevention
- Accessibility And Review

Demo map set:

- Locator context
- Historical wildfire context
- Drought risk over time
- Wind and fire spread risk
- Road access and maintenance feasibility
- Surface runoff and dryness proxy
- Evaporation and dry-fuel potential
- Combined wildfire risk index
- Recommended rainwater harvesting tank sites
- Unified wildfire risk and tank infrastructure map

Production map system:

The Smokeywood spec also lists 30 production map slots to show how the same process scales to the original request. Each map slot has:

- stable map ID
- title
- status
- source mode
- data inputs
- layer plan
- StoryMap section assignment
- caption
- alt text
- manual review tasks
- ArcGIS item ID placeholder

## What Still Needs Real Inputs

- ArcGIS StoryMap template item ID
- ArcGIS web map template item ID
- Final ADA checker choice
- Final public or client-approved GIS data sources
- Final tank-site coordinates or field-reviewed locations
- Final decision on whether Dollywood/HFE should be named directly in a public StoryMap
- Final citations and source language for publication

## Why This Is Reusable

The reusable part is not the Smokeywood topic. The reusable part is the production framework:

- project spec in
- data folder in
- map work order out
- StoryMap content outline out
- alt text table out
- ADA checklist out
- ArcGIS placeholder dictionary out

For another county or client, replace the project spec and data folder, then run the same builder.
