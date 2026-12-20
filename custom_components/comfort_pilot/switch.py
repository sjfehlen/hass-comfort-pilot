"""Switches: control the thermostat, learning."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ComfortPilotEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    pilot = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([EnabledSwitch(pilot), LearningSwitch(pilot)])


class EnabledSwitch(ComfortPilotEntity, SwitchEntity):
    def __init__(self, pilot) -> None:
        super().__init__(pilot, "enabled")

    @property
    def is_on(self) -> bool:
        return bool(self.pilot.state.get("enabled"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.pilot.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.pilot.async_set_enabled(False)


class LearningSwitch(ComfortPilotEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, pilot) -> None:
        super().__init__(pilot, "learning")

    @property
    def is_on(self) -> bool:
        return bool(self.pilot.settings.get("learning_enabled"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.pilot.async_set_learning(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.pilot.async_set_learning(False)
