# Comfort Pilot: design

Comfort Pilot sits in front of an ordinary single-sensor thermostat. It
steers the thermostat's setpoint so the rooms you care about reach the
temperature you want, and learns that temperature from what you do.

## Decisions (from the brainstorm, 2026-12-19)

| Question | Decision |
| --- | --- |
| What temperature is controlled | Weighted average of room sensors; the weights change with the time of day (periods), e.g. bedroom at night, office in work hours, living room in the evening. |
| How preferences are learned | From manual changes (thermostat, the Comfort Pilot climate entity, the panel) and from "too hot / too cold" feedback. No thermal model in v1. |
| Heat vs cool | Automatic switching with a deadband, outdoor-temperature check and a minimum dwell time. |
| Away / sleep | Away setback and a door/window pause are built in but **off by default**. Sleep is covered by the night period's room weights plus learning. |
| Sensors | Real air sensors only to start (thermostat, office Q sensor, master bedroom, master bathroom); more can be added in the panel. |
| Feedback | Sidebar panel buttons, HA button entities, actionable phone notifications. |
| Safety limits | Room target always within 60–80 °F; the thermostat setpoint is never more than 7 °F from the room target. Editable. |
| Name | Comfort Pilot, domain `comfort_pilot` (`adaptive_climate` is taken). |

## How it works

### 1. House temperature

Every room has one or more sensors (averaged). Every period (start
time, end time, weekdays) gives each room a weight; rooms not mentioned
weigh 1. A sensor is skipped when it's unavailable or hasn't reported
for `stale_minutes`. The result is smoothed (EMA) so the setpoint
doesn't twitch. If no room sensor is usable the thermostat's own
reading is used and the status says so.

### 2. Target

Two learned profiles, `heat` and `cool`, each 2 day types (weekday,
weekend) × 24 hours. The cool target is kept at least `min_gap` above
the heat target. In auto mode the active profile follows the chosen
HVAC mode. Priority: window pause > hold (manual change) > away > the
learned schedule. Everything is clamped to the safety limits.

### 3. Thermostat setpoint

```
setpoint = target + (thermostat_reading - house_temp) + bias
```

The middle term makes up for where the thermostat is mounted; `bias` is
a slow integral of the remaining error (clamped, with anti-windup). The
setpoint is clamped to `target ± max_offset` and the thermostat's own
min/max, and rounded to its step. A new setpoint is written only when
it differs by at least one step and `min_write_minutes` have passed;
user actions and mode changes are written immediately.

### 4. Heat / cool switching (auto)

Switch to cool when the house is above `cool_target + switch_margin`,
the outdoor temperature is above the heat target (no switching at all while
it's unknown), and the
current mode has run for `min_dwell_minutes`. Switch to heat the same
way in reverse. The first choice is made from the outdoor temperature,
or the indoor one if no outdoor sensor is set.

### 5. Learning

A sample is (time, profile, desired room temperature, weight). Each
sample pulls the hours around it toward the desired value with a
Gaussian spread (σ = 1.5 h, wrapping at midnight, same day type only):

```
value[h] += learning_rate * weight * g(h - hour) * (desired - value[h])
```

Sources:

- **Thermostat changed by hand**: desired = current target + (new
  setpoint − setpoint Comfort Pilot last wrote). Starts a hold.
- **Comfort Pilot target changed** (climate entity, panel): desired = the
  new value. Starts a hold.
- **Too hot / too cold**: desired = min(target, house) − step or
  max(target, house) + step. Starts a hold.
- **Just right** (notification answer): desired = house temperature,
  half weight, no hold.

Learning can be switched off (holds still work). Schedule cells can be
edited by hand in the panel.

Thermostat changes are told apart from Comfort Pilot's own writes by
value: changes within 90 s of any write, or equal to the last written
setpoint, are Comfort Pilot's. A hand change of the thermostat's mode
is followed: off turns Comfort Pilot's mode off; heat or cool forces
that mode.

### 6. Away, window pause, comfort checks

- Away (opt-in): when every selected person has been away for
  `away_delay_minutes`, the target becomes the away setback (heat 62 /
  cool 80 by default).
- Window pause (opt-in): when a selected contact sensor has been open
  for `window_open_minutes` the thermostat is turned off; the previous
  mode comes back `window_close_minutes` after it closes.
- Comfort checks: up to `checks_per_day` actionable notifications (Too
  cold / Just right / Too hot) within the allowed hours,
  sent only to phones whose device tracker says home, and only when nobody
  has adjusted anything in the last 2 h.

## Pieces

| File | What |
| --- | --- |
| `house.py` | Weighted house temperature, periods (pure Python) |
| `learning.py` | Profiles and sample updates (pure Python) |
| `controller.py` | Target, mode switching, setpoint maths (pure Python) |
| `pilot.py` | HA glue: listens, runs the controller every minute, writes the thermostat, stores state |
| `climate.py` | `climate.comfort_pilot` (house temp, target, modes off/heat/cool/heat_cool=auto) |
| `sensor.py` | House temperature, target, thermostat setpoint, offset, status |
| `button.py` / `switch.py` | Too hot / too cold / resume schedule; pilot enabled, learning |
| `notifications.py` | Comfort-check notifications and their actions |
| `websocket_api.py` | Snapshot subscription, settings, schedule edits, feedback, events log |
| `panel.py` + `frontend/comfort-pilot-panel.js` | Sidebar panel: Overview, Schedule, History, Settings |

Settings live in the integration's storage (edited from the panel); the
config entry only holds the thermostat and first sensors.
