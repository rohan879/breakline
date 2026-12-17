import numpy as np
import pytest

from breakline.contracts import Brief, PolylineElement, Scheme, SchemeOrigin
from breakline.engine.frames import decode
from breakline.engine.solver import ParamOverrides, RunOutput
from breakline.session import pipeline
from breakline.sites.sitepack import load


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
