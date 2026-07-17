"""TDOT County StoryMap automation pipeline.

This package automates the creation of ESRI StoryMap county profiles for the
Tennessee Department of Transportation (TDOT). It is split into one module per
job so each piece is easy to read, test, and modify on its own:

    config.py          - load and validate config.yaml
    arcgis_client.py   - log in to ArcGIS Online once and share the connection
    map_generator.py   - clone a web map per county and zoom it to that county
    data_pipeline.py   - read county data (CSV/GeoJSON) and refresh a Feature Layer
    storymap_builder.py- clone a StoryMap template and swap in county content
    narrative.py       - write a profile narrative with the Anthropic Claude API
    utils.py           - logging, name cleanup, and a small retry helper

Start with main.py in the project root, which wires all of these together.
"""

__version__ = "1.0.0"
