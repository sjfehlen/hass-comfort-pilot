# Comfort Pilot

Room-aware, learning control for an ordinary thermostat in Home Assistant.

Most thermostats only know the temperature where they hang. Comfort Pilot
averages the room sensors you choose (weighted by time of day: bedroom at
night, office during work hours…), and steers the thermostat's setpoint so
*those rooms* reach your target. It learns the targets you like at each hour
from the changes you make and from quick "too hot / too cold" feedback.

![Overview](docs/images/overview.png)

## Install

### From the Marketplace (HACS) as a custom repository

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sjfehlen&repository=hass-comfort-pilot&category=integration)

The button above does steps 1–4 for you. By hand:

1. In Home Assistant, open **Marketplace** (HACS) in the sidebar.
2. Open the **⋮** menu (top right) → **Custom repositories**.
3. Repository: `https://github.com/sjfehlen/hass-comfort-pilot`, Type:
   **Integration** → **Add**.
4. Search the Marketplace for **Comfort Pilot**, open it and choose
   **Download**.
5. **Restart Home Assistant** (Settings → System → Restart).
6. **Settings → Devices & services → Add integration → Comfort Pilot.** Pick
   the thermostat and your room temperature sensors. Each sensor's area
   becomes a room.
7. Open **Comfort Pilot** in the sidebar to check the rooms, weights and
   limits.

Updates show up in the Marketplace like any other repository; restart after
updating.

### Changing the thermostat

Renamed or replaced the thermostat? Go to **Settings → Devices & services →
Comfort Pilot → ⋮ → Reconfigure** and pick it. Rooms, schedule and learned
temperatures are kept.

### By hand

Copy `custom_components/comfort_pilot` into your Home Assistant
`config/custom_components/` folder, restart, then do step 6 above.

## The panel

Back stays inside the panel (an arrow shows in the header away from
Overview), and after 5 minutes without use it returns to Overview.

**Overview**: house temperature, targets with +/−, mode, status, how much
each room counts right now, Too cold / Just right / Too hot, recent activity.

**Schedule**: the learned heating and cooling targets for each hour,
weekdays and weekends. Tap an hour to set it by hand.

![Schedule](docs/images/schedule.png)

**History**: house, target, thermostat reading and setpoint, outdoor and
room temperatures, heating and cooling bands, and a full activity log.

![History](docs/images/history.png)

**Settings**: rooms and sensors, periods and room weights, limits, learning,
heat/cool switching, away setback, door/window pause, comfort checks.

![Settings](docs/images/settings.png)

On a phone the tabs move to the bottom and the schedule becomes a list:

![Phone](docs/images/phone.png)

## What you get

- **`climate.comfort_pilot`**: the whole house as one thermostat. Its current
  temperature is the weighted room average. Modes: off, heat, cool and
  heat/cool (auto switching). Changing the target here, or on the real
  thermostat, holds it for a while and teaches the schedule.
- Tap the Comfort Pilot thermostat on any dashboard: the usual thermostat
  dialog, plus Too cold / Just right / Too hot and a link to the settings.
- Sensors: house temperature, target, thermostat setpoint, thermostat offset,
  status. Buttons: too hot, too cold, resume schedule. Switches: control
  thermostat, learning.
- Services: `comfort_pilot.feedback` (`kind`: `too_hot`, `too_cold`,
  `just_right`), `comfort_pilot.set_hold`, `comfort_pilot.clear_hold`, for
  buttons, dashboards and automations; `comfort_pilot.update_settings`
  (admin) changes settings, e.g. `{"away": {"enabled": true}}`.
- Comfort checks (optional): now and then, an actionable phone notification
  asks how it feels. Only phones whose location says home are asked.

## How it decides

```
setpoint = room target + (thermostat reading − house temperature) + bias
```

The middle term makes up for where the thermostat is mounted; the bias is a
slow integral of what's left. The setpoint never goes more than *max
thermostat push* (default 7°) from the room target, and room targets always
stay inside your limits (default 60–80 °F). Writes are rate limited (default
5 min) so the thermostat isn't hammered.

**Changes on the thermostat itself count.** Turning it up 2° means "2°
warmer than the current target": Comfort Pilot holds that for 2 hours
(configurable) and nudges the schedule for that time of day. Turning the
thermostat off turns Comfort Pilot off; switching heat/cool by hand is
respected. Comfort Pilot's own writes are told apart from yours.

Learning: each signal pulls the hours around it toward what you wanted, with
a Gaussian spread of about 1.5 h. Weekdays and weekends, heating and cooling
are learned separately. See [docs/design.md](docs/design.md).

## Development

```
python -m pytest
```

(needs `pytest-homeassistant-custom-component`). `python3 tools/make_icon.py`
redraws the brand icon.
