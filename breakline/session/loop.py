"""Pipelined AI screening rounds and full-window verification (AI §5)."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event as StopEvent
from time import perf_counter
from uuid import uuid4

from breakline.ai.budget import BudgetExceeded, guard_for
from breakline.ai.clients import ConfigError, LlmResult, complete_json
from breakline.ai.nexus import write_memo
from breakline.ai.prompts import (
    STRATEGISTS,
    TEMPERATURE,
    build_prompt,
    max_tokens_for,
    seed_for,
)
from breakline.ai.proposer import (
    canonical_index_order,
    canonical_key,
    canonical_scheme,
    duplicate_diagnostic,
    normalise_proposer_text,
    parse,
)
from breakline.baselines.common import SCHEMES_PER_ROUND, BaselineSession
from breakline.config import get_settings
from breakline.contracts import (
    Escalated,
    LlmCall,
    ProposalsReceived,
    ProposerOutput,
    RoundCompleted,
    RoundStarted,
    RunCompleted,
    RunRecord,
    Scheme,
    SessionCompleted,
    SessionFailed,
    SessionInfo,
    SessionRequest,
    SessionStarted,
    SessionTotals,
    VerificationStarted,
    WindowName,
)
from breakline.impacts.metrics import BaselineState
from breakline.impacts.score import rank_key
from breakline.session.arms import LIVE_BASELINES, resolve_arm
from breakline.session.pipeline import evaluate_schemes, run_baseline
from breakline.session.store import SessionWriter
from breakline.sites.sitepack import load

_ESCALATION_MODEL = "claude-opus-5-5"
_MAX_ESCALATIONS = 2

_STAMP = {"seq": 0, "t": 0}  # SessionWriter replaces these with its event clock.


@dataclass
class _ScreenGroup:
    live_owner: Scheme
    feedback_order: tuple[int, int, int]
    feedback_id: str
    waiting: list[Scheme] = field(default_factory=list)
    evaluation: RunRecord | None = None


def _duplicate_record(scheme: Scheme, original: RunRecord, owner_id: str) -> RunRecord:
    return original.model_copy(
        update={
            "run_id": scheme.scheme_id,
            "scheme": scheme,
            "simulated": False,
            "diagnostics": [duplicate_diagnostic(owner_id)],
            "element_stats": [],
            "sim_wall_s": None,
        }
    )


_SOURCE_ORDER = {"compiler": 0, "engine": 1, "impacts": 2, "session": 3}


def _bind_result(record: RunRecord, owner: Scheme, run_id: str) -> RunRecord:
    """Attach a canonical evaluation to its owner using that proposal's indices."""
    order = canonical_index_order(owner)
    stats = [
        stat.model_copy(update={"index": order[stat.index]})
        for stat in record.element_stats
    ]
    mapped = [
        diagnostic
        if diagnostic.element_index is None
        else diagnostic.model_copy(
            update={"element_index": order[diagnostic.element_index]}
        )
        for diagnostic in record.diagnostics
    ]
    diagnostics = [
        diagnostic
        for _, diagnostic in sorted(
            enumerate(mapped),
            key=lambda item: (
                _SOURCE_ORDER.get(item[1].source, 99),
                item[1].element_index is None,
                -1 if item[1].element_index is None else item[1].element_index,
                item[0],
            ),
        )
    ]
    return record.model_copy(
        update={
            "run_id": run_id,
            "scheme": owner,
            "element_stats": sorted(stats, key=lambda stat: stat.index),
            "diagnostics": diagnostics,
        }
    )


@dataclass
class _StrategistProgress:
    best_score: float = -math.inf
    qualifying_rounds: int = 0


