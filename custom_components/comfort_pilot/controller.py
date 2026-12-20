"""Control maths (no Home Assistant imports)."""

from __future__ import annotations

from typing import Any

from .const import MODE_AUTO, MODE_COOL, MODE_HEAT, MODE_OFF


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def round_step(value: float, step: float) -> float:
    """Round to the thermostat's step (1 °F, 0.5 °C ...)."""
    rounded = round(value / step) * step
    return round(rounded, 2)


def resolve_targets(
    heat_learned: float,
    cool_learned: float,
    settings: dict[str, Any],
    hold: dict[str, float | None] | None,
    away: bool,
) -> tuple[float, float]:
    """Heat and cool room targets after hold, away, limits and the gap.

    Priority: hold > away > learned schedule. A held side keeps its value
    and the other side moves to keep the minimum gap.
    """
    limits = settings["limits"]
    gap = settings["min_gap"]
    heat, cool = heat_learned, cool_learned
    if away:
        heat, cool = settings["away"]["heat"], settings["away"]["cool"]
    held_heat = hold.get("heat") if hold else None
    held_cool = hold.get("cool") if hold else None
    if held_heat is not None:
        heat = held_heat
    if held_cool is not None:
        cool = held_cool
    heat = _clamp(heat, limits["min"], limits["max"])
    cool = _clamp(cool, limits["min"], limits["max"])
    if cool - heat < gap:
        if held_cool is not None and held_heat is None:
            heat = cool - gap
        else:
            cool = heat + gap
    return heat, cool


def choose_mode(
    pilot_mode: str,
    current: str | None,
    house: float | None,
    outdoor: float | None,
    heat_target: float,
    cool_target: float,
    minutes_in_mode: float,
    settings: dict[str, Any],
) -> str:
    """The HVAC mode to run: off, heat or cool."""
    if pilot_mode in (MODE_OFF, MODE_HEAT, MODE_COOL):
        return pilot_mode
    if pilot_mode != MODE_AUTO:
        return MODE_OFF
    margin = settings["switch_margin"]
    if current not in (MODE_HEAT, MODE_COOL):
        if outdoor is not None and outdoor < heat_target:
            return MODE_HEAT
        if outdoor is not None and outdoor > cool_target:
            return MODE_COOL
        if house is not None and house > cool_target:
            return MODE_COOL
        return MODE_HEAT
    # Switching needs the outdoor temperature: without it, a sunny room or an
    # oven could start the AC in winter. Stay put until it's known again.
    if house is None or outdoor is None or minutes_in_mode < settings["min_dwell_minutes"]:
        return current
    if current == MODE_HEAT and house > cool_target + margin and outdoor > heat_target:
        return MODE_COOL
    if current == MODE_COOL and house < heat_target - margin and outdoor < cool_target:
        return MODE_HEAT
    return current


def raw_setpoint(
    target: float, house: float | None, thermostat_temp: float | None, bias: float
) -> float:
    """Setpoint before clamping and rounding."""
    if house is None or thermostat_temp is None:
        return target
    return target + (thermostat_temp - house) + bias


def compute_setpoint(
    target: float,
    house: float | None,
    thermostat_temp: float | None,
    bias: float,
    settings: dict[str, Any],
    step: float,
    t_min: float,
    t_max: float,
) -> float:
    """Thermostat setpoint that brings the house to ``target``."""
    offset = settings["limits"]["max_offset"]
    value = raw_setpoint(target, house, thermostat_temp, bias)
    value = _clamp(value, target - offset, target + offset)
    value = _clamp(value, t_min, t_max)
    return round_step(value, step)


def update_bias(
    bias: float,
    target: float,
    house: float | None,
    minutes: float,
    settings: dict[str, Any],
    saturated: bool,
) -> float:
    """Slow integral of the remaining error (positive = house too cold)."""
    if house is None or saturated:
        return bias
    limit = settings["bias"]["max"]
    error = target - house
    if abs(error) > limit:
        return bias  # a transient (mode change, recovery): don't wind up
    bias += settings["bias"]["ki"] * error * minutes
    return round(_clamp(bias, -limit, limit), 4)


def should_write(
    new: float,
    current: float | None,
    minutes_since_write: float,
    settings: dict[str, Any],
    step: float,
    force: bool,
) -> bool:
    """Whether to send a new setpoint to the thermostat."""
    if current is None:
        return True
    if abs(new - current) < step - 1e-6:
        return False
    return force or minutes_since_write >= settings["min_write_minutes"]


def feedback_desired(
    kind: str, target: float, house: float | None, step: float
) -> float:
    """Desired room temperature implied by a too hot / too cold / just right."""
    if kind == "just_right":
        return house if house is not None else target
    felt = target if house is None else house
    if kind == "too_hot":
        return min(target, felt) - step
    return max(target, felt) + step
