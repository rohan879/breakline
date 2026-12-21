"""Unit tests for the session and daily LLM budget guard (AI §2)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from breakline.ai import budget
from breakline.ai.budget import BudgetExceeded, BudgetGuard
from breakline.config import Settings

ULTRAFAST_1214 = "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast"
CLAUDE_OPUS = "claude-opus-5-5"


def make_guard(tmp_path: Path, **kwargs) -> BudgetGuard:
    defaults = dict(
        max_session_usd=1.50,
        daily_usd=15.0,
        today=lambda: "2026-12-17",
    )
    defaults.update(kwargs)
    return BudgetGuard(tmp_path / "spend.json", **defaults)


def test_estimate_prompt_tokens_from_text_length() -> None:
    assert budget.estimate_prompt_tokens("a" * 400, "b" * 3600) >= 4000
    assert budget.estimate_prompt_tokens("", "") == 1


@pytest.mark.parametrize("cap", ["session", "daily"])
def test_bewdley_prompt_underestimate_cannot_fit_under_cap(tmp_path, cap):
    # Measured: ~7,284 prompt chars and 3,798 billed Fireworks input tokens.
    # With the 3,000 output allowance, the old chars/4 estimate was $0.005183,
    # but measured input + maximum output would cost $0.00592425.
    limits = {"max_session_usd" if cap == "session" else "daily_usd": 0.0055}
    guard = make_guard(tmp_path, **limits)
    with pytest.raises(BudgetExceeded, match=cap):
        guard.reserve(
            "fireworks",
            ULTRAFAST_1214,
            session_id="s1",
            system="x" * 1800,
            user="1.2|" * 1371,
            max_tokens=3000,
        )
    assert guard.session_reserved("s1") == 0
    assert not guard.spend_path.exists()


def test_session_cap_refuses_before_the_call(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.01)
    guard.record("fireworks", 0.009, session_id="s1")

    with pytest.raises(BudgetExceeded, match="session budget"):
        guard.check(
            "fireworks",
            ULTRAFAST_1214,
            system="Respond only with JSON matching the schema.",
            user="x" * 400,
            max_tokens=3_000,
            session_id="s1",
        )

    # Another session has its own total.
    guard.check(
        "fireworks",
        ULTRAFAST_1214,
        system="Respond only with JSON matching the schema.",
        user="x" * 400,
        max_tokens=3_000,
        session_id="s2",
    )


def test_session_cap_passes_below_the_limit(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=1.50)
    guard.record("fireworks", 0.10, session_id="s1")
    guard.check(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=3_000,
        session_id="s1",
    )
    assert guard.session_spend("s1") == pytest.approx(0.10)


def test_session_limit_override(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=10.0)
    guard.set_session_limit("frontier", 0.0001)
    with pytest.raises(BudgetExceeded, match="session budget"):
        guard.check(
            "anthropic",
            CLAUDE_OPUS,
            system="s",
            user="u",
            max_tokens=3_000,
            session_id="frontier",
        )


def test_daily_cap_is_per_provider(tmp_path: Path) -> None:
    spend = tmp_path / "spend.json"
    spend.write_text(
        json.dumps({"2026-12-17": {"fireworks": 14.999, "anthropic": 0.0}}),
        encoding="utf-8",
    )
    guard = make_guard(tmp_path, daily_usd=15.0)

    with pytest.raises(BudgetExceeded, match="daily fireworks budget"):
        guard.check(
            "fireworks",
            ULTRAFAST_1214,
            system="s",
            user="u",
            max_tokens=3_000,
        )

    # Anthropic's daily total is separate.
    guard.check("anthropic", CLAUDE_OPUS, system="s", user="u", max_tokens=3_000)


def test_ledger_shape_and_accumulation(tmp_path: Path) -> None:
    guard = make_guard(tmp_path)
    guard.record("fireworks", 0.01, session_id="s1")
    guard.record("fireworks", 0.02, session_id="s1")
    guard.record("anthropic", 0.30, session_id="s1")
    guard.record("nexus", 0.0, session_id="s1")

    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger == {
        "2026-12-17": {
            "fireworks": pytest.approx(0.03),
            "anthropic": pytest.approx(0.30),
        }
    }
    assert guard.session_spend("s1") == pytest.approx(0.33)


def test_ledger_rolls_over_by_date(tmp_path: Path) -> None:
    days = iter(["2026-12-17", "2026-12-18"])
    guard = make_guard(tmp_path, today=lambda: next(days))
    guard.record("fireworks", 0.01)
    guard.record("fireworks", 0.02)

    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.01)
    assert ledger["2026-12-18"]["fireworks"] == pytest.approx(0.02)


def test_concurrent_records_do_not_lose_spend(tmp_path: Path) -> None:
    guard = make_guard(tmp_path)
    threads = [
        threading.Thread(target=guard.record, args=("fireworks", 0.01))
        for _ in range(10)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.10)


def test_guard_for_uses_data_dir_and_settings_limits(tmp_path: Path) -> None:
    budget.reset_guards()
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        max_session_usd=2.5,
        daily_usd=7.0,
    )
    guard = budget.guard_for(settings)
    assert guard.spend_path == tmp_path / "spend.json"
    assert guard.max_session_usd == 2.5
    assert guard.daily_usd == 7.0
    assert budget.guard_for(settings) is guard


def test_reserve_blocks_concurrent_session_requests(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.003)
    kwargs = dict(system="s", user="u", max_tokens=1000)

    first = guard.reserve("fireworks", ULTRAFAST_1214, session_id="s1", **kwargs)
    assert guard.session_reserved("s1") == pytest.approx(first.estimated_usd)
    assert guard.session_spend("s1") == 0.0

    with pytest.raises(BudgetExceeded, match="session budget"):
        guard.reserve("fireworks", ULTRAFAST_1214, session_id="s1", **kwargs)

    guard.reconcile(first, actual_usd=0.001)
    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == pytest.approx(0.001)

    second = guard.reserve("fireworks", ULTRAFAST_1214, session_id="s1", **kwargs)
    guard.reconcile(second)
    assert guard.session_spend("s1") == pytest.approx(0.001)


def test_reserve_blocks_concurrent_daily_requests(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, daily_usd=0.003)
    kwargs = dict(system="s", user="u", max_tokens=1000)

    first = guard.reserve("fireworks", ULTRAFAST_1214, **kwargs)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(first.estimated_usd)

    with pytest.raises(BudgetExceeded, match="daily fireworks budget"):
        guard.reserve("fireworks", ULTRAFAST_1214, **kwargs)

    guard.reconcile(first, actual_usd=0.001)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.001)


def test_reserve_is_atomic_across_threads(tmp_path: Path) -> None:
    # One reservation is ~$0.001500375; at $0.004 exactly two fit.
    guard = make_guard(tmp_path, max_session_usd=0.004, daily_usd=0.004)
    kwargs = dict(system="s", user="u", max_tokens=1000)
    barrier = threading.Barrier(6)
    reservations: list = []
    exceeded: list = []
    result_lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            reservation = guard.reserve(
                "fireworks", ULTRAFAST_1214, session_id="s1", **kwargs
            )
        except BudgetExceeded as exc:
            with result_lock:
                exceeded.append(exc)
        else:
            with result_lock:
                reservations.append(reservation)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(reservations) == 2
    assert len(exceeded) == 4
    reserved_total = sum(r.estimated_usd for r in reservations)
    assert guard.session_reserved("s1") == pytest.approx(reserved_total)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(reserved_total)


def test_daily_reservations_are_shared_across_guards(tmp_path: Path) -> None:
    guard_a = make_guard(tmp_path, max_session_usd=1.0, daily_usd=0.004)
    guard_b = make_guard(tmp_path, max_session_usd=1.0, daily_usd=0.004)
    kwargs = dict(system="s", user="u", max_tokens=1000)

    first = guard_a.reserve("fireworks", ULTRAFAST_1214, **kwargs)
    second = guard_b.reserve("fireworks", ULTRAFAST_1214, **kwargs)

    with pytest.raises(BudgetExceeded, match="daily fireworks budget"):
        guard_a.reserve("fireworks", ULTRAFAST_1214, **kwargs)

    guard_a.reconcile(first, actual_usd=0.001)
    guard_b.reconcile(second, actual_usd=0.001)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.002)


def test_reconcile_releases_reservation_on_failure(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.01, daily_usd=0.01)
    reservation = guard.reserve(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=1000,
        session_id="s1",
    )
    guard.reconcile(reservation)

    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.0)


def test_reconcile_charges_estimate_when_usage_is_missing(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.01, daily_usd=0.01)
    reservation = guard.reserve(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=1000,
        session_id="s1",
    )
    guard.reconcile(reservation, charge_estimate=True)

    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == pytest.approx(reservation.estimated_usd)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(reservation.estimated_usd)


def test_reconcile_replaces_reservation_with_actual_usage(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.01, daily_usd=0.01)
    reservation = guard.reserve(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=1000,
        session_id="s1",
    )
    guard.reconcile(reservation, actual_usd=0.0005)

    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == pytest.approx(0.0005)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.0005)


def test_reconcile_is_idempotent(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.01, daily_usd=0.01)
    reservation = guard.reserve(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=1000,
        session_id="s1",
    )
    guard.reconcile(reservation, actual_usd=0.0005)
    guard.reconcile(reservation, actual_usd=0.0005)

    assert guard.session_spend("s1") == pytest.approx(0.0005)
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger["2026-12-17"]["fireworks"] == pytest.approx(0.0005)


def test_reserve_releases_file_lock_before_network(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, max_session_usd=1.0, daily_usd=1.0)
    first = guard.reserve(
        "fireworks",
        ULTRAFAST_1214,
        system="s",
        user="u",
        max_tokens=1000,
        session_id="s1",
    )
    done = threading.Event()
    other: dict = {}

    def worker() -> None:
        other["reservation"] = guard.reserve(
            "fireworks",
            ULTRAFAST_1214,
            system="s",
            user="u",
            max_tokens=1000,
            session_id="s2",
        )
        done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert done.wait(timeout=2.0), "budget lock held after reserve returned"
    guard.reconcile(first)
    guard.reconcile(other["reservation"])


def test_nexus_reservations_are_free_and_do_not_touch_the_ledger(
    tmp_path: Path,
) -> None:
    guard = make_guard(tmp_path, max_session_usd=0.000001, daily_usd=0.000001)
    reservation = guard.reserve(
        "nexus", "auto", system="s", user="u", max_tokens=3000, session_id="s1"
    )
    assert reservation.estimated_usd == 0.0
    guard.reconcile(reservation)
    assert guard.session_spend("s1") == 0.0
    assert not (tmp_path / "spend.json").exists()


def test_mixed_provider_session_spend_and_combined_cap(tmp_path):
    guard = make_guard(tmp_path, max_session_usd=0.15)
    prompt = dict(session_id="mixed", system="s", user="u")
    primary = guard.reserve("fireworks", ULTRAFAST_1214, max_tokens=3000, **prompt)
    guard.reconcile(primary, actual_usd=0.003)
    opus = guard.reserve("anthropic", CLAUDE_OPUS, max_tokens=7000, **prompt)
    guard.reconcile(opus, charge_estimate=True)
    assert guard.session_spend("mixed", provider="fireworks") == pytest.approx(0.003)
    assert guard.session_spend("mixed", provider="anthropic") == pytest.approx(0.140008)
    assert guard.session_spend("mixed") == pytest.approx(0.143008)
    guard.record("fireworks", 0.003, session_id="mixed")
    with pytest.raises(BudgetExceeded, match="session budget"):
        guard.reserve("fireworks", ULTRAFAST_1214, max_tokens=3000, **prompt)
    assert guard.session_reserved("mixed") == 0
