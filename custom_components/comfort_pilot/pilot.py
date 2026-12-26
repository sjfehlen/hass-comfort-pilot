"""The pilot: reads the house, runs the controller, drives the thermostat."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_CURRENT_HUMIDITY,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TARGET_TEMP_STEP,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    EVENT_HOMEASSISTANT_STARTED,
    STATE_HOME,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import controller as ctl
from .const import (
    CONF_THERMOSTAT,
    CONTROL_INTERVAL_SECONDS,
    DOMAIN,
    EVENT_LOG_SIZE,
    MODE_AUTO,
    MODE_COOL,
    MODE_HEAT,
    MODE_OFF,
    PILOT_MODES,
    PROFILE_COOL,
    PROFILE_HEAT,
    SAMPLE_LOG_SIZE,
    SIGNAL_UPDATE,
    SRC_JUST_RIGHT,
    SRC_SCHEDULE_EDIT,
    SRC_TARGET,
    SRC_THERMOSTAT,
    STATUS_AWAY,
    STATUS_HOLD,
    STATUS_NO_SENSORS,
    STATUS_OFF,
    STATUS_PAUSED,
    STATUS_SCHEDULE,
    STATUS_WINDOW,
    STORAGE_VERSION,
    WRITE_GRACE_SECONDS,
)
from .house import active_periods, house_temperature, room_weights
from .learning import apply_sample, new_profiles, set_cell, valid_profiles, value_at
from .settings import validate_settings

_LOGGER = logging.getLogger(__name__)

SIGMA_HOURS = 1.5
TEMP_UNITS = {u.value for u in UnitOfTemperature}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


class ComfortPilot:
    """One Comfort Pilot instance (one thermostat)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.thermostat: str = entry.data[CONF_THERMOSTAT]
        self.celsius = hass.config.units.temperature_unit == UnitOfTemperature.CELSIUS
        self.unit = hass.config.units.temperature_unit
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.settings: dict[str, Any] = {}
        self.profiles: dict[str, Any] = {}
        self.state: dict[str, Any] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=EVENT_LOG_SIZE)
        self.samples: deque[dict[str, Any]] = deque(maxlen=SAMPLE_LOG_SIZE)
        self.snapshot: dict[str, Any] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._sensor_unsub: CALLBACK_TYPE | None = None
        self._debounce: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._last_tick: datetime | None = None
        self._started = False
        self.notifier: Any = None  # set by __init__ (notifications.ComfortChecks)

    @property
    def signal(self) -> str:
        return f"{SIGNAL_UPDATE}_{self.entry.entry_id}"

    # ------------------------------------------------------------------ setup

    async def async_setup(self, initial_settings: dict[str, Any]) -> None:
        data = await self._store.async_load() or {}
        try:
            self.settings = validate_settings(
                data.get("settings") or initial_settings, self.celsius
            )
        except Exception:  # noqa: BLE001 - never fail setup over bad stored settings
            _LOGGER.warning("Stored Comfort Pilot settings invalid; using defaults")
            self.settings = validate_settings(initial_settings, self.celsius)
        profiles = data.get("profiles")
        if not valid_profiles(profiles):
            d = self.settings["defaults"]
            profiles = new_profiles(d["heat"], d["cool"])
        self.profiles = profiles
        self.state = {
            "enabled": True,
            "pilot_mode": MODE_AUTO,
            "current_mode": None,
            "mode_since": None,
            "hold": None,
            "bias": {PROFILE_HEAT: 0.0, PROFILE_COOL: 0.0},
            "house_ema": None,
            "last_written": None,
            "last_write_at": None,
            "last_adjust_at": None,
            "window_paused": False,
            "window_ignore": False,
            "checks_sent": [],
            **(data.get("state") or {}),
        }
        # What was last written belongs to the old thermostat after a swap; keeping
        # it would read the new one's first hand change against the wrong setpoint.
        if self.state.get("thermostat", self.thermostat) != self.thermostat:
            self.state.update(
                last_written=None,
                last_write_at=None,
                last_written_mode=None,
                last_write_changed_mode=None,
            )
        self.state["thermostat"] = self.thermostat
        if self.state["pilot_mode"] not in PILOT_MODES:
            self.state["pilot_mode"] = MODE_AUTO
        self.events.extend(data.get("events") or [])
        self.samples.extend(data.get("samples") or [])

        self._unsubs.append(
            async_track_state_change_event(
                self.hass, [self.thermostat], self._thermostat_changed
            )
        )
        self._subscribe_inputs()
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._interval, timedelta(seconds=CONTROL_INTERVAL_SECONDS)
            )
        )

        if self.hass.state is CoreState.running:
            self._started = True
            self.hass.async_create_task(self.async_tick())
        else:

            async def _on_start(_: Event) -> None:
                self._started = True
                await self.async_tick()

            self._unsubs.append(
                self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_start)
            )

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._sensor_unsub:
            self._sensor_unsub()
            self._sensor_unsub = None
        if self._debounce:
            self._debounce()
            self._debounce = None
        await self._store.async_save(self._data())

    def _subscribe_inputs(self) -> None:
        if self._sensor_unsub:
            self._sensor_unsub()
        entities = {s for r in self.settings["rooms"] for s in r["sensors"]}
        if self.settings["outdoor_sensor"]:
            entities.add(self.settings["outdoor_sensor"])
        entities.update(self.settings["away"]["people"])
        entities.update(self.settings["window"]["sensors"])
        if not entities:
            self._sensor_unsub = None
            return
        self._sensor_unsub = async_track_state_change_event(
            self.hass, sorted(entities), self._input_changed
        )

    @callback
    def _input_changed(self, _: Event[EventStateChangedData]) -> None:
        if self._debounce or not self._started:
            return

        @callback
        def _run(_now: datetime) -> None:
            self._debounce = None
            self.hass.async_create_task(self.async_tick(control=False))

        self._debounce = async_call_later(self.hass, 10, _run)

    async def _interval(self, _now: datetime) -> None:
        if self._started:
            await self.async_tick()

    # ---------------------------------------------------------------- storage

    def _data(self) -> dict[str, Any]:
        return {
            "settings": self.settings,
            "profiles": self.profiles,
            "state": self.state,
            "events": list(self.events),
            "samples": list(self.samples),
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 15)

    def log(self, kind: str, message: str, **data: Any) -> None:
        self.events.append(
            {"time": dt_util.now().isoformat(), "kind": kind, "message": message, **data}
        )

    # ----------------------------------------------------------------- inputs

    def _fmt(self, value: float | None) -> str:
        if value is None:
            return "–"
        return f"{value:.1f}{self.unit}"

    def _temperature(self, state: State | None, now: datetime) -> float | None:
        """A usable temperature from a sensor (or weather entity) state."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
            return None
        stale = timedelta(minutes=self.settings["stale_minutes"])
        seen = getattr(state, "last_reported", None) or state.last_updated
        if now - seen > stale:
            return None
        if state.domain == "weather":
            value = state.attributes.get(ATTR_TEMPERATURE)
            unit = state.attributes.get("temperature_unit")
        elif state.domain == CLIMATE_DOMAIN:
            value = state.attributes.get(ATTR_CURRENT_TEMPERATURE)
            unit = self.unit
        else:
            value = state.state
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if unit in TEMP_UNITS and unit != self.unit:
            number = TemperatureConverter.convert(number, unit, self.unit)
        return number

    def _thermostat_info(self) -> dict[str, Any]:
        state = self.hass.states.get(self.thermostat)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return {"available": False}
        attrs = state.attributes
        step = attrs.get(ATTR_TARGET_TEMP_STEP) or (0.5 if self.celsius else 1.0)
        return {
            "available": True,
            "mode": state.state,
            "temperature": attrs.get(ATTR_CURRENT_TEMPERATURE),
            "setpoint": attrs.get(ATTR_TEMPERATURE),
            "action": attrs.get(ATTR_HVAC_ACTION),
            "humidity": attrs.get(ATTR_CURRENT_HUMIDITY),
            "step": float(step),
            "min_temp": float(attrs.get(ATTR_MIN_TEMP, 7 if self.celsius else 45)),
            "max_temp": float(attrs.get(ATTR_MAX_TEMP, 35 if self.celsius else 95)),
        }

    def _away(self, now: datetime) -> bool:
        away = self.settings["away"]
        if not away["enabled"] or not away["people"]:
            return False
        delay = timedelta(minutes=away["delay_minutes"])
        for person in away["people"]:
            state = self.hass.states.get(person)
            if state is None or state.state == STATE_HOME:
                return False
            if now - state.last_changed < delay:
                return False
        return True

    def _window(self, now: datetime) -> bool:
        window = self.settings["window"]
        if not window["enabled"] or not window["sensors"]:
            self.state["window_paused"] = False
            self.state["window_ignore"] = False
            return False
        states = [self.hass.states.get(s) for s in window["sensors"]]
        open_states = [s for s in states if s is not None and s.state == STATE_ON]
        if not open_states:
            closed_long = all(
                s is None
                or now - s.last_changed >= timedelta(minutes=window["close_minutes"])
                for s in states
            )
            self.state["window_ignore"] = False
            if closed_long and self.state["window_paused"]:
                self.state["window_paused"] = False
                self.log("window", "Doors/windows closed: resuming")
            return self.state["window_paused"]
        if self.state["window_ignore"]:
            return False
        open_long = any(
            now - s.last_changed >= timedelta(minutes=window["open_minutes"])
            for s in open_states
        )
        if open_long and not self.state["window_paused"]:
            self.state["window_paused"] = True
            names = ", ".join(s.name for s in open_states)
            self.log("window", f"Paused: {names} open")
        return self.state["window_paused"]

    def _hold(self, now: datetime) -> dict[str, Any] | None:
        hold = self.state.get("hold")
        if not hold:
            return None
        until = _parse(hold.get("until"))
        if until and now >= until:
            self.state["hold"] = None
            self.log("hold", "Hold ended: back to the schedule")
            return None
        return hold

    # --------------------------------------------------------------- control

    async def async_tick(self, control: bool = True, force: bool = False) -> None:
        """Recompute everything; with ``control`` also drive the thermostat."""
        async with self._lock:
            await self._tick(control, force)

    async def _tick(self, control: bool, force: bool) -> None:
        now = dt_util.now()
        settings = self.settings
        stat = self._thermostat_info()

        readings = {
            s: self._temperature(self.hass.states.get(s), now)
            for r in settings["rooms"]
            for s in r["sensors"]
        }
        periods = active_periods(settings["periods"], now)
        weights = room_weights(settings["rooms"], periods)
        raw, rooms = house_temperature(settings["rooms"], readings, weights)
        ema = self.state.get("house_ema")
        if raw is None:
            ema = None
        elif ema is None or abs(raw - ema) > 3:
            ema = raw  # first reading, or a jump (sensors added/removed)
        elif control:
            ema = ema + settings["smoothing"] * (raw - ema)
        self.state["house_ema"] = round(ema, 3) if ema is not None else None
        house = self.state["house_ema"]
        control_temp = house if house is not None else stat.get("temperature")

        outdoor = None
        if settings["outdoor_sensor"]:
            outdoor = self._temperature(self.hass.states.get(settings["outdoor_sensor"]), now)

        learned_heat = value_at(self.profiles, PROFILE_HEAT, now)
        learned_cool = value_at(self.profiles, PROFILE_COOL, now)
        hold = self._hold(now)
        away = self._away(now)
        window = self._window(now)
        heat_t, cool_t = ctl.resolve_targets(learned_heat, learned_cool, settings, hold, away)

        enabled = self.state["enabled"]
        pilot_mode = self.state["pilot_mode"]
        current = self.state.get("current_mode")
        since = _parse(self.state.get("mode_since"))
        minutes_in_mode = (now - since).total_seconds() / 60 if since else 1e9
        mode = ctl.choose_mode(
            pilot_mode, current, control_temp, outdoor, heat_t, cool_t, minutes_in_mode, settings
        )
        if enabled and mode != current:
            if current is not None:
                self.log("mode", f"Mode {current or 'none'} → {mode}", mode=mode)
            self.state["current_mode"] = mode
            self.state["mode_since"] = now.isoformat()
            force = True

        target = heat_t if mode == MODE_HEAT else cool_t if mode == MODE_COOL else None
        setpoint = None
        if target is not None and stat.get("available"):
            profile = mode
            bias = self.state["bias"].get(profile, 0.0)
            minutes = (
                min((now - self._last_tick).total_seconds() / 60, 5)
                if self._last_tick and control
                else 0
            )
            if control and minutes > 0 and house is not None and enabled and not window:
                raw_sp = ctl.raw_setpoint(target, house, stat["temperature"], bias)
                offset = settings["limits"]["max_offset"]
                lo = max(target - offset, stat["min_temp"])
                hi = min(target + offset, stat["max_temp"])
                error = target - house
                saturated = (raw_sp >= hi and error > 0) or (raw_sp <= lo and error < 0)
                bias = ctl.update_bias(bias, target, house, minutes, settings, saturated)
                self.state["bias"][profile] = bias
            setpoint = ctl.compute_setpoint(
                target,
                house,
                stat["temperature"],
                bias,
                settings,
                stat["step"],
                stat["min_temp"],
                stat["max_temp"],
            )
        if control:
            self._last_tick = now

        if not enabled:
            status = STATUS_PAUSED
        elif window:
            status = STATUS_WINDOW
        elif pilot_mode == MODE_OFF:
            status = STATUS_OFF
        elif raw is None:
            status = STATUS_NO_SENSORS
        elif hold:
            status = STATUS_HOLD
        elif away:
            status = STATUS_AWAY
        else:
            status = STATUS_SCHEDULE

        if control and enabled and stat.get("available"):
            await self._drive(stat, MODE_OFF if window else mode, setpoint, now, force)

        self.snapshot = {
            "time": now.isoformat(),
            "unit": self.unit,
            "status": status,
            "enabled": enabled,
            "learning": settings["learning_enabled"],
            "pilot_mode": pilot_mode,
            "mode": mode,
            "mode_since": self.state.get("mode_since"),
            "house_temperature": house,
            "house_raw": raw,
            "rooms": rooms,
            "periods": [p["id"] for p in periods],
            "outdoor": outdoor,
            "learned": {PROFILE_HEAT: learned_heat, PROFILE_COOL: learned_cool},
            "targets": {PROFILE_HEAT: heat_t, PROFILE_COOL: cool_t},
            "target": target,
            "setpoint": setpoint,
            "offset": (
                round(stat["temperature"] - house, 2)
                if house is not None and stat.get("temperature") is not None
                else None
            ),
            "bias": dict(self.state["bias"]),
            "hold": hold,
            "away": away,
            "window": window,
            "thermostat": {"entity_id": self.thermostat, **stat},
            "last_adjust_at": self.state.get("last_adjust_at"),
        }
        if control and self.notifier is not None:
            await self.notifier.async_maybe_check(now)
        self._save()
        async_dispatcher_send(self.hass, self.signal)

    async def _drive(
        self,
        stat: dict[str, Any],
        mode: str,
        setpoint: float | None,
        now: datetime,
        force: bool,
    ) -> None:
        """Send mode and setpoint to the thermostat when they need to change."""
        context = Context()
        last_at = _parse(self.state.get("last_write_at"))
        since_write = (now - last_at).total_seconds() / 60 if last_at else 1e9
        try:
            if mode == MODE_OFF:
                if stat["mode"] != MODE_OFF:
                    self._mark_write(now, None, MODE_OFF, True)
                    await self.hass.services.async_call(
                        CLIMATE_DOMAIN,
                        SERVICE_SET_HVAC_MODE,
                        {ATTR_ENTITY_ID: self.thermostat, ATTR_HVAC_MODE: MODE_OFF},
                        blocking=True,
                        context=context,
                    )
                    self.log("write", "Thermostat turned off")
                return
            if setpoint is None:
                return
            mode_change = stat["mode"] != mode
            current = None if mode_change else stat.get("setpoint")
            if not mode_change and not ctl.should_write(
                setpoint, current, since_write, self.settings, stat["step"], force
            ):
                return
            data: dict[str, Any] = {ATTR_ENTITY_ID: self.thermostat, ATTR_TEMPERATURE: setpoint}
            if mode_change:
                data[ATTR_HVAC_MODE] = mode
            self._mark_write(now, setpoint, mode, mode_change)
            await self.hass.services.async_call(
                CLIMATE_DOMAIN, SERVICE_SET_TEMPERATURE, data, blocking=True, context=context
            )
            what = f"{mode} {self._fmt(setpoint)}" if mode_change else self._fmt(setpoint)
            self.log("write", f"Thermostat set to {what}", setpoint=setpoint, mode=mode)
        except Exception as err:  # noqa: BLE001 - keep the loop alive
            _LOGGER.warning("Could not update %s: %s", self.thermostat, err)
            self.log("error", f"Could not update the thermostat: {err}")

    def _mark_write(
        self, now: datetime, setpoint: float | None, mode: str, mode_change: bool = False
    ) -> None:
        self.state["last_write_at"] = now.isoformat()
        self.state["last_written_mode"] = mode
        self.state["last_write_changed_mode"] = mode_change
        if setpoint is not None:
            self.state["last_written"] = setpoint

    # ------------------------------------------------------- manual changes

    @callback
    def _thermostat_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if (
            old is None
            or new is None
            or not self.state["enabled"]
            or not self._started
            or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            or old.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ):
            return
        now = dt_util.now()
        last_at = _parse(self.state.get("last_write_at"))
        recent = last_at is not None and (now - last_at).total_seconds() < WRITE_GRACE_SECONDS
        mode_write = recent and self.state.get("last_write_changed_mode")

        if new.state != old.state:
            if recent and new.state == self.state.get("last_written_mode"):
                return  # our own mode change arriving
            self._manual_mode(new.state)
            return
        if mode_write:
            return  # the thermostat shuffling setpoints after our mode change

        new_sp = new.attributes.get(ATTR_TEMPERATURE)
        old_sp = old.attributes.get(ATTR_TEMPERATURE)
        if new_sp is None or new_sp == old_sp or new.state not in (MODE_HEAT, MODE_COOL):
            return
        written = self.state.get("last_written")
        if written is not None and abs(new_sp - written) < 1e-6:
            return
        reference = written if written is not None else old_sp
        if reference is None:
            return
        delta = float(new_sp) - float(reference)
        profile = new.state
        base = (self.snapshot.get("targets") or {}).get(profile)
        if base is None:
            base = value_at(self.profiles, profile, now)
        self.state["last_written"] = new_sp
        self.hass.async_create_task(
            self.async_adjust(
                profile,
                base + delta,
                SRC_THERMOSTAT,
                note=f"Thermostat changed by hand to {self._fmt(new_sp)}",
            )
        )

    def _manual_mode(self, mode: str) -> None:
        if mode == MODE_OFF:
            self.state["pilot_mode"] = MODE_OFF
            self.log("mode", "Thermostat turned off by hand: Comfort Pilot mode off")
        elif mode in (MODE_HEAT, MODE_COOL):
            if self.state.get("window_paused"):
                self.state["window_paused"] = False
                self.state["window_ignore"] = True
            if self.state["pilot_mode"] == MODE_AUTO:
                self.state["current_mode"] = mode
                self.state["mode_since"] = dt_util.now().isoformat()
                self.log("mode", f"Thermostat switched to {mode} by hand (auto keeps it for now)")
            else:
                self.state["pilot_mode"] = mode
                self.log("mode", f"Thermostat switched to {mode} by hand")
        else:
            self.state["pilot_mode"] = MODE_AUTO
            self.log("mode", f"Thermostat set to {mode} by hand: Comfort Pilot auto")
        self.hass.async_create_task(self.async_tick(force=True))

    # ------------------------------------------------------------ user actions

    async def async_adjust(
        self,
        profile: str,
        desired: float,
        source: str,
        weight: float = 1.0,
        hold: bool = True,
        note: str | None = None,
    ) -> None:
        """A comfort signal: learn from it and (usually) hold it."""
        limits = self.settings["limits"]
        desired = round(max(limits["min"], min(limits["max"], desired)), 2)
        now = dt_util.now()
        before = (self.snapshot.get("targets") or {}).get(profile)
        if self.settings["learning_enabled"]:
            apply_sample(
                self.profiles,
                profile,
                now,
                desired,
                weight,
                self.settings["learning_rate"],
                SIGMA_HOURS,
                limits["min"],
                limits["max"],
            )
            self.samples.append(
                {
                    "time": now.isoformat(),
                    "profile": profile,
                    "desired": desired,
                    "source": source,
                    "weight": weight,
                    "house": self.snapshot.get("house_temperature"),
                    "target_before": before,
                }
            )
        if hold:
            current = self.state.get("hold") or {}
            self.state["hold"] = {
                PROFILE_HEAT: current.get(PROFILE_HEAT),
                PROFILE_COOL: current.get(PROFILE_COOL),
                profile: desired,
                "until": (now + timedelta(minutes=self.settings["hold_minutes"])).isoformat(),
            }
        self.state["last_adjust_at"] = now.isoformat()
        message = note or {
            SRC_TARGET: f"Target set to {self._fmt(desired)}",
            SRC_JUST_RIGHT: "Feels just right",
        }.get(source, f"{source.replace('_', ' ').capitalize()}: target {self._fmt(desired)}")
        if source in ("too_hot", "too_cold"):
            message = f"{'Too hot' if source == 'too_hot' else 'Too cold'}: target {self._fmt(desired)}"
        self.log(
            "adjust",
            message,
            source=source,
            profile=profile,
            desired=desired,
            learned=self.settings["learning_enabled"],
        )
        await self.async_tick(force=True)

    def active_profile(self) -> str:
        mode = self.state.get("current_mode")
        return mode if mode in (PROFILE_HEAT, PROFILE_COOL) else PROFILE_HEAT

    async def async_set_target(self, value: float, profile: str | None = None) -> None:
        await self.async_adjust(profile or self.active_profile(), value, SRC_TARGET)

    async def async_set_range(self, low: float | None, high: float | None) -> None:
        targets = self.snapshot.get("targets") or {}
        if low is not None and low != targets.get(PROFILE_HEAT):
            await self.async_adjust(PROFILE_HEAT, low, SRC_TARGET)
        if high is not None and high != targets.get(PROFILE_COOL):
            await self.async_adjust(PROFILE_COOL, high, SRC_TARGET)

    async def async_feedback(self, kind: str, source: str = "button") -> None:
        profile = self.active_profile()
        target = (self.snapshot.get("targets") or {}).get(profile)
        if target is None:
            target = value_at(self.profiles, profile, dt_util.now())
        house = self.snapshot.get("house_temperature")
        desired = ctl.feedback_desired(kind, target, house, self.settings["feedback_step"])
        if kind == SRC_JUST_RIGHT:
            await self.async_adjust(profile, desired, kind, weight=0.5, hold=False)
        else:
            await self.async_adjust(profile, desired, kind)
        if source != "button":
            self.events[-1]["via"] = source

    async def async_set_hold(
        self, value: float, profile: str | None = None, minutes: int | None = None
    ) -> None:
        profile = profile or self.active_profile()
        await self.async_adjust(profile, value, SRC_TARGET, hold=True)
        if minutes:
            until = dt_util.now() + timedelta(minutes=minutes)
            self.state["hold"]["until"] = until.isoformat()
            await self.async_tick(force=True)

    async def async_clear_hold(self) -> None:
        if self.state.get("hold"):
            self.state["hold"] = None
            self.log("hold", "Hold cleared: back to the schedule")
        await self.async_tick(force=True)

    async def async_set_mode(self, mode: str) -> None:
        if mode not in PILOT_MODES:
            raise ValueError(mode)
        self.state["pilot_mode"] = mode
        if mode in (MODE_HEAT, MODE_COOL):
            self.state["current_mode"] = mode
            self.state["mode_since"] = dt_util.now().isoformat()
        self.log("mode", f"Comfort Pilot mode set to {mode}")
        await self.async_tick(force=True)

    async def async_set_enabled(self, enabled: bool) -> None:
        self.state["enabled"] = enabled
        self.log(
            "setting",
            "Comfort Pilot is controlling the thermostat"
            if enabled
            else "Comfort Pilot paused: the thermostat is left alone",
        )
        await self.async_tick(force=True)

    async def async_set_learning(self, enabled: bool) -> None:
        self.settings["learning_enabled"] = enabled
        self.log("setting", f"Learning {'on' if enabled else 'off'}")
        await self.async_tick(control=False)

    async def async_update_settings(self, settings: dict[str, Any]) -> None:
        self.settings = validate_settings(settings, self.celsius)
        self._subscribe_inputs()
        self.log("setting", "Settings changed")
        await self.async_tick(force=True)

    async def async_set_cell(self, profile: str, day: str, hour: int, value: float) -> None:
        limits = self.settings["limits"]
        set_cell(self.profiles, profile, day, hour, value, limits["min"], limits["max"])
        self.log(
            "schedule",
            f"Schedule {profile} {day} {hour:02d}:00 set to {self._fmt(value)}",
            source=SRC_SCHEDULE_EDIT,
        )
        await self.async_tick(force=True)

    async def async_reset_profiles(self, profile: str | None = None) -> None:
        d = self.settings["defaults"]
        fresh = new_profiles(d["heat"], d["cool"])
        for p in [profile] if profile else [PROFILE_HEAT, PROFILE_COOL]:
            self.profiles[p] = fresh[p]
        self.log("schedule", f"Schedule reset ({profile or 'heat and cool'})")
        await self.async_tick(force=True)

    def add_listener(self, fn: Callable[[], None]) -> CALLBACK_TYPE:
        from homeassistant.helpers.dispatcher import async_dispatcher_connect

        return async_dispatcher_connect(self.hass, self.signal, fn)
