# Data, attribution and adding a site

Breakline uses open data only: Environment Agency flood and hydrology data, Ordnance Survey buildings and addresses, the European Commission's JRC depth-damage curves, and Environment Agency cost reports. No key is needed for any download. Every source is fetched by the site builder into `data/raw/<site_id>/` (not committed); the built packs in `sitepacks/` are committed.

## Sources

| Data | Source and URL | Licence | Attribution text |
|---|---|---|---|
| Terrain, 1 m DTM | Environment Agency LIDAR Composite DTM 1 m, ArcGIS ImageServer `exportImage`: `https://utility.arcgis.com/usrsvcs/servers/f9c4694d7d5140638536c4afe4119e6d/rest/services/LIDAR/LIDAR_Composite_1m_DTM/ImageServer/exportImage?bbox={x0},{y0},{x1},{y1}&bboxSR=27700&imageSR=27700&size={w},{h}&format=tiff&pixelType=F32&renderingRule={"rasterFunction":"None"}&f=image` (tile requests at 2 km; max about 4000 × 4000 px) | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| Recorded flood outlines | Environment Agency OGC API: `https://environment.data.gov.uk/spatialdata/recorded-flood-outlines/ogc/features/v1/collections/Recorded_Flood_Outlines/items?f=json&bbox={lon0},{lat0},{lon1},{lat1}&limit=200` | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| River flow and level, 15 min | Environment Agency Hydrology API: `https://environment.data.gov.uk/hydrology/id/measures/{measure_id}/readings?mineq-date={YYYY-MM-DD}&max-date={YYYY-MM-DD}&_limit=5000`. Measure IDs look like `<station-guid>-flow-i-900-m3s-qualified` and `<station-guid>-level-i-900-m-qualified`. Station search: `https://environment.data.gov.uk/hydrology/id/stations?search={name}` | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| Existing defences | Environment Agency "Spatial Flood Defences (including standardised attributes)", OGC API: `https://environment.data.gov.uk/spatialdata/spatial-flood-defences-including-standardised-attributes/ogc/features/v1/collections/Spatial_Flood_Defences_Including_Standardised_Attributes/items` | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| Building footprints | Ordnance Survey OpenMap Local, per 100 km tile, Shapefile: `https://api.os.uk/downloads/v1/products/OpenMapLocal/downloads?area={tile}&format=ESRI%C2%AE+Shapefile&redirect` (Bewdley tile `SO`, Ironbridge `SJ`; about 105 MB). Layer `<tile>_Building`, fields `ID`, `FEATCODE` | OGL v3 | "Contains OS data © Crown copyright and database right 2026" |
| Property points | Ordnance Survey Open UPRN, GB CSV: `https://api.os.uk/downloads/v1/products/OpenUPRN/downloads?area=GB&format=CSV&redirect` (about 620 MB zip; the builder streams it and keeps rows in the bbox) | OGL v3 | "Contains OS data © Crown copyright and database right 2026" |
| Climate allowances | Environment Agency peak river flow allowances by management catchment (June 2021 data, table version 21 March 2022). Point query: `https://environment.data.gov.uk/geoservices/datasets/75026b29-5119-4f87-a3d2-fa218773a005/ogc/features/v1/collections/CCA_Peak_River_Flows_by_Management_Catchments/items?bbox={x0},{y0},{x1},{y1}&bbox-crs=http://www.opengis.net/def/crs/EPSG/0/27700`. Values are copied into the site YAML by hand | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| Flood depth-damage curves | JRC global flood depth-damage functions (Huizinga, de Moel and Szewczyk 2017, EUR 28552 EN, doi:10.2760/16510), Europe, residential | European Commission reuse policy | "© European Union, 2017, JRC" |
| Defence unit costs | Environment Agency SC080039, *Cost estimation for fluvial defences* (2015) and *Cost estimation for temporary and demountable defences* (2015), JBA for the Environment Agency. Project page: `https://www.gov.uk/flood-and-coastal-erosion-risk-management-research-reports/long-term-costing-tool-for-flood-and-coastal-risk-management`. Fluvial PDF: `https://assets.publishing.service.gov.uk/media/6034ed2ed3bf7f264f23eb51/Cost_estimation_for_fluvial_defences.pdf`. Temporary and demountable PDF: `https://assets.publishing.service.gov.uk/media/6034ee9d8fa8f54333d24c79/Cost_estimation_for_temporary_and_demountable_defences.pdf` | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| 3D scenery heights, visual only | Environment Agency LiDAR Composite 1 m DSM, first-return and last-return, ArcGIS ImageServer `exportImage`: `https://utility.arcgis.com/usrsvcs/servers/5a412eedf4604138aeb82a0fced552ce/rest/services/LIDAR/LIDAR_Composite_1m_LZ_DSM/ImageServer/exportImage` and `https://utility.arcgis.com/usrsvcs/servers/5b0eefaf165d46699a2e844c4d074971/rest/services/LIDAR/LIDAR_Composite_1m_FZ_DSM/ImageServer/exportImage`. Fetched by `breakline site scenery` into `var/cache/scenery/<site_id>/`; written to `sitepacks/<site_id>/web/scenery.json` for trees, building heights and context hills | OGL v3 | "Contains Environment Agency information © Environment Agency and/or database right" |
| 3D scenery roads, railways and bridges, visual only | OpenStreetMap via the Overpass API: `https://overpass-api.de/api/interpreter` (fallback `https://maps.mail.ru/osm/tools/overpass/api/interpreter`); ways tagged `highway`, `railway` or `bridge`. Fetched by `breakline site scenery` into `var/cache/scenery/<site_id>/`; written to `sitepacks/<site_id>/web/scenery.json` | ODbL 1.0 | "© OpenStreetMap contributors" |

