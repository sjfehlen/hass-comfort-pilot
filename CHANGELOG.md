# Changelog

## 0.1.11

- Change the thermostat without setting up again: **Settings → Devices &
  services → Comfort Pilot → ⋮ → Reconfigure**. Rooms, schedule, settings and
  learned temperatures are kept. Use it after renaming or replacing the
  thermostat.

## 0.1.10

- Back (browser or app gesture) stays inside the panel: tabs and the
  schedule's hour editor are history steps, and a back arrow shows in the
  header on every view but Overview.
- After 5 minutes without use the panel returns to Overview. Within that
  time it reopens where you left it. Unsaved settings are never dropped, and
  now survive leaving the panel and coming back.
- Bottom navigation up to 700 px wide (was 600).
- The more-info dialog's settings link now switches tab when the panel is
  already open.
- Larger touch targets, the week's 24 hours fit at tablet width, charts use
  the full card width, and the outdoor sensor label lines up on phones.

## 0.1.9

- The more-info dialog now uses Home Assistant's own thermostat controls
  (dial, mode, preset), so it looks like any thermostat, with Too cold /
  Just right / Too hot, a hold line and a settings link below. Styled from
  the active theme. History and attributes show as usual.

## 0.1.8

- Simpler more-info view: house temperature, one status line, target +/−,
  Too cold / Just right / Too hot, modes, and a settings link. Three text
  sizes, no section labels. Rooms and thermostat details stay in the panel.
- The settings link now closes the dialog before opening the panel.

## 0.1.7

- The more-info dialog of `climate.comfort_pilot` shows Comfort Pilot's own
  view: house temperature, Too cold / Just right / Too hot, targets with +/−,
  status with Resume schedule, modes, what the thermostat is doing, rooms,
  and History / Settings buttons that open the panel on that tab.
- The panel opens on the tab given in the URL (`/comfort-pilot?tab=settings`).

## 0.1.6

- Auto never switches between heating and cooling while the outdoor
  temperature is unknown (before, a missing outdoor reading skipped that
  check). Heat mode never cools: "too hot" lowers the heat target, which
  turns the furnace off. Both now covered by tests.

## 0.1.5

- New admin-only service `comfort_pilot.update_settings`: merge a partial
  settings dict (same shape as the panel's), e.g.
  `{"checks": {"targets": ["mobile_app_my_phone"]}}` or
  `{"away": {"enabled": true}}`, from scripts and automations.

## 0.1.4

- README: screenshots of the panel (desktop and phone) and step-by-step Marketplace (HACS) custom-repository install.
- Phones show by their Companion app name ("Kenzie phone") in Settings and in
  the activity log.

## 0.1.3

- Comfort checks only go to phones whose location says they're home (each
  notify target is matched to its phone's device tracker). A phone that's
  away gets asked once it comes home, if the check is still due today; a
  phone with no location is never asked. Settings shows each phone's state.
- Answering a check clears it only on the phones that were asked.

## 0.1.2

- Phone layout: tabs move to a bottom bar; tighter cards; full-width target
  steppers; 4-up mode buttons; room bars on their own line; the schedule
  becomes a vertical hour list; single-column settings; the chart tooltip
  stays on screen. Outside temperature starts hidden on the history chart
  so it doesn't squash the indoor lines.
- A change made on the thermostat right after Comfort Pilot wrote to it is
  no longer ignored: only Comfort Pilot's own echo is.

## 0.1.1

- New setups get room weights suggested from room names (bedroom at night,
  bathroom and bedroom in the morning, office in work hours, living room in
  the evening).
- The setup form no longer suggests outdoor, appliance, toothbrush or button
  temperature sensors.

## 0.1.0

First version: weighted room temperature by period, learned heat/cool
schedules from manual changes and feedback, auto heat/cool switching,
holds, away setback, door/window pause, comfort-check notifications,
sidebar panel (overview, schedule, history, settings).
