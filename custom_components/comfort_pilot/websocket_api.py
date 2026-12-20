"""Websocket API for the sidebar panel."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, FEEDBACK_KINDS, PILOT_MODES, PROFILES
from .learning import DAY_TYPES
from .notifications import available_notify_targets, target_home, target_name, tracker_for_target
from .pilot import ComfortPilot

ENTITY_KEYS = [
    "climate",
    "house_temperature",
    "target_temperature",
    "thermostat_setpoint",
    "thermostat_offset",
    "status",
]


def _pilot(hass: HomeAssistant) -> ComfortPilot | None:
    pilots = hass.data.get(DOMAIN) or {}
    return next(iter(pilots.values()), None)


def _entity_ids(hass: HomeAssistant, pilot: ComfortPilot) -> dict[str, str | None]:
    reg = er.async_get(hass)
    out = {}
    for key in ENTITY_KEYS:
        platform = "climate" if key == "climate" else "sensor"
        out[key] = reg.async_get_entity_id(platform, DOMAIN, f"{pilot.entry.entry_id}_{key}")
    return out


def full_payload(hass: HomeAssistant, pilot: ComfortPilot) -> dict[str, Any]:
    return {
        "snapshot": pilot.snapshot,
        "settings": pilot.settings,
        "profiles": pilot.profiles,
        "events": list(pilot.events)[-30:],
        "entities": _entity_ids(hass, pilot),
        "notify_targets": available_notify_targets(hass),
        "notify_home": {
            t: {
                "home": target_home(hass, t),
                "tracker": tracker_for_target(hass, t),
                "name": target_name(hass, t),
            }
            for t in available_notify_targets(hass)
        },
    }


@callback
def async_register(hass: HomeAssistant) -> None:
    for handler in (
        ws_subscribe,
        ws_events,
        ws_settings,
        ws_schedule_set,
        ws_schedule_reset,
        ws_feedback,
        ws_target,
        ws_hold_clear,
        ws_mode,
        ws_enabled,
    ):
        websocket_api.async_register_command(hass, handler)


def _no_pilot(connection, msg) -> None:
    connection.send_error(msg["id"], "not_loaded", "Comfort Pilot is not set up")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@websocket_api.async_response
async def ws_subscribe(hass, connection, msg) -> None:
    pilot = _pilot(hass)
    if pilot is None:
        _no_pilot(connection, msg)
        return

    @callback
    def _send() -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], full_payload(hass, pilot))
        )

    connection.subscriptions[msg["id"]] = pilot.add_listener(_send)
    connection.send_result(msg["id"])
    _send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/events",
        vol.Optional("limit", default=500): vol.All(int, vol.Range(min=1, max=1000)),
    }
)
@websocket_api.async_response
async def ws_events(hass, connection, msg) -> None:
    pilot = _pilot(hass)
    if pilot is None:
        _no_pilot(connection, msg)
        return
    limit = msg["limit"]
    connection.send_result(
        msg["id"],
        {"events": list(pilot.events)[-limit:], "samples": list(pilot.samples)[-limit:]},
    )


def _action(schema: dict, fn):
    @websocket_api.websocket_command(schema)
    @websocket_api.async_response
    async def handler(hass, connection, msg) -> None:
        pilot = _pilot(hass)
        if pilot is None:
            _no_pilot(connection, msg)
            return
        try:
            await fn(pilot, msg)
        except (vol.Invalid, ValueError) as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"])

    return handler


ws_settings = websocket_api.require_admin(
    _action(
        {vol.Required("type"): f"{DOMAIN}/settings", vol.Required("settings"): dict},
        lambda p, m: p.async_update_settings(m["settings"]),
    )
)
ws_schedule_set = _action(
    {
        vol.Required("type"): f"{DOMAIN}/schedule/set",
        vol.Required("profile"): vol.In(PROFILES),
        vol.Required("day"): vol.In(DAY_TYPES),
        vol.Required("hour"): vol.All(int, vol.Range(min=0, max=23)),
        vol.Required("value"): vol.Coerce(float),
    },
    lambda p, m: p.async_set_cell(m["profile"], m["day"], m["hour"], m["value"]),
)
ws_schedule_reset = websocket_api.require_admin(
    _action(
        {
            vol.Required("type"): f"{DOMAIN}/schedule/reset",
            vol.Optional("profile"): vol.In(PROFILES),
        },
        lambda p, m: p.async_reset_profiles(m.get("profile")),
    )
)
ws_feedback = _action(
    {vol.Required("type"): f"{DOMAIN}/feedback", vol.Required("kind"): vol.In(FEEDBACK_KINDS)},
    lambda p, m: p.async_feedback(m["kind"], source="panel"),
)
ws_target = _action(
    {
        vol.Required("type"): f"{DOMAIN}/target",
        vol.Required("value"): vol.Coerce(float),
        vol.Optional("profile"): vol.In(PROFILES),
    },
    lambda p, m: p.async_set_target(m["value"], m.get("profile")),
)
ws_hold_clear = _action(
    {vol.Required("type"): f"{DOMAIN}/hold/clear"},
    lambda p, m: p.async_clear_hold(),
)
ws_mode = _action(
    {vol.Required("type"): f"{DOMAIN}/mode", vol.Required("mode"): vol.In(PILOT_MODES)},
    lambda p, m: p.async_set_mode(m["mode"]),
)
ws_enabled = _action(
    {vol.Required("type"): f"{DOMAIN}/enabled", vol.Required("enabled"): bool},
    lambda p, m: p.async_set_enabled(m["enabled"]),
)
