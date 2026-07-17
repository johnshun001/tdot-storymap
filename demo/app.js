const demo = window.TDOT_DEMO;
const counties = demo.counties;
const countyByFips = new Map(counties.map((county) => [county.fips, county]));
const featureByFips = new Map(
  demo.geojson.features.map((feature) => [feature.properties.GEOID, feature])
);

const TIGERWEB_COUNTIES =
  "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1";
const defaultFips = countyByFips.has("47175") ? "47175" : counties[0]?.fips;

require([
  "esri/core/reactiveUtils",
  "esri/Map",
  "esri/views/MapView",
  "esri/layers/FeatureLayer",
  "esri/layers/GraphicsLayer",
  "esri/Graphic",
  "esri/geometry/Extent",
  "esri/widgets/Expand",
  "esri/widgets/LayerList",
  "esri/widgets/Legend",
], (
  reactiveUtils,
  ArcGISMap,
  MapView,
  FeatureLayer,
  GraphicsLayer,
  Graphic,
  Extent,
  Expand,
  LayerList,
  Legend
) => {
  const profileGraphics = demo.geojson.features.map((feature, index) =>
    buildCountyGraphic(Graphic, feature, index)
  );

  const countyLinesLayer = new FeatureLayer({
    title: "Tennessee county lines",
    url: TIGERWEB_COUNTIES,
    definitionExpression: "STATE = '47'",
    outFields: ["NAME", "GEOID"],
    minScale: 0,
    maxScale: 0,
    opacity: 0.75,
    renderer: {
      type: "simple",
      symbol: {
        type: "simple-fill",
        color: [255, 255, 255, 0],
        outline: {
          color: [44, 93, 77, 0.72],
          width: 0.75,
        },
      },
    },
    popupTemplate: {
      title: "{NAME}",
      content: "Tennessee county boundary from Census TIGERweb.",
    },
  });

  const profileLayer = new FeatureLayer({
    title: "TDOT profile counties",
    source: profileGraphics,
    objectIdField: "OBJECTID",
    fields: [
      { name: "OBJECTID", type: "oid" },
      { name: "fips", alias: "FIPS", type: "string" },
      { name: "name", alias: "County", type: "string" },
      { name: "population", alias: "Population", type: "integer" },
      { name: "road_miles", alias: "Road miles", type: "double" },
      { name: "major_routes", alias: "Major routes", type: "string" },
    ],
    outFields: ["*"],
    geometryType: "polygon",
    spatialReference: { wkid: 4326 },
    renderer: {
      type: "simple",
      symbol: {
        type: "simple-fill",
        color: [130, 194, 163, 0.32],
        outline: {
          color: [47, 125, 99, 0.95],
          width: 1.4,
        },
      },
    },
    labelingInfo: [
      {
        labelExpressionInfo: { expression: "$feature.name" },
        labelPlacement: "always-horizontal",
        symbol: {
          type: "text",
          color: "#17221f",
          haloColor: "#fffdf8",
          haloSize: 1,
          font: {
            family: "Arial",
            size: 10,
            weight: "bold",
          },
        },
      },
    ],
    popupTemplate: {
      title: "{name} County",
      content: [
        {
          type: "fields",
          fieldInfos: [
            { fieldName: "population", label: "Population", format: { digitSeparator: true } },
            { fieldName: "road_miles", label: "Road miles", format: { digitSeparator: true } },
            { fieldName: "major_routes", label: "Major routes" },
          ],
        },
      ],
    },
  });

  const selectedLayer = new GraphicsLayer({
    title: "Selected county highlight",
    listMode: "hide",
  });

  const map = new ArcGISMap({
    basemap: "topo-vector",
    layers: [countyLinesLayer, profileLayer, selectedLayer],
  });

  const view = new MapView({
    container: "map",
    map,
    center: [-86.2, 35.85],
    zoom: 7,
    constraints: {
      minZoom: 5,
      snapToZoom: false,
    },
    popup: {
      dockEnabled: true,
      dockOptions: {
        buttonEnabled: false,
        breakpoint: false,
        position: "bottom-right",
      },
    },
  });

  const workflowPanel = buildWorkflowPanel();
  const detailsPanel = buildDetailsPanel();
  const layersPanel = document.createElement("div");
  const legendPanel = document.createElement("div");
  const wideLayout = window.matchMedia("(min-width: 1040px)").matches;

  const workflowExpand = new Expand({
    view,
    content: workflowPanel,
    expanded: wideLayout,
    expandIcon: "collection",
    expandTooltip: "County workflow",
    collapseTooltip: "Hide county workflow",
  });

  const detailsExpand = new Expand({
    view,
    content: detailsPanel,
    expanded: wideLayout,
    expandIcon: "information",
    expandTooltip: "County details",
    collapseTooltip: "Hide county details",
    group: "right-panel",
  });

  const layerList = new LayerList({
    view,
    container: layersPanel,
    listItemCreatedFunction: (event) => {
      const item = event.item;
      item.panel = {
        content: "legend",
        open: item.layer === profileLayer,
      };
    },
  });

  const layersExpand = new Expand({
    view,
    content: layersPanel,
    expanded: false,
    expandIcon: "layers",
    expandTooltip: "Map layers",
    group: "right-panel",
  });

  const legend = new Legend({
    view,
    container: legendPanel,
  });

  const legendExpand = new Expand({
    view,
    content: legendPanel,
    expanded: false,
    expandIcon: "legend",
    expandTooltip: "Legend",
    group: "right-panel",
  });

  view.ui.add(workflowExpand, "top-left");
  view.ui.add(detailsExpand, "top-right");
  view.ui.add(layersExpand, "top-right");
  view.ui.add(legendExpand, "top-right");

  wireWorkflowPanel(workflowPanel, {
    countyLinesLayer,
    profileLayer,
  });
  wireDetailsPanel(detailsPanel);

  let selectedFips = defaultFips;

  view.when(async () => {
    await profileLayer.when();
    view.goTo(countyExtent(Extent).expand(1.8), { duration: 0 }).catch(() => {});
    selectCounty(selectedFips, { zoom: false });
  });

  view.on("click", async (event) => {
    const response = await view.hitTest(event, { include: [profileLayer] });
    const hit = response.results.find((result) => result.graphic?.layer === profileLayer);
    if (hit?.graphic?.attributes?.fips) {
      selectCounty(hit.graphic.attributes.fips, { zoom: true });
    }
  });

  function selectCounty(fips, options = {}) {
    const county = countyByFips.get(fips);
    const feature = featureByFips.get(fips);
    const sourceGraphic = profileGraphics.find((graphic) => graphic.attributes.fips === fips);
    if (!county || !feature || !sourceGraphic) return;

    selectedFips = fips;
    selectedLayer.removeAll();
    selectedLayer.add(
      new Graphic({
        geometry: sourceGraphic.geometry,
        attributes: sourceGraphic.attributes,
        symbol: {
          type: "simple-fill",
          color: [200, 117, 61, 0.38],
          outline: {
            color: [23, 34, 31, 1],
            width: 3,
          },
        },
      })
    );

    setText("selected-county", `Selected: ${county.county} County`);
    setText("metric-population", numberFormat(county.population));
    setText("metric-roads", numberFormat(county.road_miles));
    setText("metric-routes", county.major_routes || "Route data pending");
    setLink("webmap-link", county.links?.webmap, "Open county map", "County map pending");
    setLink("storymap-link", county.links?.storymap, "StoryMap item", "StoryMap pending");
    renderNarrative(county.narrative || county.narrative_preview || "County summary pending.");

    document.querySelectorAll(".county-tab").forEach((button) => {
      button.classList.toggle("is-active", button.dataset.fips === fips);
    });

    if (options.zoom) {
      view.goTo(sourceGraphic.geometry.extent.expand(1.9), { duration: 620 }).catch(() => {});
    }
  }

  function buildWorkflowPanel() {
    const panel = document.createElement("aside");
    panel.className = "arcgis-panel workflow-panel";
    panel.innerHTML = `
      <div class="brand-block">
        <p class="eyebrow">TDOT rural county profiles</p>
        <h1>TDOT County Profile Map</h1>
        <p class="brand-copy">
          Core county boundaries, profile prose, and StoryMap-ready outputs for the current run.
        </p>
      </div>

      <div class="run-status">
        <div>
          <span class="status-label">Current run</span>
          <strong>${counties.length} counties available</strong>
        </div>
        <span class="status-dot" aria-hidden="true"></span>
      </div>

      <div class="county-picker">
        <p class="section-label">County</p>
        <input type="search" data-county-search placeholder="Find county" aria-label="Find county" />
      </div>

      <nav class="county-tabs" aria-label="Counties on the ArcGIS map">
        ${counties
          .map(
            (county) =>
              `<button type="button" class="county-tab" data-fips="${county.fips}">${county.county}</button>`
          )
          .join("")}
      </nav>

      <div class="map-switches" aria-label="Map layer toggles">
        <p class="section-label">ArcGIS Layers</p>
        <label>
          <input type="checkbox" data-layer-toggle="profile" checked />
          <span>Profile counties</span>
        </label>
        <label>
          <input type="checkbox" data-layer-toggle="county-lines" checked />
          <span>Tennessee county lines</span>
        </label>
        <label>
          <input type="checkbox" data-layer-toggle="labels" checked />
          <span>County labels</span>
        </label>
      </div>

      <div class="flow">
        <p class="section-label">Automation Flow</p>
        <ol>
          <li><span>01</span><strong>County data</strong></li>
          <li><span>02</span><strong>Claude narrative</strong></li>
          <li><span>03</span><strong>Core GIS map</strong></li>
          <li><span>04</span><strong>StoryMap output</strong></li>
        </ol>
      </div>

      <div class="command-block">
        <p class="section-label">Demo Command</p>
        <code>python main.py --all --data data/tennessee_counties.csv --skip-data-refresh</code>
      </div>
    `;
    return panel;
  }

  function buildDetailsPanel() {
    const panel = document.createElement("section");
    panel.className = "arcgis-panel detail-panel";
    panel.innerHTML = `
      <div class="detail-heading">
        <div>
          <p class="section-label">Interactive Core Map</p>
          <h2>County profile</h2>
          <p class="selected-county" id="selected-county"></p>
        </div>
        <a class="arcgis-link" id="webmap-link" target="_blank" rel="noreferrer">Open county map</a>
      </div>

      <div class="metrics" aria-label="County metrics">
        <div>
          <span>Population</span>
          <strong id="metric-population"></strong>
        </div>
        <div>
          <span>Road miles</span>
          <strong id="metric-roads"></strong>
        </div>
        <div class="metric-wide">
          <span>Major routes</span>
          <strong id="metric-routes"></strong>
        </div>
      </div>

      <div class="dashboard-stack" aria-label="Dashboard views">
        <p class="section-label">Dashboard Views</p>
        <div class="dashboard-buttons">
          <button type="button" class="is-active" data-dashboard="Safety">Safety</button>
          <button type="button" data-dashboard="Mobility">Mobility</button>
          <button type="button" data-dashboard="Economy">Economy</button>
        </div>
        <p class="dashboard-note" id="dashboard-note">Safety dashboard slot follows the selected county.</p>
      </div>

      <article class="narrative-preview">
        <div class="panel-heading">
          <p class="section-label">AI Narrative Output</p>
          <a id="storymap-link" target="_blank" rel="noreferrer">StoryMap item</a>
        </div>
        <div id="narrative-text" class="narrative-text"></div>
      </article>

      <div class="proof-strip" aria-label="Run proof">
        <div>
          <span>Profile coverage</span>
          <strong>${counties.length} Tennessee counties</strong>
        </div>
        <div>
          <span>Boundary source</span>
          <strong>Census TIGERweb</strong>
        </div>
        <div>
          <span>Data sources</span>
          <strong>Census PEP; CTAS; TNMap</strong>
        </div>
      </div>
    `;
    return panel;
  }

  function wireWorkflowPanel(panel, layers) {
    const profileToggle = panel.querySelector('[data-layer-toggle="profile"]');
    const countyLinesToggle = panel.querySelector('[data-layer-toggle="county-lines"]');
    const labelsToggle = panel.querySelector('[data-layer-toggle="labels"]');
    const countySearch = panel.querySelector('[data-county-search]');

    panel.querySelectorAll(".county-tab").forEach((button) => {
      button.addEventListener("click", () => selectCounty(button.dataset.fips, { zoom: true }));
    });

    if (countySearch) {
      countySearch.addEventListener("input", () => {
        const query = countySearch.value.trim().toLowerCase();
        panel.querySelectorAll(".county-tab").forEach((button) => {
          button.classList.toggle(
            "is-hidden",
            query && !button.textContent.toLowerCase().includes(query)
          );
        });
      });
    }

    panel.querySelectorAll("[data-layer-toggle]").forEach((toggle) => {
      toggle.addEventListener("change", () => {
        const target = toggle.dataset.layerToggle;
        if (target === "profile") {
          layers.profileLayer.visible = toggle.checked;
          selectedLayer.visible = toggle.checked;
        }
        if (target === "county-lines") {
          layers.countyLinesLayer.visible = toggle.checked;
        }
        if (target === "labels") {
          layers.profileLayer.labelsVisible = toggle.checked;
        }
      });
    });

    reactiveUtils.watch(() => layers.profileLayer.visible, (visible) => {
      if (profileToggle) profileToggle.checked = visible;
      selectedLayer.visible = visible;
    });
    reactiveUtils.watch(() => layers.countyLinesLayer.visible, (visible) => {
      if (countyLinesToggle) countyLinesToggle.checked = visible;
    });
    reactiveUtils.watch(() => layers.profileLayer.labelsVisible, (visible) => {
      if (labelsToggle) labelsToggle.checked = visible;
    });
  }

  function wireDetailsPanel(panel) {
    panel.querySelectorAll("[data-dashboard]").forEach((button) => {
      button.addEventListener("click", () => {
        panel.querySelectorAll("[data-dashboard]").forEach((item) => {
          item.classList.toggle("is-active", item === button);
        });
        setText(
          "dashboard-note",
          `${button.dataset.dashboard} dashboard slot follows the selected county.`
        );
      });
    });
  }
});

