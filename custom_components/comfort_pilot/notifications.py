"""Comfort checks: an occasional 'how does it feel?' phone notification."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import random
from typing import TYPE_CHECKING

from homeassistant.const import STATE_HOME
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import slugify

from .const import FEEDBACK_KINDS, NOTIFY_ACTION_PREFIX, SRC_JUST_RIGHT, SRC_TOO_COLD, SRC_TOO_HOT
from .house import parse_hhmm

if TYPE_CHECKING:
    from .pilot import ComfortPilot

_LOGGER = logging.getLogger(__name__)

TAG = "comfort_pilot_check"
QUIET_AFTER_ADJUST = timedelta(hours=2)


def available_notify_targets(hass: HomeAssistant) -> list[str]:
    """notify.mobile_app_* services (the ones that can show buttons)."""
    return sorted(
        s for s in hass.services.async_services_for_domain("notify") if s.startswith("mobile_app_")
    )


def tracker_for_target(hass: HomeAssistant, target: str) -> str | None:
    """The device_tracker of the phone behind notify.<target>, if it has one.

    notify.mobile_app_<slug> is named after the mobile_app entry's device name;
    its tracker is the device_tracker entity on that entry's device.
    """
    if not target.startswith("mobile_app_"):
        return None
    slug = target[len("mobile_app_") :]
    dev_reg, ent_reg = dr.async_get(hass), er.async_get(hass)
    for entry in hass.config_entries.async_entries("mobile_app"):
        if slugify(str(entry.data.get("device_name", ""))) != slug:
            continue
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            for ent in er.async_entries_for_device(ent_reg, device.id):
                if ent.domain == "device_tracker" and not ent.disabled:
                    return ent.entity_id
    return None


def target_name(hass: HomeAssistant, target: str) -> str:
    """The phone's name as the Companion app registered it (e.g. "Kenzie phone")."""
    slug = target.removeprefix("mobile_app_")
    for entry in hass.config_entries.async_entries("mobile_app"):
        name = str(entry.data.get("device_name", ""))
        if name and slugify(name) == slug:
            return name
    return slug.replace("_", " ")


def target_home(hass: HomeAssistant, target: str) -> bool | None:
    """True/False when the phone's location is known, None when it isn't."""
    tracker = tracker_for_target(hass, target)
    state = hass.states.get(tracker) if tracker else None
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return state.state == STATE_HOME


def check_times(day: datetime, start: str, end: str, per_day: int) -> list[datetime]:
    """Today's check times: evenly spread, jittered by a per-day seed."""
    s, e = parse_hhmm(start), parse_hhmm(end)
    if per_day <= 0 or e <= s:
        return []
    span = (e - s) / per_day
    rng = random.Random(day.date().toordinal())
    midnight = day.replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        midnight + timedelta(minutes=s + span * (k + 0.5 + rng.uniform(-0.3, 0.3)))
        for k in range(per_day)
    ]


class ComfortChecks:
    """Sends the checks and turns the answers into feedback."""

    def __init__(self, pilot: ComfortPilot) -> None:
        self.pilot = pilot
        self.hass = pilot.hass

    @callback
    def async_listen(self) -> None:
        self.pilot.entry.async_on_unload(
            self.hass.bus.async_listen("mobile_app_notification_action", self._action)
        )

    async def async_maybe_check(self, now: datetime) -> None:
        pilot = self.pilot
        cfg = pilot.settings["checks"]
        if (
            not cfg["enabled"]
            or not cfg["targets"]
            or not pilot.state["enabled"]
            or pilot.snapshot.get("mode") in (None, "off")
            or pilot.snapshot.get("window")
        ):
            return
        sent = [t for t in pilot.state.get("checks_sent", []) if t.startswith(now.date().isoformat())]
        pilot.state["checks_sent"] = sent
        due = [t for t in check_times(now, cfg["start"], cfg["end"], cfg["per_day"]) if t <= now]
        if len(due) <= len(sent):
            return
        end_today = now.replace(hour=0, minute=0) + timedelta(minutes=parse_hhmm(cfg["end"]))
        if now >= end_today:
            return
        last_adjust = pilot.state.get("last_adjust_at")
        if last_adjust:
            from homeassistant.util import dt as dt_util

            when = dt_util.parse_datetime(last_adjust)
            if when and now - when < QUIET_AFTER_ADJUST:
                return
        home = [t for t in cfg["targets"] if target_home(self.hass, t)]
        if not home:
            return  # nobody to ask yet: try again next minute
        sent.append(now.isoformat())
        await self.async_send(home)

    async def async_send(self, targets: list[str]) -> None:
        pilot = self.pilot
        self._last_targets = targets
        snap = pilot.snapshot
        house, target = snap.get("house_temperature"), snap.get("target")
        message = (
            f"It's {pilot._fmt(house)} in the house (target {pilot._fmt(target)}). "
            "How does it feel?"
        )
        data = {
            "title": "Comfort check",
            "message": message,
            "data": {
                "tag": TAG,
                "actions": [
                    {"action": f"{NOTIFY_ACTION_PREFIX}{SRC_TOO_COLD.upper()}", "title": "Too cold"},
                    {"action": f"{NOTIFY_ACTION_PREFIX}{SRC_JUST_RIGHT.upper()}", "title": "Just right"},
                    {"action": f"{NOTIFY_ACTION_PREFIX}{SRC_TOO_HOT.upper()}", "title": "Too hot"},
                ],
            },
        }
        for target_service in targets:
            try:
                await self.hass.services.async_call("notify", target_service, data, blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Comfort check to notify.%s failed: %s", target_service, err)
        names = ", ".join(target_name(self.hass, t) for t in targets)
        pilot.log("check", f"Comfort check sent to {names}")

    async def _action(self, event: Event) -> None:
        action = str(event.data.get("action", ""))
        if not action.startswith(NOTIFY_ACTION_PREFIX):
            return
        kind = action[len(NOTIFY_ACTION_PREFIX) :].lower()
        if kind not in FEEDBACK_KINDS:
            return
        await self.pilot.async_feedback(kind, source="notification")
        # clear the question on the other phones
        for target_service in getattr(self, "_last_targets", None) or self.pilot.settings["checks"]["targets"]:
            try:
                await self.hass.services.async_call(
                    "notify",
                    target_service,
                    {"message": "clear_notification", "data": {"tag": TAG}},
                    blocking=False,
                )
            except Exception:  # noqa: BLE001
                pass
