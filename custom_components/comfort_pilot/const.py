"""Constants and default settings for Comfort Pilot."""

from __future__ import annotations

import copy
from typing import Any

DOMAIN = "comfort_pilot"
NAME = "Comfort Pilot"

CONF_THERMOSTAT = "thermostat"
CONF_SENSORS = "sensors"

STORAGE_VERSION = 1

# Comfort Pilot's own modes (climate entity: heat_cool == auto).
MODE_OFF = "off"
MODE_HEAT = "heat"
MODE_COOL = "cool"
MODE_AUTO = "auto"
PILOT_MODES = [MODE_OFF, MODE_HEAT, MODE_COOL, MODE_AUTO]

PROFILE_HEAT = "heat"
PROFILE_COOL = "cool"
PROFILES = [PROFILE_HEAT, PROFILE_COOL]

STATUS_SCHEDULE = "schedule"
STATUS_HOLD = "hold"
STATUS_AWAY = "away"
STATUS_WINDOW = "window_open"
STATUS_PAUSED = "paused"
STATUS_OFF = "off"
STATUS_NO_SENSORS = "no_sensors"
STATUSES = [
    STATUS_SCHEDULE,
    STATUS_HOLD,
    STATUS_AWAY,
    STATUS_WINDOW,
    STATUS_PAUSED,
    STATUS_OFF,
    STATUS_NO_SENSORS,
]

# Learning sample sources
SRC_THERMOSTAT = "thermostat"
SRC_TARGET = "target"
SRC_TOO_HOT = "too_hot"
SRC_TOO_COLD = "too_cold"
SRC_JUST_RIGHT = "just_right"
SRC_SCHEDULE_EDIT = "schedule_edit"

FEEDBACK_KINDS = [SRC_TOO_HOT, SRC_TOO_COLD, SRC_JUST_RIGHT]

SIGNAL_UPDATE = f"{DOMAIN}_update"
EVENT_LOG_SIZE = 1000
SAMPLE_LOG_SIZE = 500

# Changes this soon after one of our writes are taken to be ours.
WRITE_GRACE_SECONDS = 90
CONTROL_INTERVAL_SECONDS = 60

NOTIFY_ACTION_PREFIX = "COMFORT_PILOT_"

# Settings in °F. Keys under TEMPERATURE_KEYS are absolute temperatures and
# DELTA_KEYS are differences; both are converted when HA uses °C.
DEFAULT_SETTINGS_F: dict[str, Any] = {
    "rooms": [],
    "periods": [
        {
            "id": "night",
            "name": "Night",
            "start": "22:00",
            "end": "06:00",
            "days": [0, 1, 2, 3, 4, 5, 6],
            "weights": {},
        },
        {
            "id": "morning",
            "name": "Morning",
            "start": "06:00",
            "end": "08:00",
            "days": [0, 1, 2, 3, 4, 5, 6],
            "weights": {},
        },
        {
            "id": "work",
            "name": "Work hours",
            "start": "08:00",
            "end": "17:00",
            "days": [0, 1, 2, 3, 4],
            "weights": {},
        },
        {
            "id": "evening",
            "name": "Evening",
            "start": "17:00",
            "end": "22:00",
            "days": [0, 1, 2, 3, 4, 5, 6],
            "weights": {},
        },
    ],
    "limits": {"min": 60.0, "max": 80.0, "max_offset": 7.0},
    "defaults": {"heat": 68.0, "cool": 75.0},
    "min_gap": 2.0,
    "switch_margin": 1.5,
    "min_dwell_minutes": 60,
    "hold_minutes": 120,
    "feedback_step": 1.0,
    "learning_enabled": True,
    "learning_rate": 0.3,
    "min_write_minutes": 5,
    "stale_minutes": 180,
    "smoothing": 0.3,
    "outdoor_sensor": None,
    "bias": {"ki": 0.01, "max": 3.0},
    "away": {
        "enabled": False,
        "people": [],
        "delay_minutes": 15,
        "heat": 62.0,
        "cool": 80.0,
    },
    "window": {
        "enabled": False,
        "sensors": [],
        "open_minutes": 5,
        "close_minutes": 2,
    },
    "checks": {
        "enabled": True,
        "targets": [],
        "per_day": 1,
        "start": "09:00",
        "end": "21:00",
    },
}

TEMPERATURE_KEYS = [
    ("limits", "min"),
    ("limits", "max"),
    ("defaults", "heat"),
    ("defaults", "cool"),
    ("away", "heat"),
    ("away", "cool"),
]
DELTA_KEYS = [
    ("limits", "max_offset"),
    ("min_gap",),
    ("switch_margin",),
    ("feedback_step",),
    ("bias", "max"),
]


def default_settings(celsius: bool = False) -> dict[str, Any]:
    """Fresh default settings in the system's temperature unit."""
    settings = copy.deepcopy(DEFAULT_SETTINGS_F)
    if not celsius:
        return settings
    for path in TEMPERATURE_KEYS:
        _convert(settings, path, lambda v: round((v - 32) * 5 / 9 * 2) / 2)
    for path in DELTA_KEYS:
        _convert(settings, path, lambda v: round(v * 5 / 9 * 2) / 2)
    settings["bias"]["ki"] = round(settings["bias"]["ki"] * 5 / 9, 4)
    return settings


def _convert(settings: dict, path: tuple[str, ...], fn) -> None:
    node = settings
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = fn(node[path[-1]])
