"""Site build pipeline (SITES §4, P1-B1)."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
from shapely.geometry import mapping, shape

from breakline.contracts import (
    BankInfo,
    ClimateAllowance,
    EdgeBoundary,
    GaugeInfo,
    GridSpec,
)
from breakline.sites.build.areas import build_areas
from breakline.sites.build.bank_profiles import PROFILE_STEP_M, build_bank_profiles
from breakline.sites.build.banks import trace_banks
from breakline.sites.build.buildings import build_buildings
from breakline.sites.build.chan_dist import chan_dist as compute_chan_dist
from breakline.sites.build.channel import channel_fraction_warning, extract_channel
from breakline.sites.build.defences import ATTRIBUTION as EA_ATTRIBUTION
from breakline.sites.build.defences import build_defences_file
from breakline.sites.build.dem import build_dem
from breakline.sites.build.events import build_event, collect_q_stage_pairs, resolve_gauge_xy
from breakline.sites.build.manifest import build_manifest, compute_boundaries, write_manifest
from breakline.sites.build.outlines import build_outlines, validation_event_ids
from breakline.sites.build.rating import fit_rating, rating_warnings
from breakline.sites.build.scenery import OSM_ATTRIBUTION
from breakline.sites.build.web import write_web
from breakline.sites.config_model import CONFIG_DIR, SiteConfig, load_config
from breakline.sites.sources import RAW_ROOT, fetch_all

SITEPACKS_ROOT = Path(__file__).resolve().parents[3] / "sitepacks"
OS_ATTRIBUTION = "Contains OS data © Crown copyright and database right 2026"


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def _write_npz(path: Path, **arrays: np.ndarray) -> None:
    """Write an uncompressed .npz with fixed timestamps (byte-identical rebuilds)."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, array in arrays.items():
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            buffer = io.BytesIO()
            np.lib.format.write_array(
                buffer, np.ascontiguousarray(array), allow_pickle=False
            )
            archive.writestr(info, buffer.getvalue())


def _grid(cfg: SiteConfig) -> tuple[GridSpec, GridSpec]:
    x0, y0, x1, y1 = cfg.bbox
    rows = int(round((y1 - y0) / cfg.dx))
    cols = int(round((x1 - x0) / cfg.dx))
    factor = int(round(cfg.dx / cfg.render_dx))
    grid = GridSpec(rows=rows, cols=cols, dx=cfg.dx, x0=x0, y_top=y1)
    render = GridSpec(
        rows=rows * factor,
        cols=cols * factor,
        dx=cfg.render_dx,
        x0=x0,
        y_top=y1,
    )
    return grid, render


def _edge_cells(channel: np.ndarray, edge: str) -> np.ndarray:
    if edge == "N":
        return channel[0, :]
    if edge == "S":
        return channel[-1, :]
    if edge == "W":
        return channel[:, 0]
    if edge == "E":
        return channel[:, -1]
    raise ValueError(f"unknown edge: {edge}")


def _read_area_polygons(path: Path) -> list[tuple[str, object]]:
    if not path.is_file():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    return [
        (feature["properties"]["id"], shape(feature["geometry"]))
        for feature in document.get("features", [])
    ]


def site_boundaries(cfg: SiteConfig, channel: np.ndarray) -> list[EdgeBoundary]:
    """Edge boundaries for a site config (SITES §4.13; free edges use initial_slope, §6)."""
    return compute_boundaries(
        channel,
        flow_axis=cfg.flow_axis,
        inflow_edge=cfg.boundaries.inflow_edge,
        outflow_edge=cfg.boundaries.outflow_edge,
        outflow_kind=cfg.boundaries.outflow_kind,
        outflow_pad_cells=cfg.boundaries.outflow_pad_cells,
        free_slope=cfg.initial_slope,
    )


