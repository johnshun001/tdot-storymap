# Screen Recording Talk Track

Target length: 4 to 6 minutes.

## Scene 1: Open The Demo

Open `demo/index.html` in the browser.

Say:

This project automates a workflow I normally do by hand in ArcGIS: preparing a
core county map, listing counties on that map, generating narrative text, and
creating StoryMap-ready outputs. By narrative, I mean the written explanation
that ties county data, maps, and planning context together for a StoryMap or
website. This screen is an ArcGIS Maps SDK app, so the county picker, county
search, county-line toggles, LayerList, Legend, and output links are part of the
map interface instead of a separate after-the-fact page. The demo now includes
all 95 Tennessee counties, while preserving the original hand-tuned StoryMap
examples for Bedford, Hickman, and Van Buren.

## Scene 2: Show The Workflow

Point to the left rail: county data, Claude narrative, GIS map clone, StoryMap item.

Say:

The input is a simple CSV with county names, FIPS codes, road miles, population,
major routes, and planning notes. The Python package reads that file, normalizes
the fields, and processes each county one at a time. For the statewide demo, the
county list is assembled from Census population estimates, CTAS county data, and
TNMap major-route intersections. The core map keeps all Tennessee counties
visible in one place, while the panel changes the selected county's details.

## Scene 3: Interact With The Map

Use the county search, then click Bedford, Hickman, Van Buren, and one larger
urban county. Let the map zoom between counties.

Say:

For each county, the code queries a county boundary layer by FIPS or county name.
In this demo, all counties are listed on one core map, so the viewer can move
across the state without opening separate maps. The same pattern can be reused
for RPO boundaries or any other planning geography. The ArcGIS layer controls
also let me turn Tennessee county lines and profile labels on or off directly
inside the map.

## Scene 4: Show The Narrative

Point to the dashboard buttons, then scroll a little in the narrative panel.

Say:

The dashboard slots are where I can attach safety, mobility, or economic
dashboard templates from ArcGIS Dashboards. Those dashboards would use the same
county map and county data, so the StoryMap or website can combine interactive
maps, dashboard summaries, and written explanation.

The production narrative path uses Claude with a cached system prompt. The
stable prompt defines the tone, audience, and required content areas, while only
the county data changes from one run to the next. For the statewide demo, any
county that does not already have a polished Claude narrative receives a local
draft summary so every county has StoryMap-ready placeholder text.

## Scene 5: Open ArcGIS Output

Click `Open web map` for one county.

Say:

This link opens the actual ArcGIS web map item created by the script for the
selected county. Those generated web maps now include a selected county boundary
layer and Tennessee county-line context layer, so ArcGIS Online's own layer list
can toggle that context when the item opens. The project also includes a script
for creating a single ArcGIS core map item from the same county list. In a fully
configured ArcGIS organization, the next step is to add the production TDOT
transportation, demographic, and land-use layers through `config.yaml`, then run
the same batch command across the county list.

## Scene 6: Explain The Current Limitation

Return to the demo page and point to the caveat in the bottom-right status area.

Say:

The current account can create web maps and StoryMap items, but ArcGIS is still
reporting that it does not have hosted Feature Layer publishing privileges. So
the demo command skips the hosted data overwrite. Once the account has publishing
privileges, or once an editable hosted Feature Layer item is provided, the same
pipeline can refresh the data layer as part of the run.

## Scene 7: Close With The Extension Path

Say:

The project is structured as a Python package, so each part can be extended:
map generation, data refresh, StoryMap building, narrative generation, and later
dashboard automation. The immediate value is that repetitive county setup moves
from manual ArcGIS editing into a repeatable, logged workflow.
