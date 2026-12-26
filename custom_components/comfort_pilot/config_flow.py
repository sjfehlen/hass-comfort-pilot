"""Config flow: pick the thermostat and the room sensors."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN, SensorDeviceClass
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import entity_registry as er, selector

from .const import CONF_SENSORS, CONF_THERMOSTAT, DOMAIN, NAME


class ComfortPilotConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_THERMOSTAT])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=NAME,
                data={
                    CONF_THERMOSTAT: user_input[CONF_THERMOSTAT],
                    CONF_SENSORS: user_input.get(CONF_SENSORS, []),
                },
            )

        climates = sorted(self.hass.states.async_entity_ids(CLIMATE_DOMAIN))
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_THERMOSTAT, default=climates[0] if climates else vol.UNDEFINED
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=CLIMATE_DOMAIN)
                ),
                vol.Optional(
                    CONF_SENSORS, default=self._suggested_sensors()
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain=SENSOR_DOMAIN,
                        device_class=SensorDeviceClass.TEMPERATURE,
                        multiple=True,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Point Comfort Pilot at another thermostat, keeping what it learned."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            thermostat = user_input[CONF_THERMOSTAT]
            return self.async_update_reload_and_abort(
                entry,
                unique_id=thermostat,
                data_updates={CONF_THERMOSTAT: thermostat},
            )

        reg = er.async_get(self.hass)
        own = [
            e.entity_id
            for e in er.async_entries_for_config_entry(reg, entry.entry_id)
            if e.domain == CLIMATE_DOMAIN
        ]
        current = entry.data[CONF_THERMOSTAT]
        # Don't prefill an entity that no longer exists (renamed or replaced).
        key = (
            vol.Required(CONF_THERMOSTAT, default=current)
            if self.hass.states.get(current) is not None
            else vol.Required(CONF_THERMOSTAT)
        )
        schema = vol.Schema(
            {
                key: selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain=CLIMATE_DOMAIN, exclude_entities=own
                    )
                )
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema)

    def _suggested_sensors(self) -> list[str]:
        """Temperature sensors that look like room air sensors."""
        reg = er.async_get(self.hass)
        skip = (
            "device_temperature", "battery", "cpu", "drive", "system", "fridge",
            "freezer", "outdoor", "outside", "weather", "toothbrush", "button",
            "water", "probe", "oven", "chip",
        )
        out = []
        for state in self.hass.states.async_all(SENSOR_DOMAIN):
            if state.attributes.get("device_class") != SensorDeviceClass.TEMPERATURE:
                continue
            entry = reg.async_get(state.entity_id)
            if entry and entry.entity_category is not None:
                continue
            if any(word in state.entity_id for word in skip):
                continue
            if entry and entry.platform in ("pirateweather", "openweathermap", "met", "accuweather"):
                continue
            if "air_temperature" in state.entity_id or state.entity_id.endswith("_temperature"):
                out.append(state.entity_id)
        return sorted(out)