def build(
    site_id: str, *, out_dir: Path | None = None, refresh: bool = False
) -> Path:
    """Fetch cached raw data and build ``sitepacks/<site_id>/`` (SITES §4)."""
    if site_id == "tiny":
        from breakline.sites.build.tiny import build_tiny

        return build_tiny(out_dir)
    cfg = load_config(site_id)
    if cfg.site_id != site_id:
        raise ValueError(f"config site_id {cfg.site_id!r} does not match {site_id!r}")
    if out_dir is None:
        out_dir = SITEPACKS_ROOT / site_id
    out_dir = Path(out_dir)

    raw_dir = RAW_ROOT / site_id
    fetch_all(cfg, raw_dir, refresh=refresh)

    grid, render_grid = _grid(cfg)

    # 1. DEM
    dem_result = build_dem(raw_dir / "lidar.tif", cfg)
    print(f"dem: filled {dem_result.nan_count} NaN cells")

    # 2. Channel
    channel = extract_channel(
        dem_result.dem,
        dx=cfg.dx,
        max_z=cfg.channel.max_z,
        keep=cfg.channel.keep,
        row_window_m=cfg.channel.row_window_m,
        flow_axis=cfg.flow_axis,
    )
    print(
        f"channel: {int(channel.sum())} cells ({100.0 * channel.mean():.1f}% of grid)"
    )
    warning = channel_fraction_warning(channel)
    if warning:
        print(f"warning: {warning}")
    dem = dem_result.dem.copy()
    dem[channel] = dem[channel] - cfg.channel.bed_depth_m

    # 3. chan_dist
    gauge_xy = resolve_gauge_xy(cfg, raw_dir, channel, refresh=refresh)
    dist = compute_chan_dist(channel, grid, gauge_xy, cfg.flow_axis)
    print(f"gauge: {gauge_xy}")

    # 4. Banks
    bank_lines = trace_banks(channel, grid, cfg.flow_axis)
    bank_infos = [
        BankInfo(bank=bank, length_m=round(bank_lines[bank].length, 3))
        for bank in ("left", "right")
    ]

    # 5. Bank profiles (SITES §4.5: sample the pre-bed-lowering DEM — the
    # setback-0 stencil on the bank face includes a channel cell)
    profiles = build_bank_profiles(
        dem_result.dem, channel, grid, bank_lines, cfg.setbacks_m, step_m=PROFILE_STEP_M
    )

    # 6. Buildings
    areas_path = CONFIG_DIR / f"{site_id}_areas.geojson"
    area_polygons = _read_area_polygons(areas_path)
    building_result = build_buildings(
        oml_zip=raw_dir / f"openmap_local_{cfg.os_tile}.zip",
        tile=cfg.os_tile,
        bbox=cfg.bbox,
        uprn_csv=raw_dir / "uprn.csv",
        dtm=dem_result.dtm,
        dtm_transform=dem_result.dtm_transform,
        grid=grid,
        channel=channel,
        areas=area_polygons,
    )
    building_features = building_result.features
    property_count = sum(int(f["properties"]["units"]) for f in building_features)
    print(f"buildings: {len(building_features)}, properties: {property_count}")

    # 7. Areas
    areas_geojson, area_infos = build_areas(
        areas_path,
        buildings=[f["properties"] for f in building_features],
        banks=bank_lines,
    )

    # 8. Events
    outflow_mask = _edge_cells(channel, cfg.boundaries.outflow_edge)
    edge = cfg.boundaries.outflow_edge
    if edge == "N":
        outflow_values = dist[0, outflow_mask]
    elif edge == "S":
        outflow_values = dist[-1, outflow_mask]
    elif edge == "W":
        outflow_values = dist[outflow_mask, 0]
    else:
        outflow_values = dist[outflow_mask, -1]
    outflow_dist = float(np.nanmean(outflow_values))
    events = {}
    for event_id in cfg.events:
        event, suspect = build_event(
            cfg, raw_dir, event_id, outflow_dist=outflow_dist
        )
        events[event_id] = event
        if suspect:
            print(f"event {event_id}: kept {suspect} level/flow readings of quality Suspect")

    # 9. Rating
    curve, rmse = fit_rating(collect_q_stage_pairs(cfg, raw_dir))
    rating_warning, rating_is_null = rating_warnings(rmse)
    rating = None if rating_is_null else curve
    print(f"rating: z0={curve.z0:.2f} a={curve.a:.4f} b={curve.b:.4f} rmse={rmse:.4f} m")
    if rating_warning:
        print(f"warning: {rating_warning}")

    # 10. Outlines
    outline_rasters, web_outlines, has_outline = build_outlines(
        raw_dir / "outlines.json", cfg.events, grid
    )
    for event_id in events:
        events[event_id] = events[event_id].model_copy(
            update={"has_outline": event_id in has_outline}
        )
    validation_events = validation_event_ids(cfg.events, has_outline)
    for event_id, raster in outline_rasters.items():
        print(f"outline {event_id}: {int(raster.sum())} cells")

    # 11. Defences
    defences_ea = build_defences_file(
        raw_dir / "defences.json",
        fallback_m=cfg.ea_crest_fallback_m_aod,
        overrides=cfg.ea_crest_overrides,
        line_ids=cfg.ea_line_ids,
    )
    print(f"defences: {len(defences_ea['features'])} assets")

    # 12-13. Write pack
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    alignments = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "bank": bank,
                    "length_m": round(bank_lines[bank].length, 3),
                },
                "geometry": mapping(bank_lines[bank]),
            }
            for bank in ("left", "right")
        ],
    }
    buildings_geojson = {"type": "FeatureCollection", "features": building_features}
    boundaries = site_boundaries(cfg, channel)
    manifest = build_manifest(
        site_id=cfg.site_id,
        name=cfg.name,
        river=cfg.river,
        grid=grid,
        render_grid=render_grid,
        boundaries=boundaries,
        manning_n=cfg.manning_n,
        bed_depth_m=cfg.channel.bed_depth_m,
        initial_slope=cfg.initial_slope,
        active_max_z=cfg.active_max_z,
        max_depth_m=cfg.max_depth_m,
        dt_s=cfg.dt_s,
        rating=rating,
        gauge=GaugeInfo(
            station_id=cfg.gauge.station_id,
            name=cfg.gauge.name,
            xy=gauge_xy,
            level_datum_m_aod=cfg.gauge.level_datum_m_aod,
        ),
        climate_allowances=[
            ClimateAllowance(label=item.label, uplift_pct=item.uplift_pct)
            for item in cfg.climate_allowances
        ],
        banks=bank_infos,
        setbacks_m=list(cfg.setbacks_m),
        areas=area_infos,
        events=list(cfg.events),
        validation_events=validation_events,
        default_event=cfg.default_event,
        building_count=len(building_features),
        property_count=property_count,
        attribution=[
            EA_ATTRIBUTION,
            OS_ATTRIBUTION,
            *([OSM_ATTRIBUTION] if (out_dir / "web" / "scenery.json").exists() else []),
        ],
        limitations=list(cfg.limitations),
    )

    write_manifest(out_dir, manifest)
    np.save(out_dir / "dem.npy", dem.astype(np.float32))
    np.save(out_dir / "channel.npy", channel.astype(bool))
    np.save(out_dir / "chan_dist.npy", dist.astype(np.float32))
    _write_npz(
        out_dir / "building_cells.npz",
        building=building_result.building_ids.astype(np.int32),
        cell=building_result.cell_ids.astype(np.int32),
    )
    _write_json(out_dir / "buildings.geojson", buildings_geojson)
    _write_json(out_dir / "areas.geojson", areas_geojson)
    _write_json(out_dir / "alignments.geojson", alignments)
    _write_json(out_dir / "bank_profiles.json", profiles.model_dump(mode="json"))
    _write_json(out_dir / "defences_ea.geojson", defences_ea)
    for event_id, event in events.items():
        _write_json(
            out_dir / "events" / f"{event_id}.json", event.model_dump(mode="json")
        )
    if outline_rasters:
        (out_dir / "outlines").mkdir()
        for event_id, raster in outline_rasters.items():
            np.save(out_dir / "outlines" / f"{event_id}.npy", raster.astype(bool))

    write_web(
        out_dir / "web",
        grid=grid,
        render_grid=render_grid,
        dem=dem,
        render_dem=dem_result.render_dem,
        channel=channel,
        buildings=building_features,
        building_cells=(building_result.building_ids, building_result.cell_ids),
        alignments=alignments,
        areas=areas_geojson,
        defences_ea=defences_ea,
        outlines=web_outlines,
    )
    return out_dir
