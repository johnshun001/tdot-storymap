# Demo Recording Guide

Open the browser demo:

```bash
open demo/index.html
```

Optional terminal command to show during recording:

```bash
cd tdot_storymap
python main.py --all --data data/tennessee_counties.csv --skip-data-refresh
```

Use `presenter_script.md` as the talk track.

What the demo shows:

- county-level input data
- Claude-generated narratives
- one ArcGIS Maps SDK core map listing all 95 Tennessee counties
- in-map county selection, county-line toggles, LayerList, and Legend controls
- links to ArcGIS web map and StoryMap items created by the pipeline
- the current hosted Feature Layer publishing limitation

In this project, "narrative" means the written profile text that explains the
county data and map context for a StoryMap or website.

Do not show `config.yaml` in the recording. The demo page is credential-safe and
does not display secrets.