The Open Government Licence v3 text is at `https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/`.

The cost model also uplifts 2010 and 2009 unit rates to 2025 prices with the ONS Consumer Prices Index (×1.55 from 2010, ×1.60 from 2009). Source: Office for National Statistics, CPI.

OpenStreetMap is not used for buildings or properties: in Bewdley it has 349 buildings against 1,109 in OS OpenMap Local. It is used for the visual-only 3D scenery (roads, railways and bridges; see the rows above). The Multi-Coloured Manual is licensed and is not used.

## Attribution in the app

Each site manifest carries the attribution lines for the sources it uses: the Environment Agency line and the OS line for Bewdley and Ironbridge; the OpenStreetMap line only for sites with 3D scenery (Bewdley); and "Synthetic test site; no third-party data." for the `tiny` test site. The web app shows these lines in the footer of every page, taking them from the site manifest (the union across sites on the landing and evidence pages). The JRC and cost-report attributions appear here and in `SCIENCE.md`.

## How site packs are built

`uv run breakline site build <site_id>` runs the pipeline and writes `sitepacks/<site_id>/`. Raw downloads are cached in `data/raw/<site_id>/`, with a `.meta.json` file per source recording the URL, UTC time and byte count; `--refresh` re-downloads. The build is deterministic apart from the `built_utc` timestamp in the manifest: rebuilding from the same raw files gives the same arrays, files and manifest values.

The steps, in order:

