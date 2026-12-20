"""Shared session writer for the baseline arms (IMPACTS §6, AI §5)."""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from breakline.contracts import (
    ArmConfig,
    Brief,
    Event,
    ProposalsReceived,
    RoundCompleted,
    RoundStarted,
    RunCompleted,
    RunRecord,
    Scheme,
    SessionCompleted,
    SessionInfo,
    SessionStarted,
    SessionTotals,
    VerificationStarted,
)
from breakline.impacts.metrics import BaselineState
from breakline.impacts.score import rank_key
from breakline.session.pipeline import evaluate_schemes, run_baseline
from breakline.session.store import SessionWriter
from breakline.sites.sitepack import SitePack

SCHEMES_PER_ROUND = 16
# The writer always replaces these placeholders with its own event clock.
_STAMP = {"seq": 0, "t": 0.0}


def scheme_key(scheme: Scheme) -> str:
    """Canonical key of a scheme's elements (AI §4 deduplication)."""
    entries = [
        ["element", el.model_dump(mode="json")]
        for el in (*scheme.bank_elements, *scheme.polyline_elements)
    ]
    entries += [
        ["template", {"template_id": el.template_id, "crest_raise_m": el.crest_raise_m}]
        for el in scheme.template_elements
    ]
    return json.dumps(sorted(json.dumps(entry, sort_keys=True) for entry in entries))


def baseline_arm(
    arm_id: str,
    *,
    rounds: int,
    schemes_per_call: int,
    verify_top: int,
    strategists: int = 1,
    seed: int = 0,
) -> ArmConfig:
    """Fully resolved ArmConfig for a baseline arm (CONTRACTS §6a)."""
    return ArmConfig(
        arm_id=arm_id,
        provider="none",
        proposer_model=None,
        feedback=False,
        escalation=False,
        max_session_usd=0,
        rounds=rounds,
        strategists=strategists,
        schemes_per_call=schemes_per_call,
        verify_top=verify_top,
        seed=seed,
    )


def _ranked(records: list[RunRecord]) -> list[RunRecord]:
    """Records ordered by descending rank_key, ties broken by run_id ascending."""
    ordered = sorted(records, key=lambda record: record.run_id)
    ordered.sort(key=rank_key, reverse=True)
    return ordered


