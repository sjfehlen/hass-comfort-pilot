"""Learned comfort schedule (no Home Assistant imports).

A profile ("heat" or "cool") holds 24 hourly targets for each day type
("weekday", "weekend"). Samples pull nearby hours toward the desired
temperature with a Gaussian spread that wraps around midnight.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

DAY_TYPES = ["weekday", "weekend"]

Profiles = dict[str, dict[str, list[float]]]


def new_profiles(heat: float, cool: float) -> Profiles:
    """Flat profiles at the default targets."""
    return {
        "heat": {d: [float(heat)] * 24 for d in DAY_TYPES},
        "cool": {d: [float(cool)] * 24 for d in DAY_TYPES},
    }


def valid_profiles(data: Any) -> bool:
    """Whether stored data has the expected shape."""
    try:
        return all(
            len(data[p][d]) == 24 and all(isinstance(v, (int, float)) for v in data[p][d])
            for p in ("heat", "cool")
            for d in DAY_TYPES
        )
    except (KeyError, TypeError):
        return False


def day_type(now: datetime) -> str:
    return "weekend" if now.weekday() >= 5 else "weekday"


def value_at(profiles: Profiles, profile: str, now: datetime) -> float:
    """Target at ``now``, linear between the hourly values."""
    hours = profiles[profile][day_type(now)]
    frac = now.minute / 60 + now.second / 3600
    here = hours[now.hour]
    nxt = hours[(now.hour + 1) % 24]
    return here + (nxt - here) * frac


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def apply_sample(
    profiles: Profiles,
    profile: str,
    when: datetime,
    desired: float,
    weight: float,
    rate: float,
    sigma: float,
    low: float,
    high: float,
) -> None:
    """Pull the hours around ``when`` toward ``desired`` (in place)."""
    hours = profiles[profile][day_type(when)]
    center = when.hour + when.minute / 60
    for hour in range(24):
        dist = abs(hour - center)
        dist = min(dist, 24 - dist)
        pull = rate * weight * math.exp(-(dist**2) / (2 * sigma**2))
        if pull < 1e-4:
            continue
        hours[hour] = round(_clamp(hours[hour] + pull * (desired - hours[hour]), low, high), 3)


def set_cell(
    profiles: Profiles,
    profile: str,
    day: str,
    hour: int,
    value: float,
    low: float,
    high: float,
) -> None:
    """Set one hourly value by hand."""
    profiles[profile][day][hour] = _clamp(float(value), low, high)
