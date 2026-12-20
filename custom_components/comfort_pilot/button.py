"""Buttons: too hot, too cold, resume schedule."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SRC_TOO_COLD, SRC_TOO_HOT
from .entity import ComfortPilotEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    pilot = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            FeedbackButton(pilot, SRC_TOO_HOT),
            FeedbackButton(pilot, SRC_TOO_COLD),
            ResumeButton(pilot),
        ]
    )


class FeedbackButton(ComfortPilotEntity, ButtonEntity):
    def __init__(self, pilot, kind: str) -> None:
        super().__init__(pilot, kind)
        self._kind = kind

    async def async_press(self) -> None:
        await self.pilot.async_feedback(self._kind)


class ResumeButton(ComfortPilotEntity, ButtonEntity):
    def __init__(self, pilot) -> None:
        super().__init__(pilot, "resume_schedule")

    async def async_press(self) -> None:
        await self.pilot.async_clear_hold()
