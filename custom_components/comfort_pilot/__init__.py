"""Comfort Pilot: room-aware, learning control for an ordinary thermostat."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import area_registry as ar, config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import CONF_SENSORS, DOMAIN, FEEDBACK_KINDS, PROFILES, default_settings
from .house import suggest_weights
from .notifications import ComfortChecks
from .panel import async_register_panel, async_unregister_panel
from .pilot import ComfortPilot
from .settings import deep_merge, slugify_id
from .websocket_api import async_register as async_register_ws

PLATFORMS = [Platform.BUTTON, Platform.CLIMATE, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    hass.data.setdefault(DOMAIN, {})
    async_register_ws(hass)
    _register_services(hass)
    return True


def rooms_from_sensors(hass: HomeAssistant, sensors: list[str]) -> list[dict]:
    """One room per area (sensors without an area get a room each)."""
    ent_reg, dev_reg, area_reg = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    rooms: dict[str, dict] = {}
    for sensor in sensors:
        entry = ent_reg.async_get(sensor)
        area_id = entry.area_id if entry else None
        if entry and not area_id and entry.device_id:
            device = dev_reg.async_get(entry.device_id)
            area_id = device.area_id if device else None
        area = area_reg.async_get_area(area_id) if area_id else None
        if area:
            room_id, name = slugify_id(area.id), area.name
        else:
            state = hass.states.get(sensor)
            name = state.name if state else sensor
            room_id = slugify_id(sensor.split(".", 1)[1])
        rooms.setdefault(room_id, {"id": room_id, "name": name, "sensors": []})
        rooms[room_id]["sensors"].append(sensor)
    return list(rooms.values())


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    pilot = ComfortPilot(hass, entry)
    rooms = rooms_from_sensors(hass, entry.data.get(CONF_SENSORS, []))
    periods = default_settings()["periods"]
    suggest_weights(rooms, periods)
    initial = {"rooms": rooms, "periods": periods}
    outdoor = next(
        (
            e
            for e in ("sensor.pirateweather_temperature",)
            if hass.states.get(e) is not None
        ),
        None,
    ) or next(iter(sorted(hass.states.async_entity_ids("weather"))), None)
    initial["outdoor_sensor"] = outdoor
    await pilot.async_setup(initial)
    pilot.notifier = ComfortChecks(pilot)
    pilot.notifier.async_listen()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = pilot
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_register_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        pilot: ComfortPilot = hass.data[DOMAIN].pop(entry.entry_id)
        await pilot.async_unload()
        if not hass.data[DOMAIN]:
            async_unregister_panel(hass)
    return ok


def _pilot(hass: HomeAssistant) -> ComfortPilot:
    pilots = hass.data.get(DOMAIN) or {}
    if not pilots:
        raise vol.Invalid("Comfort Pilot is not set up")
    return next(iter(pilots.values()))


def _register_services(hass: HomeAssistant) -> None:
    async def feedback(call: ServiceCall) -> None:
        await _pilot(hass).async_feedback(call.data["kind"], source="service")

    async def set_hold(call: ServiceCall) -> None:
        await _pilot(hass).async_set_hold(
            call.data["temperature"], call.data.get("profile"), call.data.get("minutes")
        )

    async def clear_hold(call: ServiceCall) -> None:
        await _pilot(hass).async_clear_hold()

    hass.services.async_register(
        DOMAIN, "feedback", feedback, vol.Schema({vol.Required("kind"): vol.In(FEEDBACK_KINDS)})
    )
    hass.services.async_register(
        DOMAIN,
        "set_hold",
        set_hold,
        vol.Schema(
            {
                vol.Required("temperature"): vol.Coerce(float),
                vol.Optional("profile"): vol.In(PROFILES),
                vol.Optional("minutes"): vol.All(vol.Coerce(int), vol.Range(min=5, max=1440)),
            }
        ),
    )
    hass.services.async_register(DOMAIN, "clear_hold", clear_hold)

    async def update_settings(call: ServiceCall) -> None:
        """Merge a partial settings dict (same shape as the panel's) and save."""
        pilot = _pilot(hass)
        await pilot.async_update_settings(deep_merge(pilot.settings, dict(call.data["settings"])))

    async_register_admin_service(
        hass,
        DOMAIN,
        "update_settings",
        update_settings,
        vol.Schema({vol.Required("settings"): dict}),
    )
