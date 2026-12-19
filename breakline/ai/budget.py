"""Per-session and per-provider daily LLM spend guard (AI §2)."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from breakline.ai import pricing
from breakline.config import Settings

LEDGER_PROVIDERS = ("fireworks", "anthropic")


class BudgetExceeded(RuntimeError):
    """A call would exceed the session or daily provider cap."""


def utc_today() -> str:
    """Return the current UTC date as YYYY-MM-DD."""
    return datetime.now(timezone.utc).date().isoformat()


def estimate_prompt_tokens(system: str, user: str) -> int:
    """Reserve conservatively for prompt text without a provider tokenizer.

    Bewdley's punctuation-heavy tables and schema used 3,798 input tokens
    where chars/4 predicted ~1,821. Budget one token per UTF-8 byte instead;
    actual provider usage still replaces the reservation after each attempt.
    This is an estimate for prompt text, not a count of provider-side framing.
    """
    return max(1, len(system.encode("utf-8")) + len(user.encode("utf-8")))


def _clean(value: float) -> float:
    return round(max(0.0, value), 12)


def _day_entry(ledger: dict, day: str) -> dict:
    entry = ledger.get(day)
    if not isinstance(entry, dict):
        entry = {}
        ledger[day] = entry
    return entry


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@dataclass
class BudgetReservation:
    """An in-flight estimate reserved against the session and daily caps."""

    provider: str
    session_id: str | None
    day: str
    estimated_usd: float
    reconciled: bool = False


class BudgetGuard:
    """Checks estimates before calls and records actual spend in var/spend.json.

    ``reserve`` atomically adds the call estimate to the session and daily
    budgets before the network request; ``reconcile`` replaces that estimate
    with the actual usage cost, releases it on failure, or keeps it when a paid
    response arrives without usage metadata. File locks are only held during
    the short ledger read-modify-write, never across a network request.
    """

    def __init__(
        self,
        spend_path: Path,
        *,
        max_session_usd: float,
        daily_usd: float,
        today: Callable[[], str] = utc_today,
    ) -> None:
        self.spend_path = Path(spend_path)
        self.lock_path = self.spend_path.with_name(self.spend_path.name + ".lock")
        self.max_session_usd = float(max_session_usd)
        self.daily_usd = float(daily_usd)
        self._today = today
        self._lock = threading.RLock()
        self._session_spent: dict[str, float] = {}
        self._session_provider_spent: dict[tuple[str, str], float] = {}
        self._session_reserved: dict[str, float] = {}
        self._session_limits: dict[str, float] = {}

    def set_session_limit(self, session_id: str, usd: float) -> None:
        """Override the per-session cap for one session (for example a preset arm)."""
        with self._lock:
            self._session_limits[session_id] = float(usd)

    def session_spend(self, session_id: str, *, provider: str | None = None) -> float:
        """Return reconciled session spend across all providers or for one provider."""
        with self._lock:
            if provider is not None:
                return self._session_provider_spent.get((session_id, provider), 0.0)
            return self._session_spent.get(session_id, 0.0)

    def _add_session_spend(self, session_id: str, provider: str, cost: float) -> None:
        # Called under the guard lock; only the total is used to enforce the cap.
        self._session_spent[session_id] = _clean(
            self._session_spent.get(session_id, 0.0) + cost
        )
        key = (session_id, provider)
        self._session_provider_spent[key] = _clean(
            self._session_provider_spent.get(key, 0.0) + cost
        )

    def session_reserved(self, session_id: str) -> float:
        """Return the in-flight reservation total for a session."""
        with self._lock:
            return self._session_reserved.get(session_id, 0.0)

    def estimate(
        self,
        provider: str,
        model: str,
        *,
        system: str,
        user: str,
        max_tokens: int,
    ) -> float:
        """Estimate the cost of a call from the prompt length and max_tokens."""
        return pricing.estimate_cost_usd(
            provider,
            model,
            prompt_tokens=estimate_prompt_tokens(system, user),
            max_tokens=max_tokens,
        )

    def reserve(
        self,
        provider: str,
        model: str,
        *,
        system: str,
        user: str,
        max_tokens: int,
        session_id: str | None = None,
    ) -> BudgetReservation:
        """Atomically check the caps and reserve the estimated cost.

        Raises BudgetExceeded without changing state when either cap would be
        exceeded. Nexus reservations cost $0 and do not touch the ledger.
        """
        estimate = self.estimate(
            provider, model, system=system, user=user, max_tokens=max_tokens
        )
        reservation = BudgetReservation(
            provider=provider,
            session_id=session_id,
            day=self._today(),
            estimated_usd=estimate,
        )
        if estimate <= 0:
            return reservation
        with self._lock:
            if session_id is not None:
                limit = self._session_limits.get(session_id, self.max_session_usd)
                committed = self._session_spent.get(
                    session_id, 0.0
                ) + self._session_reserved.get(session_id, 0.0)
                if committed + estimate > limit:
                    raise BudgetExceeded(
                        f"session budget exceeded: ${committed:.4f} committed + "
                        f"${estimate:.4f} estimated > ${limit:.2f} limit"
                    )
            if provider in LEDGER_PROVIDERS:
                with _file_lock(self.lock_path):
                    ledger = self._read_ledger()
                    entry = _day_entry(ledger, reservation.day)
                    spent = float(entry.get(provider, 0.0))
                    if spent + estimate > self.daily_usd:
                        raise BudgetExceeded(
                            f"daily {provider} budget exceeded: ${spent:.4f} committed + "
                            f"${estimate:.4f} estimated > ${self.daily_usd:.2f} limit"
                        )
                    entry[provider] = _clean(spent + estimate)
                    self._write_ledger(ledger)
            if session_id is not None:
                self._session_reserved[session_id] = _clean(
                    self._session_reserved.get(session_id, 0.0) + estimate
                )
        return reservation

    def reconcile(
        self,
        reservation: BudgetReservation | None,
        actual_usd: float | None = None,
        *,
        charge_estimate: bool = False,
    ) -> None:
        """Replace a reservation with actual usage or release it.

        ``actual_usd=None`` releases the estimate (failed call). With
        ``charge_estimate=True`` the estimate is kept as spend (a paid response
        arrived without usage metadata). Safe to call more than once.
        """
        if reservation is None:
            return
        with self._lock:
            if reservation.reconciled:
                return
            reservation.reconciled = True
            estimate = max(0.0, reservation.estimated_usd)
            if actual_usd is not None:
                final = max(0.0, float(actual_usd))
            elif charge_estimate:
                final = estimate
            else:
                final = 0.0
            if reservation.session_id is not None:
                reserved = self._session_reserved.get(reservation.session_id, 0.0)
                self._session_reserved[reservation.session_id] = _clean(
                    max(0.0, reserved - estimate)
                )
                self._add_session_spend(
                    reservation.session_id, reservation.provider, final
                )
            if reservation.provider in LEDGER_PROVIDERS and (estimate or final):
                delta = final - estimate
                with _file_lock(self.lock_path):
                    ledger = self._read_ledger()
                    entry = _day_entry(ledger, reservation.day)
                    current = float(entry.get(reservation.provider, 0.0))
                    entry[reservation.provider] = _clean(current + delta)
                    self._write_ledger(ledger)

    def check(
        self,
        provider: str,
        model: str,
        *,
        system: str,
        user: str,
        max_tokens: int,
        session_id: str | None = None,
    ) -> None:
        """Raise BudgetExceeded if the call's estimate would cross a cap."""
        estimate = self.estimate(
            provider, model, system=system, user=user, max_tokens=max_tokens
        )
        if estimate <= 0:
            return
        if session_id is not None:
            with self._lock:
                limit = self._session_limits.get(session_id, self.max_session_usd)
                committed = self._session_spent.get(
                    session_id, 0.0
                ) + self._session_reserved.get(session_id, 0.0)
                if committed + estimate > limit:
                    raise BudgetExceeded(
                        f"session budget exceeded: ${committed:.4f} committed + "
                        f"${estimate:.4f} estimated > ${limit:.2f} limit"
                    )
        today = self._today()
        spent_today = self._daily_spend(provider, today)
        if spent_today + estimate > self.daily_usd:
            raise BudgetExceeded(
                f"daily {provider} budget exceeded: ${spent_today:.4f} committed + "
                f"${estimate:.4f} estimated > ${self.daily_usd:.2f} limit"
            )

    def record(
        self, provider: str, cost_usd: float, *, session_id: str | None = None
    ) -> None:
        """Record actual spend for a session and in the daily ledger."""
        cost = max(0.0, float(cost_usd))
        with self._lock:
            if session_id is not None:
                self._add_session_spend(session_id, provider, cost)
            if provider in LEDGER_PROVIDERS:
                self._add_daily_spend(provider, cost, self._today())

    def _read_ledger(self) -> dict:
        try:
            raw = self.spend_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        if not raw.strip():
            return {}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"spend ledger {self.spend_path} is not a JSON object")
        return data

    def _write_ledger(self, ledger: dict) -> None:
        self.spend_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.spend_path.parent,
            prefix=self.spend_path.name + ".",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(ledger, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_name, self.spend_path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _daily_spend(self, provider: str, day: str) -> float:
        ledger = self._read_ledger()
        entry = ledger.get(day, {})
        if not isinstance(entry, dict):
            return 0.0
        return float(entry.get(provider, 0.0))

    def _add_daily_spend(self, provider: str, cost: float, day: str) -> None:
        with _file_lock(self.lock_path):
            ledger = self._read_ledger()
            entry = _day_entry(ledger, day)
            entry[provider] = _clean(float(entry.get(provider, 0.0)) + cost)
            self._write_ledger(ledger)


_guards: dict[tuple[str, float, float], BudgetGuard] = {}


def guard_for(settings: Settings) -> BudgetGuard:
    """Return the process-wide guard for these settings."""
    spend_path = settings.data_dir / "spend.json"
    key = (str(spend_path), settings.max_session_usd, settings.daily_usd)
    guard = _guards.get(key)
    if guard is None:
        guard = BudgetGuard(
            spend_path,
            max_session_usd=settings.max_session_usd,
            daily_usd=settings.daily_usd,
        )
        _guards[key] = guard
    return guard


def reset_guards() -> None:
    """Clear the process-wide guard cache (tests)."""
    _guards.clear()
