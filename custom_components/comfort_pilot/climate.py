"""climate.comfort_pilot: the house as one thermostat."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MODE_AUTO, MODE_COOL, MODE_HEAT, MODE_OFF
from .entity import ComfortPilotEntity

TO_HVAC = {
    MODE_OFF: HVACMode.OFF,
    MODE_HEAT: HVACMode.HEAT,
    MODE_COOL: HVACMode.COOL,
    MODE_AUTO: HVACMode.HEAT_COOL,
}
FROM_HVAC = {v: k for k, v in TO_HVAC.items()}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ComfortPilotClimate(hass.data[DOMAIN][entry.entry_id])])


class ComfortPilotClimate(ComfortPilotEntity, ClimateEntity):
    _attr_name = None
    _attr_hvac_modes = list(TO_HVAC.values())
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_icon = "mdi:home-thermometer"
    _unrecorded_attributes = frozenset({"custom_ui_more_info"})

    def __init__(self, pilot) -> None:
        super().__init__(pilot, "climate")
        self._attr_temperature_unit = pilot.unit

    @property
    def target_temperature_step(self) -> float:
        return self.snap.get("thermostat", {}).get("step") or (0.5 if self.pilot.celsius else 1.0)

    @property
    def min_temp(self) -> float:
        return self.pilot.settings["limits"]["min"]

    @property
    def max_temp(self) -> float:
        return self.pilot.settings["limits"]["max"]

    @property
    def hvac_mode(self) -> HVACMode:
        return TO_HVAC.get(self.pilot.state["pilot_mode"], HVACMode.OFF)

    @property
    def hvac_action(self) -> HVACAction | None:
        action = self.snap.get("thermostat", {}).get("action")
        try:
            return HVACAction(action) if action else None
        except ValueError:
            return None

    @property
    def current_temperature(self) -> float | None:
        temp = self.snap.get("house_temperature")
        return round(temp, 1) if temp is not None else None

    @property
    def current_humidity(self) -> float | None:
        return self.snap.get("thermostat", {}).get("humidity")

    @property
    def target_temperature(self) -> float | None:
        if self.hvac_mode in (HVACMode.HEAT, HVACMode.COOL):
            target = self.snap.get("target")
            return round(target, 1) if target is not None else None
        return None

    @property
    def target_temperature_low(self) -> float | None:
        if self.hvac_mode == HVACMode.HEAT_COOL:
            value = self.snap.get("targets", {}).get("heat")
            return round(value, 1) if value is not None else None
        return None

    @property
    def target_temperature_high(self) -> float | None:
        if self.hvac_mode == HVACMode.HEAT_COOL:
            value = self.snap.get("targets", {}).get("cool")
            return round(value, 1) if value is not None else None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.snap
        return {
            "status": snap.get("status"),
            "running_mode": snap.get("mode"),
            "thermostat_setpoint": snap.get("setpoint"),
            "hold_until": (snap.get("hold") or {}).get("until"),
            # Makes the more-info dialog show Comfort Pilot's view (frontend/).
            "custom_ui_more_info": "comfort-pilot-more-info",
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.pilot.async_set_mode(FROM_HVAC[HVACMode(hvac_mode)])

    async def async_turn_on(self) -> None:
        await self.pilot.async_set_mode(MODE_AUTO)

    async def async_turn_off(self) -> None:
        await self.pilot.async_set_mode(MODE_OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.pilot.async_set_mode(FROM_HVAC[HVACMode(mode)])
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.pilot.async_set_target(float(temp))
        low, high = kwargs.get(ATTR_TARGET_TEMP_LOW), kwargs.get(ATTR_TARGET_TEMP_HIGH)
        if low is not None or high is not None:
            await self.pilot.async_set_range(
                float(low) if low is not None else None,
                float(high) if high is not None else None,
            )
