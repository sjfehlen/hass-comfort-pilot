"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME
from .pilot import ComfortPilot


class ComfortPilotEntity(Entity):
    """Updates whenever the pilot publishes a new snapshot."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, pilot: ComfortPilot, key: str) -> None:
        self.pilot = pilot
        self._attr_unique_id = f"{pilot.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pilot.entry.entry_id)},
            name=NAME,
            manufacturer="Comfort Pilot",
            model="Learning thermostat controller",
        )
        if key != "climate":
            self._attr_translation_key = key

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.pilot.add_listener(self.async_write_ha_state))

    @property
    def snap(self) -> dict:
        return self.pilot.snapshot
