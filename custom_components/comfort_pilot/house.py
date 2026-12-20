"""House temperature: rooms, periods and weights (no Home Assistant imports)."""

from __future__ import annotations

from datetime import datetime
from typing import Any


def parse_hhmm(value: str) -> int:
    """'HH:MM' -> minutes after midnight."""
    hours, minutes = value.split(":")[:2]
    return int(hours) * 60 + int(minutes)


def period_active(period: dict[str, Any], now: datetime) -> bool:
    """Whether a period covers ``now``.

    ``days`` are weekdays (Monday 0) on which the period *starts*, so a
    22:00–06:00 period on Monday also covers Tuesday 03:00.
    """
    start = parse_hhmm(period["start"])
    end = parse_hhmm(period["end"])
    days = period.get("days") or list(range(7))
    minute = now.hour * 60 + now.minute
    weekday = now.weekday()
    if start == end:
        return weekday in days
    if start < end:
        return weekday in days and start <= minute < end
    if minute >= start:
        return weekday in days
    if minute < end:
        return (weekday - 1) % 7 in days
    return False


def active_periods(periods: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """The periods covering ``now``, in their configured order."""
    return [p for p in periods if period_active(p, now)]


def room_weights(
    rooms: list[dict[str, Any]], periods: list[dict[str, Any]]
) -> dict[str, float]:
    """Weight per room: 1 unless an active period says otherwise.

    When several active periods name the same room the largest weight wins.
    """
    weights: dict[str, float] = {}
    for room in rooms:
        named = [
            float(p["weights"][room["id"]])
            for p in periods
            if room["id"] in (p.get("weights") or {})
        ]
        weights[room["id"]] = max(named) if named else 1.0
    return weights


def house_temperature(
    rooms: list[dict[str, Any]],
    readings: dict[str, float | None],
    weights: dict[str, float],
) -> tuple[float | None, list[dict[str, Any]]]:
    """Weighted average over the rooms that have a usable reading.

    Returns the temperature (None when no room has a reading) and one row
    per room: id, name, temperature (sensor average or None), weight.
    If every usable room weighs 0 the plain average is used instead.
    """
    details: list[dict[str, Any]] = []
    for room in rooms:
        values = [
            readings[s] for s in room.get("sensors", []) if readings.get(s) is not None
        ]
        temp = sum(values) / len(values) if values else None
        details.append(
            {
                "id": room["id"],
                "name": room.get("name", room["id"]),
                "temperature": temp,
                "weight": weights.get(room["id"], 1.0),
            }
        )
    usable = [d for d in details if d["temperature"] is not None]
    if not usable:
        return None, details
    total = sum(d["weight"] for d in usable)
    if total <= 0:
        return sum(d["temperature"] for d in usable) / len(usable), details
    return sum(d["temperature"] * d["weight"] for d in usable) / total, details


# Room-name keywords -> weight per default period.
_SUGGESTED = {
    "night": [(("bed",), 3.0), (("office", "study"), 0.5)],
    "morning": [(("bed", "bath"), 2.0)],
    "work": [(("office", "study"), 3.0), (("bed",), 0.5)],
    "evening": [(("living", "family", "den", "lounge", "kitchen"), 3.0)],
}


def suggest_weights(rooms: list[dict[str, Any]], periods: list[dict[str, Any]]) -> None:
    """Fill the default periods' weights from room names (in place)."""
    for period in periods:
        rules = _SUGGESTED.get(period["id"])
        if not rules or period.get("weights"):
            continue
        weights = {}
        for room in rooms:
            text = f"{room['id']} {room.get('name', '')}".lower()
            for words, weight in rules:
                if any(w in text for w in words):
                    weights[room["id"]] = weight
                    break
        period["weights"] = weights
