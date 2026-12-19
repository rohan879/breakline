import numpy as np
import pytest

from breakline.contracts import Brief, PolylineElement, Scheme, SchemeOrigin
from breakline.engine.frames import decode
from breakline.engine.solver import ParamOverrides, RunOutput
from breakline.impacts.metrics import flooded_building_ids
from breakline.session import pipeline
from breakline.sites.sitepack import load


def test_flooded_buildings_use_full_precision_not_quantised_frames(monkeypatch):
    # Tiny building 0 (floor 18.882) over cell 699 (z 18.5888): 0.2922 m gives
    # wse 18.881 (dry), but the BLF max layer rounds it to 0.30 m (wse 18.889).
    site = load("tiny")
    h = np.zeros_like(site.dem)
    h.ravel()[699] = 0.2922
    out = RunOutput(h, h[None], [0.0], np.zeros(1), 0.0, 0.0, False, 0.1)
    monkeypatch.setattr(pipeline, "simulate", lambda *args, **kwargs: out)

    record, data, _base = pipeline.run_baseline(
        site, site.events["synth"], "screen", 0.0
    )

    assert record.flooded_buildings == []
    _header, _depths, maximum, _footprint = decode(data)
    quantised = maximum.astype(np.float64) * 0.05
    assert flooded_building_ids(site, quantised) == [0]


def test_infeasible_yields_before_batch_and_results_follow_completion(monkeypatch):
    site = load("tiny")
    event = site.events["synth"]
    brief = Brief(site_id="tiny", event_id="synth", budget_gbp=2e6)
    origin = SchemeOrigin(kind="reference")
    schemes = [
        Scheme(scheme_id="first", label="First", origin=origin),
        Scheme(
            scheme_id="outside",
            label="Outside",
            origin=origin,
            polyline_elements=[
                PolylineElement(
                    kind="wall",
                    coords=[(-8, 140), (40, 140)],
                    crest_m_aod=19,
                    source="baseline",
                )
            ],
        ),
        Scheme(scheme_id="last", label="Last", origin=origin),
    ]
    opts = ParamOverrides(inflow_scale=0.95)
    zero = np.zeros_like(site.dem)

    def output(depth, wall_s):
        frame = np.full_like(zero, depth)
        return RunOutput(
            frame, frame[None], [0.0], np.zeros(1), 0.0, 0.0, False, wall_s
        )

    consumed = []

    def completed(actual_site, actual_event, window, dems, *, uplift_pct, overrides):
        assert actual_site is site and actual_event is event
        assert window == "screen" and uplift_pct == 20 and overrides is opts
        assert len(dems) == 2
        consumed.append(1)
        yield 1, output(0.5, 0.2)
        consumed.append(0)
        yield 0, output(0.0, 0.4)

    monkeypatch.setattr(pipeline.batch, "simulate_batch_as_completed", completed)
    base = pipeline.baseline_state(site, output(0.0, 0.1))
    runs = pipeline.evaluate_schemes(
        site,
        brief,
        event,
        "screen",
        schemes,
        base,
        run_ids=["r-1", "r-2", "r-3"],
        uplift_pct=20,
        overrides=opts,
    )
    failed, data = next(runs)
    assert consumed == []
    assert failed.run_id == "r-2" and failed.scheme == schemes[1]
    assert not failed.simulated and failed.metrics is None and data is None
    assert failed.frames_file is None and failed.sim_wall_s is None
    assert any(d.code == "outside_domain" for d in failed.diagnostics)

    fast, data = next(runs)
    assert consumed == [1]
    assert fast.run_id == "r-3" and fast.scheme == schemes[2]
    assert fast.simulated and fast.sim_wall_s == 0.2 and fast.climate_uplift_pct == 20
    assert fast.metrics is not None and fast.metrics.cost_gbp == 0.0
    # Logged per-building status agrees with the logged count (IMPACTS §2).
    assert failed.flooded_buildings is None
    assert fast.flooded_buildings == sorted(fast.flooded_buildings)
    assert fast.flooded_buildings, "0.5 m everywhere floods some tiny buildings"
    units = [site.buildings[i]["units"] for i in fast.flooded_buildings]
    assert sum(units) == fast.metrics.properties_flooded
    header, depths, maximum, footprint = decode(data)
    assert (header.rows, header.cols, header.dx, header.n_frames) == (40, 60, 8, 1)
    assert header.frame_times_s == [0.0]
    assert np.all(depths == 10) and np.all(maximum == 10) and not footprint.any()
    slow, _ = next(runs)
    assert slow.run_id == "r-1" and slow.sim_wall_s == 0.4
    assert consumed == [1, 0]
    with pytest.raises(StopIteration):
        next(runs)

    (rejected,) = pipeline.evaluate_schemes(
        site,
        brief,
        event,
        "screen",
        [schemes[1]],
        base,
        run_ids=["rejected"],
    )
    assert rejected[0].run_id == "rejected" and rejected[1] is None
    with pytest.raises(ValueError, match="run_ids"):
        list(
            pipeline.evaluate_schemes(
                site, brief, event, "screen", schemes, base, run_ids=[]
            )
        )