class BaselineSession:
    """Writes a baseline arm as a normal session directory."""

    def __init__(
        self,
        root: Path,
        brief: Brief,
        arm: ArmConfig,
        title: str,
        site: SitePack,
        event: Event,
        *,
        info: SessionInfo | None = None,
    ):
        self._site = site
        self._event = event
        self._brief = brief
        self._uplift = brief.climate_uplift_pct
        self._arm = arm
        if info is None:
            created = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
            session_id = (
                f"{brief.site_id}-{arm.arm_id}-{created}-{secrets.token_hex(2)}"
            )
            info = SessionInfo(
                session_id=session_id,
                created_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                site_id=brief.site_id,
                brief=brief,
                arm=arm,
                status="running",
                title=title,
            )
        self._info = info
        self.writer = SessionWriter(root, info)
        self.path = root / info.session_id
        self._records: list[RunRecord] = []
        self._round_records: list[RunRecord] = []
        self._rounds = 0
        self.screen_base: BaselineState | None = None
        self.screen_record: RunRecord | None = None

    @property
    def screen_scheme(self) -> Scheme | None:
        return None if self.screen_record is None else self.screen_record.scheme

    def complete(
        self, record: RunRecord, data: bytes | None, round_: int | None
    ) -> RunRecord:
        if data is not None:
            record = record.model_copy(
                update={"frames_file": self.writer.write_frames(record.run_id, data)}
            )
        self._records.append(record)
        self.writer.emit(RunCompleted(**_STAMP, round=round_, record=record))
        return record

    def start(self) -> None:
        """Emit session.started and the screen-window b-nothing baseline."""
        self.writer.emit(SessionStarted(**_STAMP, session=self._info))
        self.screen_nothing()

    def screen_nothing(self) -> None:
        """Compute the initial baseline after the session has been announced."""
        record, data, base = run_baseline(
            self._site, self._event, "screen", self._uplift
        )
        self.screen_base = base
        self.screen_record = self.complete(record, data, None)

    def begin_round(self, round_: int) -> None:
        self._rounds = max(self._rounds, round_)
        self.writer.emit(RoundStarted(**_STAMP, round=round_))

    def propose(
        self,
        round_: int,
        schemes: list[Scheme],
        *,
        parse_errors: list[str] | None = None,
    ) -> None:
        self.writer.emit(
            ProposalsReceived(
                **_STAMP,
                round=round_,
                strategist=self._arm.arm_id,
                call=None,
                schemes=schemes,
                parse_errors=parse_errors or [],
            )
        )

    def evaluate(
        self, round_: int, schemes: list[Scheme], run_ids: list[str]
    ) -> Iterator[RunRecord]:
        """Evaluate screen-window schemes, yielding records as they complete."""
        assert self.screen_base is not None
        for record, data in evaluate_schemes(
            self._site,
            self._brief,
            self._event,
            "screen",
            schemes,
            self.screen_base,
            run_ids=run_ids,
            uplift_pct=self._uplift,
        ):
            record = self.complete(record, data, round_)
            self._round_records.append(record)
            yield record

    def run_schemes(
        self, round_: int, schemes: list[Scheme], run_ids: list[str]
    ) -> list[RunRecord]:
        return list(self.evaluate(round_, schemes, run_ids))

    def end_round(self, round_: int, records: list[RunRecord]) -> None:
        """Emit round.completed with the best feasible screen run so far."""
        best = next(
            (
                record
                for record in _ranked(self._round_records)
                if record.simulated
                and record.metrics is not None
                and record.metrics.feasible
            ),
            None,
        )
        self.writer.emit(
            RoundCompleted(
                **_STAMP,
                round=round_,
                best_run_id=best.run_id if best else None,
                best_score=best.metrics.score if best else None,
                round_llm_s=0.0,
                round_sim_s=sum(record.sim_wall_s or 0.0 for record in records),
            )
        )

    def verify(self, candidates: list[RunRecord], verify_top: int) -> list[str]:
        """Run the verification stage on the full window; return the shortlist."""
        chosen: list[RunRecord] = []
        seen: set[str] = set()
        for record in _ranked(candidates):
            if len(chosen) >= verify_top:
                break
            if not record.simulated or record.metrics is None:
                continue
            if not record.metrics.feasible:
                continue
            key = scheme_key(record.scheme)
            if key in seen:
                continue
            seen.add(key)
            chosen.append(record)
        verify_ids = [f"v-{record.run_id}" for record in chosen]
        self.writer.emit(
            VerificationStarted(**_STAMP, run_ids=["v-b-nothing", *verify_ids])
        )
        record, data, full_base = run_baseline(
            self._site, self._event, "full", self._uplift
        )
        record = record.model_copy(update={"run_id": "v-b-nothing"})
        self.complete(record, data, None)
        verified: list[RunRecord] = []
        if chosen:
            for record, data in evaluate_schemes(
                self._site,
                self._brief,
                self._event,
                "full",
                [candidate.scheme for candidate in chosen],
                full_base,
                run_ids=verify_ids,
                uplift_pct=self._uplift,
            ):
                verified.append(self.complete(record, data, None))
        return [record.run_id for record in _ranked(verified)]

    def finish_cancelled(self) -> Path:
        shortlist = [
            record.run_id
            for record in _ranked(self._round_records)
            if record.simulated
            and record.metrics is not None
            and record.metrics.feasible
        ]
        self.finish(shortlist[: self._arm.verify_top], cancelled=True)
        return self.path

    def finish(self, shortlist: list[str], *, cancelled: bool = False) -> None:
        self.writer.emit(
            SessionCompleted(
                **_STAMP,
                shortlist=shortlist,
                cancelled=cancelled,
                totals=SessionTotals(
                    runs=len(self._records),
                    rounds=self._rounds,
                    llm_calls=0,
                    llm_s=0.0,
                    sim_s=sum(record.sim_wall_s or 0.0 for record in self._records),
                    tokens_in=0,
                    tokens_out=0,
                    cost_usd={},
                ),
            )
        )
        self.writer.set_status("cancelled" if cancelled else "completed")
