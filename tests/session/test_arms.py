import pytest

from breakline.config import Settings
from breakline.contracts import ArmConfig
from breakline.session.arms import resolve_arm


@pytest.mark.parametrize(
    "arm,expected",
    [
        ("ultrafast", ("fireworks", "proposer", True, True, 1.50)),
        ("standard", ("fireworks", "standard", True, False, 1.50)),
        ("frontier", ("anthropic", "claude-opus-5-5", True, False, 4.00)),
        ("oneshot", ("fireworks", "proposer", False, False, 1.50)),
        ("nothing", ("none", None, False, False, 0.00)),
    ],
)
def test_arm_presets(arm, expected):
    settings = Settings(
        _env_file=None,
        proposer_model="proposer",
        standard_model="standard",
        max_session_usd=1.50,
    )
    resolved = resolve_arm(ArmConfig(arm_id=arm), settings)
    assert (
        resolved.provider,
        resolved.proposer_model,
        resolved.feedback,
        resolved.escalation,
        resolved.max_session_usd,
    ) == expected
    assert (
        resolved.rounds,
        resolved.strategists,
        resolved.schemes_per_call,
        resolved.verify_top,
    ) == (8, 4, 4, 4)


def test_explicit_benchmark_flags_and_zero_cap_are_preserved():
    arm = ArmConfig(
        arm_id="ultrafast", escalation=False, feedback=False, max_session_usd=0, seed=2
    )
    resolved = resolve_arm(arm, Settings(_env_file=None))
    assert resolved.escalation is False and resolved.feedback is False
    assert resolved.max_session_usd == 0 and resolved.seed == 2
