"""Controller maths."""

import pytest

from custom_components.comfort_pilot.const import default_settings
from custom_components.comfort_pilot.controller import (
    choose_mode,
    compute_setpoint,
    feedback_desired,
    resolve_targets,
    round_step,
    should_write,
    update_bias,
)

S = default_settings()


def test_resolve_targets_schedule_clamped_and_gap():
    heat, cool = resolve_targets(70, 71, S, hold=None, away=False)
    assert (heat, cool) == (70, 72)  # gap of 2 enforced
    heat, cool = resolve_targets(50, 99, S, hold=None, away=False)
    assert (heat, cool) == (60, 80)


def test_resolve_targets_hold_beats_away_beats_schedule():
    assert resolve_targets(68, 75, S, hold=None, away=True) == (62, 80)
    assert resolve_targets(68, 75, S, hold={"heat": 71, "cool": None}, away=True) == (71, 80)
    assert resolve_targets(68, 75, S, hold={"heat": None, "cool": 73}, away=False) == (68, 73)


def test_resolve_targets_hold_pushes_other_side_for_gap():
    heat, cool = resolve_targets(68, 72, S, hold={"heat": 72, "cool": None}, away=False)
    assert (heat, cool) == (72, 74)
    heat, cool = resolve_targets(68, 72, S, hold={"heat": None, "cool": 67}, away=False)
    assert (heat, cool) == (65, 67)


def test_choose_mode_forced_and_off():
    assert choose_mode("off", "heat", 70, 30, 68, 75, 999, S) == "off"
    assert choose_mode("cool", "heat", 70, 30, 68, 75, 0, S) == "cool"


def test_choose_mode_auto_initial_from_outdoor():
    assert choose_mode("auto", None, 70, 30, 68, 75, 0, S) == "heat"
    assert choose_mode("auto", None, 70, 90, 68, 75, 0, S) == "cool"
    # mild outside: decided by indoor
    assert choose_mode("auto", None, 77, 72, 68, 75, 0, S) == "cool"
    assert choose_mode("auto", None, 70, 72, 68, 75, 0, S) == "heat"
    assert choose_mode("auto", None, 70, None, 68, 75, 0, S) == "heat"


def test_choose_mode_auto_switching_needs_margin_outdoor_and_dwell():
    # hot inside, warm outside, dwell met -> cool
    assert choose_mode("auto", "heat", 77, 80, 68, 75, 61, S) == "cool"
    # dwell not met
    assert choose_mode("auto", "heat", 77, 80, 68, 75, 30, S) == "heat"
    # inside the margin
    assert choose_mode("auto", "heat", 76, 80, 68, 75, 61, S) == "heat"
    # freezing outside: sun on the sensor, don't start the AC
    assert choose_mode("auto", "heat", 77, 30, 68, 75, 61, S) == "heat"
    # back to heat
    assert choose_mode("auto", "cool", 66, 50, 68, 75, 61, S) == "heat"
    assert choose_mode("auto", "cool", 66, 90, 68, 75, 61, S) == "cool"


def test_compute_setpoint_compensates_thermostat_position():
    # thermostat reads 75, house 65, want 70 -> push to 80, clamped to 77
    assert compute_setpoint(70, 65, 75, 0, S, 1, 32, 122) == 77
    # small offset passes through, rounded
    assert compute_setpoint(70, 69, 71.4, 0, S, 1, 32, 122) == 72
    # bias adds
    assert compute_setpoint(70, 70, 70, 1.6, S, 1, 32, 122) == 72
    # thermostat limits
    assert compute_setpoint(70, 65, 75, 0, S, 1, 50, 74) == 74


def test_compute_setpoint_without_house_temp_is_target():
    assert compute_setpoint(70, None, 75, 2, S, 1, 32, 122) == 70


def test_round_step():
    assert round_step(71.4, 1) == 71
    assert round_step(21.3, 0.5) == 21.5


def test_update_bias_integrates_and_clamps():
    b = update_bias(0, 70, 69, 1, S, saturated=False)
    assert b == pytest.approx(0.01)
    b = update_bias(2.99, 70, 68, 10, S, saturated=False)
    assert b == 3.0
    # anti-windup: saturated in the direction of the error -> unchanged
    assert update_bias(1.0, 70, 69, 1, S, saturated=True) == 1.0
    # far from target (transient): don't integrate
    assert update_bias(1.0, 70, 60, 1, S, saturated=False) == 1.0


def test_should_write():
    assert should_write(72, 71, 10, S, 1, force=False)
    assert not should_write(72, 71, 2, S, 1, force=False)  # too soon
    assert should_write(72, 71, 2, S, 1, force=True)
    assert not should_write(71.2, 71, 100, S, 1, force=False)  # under a step
    assert should_write(72, None, 0, S, 1, force=False)  # thermostat had no setpoint


def test_feedback_desired():
    assert feedback_desired("too_hot", target=70, house=72, step=1) == 69
    assert feedback_desired("too_hot", target=70, house=68, step=1) == 67
    assert feedback_desired("too_cold", target=70, house=68, step=1) == 71
    assert feedback_desired("too_cold", target=70, house=72, step=1) == 73
    assert feedback_desired("just_right", target=70, house=68.5, step=1) == 68.5
    assert feedback_desired("too_cold", target=70, house=None, step=1) == 71


def test_choose_mode_auto_never_switches_without_outdoor():
    assert choose_mode("auto", "heat", 85, None, 68, 75, 999, S) == "heat"
    assert choose_mode("auto", "cool", 55, None, 68, 75, 999, S) == "cool"


def test_choose_mode_heat_never_cools():
    assert choose_mode("heat", "heat", 90, 100, 68, 75, 999, S) == "heat"
