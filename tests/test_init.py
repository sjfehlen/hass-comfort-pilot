"""Integration tests in a running Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.comfort_pilot.const import DOMAIN

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

STAT = "climate.stat"
CLIMATE = "climate.comfort_pilot"
STATUS = "sensor.comfort_pilot_status"
HOUSE = "sensor.comfort_pilot_house_temperature"
SENSORS = ["sensor.alpha", "sensor.beta", "sensor.gamma"]


@pytest.fixture(autouse=True)
def no_panel():
    import custom_components.comfort_pilot  # noqa: F401

    with patch("custom_components.comfort_pilot.async_register_panel"), patch(
        "custom_components.comfort_pilot.async_unregister_panel"
    ):
        yield


def set_stat(hass, mode="heat", setpoint=70.0, current=75.0, action="idle"):
    hass.states.async_set(
        STAT,
        mode,
        {
            "hvac_modes": ["off", "heat", "cool", "heat_cool"],
            "current_temperature": current,
            "temperature": setpoint if mode != "off" else None,
            "min_temp": 32,
            "max_temp": 122,
            "hvac_action": action,
            "current_humidity": 30,
        },
    )


def set_temps(hass, living=75.0, office=65.0, bed=61.0):
    for entity, value in zip(SENSORS, (living, office, bed)):
        hass.states.async_set(
            entity, str(value), {"unit_of_measurement": "°F", "device_class": "temperature"}
        )


async def tick(hass, freezer, minutes: float = 1) -> None:
    steps = max(1, int(minutes))
    for _ in range(steps):
        freezer.tick(timedelta(minutes=minutes / steps))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


@pytest.fixture
async def calls(hass):
    assert await async_setup_component(hass, "climate", {})
    return {
        "set_temperature": async_mock_service(hass, "climate", "set_temperature"),
        "set_hvac_mode": async_mock_service(hass, "climate", "set_hvac_mode"),
    }


async def setup(hass, freezer, calls, when=datetime(2026, 12, 21, 10, 0)):
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(dt_util.as_utc(when.replace(tzinfo=dt_util.get_default_time_zone())))
    set_stat(hass)
    set_temps(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Comfort Pilot",
        data={"thermostat": STAT, "sensors": SENSORS},
        unique_id=STAT,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def pilot(hass):
    return next(iter(hass.data[DOMAIN].values()))


async def test_config_flow(hass: HomeAssistant) -> None:
    set_stat(hass)
    set_temps(hass)
    with patch("custom_components.comfort_pilot.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"thermostat": STAT, "sensors": SENSORS[:2]}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"thermostat": STAT, "sensors": SENSORS[:2]}


async def test_setup_computes_house_and_drives_thermostat(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    state = hass.states.get(CLIMATE)
    assert state.state == "heat_cool"  # auto
    assert state.attributes["current_temperature"] == pytest.approx(67.0)
    assert state.attributes["target_temp_low"] == 68
    assert state.attributes["target_temp_high"] == 75
    assert float(hass.states.get(HOUSE).state) == pytest.approx(67.0)
    assert hass.states.get(STATUS).state == "schedule"
    # thermostat reads 8° warm -> setpoint pushed up, capped at target + 7
    assert calls["set_temperature"][-1].data == {"entity_id": STAT, "temperature": 75.0}
    assert hass.states.get("sensor.comfort_pilot_thermostat_setpoint").state == "75.0"


async def test_rate_limited_writes(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    set_stat(hass, setpoint=75.0)
    n = len(calls["set_temperature"])
    set_temps(hass, living=75, office=67, bed=66)  # house warms: setpoint should drop
    await tick(hass, freezer, 2)
    assert len(calls["set_temperature"]) == n  # under min_write_minutes
    await tick(hass, freezer, 4)
    assert len(calls["set_temperature"]) == n + 1
    assert calls["set_temperature"][-1].data["temperature"] < 75


async def test_manual_thermostat_change_learns_and_holds(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    set_stat(hass, setpoint=75.0)  # echo of our own write: ignored
    await hass.async_block_till_done()
    assert p.state["hold"] is None

    await tick(hass, freezer, 2)
    set_stat(hass, setpoint=77.0)  # someone turns it up 2°
    await hass.async_block_till_done()
    assert p.state["hold"]["heat"] == pytest.approx(70)
    assert hass.states.get(STATUS).state == "hold"
    assert p.profiles["heat"]["weekday"][10] == pytest.approx(68.6)
    assert p.profiles["heat"]["weekend"][10] == 68
    assert p.samples[-1]["source"] == "thermostat"
    assert any("by hand" in e["message"] for e in p.events)

    await tick(hass, freezer, 121)
    assert p.state["hold"] is None
    assert hass.states.get(STATUS).state == "schedule"


async def test_hand_change_right_after_our_write_still_counts(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    set_stat(hass, setpoint=75.0)  # our write echoing back
    await hass.async_block_till_done()
    assert p.state["hold"] is None
    freezer.tick(timedelta(seconds=20))
    set_stat(hass, setpoint=73.0)  # someone turns it down 20 s later
    await hass.async_block_till_done()
    assert p.state["hold"]["heat"] == pytest.approx(66)


async def test_update_settings_service_merges(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    await hass.services.async_call(
        DOMAIN,
        "update_settings",
        {"settings": {"checks": {"targets": ["mobile_app_phone"]}, "away": {"enabled": True}}},
        blocking=True,
    )
    assert p.settings["checks"]["targets"] == ["mobile_app_phone"]
    assert p.settings["checks"]["enabled"] is True  # untouched keys kept
    assert p.settings["away"]["enabled"] is True
    assert len(p.settings["rooms"]) == 3

    with pytest.raises(Exception):
        await hass.services.async_call(
            DOMAIN, "update_settings", {"settings": {"limits": {"min": 90}}}, blocking=True
        )
    assert p.settings["limits"]["min"] == 60


async def test_feedback_buttons_and_resume(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.comfort_pilot_too_cold"}, blocking=True
    )
    assert p.state["hold"]["heat"] == 69  # max(68, 67) + 1
    assert hass.states.get(CLIMATE).attributes["target_temp_low"] == 69
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.comfort_pilot_resume_schedule"}, blocking=True
    )
    assert p.state["hold"] is None

    await hass.services.async_call(DOMAIN, "feedback", {"kind": "just_right"}, blocking=True)
    assert p.state["hold"] is None
    assert p.samples[-1]["weight"] == 0.5


async def test_climate_set_temperature_and_modes(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    # climate.* services are mocked for the fake thermostat, so call the entity directly
    entity = hass.data["climate"].get_entity(CLIMATE)
    await entity.async_set_hvac_mode("heat")
    await entity.async_set_temperature(temperature=71)
    await hass.async_block_till_done()
    state = hass.states.get(CLIMATE)
    assert state.state == "heat"
    assert state.attributes["temperature"] == 71
    assert p.state["hold"]["heat"] == 71

    await entity.async_set_hvac_mode("heat_cool")
    await entity.async_set_temperature(target_temp_low=69, target_temp_high=76)
    await hass.async_block_till_done()
    assert p.state["hold"]["heat"] == 69 and p.state["hold"]["cool"] == 76

    await entity.async_set_hvac_mode("off")
    await hass.async_block_till_done()
    assert calls["set_hvac_mode"][-1].data == {"entity_id": STAT, "hvac_mode": "off"}
    assert hass.states.get(STATUS).state == "off"


async def test_too_hot_in_heat_mode_turns_heat_down_never_cools(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    await p.async_set_mode("heat")
    set_temps(hass, 76, 76, 76)  # warm house, thermostat reads 75
    set_stat(hass, setpoint=75.0)
    await tick(hass, freezer, 6)
    for _ in range(3):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.comfort_pilot_too_hot"}, blocking=True
        )
        await tick(hass, freezer, 1)
    assert p.snapshot["mode"] == "heat"
    assert all(c.data.get("hvac_mode", "heat") == "heat" for c in calls["set_temperature"])
    assert all(c.data["hvac_mode"] != "cool" for c in calls["set_hvac_mode"])
    last = calls["set_temperature"][-1].data["temperature"]
    assert last < 75  # setpoint below the thermostat's reading: the furnace stays off


async def test_thermostat_turned_off_by_hand(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    await tick(hass, freezer, 2)
    set_stat(hass, mode="off")
    await hass.async_block_till_done()
    assert pilot(hass).state["pilot_mode"] == "off"
    assert hass.states.get(CLIMATE).state == "off"
    await tick(hass, freezer, 2)
    set_stat(hass, mode="heat", setpoint=70)
    await hass.async_block_till_done()
    assert pilot(hass).state["pilot_mode"] == "heat"


async def test_auto_switches_to_cool_after_dwell(hass, freezer, calls) -> None:
    hass.states.async_set("sensor.outside", "33", {"unit_of_measurement": "°F"})
    await setup(hass, freezer, calls)
    p = pilot(hass)
    await p.async_update_settings({**p.settings, "outdoor_sensor": "sensor.outside"})
    assert p.snapshot["mode"] == "heat"
    hass.states.async_set("sensor.outside", "90", {"unit_of_measurement": "°F"})
    set_temps(hass, 80, 80, 80)
    await tick(hass, freezer, 30)
    assert p.snapshot["mode"] == "heat"  # dwell not met
    await tick(hass, freezer, 31)
    assert p.snapshot["mode"] == "cool"
    last = calls["set_temperature"][-1].data
    assert last["hvac_mode"] == "cool"


async def test_window_pause(hass, freezer, calls) -> None:
    hass.states.async_set("binary_sensor.window", "off")
    await setup(hass, freezer, calls)
    p = pilot(hass)
    window = {**p.settings["window"], "enabled": True, "sensors": ["binary_sensor.window"]}
    await p.async_update_settings({**p.settings, "window": window})
    set_stat(hass, setpoint=75)
    hass.states.async_set("binary_sensor.window", "on")
    await tick(hass, freezer, 6)
    assert calls["set_hvac_mode"][-1].data["hvac_mode"] == "off"
    assert hass.states.get(STATUS).state == "window_open"
    set_stat(hass, mode="off")
    hass.states.async_set("binary_sensor.window", "off")
    await tick(hass, freezer, 3)
    assert hass.states.get(STATUS).state == "schedule"
    assert calls["set_temperature"][-1].data["hvac_mode"] == "heat"


async def test_away_setback(hass, freezer, calls) -> None:
    hass.states.async_set("person.a", "home")
    await setup(hass, freezer, calls)
    p = pilot(hass)
    away = {**p.settings["away"], "enabled": True, "people": ["person.a"]}
    await p.async_update_settings({**p.settings, "away": away})
    hass.states.async_set("person.a", "not_home")
    await tick(hass, freezer, 16)
    assert hass.states.get(STATUS).state == "away"
    assert p.snapshot["targets"]["heat"] == 62


async def test_disabled_leaves_thermostat_alone(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.comfort_pilot_control_thermostat"}, blocking=True
    )
    n = len(calls["set_temperature"]) + len(calls["set_hvac_mode"])
    set_temps(hass, 60, 60, 60)
    await tick(hass, freezer, 20)
    assert len(calls["set_temperature"]) + len(calls["set_hvac_mode"]) == n
    assert hass.states.get(STATUS).state == "paused"


async def test_period_weights(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    p = pilot(hass)
    periods = p.settings["periods"]
    work = next(x for x in periods if x["id"] == "work")
    work["weights"] = {"beta": 4, "gamma": 0}
    await p.async_update_settings({**p.settings, "periods": periods})
    assert p.snapshot["house_raw"] == pytest.approx((75 + 65 * 4) / 5)


async def test_websocket(hass, hass_ws_client, freezer, calls) -> None:
    client = await hass_ws_client(hass)
    await setup(hass, freezer, calls)
    await client.send_json({"id": 1, "type": "comfort_pilot/subscribe"})
    assert (await client.receive_json())["success"]
    event = (await client.receive_json())["event"]
    assert event["snapshot"]["house_temperature"] == pytest.approx(67)
    assert len(event["profiles"]["heat"]["weekday"]) == 24
    assert event["entities"]["house_temperature"] == HOUSE

    await client.send_json(
        {"id": 2, "type": "comfort_pilot/schedule/set", "profile": "heat", "day": "weekday", "hour": 10, "value": 70}
    )
    msg = await client.receive_json()
    while msg.get("type") == "event":
        msg = await client.receive_json()
    assert msg["success"]
    assert pilot(hass).profiles["heat"]["weekday"][10] == 70

    bad = {**pilot(hass).settings, "limits": {"min": 80, "max": 60, "max_offset": 7}}
    await client.send_json({"id": 3, "type": "comfort_pilot/settings", "settings": bad})
    msg = await client.receive_json()
    while msg.get("type") == "event":
        msg = await client.receive_json()
    assert not msg["success"]

    await client.send_json({"id": 4, "type": "comfort_pilot/events"})
    msg = await client.receive_json()
    while msg.get("type") == "event":
        msg = await client.receive_json()
    assert any(e["kind"] == "schedule" for e in msg["result"]["events"])


def add_phone(hass, name: str, location: str) -> str:
    """A mobile_app phone with a device tracker; returns the tracker entity id."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    entry = MockConfigEntry(domain="mobile_app", data={"device_name": name}, title=name)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mobile_app", name)}, name=name
    )
    ent = er.async_get(hass).async_get_or_create(
        "device_tracker", "mobile_app", f"{name}_location", device_id=device.id, config_entry=entry
    )
    hass.states.async_set(ent.entity_id, location)
    return ent.entity_id


