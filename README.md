# Comfort Pilot

Room-aware, learning control for an ordinary thermostat in Home Assistant.

Most thermostats only know the temperature where they hang. Comfort Pilot
averages the room sensors you choose (weighted by time of day: bedroom at
night, office during work hours…), and steers the thermostat's setpoint so
*those rooms* reach your target. It learns the targets you like at each hour
from the changes you make and from quick "too hot / too cold" feedback.

## What you get

- **`climate.comfort_pilot`**: the whole house as one thermostat. The current
  temperature is the weighted room average. Modes: off, heat, cool and
  heat/cool (auto switching). Changing the target here (or on the real
  thermostat) holds it for a while and teaches the schedule.
- **Sidebar panel** with:
  - **Overview**: house temperature, targets with +/−, mode, status, rooms
    and how much each counts right now, Too cold / Just right / Too hot, and
    recent activity.
  - **Schedule**: the learned heating and cooling targets per hour (weekdays
    and weekends). Tap an hour to set it by hand.
  - **History**: house, target, thermostat reading and setpoint, outdoor and
    room temperatures, heating/cooling bands, plus a full activity log.
  - **Settings**: rooms and sensors, periods and room weights, limits,
    learning, heat/cool switching, away setback, door/window pause, comfort
    checks.
- Sensors: house temperature, target, thermostat setpoint, thermostat offset,
  status. Buttons: too hot, too cold, resume schedule. Switches: control
  thermostat, learning.
- Services: `comfort_pilot.feedback`, `comfort_pilot.set_hold`,
  `comfort_pilot.clear_hold`.
- Optional comfort checks: an occasional actionable phone notification asking
  how it feels.

## How it decides

```
setpoint = room target + (thermostat reading − house temperature) + bias
```

The middle term makes up for where the thermostat is mounted; the bias is a
slow integral of what's left. The setpoint never goes more than *max
thermostat push* (default 7°) from the room target, and room targets always
stay inside your limits (default 60–80 °F). Writes are rate limited
(default 5 min) so the thermostat isn't hammered.

Learning: each signal pulls the hours around it toward what you wanted,
with a Gaussian spread of about 1.5 h. Weekdays and weekends, heating and
cooling are learned separately. See [docs/design.md](docs/design.md).

## Install

HACS → custom repository → `https://github.com/sjfehlen/hass-comfort-pilot`
(Integration), install, restart, then *Settings → Devices & services → Add
integration → Comfort Pilot*. Pick the thermostat and your room sensors.

## Development

```
python -m pytest
```

(needs `pytest-homeassistant-custom-component`).
