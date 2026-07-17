# TDOT Rural County StoryMap Automation

Automates the repetitive work of building ESRI StoryMap county profiles for Tennessee's rural counties and Rural Planning Organizations — turning a county's data into a published, map-based narrative with almost no manual assembly.

![Smokeywood Initiative demo StoryMap](assets/smokeywood_demo.png)

*A generated sample profile — "The Smokeywood Initiative" — mapping wildfire risk and prevention around Gatlinburg, Dollywood, and the Great Smoky Mountains: a risk surface overlay, 12 proposed rainwater-harvesting tank sites, dashed access corridors, fire-history markers, and a Claude-written narrative, all in one operational map.*

## What it does

For each county, the pipeline:

1. Reads county data from CSV or GeoJSON.
2. Generates a county **narrative** — the written profile prose — with Claude.
3. Refreshes the hosted county-data Feature Layer.
4. Clones a web-map template and zooms it to the county boundary.
5. Clones a StoryMap template and replaces the supported placeholders.
6. Logs anything that still needs a manual StoryMap touch-up.

A "narrative" here is the profile text that sits beside the interactive map — the prose that explains what the county data and map are showing.

## Demo

`demo/index.html` is a self-contained, browser-runnable demo of a finished county profile (no ArcGIS account needed) — a county picker, an interactive core map, dashboard views, and the AI-generated narrative panel.

## Structure

| Path | What's inside |
|------|---------------|
| `main.py` | Pipeline entry point |
| `tdot_storymap/` | Core library: narrative generation, layer refresh, template cloning |
| `scripts/` | Helpers, including demo-asset builders |
| `demo/` | Standalone browser demo of a generated county profile |
| `county_configs/` | Per-county configuration |
| `config.example.yaml` | Template config — copy to `config.yaml` and fill in your own ArcGIS + Anthropic credentials |

## Setup

```bash
cp config.example.yaml config.yaml   # add your ArcGIS username/API key + Anthropic key
pip install -r requirements.txt
python main.py
```

## Security note

`config.yaml` (with real credentials) is gitignored — only `config.example.yaml` with placeholders is committed. No API keys or passwords are in this repository.