async def test_comfort_check_only_to_phones_at_home(hass, freezer, calls) -> None:
    mine = async_mock_service(hass, "notify", "mobile_app_my_phone")
    theirs = async_mock_service(hass, "notify", "mobile_app_their_phone")
    my_tracker = add_phone(hass, "My Phone", "not_home")
    add_phone(hass, "Their Phone", "not_home")
    await setup(hass, freezer, calls, when=datetime(2026, 12, 21, 8, 0))
    p = pilot(hass)
    checks = {
        **p.settings["checks"],
        "targets": ["mobile_app_my_phone", "mobile_app_their_phone"],
        "per_day": 1,
    }
    await p.async_update_settings({**p.settings, "checks": checks})
    await tick(hass, freezer, 60 * 9)  # 17:00: past today's check time, both away
    assert not mine and not theirs

    hass.states.async_set(my_tracker, "home")
    await tick(hass, freezer, 2)
    assert len(mine) == 1 and not theirs
    actions = [a["action"] for a in mine[0].data["data"]["actions"]]
    assert actions == ["COMFORT_PILOT_TOO_COLD", "COMFORT_PILOT_JUST_RIGHT", "COMFORT_PILOT_TOO_HOT"]
    assert any(e["message"] == "Comfort check sent to My Phone" for e in p.events)

    hass.bus.async_fire("mobile_app_notification_action", {"action": "COMFORT_PILOT_TOO_HOT"})
    await hass.async_block_till_done()
    assert p.state["hold"] is not None
    assert p.samples[-1]["source"] == "too_hot"
    assert not theirs  # the clear only goes to phones that were asked
    await tick(hass, freezer, 60 * 3)
    assert len([n for n in mine if n.data.get("message") != "clear_notification"]) == 1


