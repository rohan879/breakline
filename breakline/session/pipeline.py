"""Compile, simulate and score schemes against a shared no-defence run."""

from collections.abc import Iterator

from breakline.contracts import (
    Brief,
    Event,
    FrameHeader,
    RunRecord,
    Scheme,
    SchemeOrigin,
    WindowName,
)
from breakline.engine import batch, frames
from breakline.engine.solver import ParamOverrides, RunOutput, simulate
from breakline.impacts.metrics import (
    BaselineState,
    baseline_state,
    evaluate,
    flooded_building_ids,
)
from breakline.schemes.compiler import CompiledScheme, compile_scheme
from breakline.sites.sitepack import SitePack


def _complete(
    site: SitePack,
    brief: Brief,
    compiled: CompiledScheme,
    record: RunRecord,
    out: RunOutput,
    base: BaselineState,
) -> tuple[RunRecord, bytes]:
    metrics, diagnostics = evaluate(site, brief, compiled, out, base)
    grid = site.manifest.grid
    header = FrameHeader(
        rows=grid.rows,
        cols=grid.cols,
        dx=grid.dx,
        x0=grid.x0,
        y_top=grid.y_top,
        n_frames=len(out.frames),
        frame_times_s=out.frame_times_s,
    )
    record.simulated = True
    record.metrics = metrics
    record.diagnostics = [*record.diagnostics, *diagnostics]
    record.sim_wall_s = out.wall_s
    record.flooded_buildings = flooded_building_ids(site, out.max_depth)
    return record, frames.encode(out, compiled.footprint, header)


def evaluate_schemes(
    site: SitePack,
    brief: Brief,
    event: Event,
    window: WindowName,
    schemes: list[Scheme],
    base: BaselineState,
    *,
    run_ids: list[str],
    uplift_pct: float = 0.0,
    overrides: ParamOverrides | None = None,
) -> Iterator[tuple[RunRecord, bytes | None]]:
    """Yield compile rejections before simulation, then simulated runs as they finish."""
    if len(schemes) != len(run_ids):
        raise ValueError("run_ids must contain one entry per scheme")
    pending: list[tuple[CompiledScheme, RunRecord]] = []
    for scheme, run_id in zip(schemes, run_ids, strict=True):
        compiled = compile_scheme(site, scheme)
        record = RunRecord(
            run_id=run_id,
            scheme=scheme,
            event_id=event.event_id,
            window=window,
            climate_uplift_pct=uplift_pct,
            simulated=False,
            metrics=None,
            element_stats=compiled.stats,
            diagnostics=compiled.diagnostics,
        )
        if compiled.feasible:
            pending.append((compiled, record))
        else:
            yield record, None
    if pending:
        completed = batch.simulate_batch_as_completed(
            site,
            event,
            window,
            [compiled.dem for compiled, _ in pending],
            uplift_pct=uplift_pct,
            overrides=overrides,
        )
        for index, out in completed:
            compiled, record = pending[index]
            yield _complete(site, brief, compiled, record, out, base)


def run_baseline(
    site: SitePack,
    event: Event,
    window: WindowName,
    uplift_pct: float,
    overrides: ParamOverrides | None = None,
) -> tuple[RunRecord, bytes, BaselineState]:
    """Simulate no defences and evaluate the result relative to itself."""
    scheme = Scheme(
        scheme_id="b-nothing", label="Do nothing", origin=SchemeOrigin(kind="baseline")
    )
    compiled = compile_scheme(site, scheme)
    out = simulate(site, event, window, uplift_pct=uplift_pct, overrides=overrides)
    base = baseline_state(site, out)
    # The empty scheme costs nothing; a positive denominator keeps score defined.
    brief = Brief(site_id=site.manifest.site_id, event_id=event.event_id, budget_gbp=1)
    record = RunRecord(
        run_id=scheme.scheme_id,
        scheme=scheme,
        event_id=event.event_id,
        window=window,
        climate_uplift_pct=uplift_pct,
        simulated=False,
        metrics=None,
        element_stats=compiled.stats,
        diagnostics=compiled.diagnostics,
    )
    record, data = _complete(site, brief, compiled, record, out, base)
    return record, data, base
