"""House temperature and periods."""

from datetime import datetime

import pytest

from custom_components.comfort_pilot.house import (
    active_periods,
    house_temperature,
    period_active,
    room_weights,
)

NIGHT = {"id": "night", "start": "22:00", "end": "06:00", "days": [0, 1, 2, 3, 4, 5, 6], "weights": {"bed": 3}}
WORK = {"id": "work", "start": "08:00", "end": "17:00", "days": [0, 1, 2, 3, 4], "weights": {"office": 4, "bed": 0}}
ROOMS = [
    {"id": "living", "name": "Living", "sensors": ["sensor.t1"]},
    {"id": "office", "name": "Office", "sensors": ["sensor.t2"]},
    {"id": "bed", "name": "Bed", "sensors": ["sensor.t3", "sensor.t4"]},
]

# 2026-12-21 is a Monday.
MON_10 = datetime(2026, 12, 21, 10, 0)
SAT_10 = datetime(2026, 12, 26, 10, 0)
MON_23 = datetime(2026, 12, 21, 23, 0)
TUE_03 = datetime(2026, 12, 22, 3, 0)


def test_period_simple_and_weekdays():
    assert period_active(WORK, MON_10)
    assert not period_active(WORK, SAT_10)
    assert not period_active(WORK, datetime(2026, 12, 21, 17, 0))  # end exclusive


def test_period_wraps_midnight_by_start_day():
    only_mon = {**NIGHT, "days": [0]}
    assert period_active(only_mon, MON_23)
    assert period_active(only_mon, TUE_03)  # Monday night continues into Tuesday
    assert not period_active(only_mon, datetime(2026, 12, 21, 3, 0))  # that's Sunday night


def test_room_weights_default_one_and_max_over_active():
    assert room_weights(ROOMS, []) == {"living": 1.0, "office": 1.0, "bed": 1.0}
    assert room_weights(ROOMS, [WORK]) == {"living": 1.0, "office": 4.0, "bed": 0.0}
    both = room_weights(ROOMS, [WORK, {**NIGHT, "weights": {"bed": 3}}])
    assert both["bed"] == 3.0


def test_active_periods():
    assert [p["id"] for p in active_periods([NIGHT, WORK], MON_10)] == ["work"]
    assert [p["id"] for p in active_periods([NIGHT, WORK], MON_23)] == ["night"]


def test_house_temperature_weighted_and_skips_missing():
    readings = {"sensor.t1": 75.0, "sensor.t2": 65.0, "sensor.t3": 60.0, "sensor.t4": 62.0}
    temp, rooms = house_temperature(ROOMS, readings, {"living": 1, "office": 4, "bed": 0})
    assert temp == pytest.approx((75 + 65 * 4) / 5)
    bed = next(r for r in rooms if r["id"] == "bed")
    assert bed["temperature"] == 61.0 and bed["weight"] == 0

    readings["sensor.t2"] = None
    temp, rooms = house_temperature(ROOMS, readings, {"living": 1, "office": 4, "bed": 1})
    assert temp == pytest.approx((75 + 61) / 2)
    assert next(r for r in rooms if r["id"] == "office")["temperature"] is None


def test_house_temperature_all_weights_zero_falls_back_to_plain_average():
    readings = {"sensor.t1": 70.0, "sensor.t2": 66.0}
    temp, _ = house_temperature(ROOMS[:2], readings, {"living": 0, "office": 0})
    assert temp == pytest.approx(68.0)


def test_house_temperature_none_when_nothing_usable():
    temp, _ = house_temperature(ROOMS, {}, {})
    assert temp is None


def test_suggest_weights_from_room_names():
    from custom_components.comfort_pilot.const import default_settings
    from custom_components.comfort_pilot.house import suggest_weights

    rooms = [
        {"id": "living_room", "name": "Living Room", "sensors": []},
        {"id": "office", "name": "Office", "sensors": []},
        {"id": "master_bedroom", "name": "Master Bedroom", "sensors": []},
        {"id": "master_bathroom", "name": "Master Bathroom", "sensors": []},
    ]
    periods = default_settings()["periods"]
    suggest_weights(rooms, periods)
    w = {p["id"]: p["weights"] for p in periods}
    assert w["night"] == {"office": 0.5, "master_bedroom": 3.0}
    assert w["morning"] == {"master_bedroom": 2.0, "master_bathroom": 2.0}
    assert w["work"] == {"office": 3.0, "master_bedroom": 0.5}
    assert w["evening"] == {"living_room": 3.0}
