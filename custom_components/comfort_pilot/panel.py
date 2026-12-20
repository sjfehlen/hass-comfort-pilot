"""Sidebar panel registration."""

from __future__ import annotations

import contextlib
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN, NAME

STATIC_URL = f"/api/{DOMAIN}/static"
_STATIC_KEY = f"{DOMAIN}_static_registered"


async def async_register_panel(hass: HomeAssistant) -> None:
    if DOMAIN in hass.data.get("frontend_panels", {}):
        return
    version = (await async_get_integration(hass, DOMAIN)).version or "0"
    if not hass.data.get(_STATIC_KEY):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False
                )
            ]
        )
        hass.data[_STATIC_KEY] = True
        # The climate entity's more-info view, loaded on every dashboard.
        with contextlib.suppress(KeyError):
            frontend.add_extra_js_url(hass, f"{STATIC_URL}/comfort-pilot-more-info.js?v={version}")
    await panel_custom.async_register_panel(
        hass=hass,
        frontend_url_path="comfort-pilot",
        webcomponent_name="comfort-pilot-panel",
        sidebar_title=NAME,
        sidebar_icon="mdi:home-thermometer",
        module_url=f"{STATIC_URL}/comfort-pilot-panel.js?v={version}",
        embed_iframe=False,
        require_admin=False,
    )


def async_unregister_panel(hass: HomeAssistant) -> None:
    with contextlib.suppress(KeyError, ValueError):
        frontend.async_remove_panel(hass, "comfort-pilot")
