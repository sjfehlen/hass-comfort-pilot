"""Settings validation and merging."""

from __future__ import annotations

import copy
import re
from typing import Any

import voluptuous as vol

from .const import default_settings

HHMM = vol.All(str, vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"))
NUM = vol.Coerce(float)
POS_INT = vol.All(vol.Coerce(int), vol.Range(min=0))
ENTITY_ID = vol.All(str, vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+$"))
ROOM_ID = vol.All(str, vol.Match(r"^[a-z0-9_]+$"))

ROOM = vol.Schema(
    {
        vol.Required("id"): ROOM_ID,
        vol.Required("name"): str,
        vol.Required("sensors"): [ENTITY_ID],
    }
)
PERIOD = vol.Schema(
    {
        vol.Required("id"): ROOM_ID,
        vol.Required("name"): str,
        vol.Required("start"): HHMM,
        vol.Required("end"): HHMM,
        vol.Required("days"): [vol.All(vol.Coerce(int), vol.Range(min=0, max=6))],
        vol.Required("weights"): {ROOM_ID: vol.All(NUM, vol.Range(min=0, max=10))},
    }
)

SCHEMA = vol.Schema(
    {
        vol.Required("rooms"): [ROOM],
        vol.Required("periods"): [PERIOD],
        vol.Required("limits"): {
            vol.Required("min"): NUM,
            vol.Required("max"): NUM,
            vol.Required("max_offset"): vol.All(NUM, vol.Range(min=0, max=20)),
        },
        vol.Required("defaults"): {vol.Required("heat"): NUM, vol.Required("cool"): NUM},
        vol.Required("min_gap"): vol.All(NUM, vol.Range(min=0, max=10)),
        vol.Required("switch_margin"): vol.All(NUM, vol.Range(min=0, max=10)),
        vol.Required("min_dwell_minutes"): POS_INT,
        vol.Required("hold_minutes"): vol.All(vol.Coerce(int), vol.Range(min=5, max=1440)),
        vol.Required("feedback_step"): vol.All(NUM, vol.Range(min=0.1, max=5)),
        vol.Required("learning_enabled"): bool,
        vol.Required("learning_rate"): vol.All(NUM, vol.Range(min=0.01, max=1)),
        vol.Required("min_write_minutes"): POS_INT,
        vol.Required("stale_minutes"): vol.All(vol.Coerce(int), vol.Range(min=5)),
        vol.Required("smoothing"): vol.All(NUM, vol.Range(min=0.05, max=1)),
        vol.Required("outdoor_sensor"): vol.Any(None, ENTITY_ID),
        vol.Required("bias"): {
            vol.Required("ki"): vol.All(NUM, vol.Range(min=0, max=1)),
            vol.Required("max"): vol.All(NUM, vol.Range(min=0, max=10)),
        },
        vol.Required("away"): {
            vol.Required("enabled"): bool,
            vol.Required("people"): [ENTITY_ID],
            vol.Required("delay_minutes"): POS_INT,
            vol.Required("heat"): NUM,
            vol.Required("cool"): NUM,
        },
        vol.Required("window"): {
            vol.Required("enabled"): bool,
            vol.Required("sensors"): [ENTITY_ID],
            vol.Required("open_minutes"): POS_INT,
            vol.Required("close_minutes"): POS_INT,
        },
        vol.Required("checks"): {
            vol.Required("enabled"): bool,
            vol.Required("targets"): [vol.All(str, vol.Match(r"^[a-z0-9_]+$"))],
            vol.Required("per_day"): vol.All(vol.Coerce(int), vol.Range(min=0, max=6)),
            vol.Required("start"): HHMM,
            vol.Required("end"): HHMM,
        },
    }
)


def deep_merge(base: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """``new`` over ``base``; nested dicts merge, everything else replaces."""
    out = copy.deepcopy(base)
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key != "weights":
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def validate_settings(
    settings: dict[str, Any], celsius: bool = False
) -> dict[str, Any]:
    """Fill missing keys from the defaults, validate, check consistency."""
    merged = deep_merge(default_settings(celsius), settings)
    valid = SCHEMA(merged)
    if valid["limits"]["min"] >= valid["limits"]["max"]:
        raise vol.Invalid("limits.min must be below limits.max")
    ids = [r["id"] for r in valid["rooms"]]
    if len(ids) != len(set(ids)):
        raise vol.Invalid("room ids must be unique")
    pids = [p["id"] for p in valid["periods"]]
    if len(pids) != len(set(pids)):
        raise vol.Invalid("period ids must be unique")
    for period in valid["periods"]:
        period["weights"] = {k: v for k, v in period["weights"].items() if k in ids}
    return valid


def slugify_id(text: str) -> str:
    """Lower-case id from a name."""
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug or "room"
