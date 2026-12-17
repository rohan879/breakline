"""Run historical events and write validation metrics and overlays."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from breakline.contracts import WindowName
from breakline.engine.solver import EngineError, simulate
from breakline.sites.sitepack import SITEPACKS_ROOT, SitePack
from breakline.validation.csi import WET_DEPTH_M, outline_metrics, sloping_plane_wet

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "bench" / "results"
EVIDENCE_DIR = REPO_ROOT / "web" / "public" / "evidence"


def _gauge_peak_error_m(
    site: SitePack, event_id: str, max_depth: np.ndarray
) -> float | None:
    grid = site.manifest.grid
    x, y = site.manifest.gauge.xy
    row = int((grid.y_top - y) // grid.dx)
    col = int((x - grid.x0) // grid.dx)
    if not (0 <= row < grid.rows and 0 <= col < grid.cols):
        return None
    simulated_peak = float(max_depth[row, col] + site.dem[row, col])
    observed_peak = max(site.events[event_id].series.stage_ref_m)
    return simulated_peak - observed_peak


def _write_overlay(
    site: SitePack, event_id: str, max_depth: np.ndarray, path: Path
) -> None:
    outline = site.outlines[event_id]
    land = ~site.channel
    simulated = (max_depth >= WET_DEPTH_M) & land
    observed = outline.astype(bool) & land
    pixels = np.zeros((*simulated.shape, 4), dtype=np.uint8)
    pixels[observed & ~simulated] = (59, 130, 246, 170)  # missed outline: blue
    pixels[simulated & ~observed] = (239, 68, 68, 150)  # false alarm: red
    pixels[simulated & observed] = (34, 197, 94, 150)  # hit: green

    basemap_path = SITEPACKS_ROOT / site.manifest.site_id / "web" / "basemap.png"
    with Image.open(basemap_path) as source:
        basemap = source.convert("RGBA")
    overlay = Image.fromarray(pixels, mode="RGBA").resize(
        basemap.size, Image.Resampling.NEAREST
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(basemap, overlay).convert("RGB").save(path)


def validate_site(
    site: SitePack,
    window: WindowName,
    *,
    results_dir: Path = RESULTS_DIR,
    evidence_dir: Path = EVIDENCE_DIR,
) -> dict:
    """Validate every outlined event for one window, preserving other windows."""
    events = []
    for event_id in site.manifest.validation_events:
        event = site.events[event_id]
        output = simulate(site, event, window, n_frames=0)
        if output.unstable:
            raise EngineError(f"unstable validation run for {event_id} ({window})")
        metrics = outline_metrics(
            output.max_depth, site.outlines[event_id], site.channel
        )
        plane = sloping_plane_wet(site, event)
        plane_csi = outline_metrics(
            plane.astype(np.float32), site.outlines[event_id], site.channel
        )["csi"]
        overlay_name = f"validation_{site.manifest.site_id}_{event_id}.png"
        _write_overlay(site, event_id, output.max_depth, evidence_dir / overlay_name)
        events.append(
            {
                "event_id": event_id,
                **metrics,
                "gauge_peak_error_m": _gauge_peak_error_m(
                    site, event_id, output.max_depth
                ),
                "mass_error_pct": float(output.mass_error_pct),
                "plane_csi": plane_csi,
                "overlay_png": f"evidence/{overlay_name}",
            }
        )

    results_dir.mkdir(parents=True, exist_ok=True)
    result_path = results_dir / f"validation_{site.manifest.site_id}.json"
    if result_path.exists():
        report = json.loads(result_path.read_text(encoding="utf-8"))
        if report.get("site_id") != site.manifest.site_id:
            raise ValueError(
                f"validation result belongs to another site: {result_path}"
            )
    else:
        report = {
            "site_id": site.manifest.site_id,
            "primary_event": (
                site.manifest.validation_events[0]
                if site.manifest.validation_events
                else None
            ),
            "windows": {},
        }
    report["windows"][window] = {"events": events}
    result_path.write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return report