class _Session:
    def __init__(
        self, info: SessionInfo, writer: SessionWriter, pool: ThreadPoolExecutor
    ):
        self.info = info
        self.writer = writer
        self.pool = pool
        self.arm = info.arm
        self.brief = info.brief
        self.site = load(info.site_id)
        self.event = self.site.events[self.brief.event_id]
        self.guard = guard_for(get_settings())
        self.guard.set_session_limit(info.session_id, self.arm.max_session_usd)
        self.failure: Exception | None = None
        self.records: dict[str, RunRecord] = {}
        self.screen_groups: dict[str, _ScreenGroup] = {}
        self.last_round: dict[int, list[str]] = {}
        self.progress = [_StrategistProgress() for _ in range(self.arm.strategists)]
        self.escalated: set[int] = set()
        self.escalation_count = 0
        self.calls: list[LlmCall] = []
        self.rounds = 0
        self.llm_s = 0.0

    def _stop(self, exc: Exception) -> None:
        if self.failure is None:
            self.failure = exc
            # Drain requests already in flight so they reconcile actual spend,
            # but prevent them from starting a retry or fallback after a fatal stop.
            self.guard.set_session_limit(self.info.session_id, 0)

    async def _guarded(self, work: Awaitable[None]) -> None:
        try:
            await work
        except Exception as exc:
            self._stop(exc)

    def _emit_run(
        self, record: RunRecord, data: bytes | None, round_number: int | None = None
    ) -> None:
        if data is not None:
            record = record.model_copy(
                update={"frames_file": self.writer.write_frames(record.run_id, data)}
            )
        self.writer.emit(RunCompleted(**_STAMP, round=round_number, record=record))
        self.records[record.run_id] = record

    def _feedback_record(self, record: RunRecord) -> RunRecord:
        """Use a stable representative for prompt history, never for replay events."""
        entry = self.screen_groups[canonical_key(record.scheme)]
        original = self.records[entry.live_owner.scheme_id]
        if record.run_id != entry.feedback_id:
            return _duplicate_record(record.scheme, original, entry.feedback_id)
        assert (
            entry.evaluation is not None
        )  # history is built only after the round drains
        return _bind_result(entry.evaluation, record.scheme, record.run_id)

    def _screen_top(self) -> list[RunRecord]:
        return sorted(
            (
                r
                for r in self.records.values()
                if r.window == "screen"
                and r.run_id != "b-nothing"
                and r.simulated
                and r.metrics is not None
                and r.metrics.feasible
            ),
            key=lambda r: (-r.metrics.score, canonical_key(r.scheme)),
        )

    async def _baseline(self, window: WindowName) -> BaselineState:
        record, data, base = await asyncio.get_running_loop().run_in_executor(
            self.pool,
            run_baseline,
            self.site,
            self.event,
            window,
            self.brief.climate_uplift_pct,
        )
        if window == "full":
            record = record.model_copy(update={"run_id": "v-b-nothing"})
        self._emit_run(record, data)
        return base

    async def _evaluate(
        self,
        scheme: Scheme,
        base: BaselineState,
        window: WindowName,
    ) -> tuple[RunRecord, bytes | None]:
        # Equivalent proposals can list elements in different orders. Use the
        # same input and diagnostic order even when a different response starts
        # the simulation. The owner and its displayed indices are bound later.
        ordered = canonical_scheme(scheme)

        def evaluate_one() -> tuple[RunRecord, bytes | None]:
            # One complete pipeline per slot keeps the worker limit shared by
            # all strategists, rather than creating a pool per response.
            (result,) = evaluate_schemes(
                self.site,
                self.brief,
                self.event,
                window,
                [ordered],
                base,
                run_ids=[scheme.scheme_id],
                uplift_pct=self.brief.climate_uplift_pct,
            )
            return result

        return await asyncio.get_running_loop().run_in_executor(self.pool, evaluate_one)

    async def _verify(self, scheme: Scheme, base: BaselineState) -> None:
        if self.failure is not None:
            return
        record, data = await self._evaluate(scheme, base, "full")
        if self.failure is None:
            self._emit_run(_bind_result(record, scheme, f"v-{scheme.scheme_id}"), data)

    async def _round(self, round_number: int, base: BaselineState) -> None:
        self.writer.emit(RoundStarted(**_STAMP, round=round_number))
        # Take the same completed-round history snapshot for every strategist.
        top = []
        last_round = {}
        if self.arm.feedback and round_number > 1:
            top = [
                self._feedback_record(
                    self.records[
                        self.screen_groups[canonical_key(r.scheme)].feedback_id
                    ]
                )
                for r in self._screen_top()
            ]
            last_round = {
                index: [
                    self._feedback_record(self.records[run_id]) for run_id in run_ids
                ]
                for index, run_ids in self.last_round.items()
            }
        self.last_round = {}
        started = perf_counter()
        llm_done = started
        sim_started: float | None = None
        sim_done: float | None = None
        n = self.arm.schemes_per_call

        async def simulate(entry: _ScreenGroup) -> None:
            nonlocal sim_started, sim_done
            if self.failure is not None:
                return
            if sim_started is None:
                sim_started = perf_counter()
            owner = entry.live_owner
            result, data = await self._evaluate(owner, base, "screen")
            sim_done = perf_counter()
            if self.failure is None:
                entry.evaluation = result
                owner_id = owner.scheme_id
                self._emit_run(
                    _bind_result(result, owner, owner_id), data, round_number
                )
                for duplicate in entry.waiting:
                    self._emit_run(
                        _duplicate_record(duplicate, self.records[owner_id], owner_id),
                        None,
                        round_number,
                    )
                entry.waiting.clear()

        async def strategist(index: int) -> None:
            nonlocal llm_done
            if self.failure is not None:
                return
            prompt = build_prompt(
                site=self.site,
                event=self.event,
                base=base,
                brief=self.brief,
                round_number=round_number,
                strategist=index,
                n=n,
                feedback=self.arm.feedback,
                top=top,
                last_round=last_round.get(index, []),
            )
            call_started = perf_counter()
            provider = self.arm.provider
            model = self.arm.proposer_model
            if index in self.escalated:
                provider = "anthropic"
                model = _ESCALATION_MODEL
            try:
                result = await complete_json(
                    provider,
                    model,
                    prompt.system,
                    prompt.user,
                    ProposerOutput,
                    max_tokens=max_tokens_for(n),
                    temperature=TEMPERATURE,
                    seed=seed_for(self.arm.seed, round_number, index)
                    if provider == "fireworks"
                    else None,
                    session_id=self.info.session_id,
                    normalise=normalise_proposer_text,
                )
            except BudgetExceeded:
                raise
            except Exception as exc:
                result = LlmResult(
                    None,
                    "",
                    LlmCall(
                        provider=provider,
                        model_requested=model,
                        model_served="",
                        latency_s=perf_counter() - call_started,
                        tokens_in=0,
                        tokens_out=0,
                        cost_usd=0,
                        ok=False,
                        error=str(exc)
                        if isinstance(exc, ConfigError)
                        else type(exc).__name__,
                    ),
                )
            llm_done = perf_counter()
            if self.failure is not None:
                return
            schemes, errors = parse(
                result,
                site=self.site,
                round_number=round_number,
                strategist=index,
                n=n,
                history_ids=prompt.history_ids,
            )
            self.calls.append(result.call)
            self.writer.emit(
                ProposalsReceived(
                    **_STAMP,
                    round=round_number,
                    strategist=STRATEGISTS[index].name,
                    call=result.call,
                    schemes=schemes,
                    parse_errors=errors,
                )
            )
            self.last_round[index] = [scheme.scheme_id for scheme in schemes]
            unique: list[_ScreenGroup] = []
            for position, scheme in enumerate(schemes):
                key = canonical_key(scheme)
                feedback_order = (round_number, index, position)
                entry = self.screen_groups.get(key)
                if entry is None:
                    entry = _ScreenGroup(scheme, feedback_order, scheme.scheme_id)
                    self.screen_groups[key] = entry
                    unique.append(entry)
                    continue
                # Live ownership never changes. Only the prompt's representative
                # follows round, strategist and proposal order instead of timing.
                if feedback_order < entry.feedback_order:
                    entry.feedback_order = feedback_order
                    entry.feedback_id = scheme.scheme_id
                owner_id = entry.live_owner.scheme_id
                original = self.records.get(owner_id)
                if original is None:
                    entry.waiting.append(scheme)
                else:
                    self._emit_run(
                        _duplicate_record(scheme, original, owner_id),
                        None,
                        round_number,
                    )
            if unique:
                await asyncio.gather(
                    *(self._guarded(simulate(entry)) for entry in unique)
                )

        group = asyncio.gather(
            *(self._guarded(strategist(i)) for i in range(self.arm.strategists))
        )
        try:
            await asyncio.shield(group)
        except asyncio.CancelledError:
            self._stop(RuntimeError("session task interrupted"))
            await group
            raise
        if self.failure is not None:
            raise self.failure
        best = next(iter(self._screen_top()), None)
        llm_s = llm_done - started
        sim_s = (
            sim_done - sim_started
            if sim_done is not None and sim_started is not None
            else 0.0
        )
        self.writer.emit(
            RoundCompleted(
                **_STAMP,
                round=round_number,
                best_run_id=best.run_id if best else None,
                best_score=best.metrics.score if best else None,
                round_llm_s=llm_s,
                round_sim_s=sim_s,
            )
        )
        self.rounds += 1
        self.llm_s += llm_s

    def _check_escalation(self, round_number: int) -> None:
        previous, self.escalated = self.escalated, set()
        # When more slots qualify than the budget permits, use strategist order,
        # not the order in which their asynchronous calls or runs finished.
        for index, progress in enumerate(self.progress):
            # Replay duplicates show only the duplicate diagnostic; use the
            # canonical evaluation so each proposal gets its real outcome.
            evaluations = [
                self.screen_groups[
                    canonical_key(self.records[run_id].scheme)
                ].evaluation
                for run_id in self.last_round.get(index, [])
            ]
            best = progress.best_score
            bad = 0
            for record in evaluations:
                assert (
                    record is not None
                )  # This round has drained, including duplicates.
                metrics = record.metrics
                if metrics is not None and metrics.feasible:
                    best = max(best, metrics.score)
                if any(d.severity == "critical" for d in record.diagnostics) or (
                    metrics is not None and metrics.properties_protected == 0
                ):
                    bad += 1
            improved = best > progress.best_score
            progress.best_score = best
            if index in previous or improved or bad < 2:
                progress.qualifying_rounds = 0
                continue
            progress.qualifying_rounds += 1
            if (
                progress.qualifying_rounds >= 2
                and self.escalation_count < _MAX_ESCALATIONS
            ):
                self.escalation_count += 1
                self.escalated.add(index)
                progress.qualifying_rounds = 0
                self.writer.emit(
                    Escalated(
                        **_STAMP,
                        round=round_number,
                        strategist=STRATEGISTS[index].name,
                        reason=(
                            f"2 rounds without improvement; {bad} of {len(evaluations)} "
                            "schemes had critical diagnostics or protected no properties this round"
                        ),
                        model=_ESCALATION_MODEL,
                    )
                )

    async def run(self, cancelled: Callable[[], bool], *, allow_memo: bool) -> None:
        base = await self._baseline("screen")
        was_cancelled = cancelled()
        for round_number in range(1, self.arm.rounds + 1):
            if was_cancelled:
                break
            await self._round(round_number, base)
            was_cancelled = cancelled()
            if (
                self.arm.escalation
                and not was_cancelled
                and round_number < self.arm.rounds
            ):
                self._check_escalation(round_number)
        top = self._screen_top()[: self.arm.verify_top]
        memo = None
        if was_cancelled:
            shortlist = [r.run_id for r in top]
        else:
            self.writer.emit(
                VerificationStarted(
                    **_STAMP,
                    run_ids=["v-b-nothing", *(f"v-{r.run_id}" for r in top)],
                )
            )
            full = await self._baseline("full")
            await asyncio.gather(
                *(self._guarded(self._verify(r.scheme, full)) for r in top)
            )
            if self.failure is not None:
                raise self.failure
            verified = [self.records[f"v-{r.run_id}"] for r in top]
            verified.sort(key=lambda r: canonical_key(r.scheme))
            verified.sort(key=rank_key, reverse=True)
            shortlist = [r.run_id for r in verified]
            if allow_memo and not cancelled():
                memo, memo_call = await write_memo(
                    verified, settings=get_settings(), session_id=self.info.session_id
                )
                if memo_call is not None:
                    self.calls.append(memo_call)
                    self.llm_s += memo_call.latency_s
        # The ledger includes retries, fallbacks and missing-usage reservations;
        # proposal call records describe the final attempt only.
        cost = {
            provider: self.guard.session_spend(self.info.session_id, provider=provider)
            for provider in sorted({call.provider for call in self.calls})
        }
        self.writer.emit(
            SessionCompleted(
                **_STAMP,
                shortlist=shortlist,
                memo=memo,
                cancelled=was_cancelled,
                totals=SessionTotals(
                    runs=len(self.records),
                    rounds=self.rounds,
                    llm_calls=len(self.calls),
                    llm_s=self.llm_s,
                    sim_s=sum(r.sim_wall_s or 0 for r in self.records.values()),
                    tokens_in=sum(c.tokens_in for c in self.calls),
                    tokens_out=sum(c.tokens_out for c in self.calls),
                    cost_usd=cost,
                ),
            )
        )
        self.writer.set_status("cancelled" if was_cancelled else "completed")