1. **DEM**: fetch the 1 m DTM for the bbox, average 8 × 8 blocks to the 8 m simulation grid and 2 × 2 blocks for the 2 m render grid, fill LiDAR voids from the nearest valid cell (fail above 2% NaN).
2. **Channel**: label cells below `channel.max_z`, keep the configured channel rule (`row_window` or `largest_component`), fill holes, and lower the bed by `bed_depth_m`.
3. **Chainage**: distance along the flow axis from the gauge.
4. **Banks**: trace left and right bank lines from the channel edges, smooth and simplify them.
5. **Bank profiles**: sample the terrain at each configured setback along both banks every 25 m.
6. **Buildings**: read OS OpenMap Local footprints in the bbox, count OS Open UPRN points inside each footprint, take ground level from the 1 m DTM, add 0.20 m for floor level, and rasterise footprints onto the 8 m grid.
7. **Areas**: read the site's areas file, assign each building to the polygon containing its centroid, and record counts and bank chainages.
8. **Events**: fetch 15-minute flow and level series, convert level to stage with `level_datum_m_aod`, pick the peak, and cut the screen and full windows.
9. **Rating**: fit `stage = z0 + a·Q^b` across all events; no climate uplift is applied if the fit is poor.
10. **Outlines**: match recorded flood outlines to events by date overlap and rasterise them for validation.
11. **Defences**: keep walls, demountables, gates and embankments; take crest levels from `effective_cl`, `actual_dcl`, the configured overrides or the fallback; record build year and line IDs.
12. **Web files**: render a 2 m basemap and copy DEM, buildings, areas, banks, outlines and defences for the app.
13. **Manifest**: write grid, gauge, boundaries, rating, areas, events, limitations and attribution.

`uv run breakline site check <site_id>` validates the pack against the file contract and prints cell, channel, building, property, area, event and outline counts. Packs must be 25 MB or smaller.

## Adding a town

A site is one YAML file and one areas file. Nothing else in the code changes: the API and web app discover every `sitepacks/*/manifest.json`.

1. **Pick the bbox and settings** in EPSG:27700. The bbox must contain the river reach and the town, with the river entering and leaving through single edges where possible. Choose `flow_axis` (`NS` or `WE`), the OS 100 km tile (`SO`, `SJ`, ...), and the gauge: station reference, the two 15-minute measure IDs (flow and level) from the Hydrology API, and `level_datum_m_aod` from the EA flood-monitoring stage datum for that station (`https://environment.data.gov.uk/flood-monitoring/id/stations/{station_id}`, field `stageScale.datum`).
2. **Write `breakline/sites/config/<site_id>.yaml`** with every key shown in `breakline/sites/config/bewdley.yaml` or `ironbridge.yaml`. `site_id` must match the file name. Set the channel thresholds and slope from the LiDAR water surface, the event windows, the climate allowances for the management catchment, and the limitations. `site build` validates the file and rejects unknown keys.
3. **Write `breakline/sites/config/<site_id>_areas.geojson`**: a GeoJSON `FeatureCollection` of EPSG:27700 polygons, each with `properties.id` and `properties.name` (for example "Severnside North"). Each building is assigned to the area containing its centroid. Without this file the site builds with no named areas.
4. **Build and check**:

   ```sh
   uv sync
   uv run breakline site build <site_id>
   uv run breakline site check <site_id>
   ```

   The first build downloads the OS Open UPRN file (about 620 MB) and the other raw data; later builds reuse the cache. The build prints channel fraction, gauge location, NaN fills, rating fit and warnings.
5. **Review the build log and the manifest limitations.** Check the rating RMSE (above 0.15 m warns, above 0.4 m disables uplift), the channel fraction (warned outside 3–15%), and whether a recorded outline matched each validation event. A site with no matched outline is unvalidated and is labelled so in the UI. Commit `sitepacks/<site_id>/` and the two config files.

Bewdley has one deliberate assumption that is not an EA record: defence asset 164677 has its crest raised from the registered 22.30 m to 23.30 m AOD so the 2007 Severnside wall is not overtopped at the November 2000 stage. The assumption is recorded in the site YAML and manifest limitations. A new site should only add overrides like this with the same explanation.

## Data caveats

- Property counts are OS Open UPRN points inside building footprints. They include some non-dwellings; OS data has no residential flag. The EA counts addressable properties the same way.
- LiDAR is the Environment Agency composite (post-2006). It contains permanent walls but not demountable defences.
- Floor level is ground plus 0.20 m, following EA NaFRA 2024 guidance that floors are often about 20 cm above outside ground.
- Existing defence crests are taken from the EA records where present; missing crests use the site's configured fallback, which is an assumption.
- Recorded flood outlines are used for validation only, not as simulation input.
