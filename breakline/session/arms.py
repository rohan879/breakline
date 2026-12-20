"""Resolve the shared session arm presets without changing explicit overrides."""

from breakline.baselines.common import SCHEMES_PER_ROUND, baseline_arm
from breakline.config import Settings
from breakline.contracts import ArmConfig


LIVE_BASELINES = frozenset({"random", "nsga"})


def resolve_arm(arm: ArmConfig, settings: Settings) -> ArmConfig:
    if arm.arm_id in LIVE_BASELINES:
        return baseline_arm(
            arm.arm_id,
            rounds=arm.rounds,
            schemes_per_call=SCHEMES_PER_ROUND,
            verify_top=4,
            seed=arm.seed,
        )
    proposer = settings.proposer_model
    limit = settings.max_session_usd
    presets = {
        "ultrafast": ("fireworks", proposer, True, True, limit),
        "standard": ("fireworks", settings.standard_model, True, False, limit),
        "frontier": ("anthropic", "claude-opus-5-5", True, False, 4.0),
        "oneshot": ("fireworks", proposer, False, False, limit),
    }
    preset = presets.get(arm.arm_id, ("none", None, False, False, 0.0))
    fields = ("provider", "proposer_model", "feedback", "escalation", "max_session_usd")
    return arm.model_copy(
        update={
            name: value
            for name, value in zip(fields, preset, strict=True)
            if getattr(arm, name) is None
        }
    )