async def _run_live_baseline(
    info: SessionInfo,
    store: Path,
    started: Callable[[], None] | None,
    cancelled: Callable[[], bool],
) -> str:
    """Use the existing seeded baseline runners with the API's session identity."""
    site = await asyncio.to_thread(load, info.site_id)
    event = site.events[info.brief.event_id]
    arm = info.arm
    session = BaselineSession(
        store, info.brief, arm, info.title, site, event, info=info
    )
    session.writer.emit(SessionStarted(**_STAMP, session=info))
    if started is not None:
        started()
    stop = StopEvent()

    def should_stop() -> bool:
        return stop.is_set() or cancelled()

    def run() -> None:
        try:
            session.screen_nothing()
            if should_stop():
                session.finish_cancelled()
                return
            if arm.arm_id == "random":
                from breakline.baselines.random_search import run_random as runner
            else:
                from breakline.baselines.nsga import run_nsga as runner
            runner(
                site,
                info.brief,
                event,
                store,
                sims=arm.rounds * SCHEMES_PER_ROUND,
                seed=arm.seed,
                session=session,
                cancelled=should_stop,
            )
        except Exception as exc:
            session.writer.emit(SessionFailed(**_STAMP, error=str(exc)))
            session.writer.set_status("failed")

    # Cancelling an asyncio task cannot stop a running thread. Keep this
    # session active until its writer has finished the current round.
    worker = asyncio.create_task(asyncio.to_thread(run))
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        stop.set()
        await worker
        raise
    return info.session_id


