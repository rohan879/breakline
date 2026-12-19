"""Single ad-hoc run endpoint."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import TypeVar

from fastapi import APIRouter, HTTPException

from breakline.config import get_settings
from breakline.contracts import Brief, RunRequest, WindowName
from breakline.impacts.metrics import BaselineState
from breakline.session.pipeline import evaluate_schemes, run_baseline
from breakline.sites.sitepack import load

router = APIRouter(prefix="/api")

_BASELINES: dict[tuple[str, str, WindowName, float], BaselineState] = {}
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="breakline-api-run")
_T = TypeVar("_T")


async def _run_in_executor(function: Callable[[], _T]) -> _T:
    future = _EXECUTOR.submit(function)
    while not future.done():
        await asyncio.sleep(0.01)
    return future.result()


@router.post("/runs")
async def run_one(request: RunRequest):
    try:
        site = load(request.site_id)
        event = site.events[request.event_id]
    except (KeyError, FileNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="invalid site or event") from None

    brief = request.brief or Brief(
        site_id=request.site_id,
        event_id=request.event_id,
        climate_uplift_pct=request.climate_uplift_pct,
        budget_gbp=1e12,
    )
    if (
        brief.site_id != request.site_id
        or brief.event_id != request.event_id
        or brief.climate_uplift_pct != request.climate_uplift_pct
    ):
        raise HTTPException(status_code=422, detail="brief does not match run")

    key = (
        request.site_id,
        request.event_id,
        request.window,
        request.climate_uplift_pct,
    )
    if key not in _BASELINES:
        baseline = await _run_in_executor(
            lambda: run_baseline(
                site,
                event,
                request.window,
                request.climate_uplift_pct,
            )
        )
        _BASELINES[key] = baseline[2]

    base = _BASELINES[key]
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    run_id = f"u-{now}-{secrets.token_hex(2)}"

    def evaluate():
        results = list(
            evaluate_schemes(
                site,
                brief,
                event,
                request.window,
                [request.scheme],
                base,
                run_ids=[run_id],
                uplift_pct=request.climate_uplift_pct,
            )
        )
        if len(results) != 1:
            raise RuntimeError("expected one evaluation result")
        return results[0]

    try:
        record, data = await _run_in_executor(evaluate)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    if data is not None:
        root = get_settings().data_dir / "sessions" / "adhoc" / "runs"
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{run_id}.blf.gz"
        path.write_bytes(data)
        record = record.model_copy(
            update={"frames_file": f"sessions/adhoc/runs/{run_id}.blf.gz"}
        )
    return record
