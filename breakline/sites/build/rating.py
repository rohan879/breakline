"""Rating curve fit: stage = z0 + a * Q**b (SITES §4.9)."""

from __future__ import annotations

import math

import numpy as np

from breakline.contracts import RatingCurve

Z0_MIN_BELOW_M = 3.0
Z0_MARGIN_M = 0.05
Z0_STEP_M = 0.05
MIN_FLOW_FRACTION = 0.2
WARN_RMSE_M = 0.15
NULL_RATING_RMSE_M = 0.4


def fit_rating(pairs: list[tuple[float, float]]) -> tuple[RatingCurve, float]:
    """Fit ``stage = z0 + a * Q**b`` by z0 grid search and log-space least squares.

    Uses pairs with ``Q > 0.2 * max(Q)``. Returns the curve and the stage RMSE
    in metres.
    """
    if not pairs:
        raise ValueError("no (Q, stage) pairs to fit")
    q = np.array([p[0] for p in pairs], dtype=np.float64)
    stage = np.array([p[1] for p in pairs], dtype=np.float64)
    q_max = float(q.max())
    keep = q > MIN_FLOW_FRACTION * q_max
    q = q[keep]
    stage = stage[keep]
    if len(q) < 2:
        raise ValueError("not enough pairs above 20% of peak flow")
    log_q = np.log(q)
    min_stage = float(stage.min())

    best: tuple[float, RatingCurve] | None = None
    n_steps = int(round((Z0_MIN_BELOW_M - Z0_MARGIN_M) / Z0_STEP_M))
    for i in range(n_steps + 1):
        z0 = min_stage - Z0_MIN_BELOW_M + i * Z0_STEP_M
        if z0 >= min_stage:
            break
        log_stage = np.log(stage - z0)
        b, log_a = np.polyfit(log_q, log_stage, 1)
        a = math.exp(log_a)
        predicted = z0 + a * q**b
        rmse = float(np.sqrt(np.mean((stage - predicted) ** 2)))
        if best is None or rmse < best[0]:
            best = (rmse, RatingCurve(z0=round(z0, 6), a=a, b=float(b)))
    assert best is not None
    return best[1], best[0]


def rating_warnings(rmse: float) -> tuple[str | None, bool]:
    """Return (warning or None, whether the rating must be stored as null)."""
    if rmse > NULL_RATING_RMSE_M:
        return (
            f"rating RMSE {rmse:.3f} m exceeds {NULL_RATING_RMSE_M} m; rating set to null",
            True,
        )
    if rmse > WARN_RMSE_M:
        return f"rating RMSE {rmse:.3f} m exceeds {WARN_RMSE_M} m", False
    return None, False