async def run_session(
    request: SessionRequest,
    store: Path,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    info: SessionInfo | None = None,
    started: Callable[[], None] | None = None,
    allow_memo: bool = False,
) -> str:
    """Write a replay to the sessions root and return its ID, even on recorded failures."""
    settings = get_settings()
    arm = resolve_arm(request.arm, settings)
    baseline = arm.arm_id in LIVE_BASELINES
    if not baseline and (
        arm.provider not in ("fireworks", "anthropic") or not arm.proposer_model
    ):
        raise ValueError("session run requires an AI arm and a proposer model")
    if not math.isfinite(arm.max_session_usd) or arm.max_session_usd < 0:
        raise ValueError("invalid session budget cap")
    if not (
        1 <= arm.strategists <= len(STRATEGISTS)
        and 1 <= arm.schemes_per_call <= (SCHEMES_PER_ROUND if baseline else 8)
        and arm.strategists * arm.schemes_per_call <= 16
        and arm.rounds >= 1
        and arm.verify_top >= 0
    ):
        raise ValueError("invalid round, strategist, scheme or verification count")
    if not request.brief.site_id or not all(
        c.isalnum() or c in "_-" for c in request.brief.site_id
    ):
        raise ValueError("invalid site ID")
    if info is None:
        info = SessionInfo(
            session_id=uuid4().hex,
            created_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            site_id=request.brief.site_id,
            brief=request.brief,
            arm=arm,
            status="running",
            title=request.title,
        )
    if baseline:
        return await _run_live_baseline(info, store, started, cancelled)
    writer = SessionWriter(store, info)
    writer.emit(SessionStarted(**_STAMP, session=info))
    if started is not None:
        started()
    try:
        with ThreadPoolExecutor(max_workers=max(1, settings.sim_workers)) as pool:
            await _Session(info, writer, pool).run(cancelled, allow_memo=allow_memo)
    except Exception as exc:
        writer.emit(SessionFailed(**_STAMP, error=str(exc)))
        writer.set_status("failed")
    except asyncio.CancelledError:
        writer.emit(SessionFailed(**_STAMP, error="session task interrupted"))
        writer.set_status("failed")
        raise
    return info.session_id
