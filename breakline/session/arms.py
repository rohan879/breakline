"""Resolve the shared session arm presets without changing explicit overrides."""

from breakline.config import Settings
from breakline.contracts import ArmConfig


def resolve_arm(arm: ArmConfig, settings: Settings) -> ArmConfig:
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