async def test_comfort_check_skips_phone_without_location(hass, freezer, calls) -> None:
    notes = async_mock_service(hass, "notify", "mobile_app_phone")
    hass.states.async_set("person.a", "home")
    await setup(hass, freezer, calls, when=datetime(2026, 12, 21, 8, 0))
    p = pilot(hass)
    checks = {**p.settings["checks"], "targets": ["mobile_app_phone"], "per_day": 1}
    await p.async_update_settings({**p.settings, "checks": checks})
    await tick(hass, freezer, 60 * 12)
    assert not notes


async def test_climate_uses_comfort_pilot_more_info(hass, freezer, calls) -> None:
    await setup(hass, freezer, calls)
    state = hass.states.get("climate.comfort_pilot")
    assert state.attributes["custom_ui_more_info"] == "comfort-pilot-more-info"


async def test_reconfigure_keeps_learning(hass, freezer, calls) -> None:
    entry = await setup(hass, freezer, calls)
    p = pilot(hass)
    await p.async_update_settings({**p.settings, "hold_minutes": 90})
    p.profiles["heat"]["weekday"][10] = 71.5
    assert p.state["last_written"] is not None
    hass.states.async_set("climate.new_stat", "heat", hass.states.get(STAT).attributes)
    hass.states.async_remove(STAT)

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"thermostat": "climate.new_stat"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {"thermostat": "climate.new_stat", "sensors": SENSORS}
    assert entry.unique_id == "climate.new_stat"
    p = pilot(hass)
    assert p.thermostat == "climate.new_stat"
    assert p.settings["hold_minutes"] == 90
    assert p.profiles["heat"]["weekday"][10] == 71.5
    assert calls["set_temperature"][-1].data["entity_id"] == "climate.new_stat"

