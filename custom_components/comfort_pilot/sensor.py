"""Sensors: house temperature, target, thermostat setpoint, offset, status."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, STATUSES
from .entity import ComfortPilotEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    pilot = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            HouseTemperature(pilot),
            TargetTemperature(pilot),
            ThermostatSetpoint(pilot),
            ThermostatOffset(pilot),
            Status(pilot),
        ]
    )


def _r(value: float | None, digits: int = 1) -> float | None:
    return round(value, digits) if value is not None else None


class _Temp(ComfortPilotEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, pilot, key: str) -> None:
        super().__init__(pilot, key)
        self._attr_native_unit_of_measurement = pilot.unit


class HouseTemperature(_Temp):
    def __init__(self, pilot) -> None:
        super().__init__(pilot, "house_temperature")

    @property
    def native_value(self) -> float | None:
        return _r(self.snap.get("house_temperature"), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "rooms": {
                r["name"]: {"temperature": _r(r["temperature"]), "weight": r["weight"]}
                for r in self.snap.get("rooms", [])
            },
            "periods": self.snap.get("periods", []),
        }


class TargetTemperature(_Temp):
    def __init__(self, pilot) -> None:
        super().__init__(pilot, "target_temperature")

    @property
    def native_value(self) -> float | None:
        return _r(self.snap.get("target"), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        targets = self.snap.get("targets", {})
        learned = self.snap.get("learned", {})
        return {
            "heat_target": _r(targets.get("heat")),
            "cool_target": _r(targets.get("cool")),
            "learned_heat": _r(learned.get("heat")),
            "learned_cool": _r(learned.get("cool")),
        }


class ThermostatSetpoint(_Temp):
    def __init__(self, pilot) -> None:
        super().__init__(pilot, "thermostat_setpoint")

    @property
    def native_value(self) -> float | None:
        return self.snap.get("setpoint")


class ThermostatOffset(ComfortPilotEntity, SensorEntity):
    """Thermostat reading minus house temperature (a difference, so no device class)."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 1

    def __init__(self, pilot) -> None:
        super().__init__(pilot, "thermostat_offset")
        self._attr_native_unit_of_measurement = pilot.unit

    @property
    def native_value(self) -> float | None:
        return self.snap.get("offset")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"bias": self.snap.get("bias")}


class Status(ComfortPilotEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES

    def __init__(self, pilot) -> None:
        super().__init__(pilot, "status")

    @property
    def native_value(self) -> str | None:
        return self.snap.get("status")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        hold = self.snap.get("hold") or {}
        return {"mode": self.snap.get("mode"), "hold_until": hold.get("until")}
