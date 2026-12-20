"""Learned schedule profiles."""

from datetime import datetime

import pytest

from custom_components.comfort_pilot.learning import (
    apply_sample,
    day_type,
    new_profiles,
    set_cell,
    value_at,
)

MON = datetime(2026, 12, 21, 7, 0)  # Monday 07:00
SAT = datetime(2026, 12, 26, 7, 0)


def test_new_profiles_flat():
    p = new_profiles(68, 75)
    assert p["heat"]["weekday"] == [68.0] * 24
    assert p["cool"]["weekend"] == [75.0] * 24


def test_day_type():
    assert day_type(MON) == "weekday"
    assert day_type(SAT) == "weekend"


def test_value_at_interpolates_between_hours():
    p = new_profiles(68, 75)
    p["heat"]["weekday"][7] = 70
    p["heat"]["weekday"][8] = 72
    assert value_at(p, "heat", MON) == 70
    assert value_at(p, "heat", datetime(2026, 12, 21, 7, 30)) == pytest.approx(71)


def test_value_at_wraps_to_hour_zero():
    p = new_profiles(68, 75)
    p["heat"]["weekday"][23] = 66
    p["heat"]["weekday"][0] = 64
    assert value_at(p, "heat", datetime(2026, 12, 21, 23, 30)) == pytest.approx(65)


def test_sample_pulls_nearby_hours_most():
    p = new_profiles(68, 75)
    apply_sample(p, "heat", MON, 72, weight=1, rate=0.5, sigma=1.5, low=60, high=80)
    wk = p["heat"]["weekday"]
    assert wk[7] == pytest.approx(70)  # half way there
    assert 68 < wk[9] < wk[8] < wk[7]
    assert wk[19] == pytest.approx(68, abs=0.01)  # far away: untouched
    assert p["heat"]["weekend"] == [68.0] * 24  # other day type untouched
    assert p["cool"]["weekday"] == [75.0] * 24  # other profile untouched


def test_sample_wraps_around_midnight():
    p = new_profiles(68, 75)
    apply_sample(p, "heat", datetime(2026, 12, 21, 23, 0), 64, 1, 0.5, 1.5, 60, 80)
    assert p["heat"]["weekday"][0] < 68


def test_sample_clamped_to_limits():
    p = new_profiles(68, 75)
    for _ in range(30):
        apply_sample(p, "heat", MON, 95, 1, 0.9, 1.5, 60, 80)
    assert max(p["heat"]["weekday"]) <= 80


def test_repeated_samples_converge():
    p = new_profiles(68, 75)
    for _ in range(20):
        apply_sample(p, "heat", MON, 71, 1, 0.3, 1.5, 60, 80)
    assert p["heat"]["weekday"][7] == pytest.approx(71, abs=0.05)


def test_set_cell():
    p = new_profiles(68, 75)
    set_cell(p, "cool", "weekend", 14, 77.0, 60, 80)
    assert p["cool"]["weekend"][14] == 77.0
    set_cell(p, "cool", "weekend", 14, 99, 60, 80)
    assert p["cool"]["weekend"][14] == 80