function buildCountyGraphic(Graphic, feature, index) {
  const county = countyByFips.get(feature.properties.GEOID) || {};
  return new Graphic({
    geometry: {
      type: "polygon",
      rings: geojsonToRings(feature.geometry),
      spatialReference: { wkid: 4326 },
    },
    attributes: {
      OBJECTID: index + 1,
      fips: feature.properties.GEOID,
      name: county.county || feature.properties.NAME,
      population: numericValue(county.population),
      road_miles: numericValue(county.road_miles),
      major_routes: county.major_routes || "",
    },
  });
}

function geojsonToRings(geometry) {
  if (geometry.type === "Polygon") {
    return geometry.coordinates.filter((ring) => ring.length >= 4);
  }
  if (geometry.type === "MultiPolygon") {
    return geometry.coordinates.flat().filter((ring) => ring.length >= 4);
  }
  return [];
}

function countyExtent(Extent) {
  let xmin = Infinity;
  let ymin = Infinity;
  let xmax = -Infinity;
  let ymax = -Infinity;

  demo.geojson.features.forEach((feature) => {
    geojsonToRings(feature.geometry).forEach((ring) => {
      ring.forEach(([x, y]) => {
        xmin = Math.min(xmin, x);
        ymin = Math.min(ymin, y);
        xmax = Math.max(xmax, x);
        ymax = Math.max(ymax, y);
      });
    });
  });

  return new Extent({
    xmin,
    ymin,
    xmax,
    ymax,
    spatialReference: { wkid: 4326 },
  });
}

function numericValue(value) {
  const number = Number(String(value).replace(/[^0-9.-]/g, ""));
  return Number.isNaN(number) ? null : number;
}

function numberFormat(value, prefix = "") {
  const number = numericValue(value);
  if (number === null) return value || "--";
  return `${prefix}${number.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value;
}

function setLink(id, href, activeLabel, inactiveLabel) {
  const link = document.getElementById(id);
  if (!link) return;
  if (activeLabel || inactiveLabel) {
    link.textContent = href ? activeLabel : inactiveLabel;
  }
  if (href) {
    link.href = href;
    link.removeAttribute("tabindex");
  } else {
    link.removeAttribute("href");
    link.setAttribute("tabindex", "-1");
  }
  link.setAttribute("aria-disabled", href ? "false" : "true");
}

function renderNarrative(text) {
  const container = document.getElementById("narrative-text");
  if (!container) return;
  container.innerHTML = "";
  text.split(/\n{2,}/).forEach((paragraph) => {
    const p = document.createElement("p");
    p.textContent = paragraph;
    container.appendChild(p);
  });
  container.scrollTop = 0;
}
