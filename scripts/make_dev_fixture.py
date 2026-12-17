#!/usr/bin/env python3
"""Generate an offline tiny-site replay with the real session pipeline."""

from datetime import UTC, datetime
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from breakline.contracts import (
    ArmConfig,
    Brief,
    PolylineElement,
    ProposalsReceived,
    RoundCompleted,
    RoundStarted,
    RunCompleted,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionCompleted,
    SessionInfo,
    SessionStarted,
    SessionTotals,
    VerificationStarted,
)
from breakline.impacts.score import rank_key
from breakline.session.pipeline import evaluate_schemes, run_baseline
from breakline.session.store import SessionWriter
from breakline.sites.sitepack import load

ROOT = Path(__file__).resolve().parents[1]
BRIEF_PATH = ROOT / "bench" / "briefs" / "dev_tiny.json"
FIXTURE_ROOT = ROOT / "tests" / "fixtures" / "sessions"
SESSION_ID = "tiny-fixture"
# The writer always replaces these placeholders with its own event clock.
_STAMP = {"seq": 0, "t": 0.0}


def _reference_schemes() -> list[Scheme]:
    candidates = [
        ("east-wall", "East wall", "wall", [(284, 232), (284, 200)]),
        ("east-embankment", "East embankment", "embankment", [(284, 200), (284, 120)]),
        ("west-wall", "West wall", "wall", [(196, 232), (196, 200)]),
        ("outside-wall", "Out-of-domain wall", "wall", [(-8, 140), (40, 140)]),
    ]
    return [
        Scheme(
            scheme_id=scheme_id,
            label=label,
            origin=SchemeOrigin(kind="reference"),
            polyline_elements=[
                PolylineElement(
                    kind=kind, coords=coords, crest_m_aod=19, source="baseline"
                )
            ],
        )
        for scheme_id, label, kind, coords in candidates
    ]


def make_fixture(root: Path) -> Path:
    brief = Brief.model_validate_json(BRIEF_PATH.read_bytes())
    site = load(brief.site_id)
    event = site.events[brief.event_id]
    uplift = brief.climate_uplift_pct
    schemes = _reference_schemes()
    info = SessionInfo(
        session_id=SESSION_ID,
        title="Tiny development fixture",
        created_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        site_id=brief.site_id,
        brief=brief,
        arm=ArmConfig(
            arm_id="fixture",
            provider="none",
            feedback=False,
            escalation=False,
            max_session_usd=0,
            rounds=1,
            strategists=1,
            schemes_per_call=len(schemes),
            verify_top=1,
        ),
        status="running",
    )
    writer = SessionWriter(root, info)
    records: list[RunRecord] = []

    def complete(record: RunRecord, data: bytes | None, round_: int | None = None):
        if data is not None:
            record = record.model_copy(
                update={"frames_file": writer.write_frames(record.run_id, data)}
            )
        records.append(record)
        writer.emit(RunCompleted(**_STAMP, round=round_, record=record))

    writer.emit(SessionStarted(**_STAMP, session=info))
    record, data, base = run_baseline(site, event, "screen", uplift)
    complete(record, data)
    writer.emit(RoundStarted(**_STAMP, round=1))
    writer.emit(
        ProposalsReceived(
            **_STAMP, round=1, strategist="fixture", call=None, schemes=schemes
        )
    )
    for record, data in evaluate_schemes(
        site,
        brief,
        event,
        "screen",
        schemes,
        base,
        run_ids=[scheme.scheme_id for scheme in schemes],
        uplift_pct=uplift,
    ):
        complete(record, data, round_=1)
    candidates = records[1:]
    best = max(
        (r for r in candidates if r.metrics is not None and r.metrics.feasible),
        key=lambda r: (rank_key(r), r.run_id),
    )
    writer.emit(
        RoundCompleted(
            **_STAMP,
            round=1,
            best_run_id=best.run_id,
            best_score=best.metrics.score,
            round_llm_s=0,
            round_sim_s=sum(r.sim_wall_s or 0 for r in candidates),
        )
    )
    verify_id = f"v-{best.run_id}"
    writer.emit(VerificationStarted(**_STAMP, run_ids=["v-b-nothing", verify_id]))
    record, data, base = run_baseline(site, event, "full", uplift)
    complete(record.model_copy(update={"run_id": "v-b-nothing"}), data)
    for record, data in evaluate_schemes(
        site,
        brief,
        event,
        "full",
        [best.scheme],
        base,
        run_ids=[verify_id],
        uplift_pct=uplift,
    ):
        complete(record, data)
    writer.emit(
        SessionCompleted(
            **_STAMP,
            shortlist=[verify_id],
            totals=SessionTotals(
                runs=len(records),
                rounds=1,
                llm_calls=0,
                llm_s=0,
                sim_s=sum(r.sim_wall_s or 0 for r in records),
                tokens_in=0,
                tokens_out=0,
                cost_usd={},
            ),
        )
    )
    writer.set_status("completed")
    return root / SESSION_ID


def main() -> None:
    target = FIXTURE_ROOT / SESSION_ID
    # Do not publish a partial replay if simulation or frame encoding fails.
    with TemporaryDirectory() as scratch:
        copytree(make_fixture(Path(scratch)), target, dirs_exist_ok=True)
    print(f"Wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
