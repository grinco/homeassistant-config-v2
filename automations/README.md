# Automations — sanitised reference exports

These are **reference snapshots**, not deployable config. Two things differ from the live
Home Assistant instance:

1. **The two children's rooms are anonymised**, exported as `Kids room 1` / `Kids room 2`
   with entity ids under `kid1_*` / `kid2_*`. The live instance uses different names.
   Applying these files to Home Assistant as-is would target entities that do not exist.
2. They are a point-in-time export. `automations.yaml` on the instance is authoritative;
   edits made through the UI will not appear here until re-exported.

## Before committing any future re-export

A raw export **will reintroduce identifying information about minors** into this public
repository. Re-apply the anonymisation first. The exact substitution list is deliberately
not recorded here — it is kept with the operator's local notes, since writing it down here
would publish precisely what it exists to remove.

Two rules for whoever does it:

- **Anchor every pattern** to a word or token boundary. Plain substring replacement corrupts
  ordinary English: one of the room names is a substring of *deliberately*, *believe*,
  *relies* and *delivered*, all of which occur in the design document.
- **Verify by canary**, not by eye. Count those words before and after; if any count changed,
  the replacement was too greedy. Then grep the result for the originals and expect zero hits.

## Run modes

Three overload strategies are used, on purpose, and each follows from what a run does:

- **`single`, `max_exceeded: silent`: the climate loop.** Every run re-reads the whole house
  and decides from scratch, so a trigger that lands during a run loses nothing: the next state
  change or the 10-minute tick decides the same thing. Runs take about 0.1 s (traces,
  2026-10-20), and the only waits are the per-room preset `wait_template`s, 10 s each with
  `continue_on_timeout`, so even the worst case is under a minute and cannot swallow a tick.
  `silent` keeps the log free of a warning for an event that is not a fault.
- **`queued`: the alarm sync, Away, the night mode, the radiators and the bedroom knob.** Each run acts on a
  *transition* (an arm, an edge of the schedule, a target change), and a dropped transition
  is a missed command. Queued runs re-read live state at the start, so a queued echo of the
  automation's own write does nothing. The alarm sync allows 25 and warns when that is
  exceeded, because a queue that deep means two systems are writing to each other in a loop,
  which is a fault worth a log line.
- **`restart`: the purifier and everyone-left.** A newer trigger replaces the older run's
  intent: a new litter-box visit restarts the 30-minute run, and someone arriving cuts short
  the run that is still waiting for the Arm Away button, so the arrival can clear the offer.
  Stacking those would give two runs fighting over one purifier or one notification.

## `battery-watchdog.json`

Sends `sensor.any_low_battery` (in `resolved-sensors.json`) to one adult's phone at 09:00, and
again the moment the list stops being `none`. All the logic is in the sensor, which is also what
Home's Needs attention shows, so the notification and the dashboard cannot disagree.

## `bedroom-knob.json`

The bedroom's Tuya ERS-10TZBVK-AA knob, driving the Torchère only. The knob is in **command**
mode (triple-press on the knob switches it; a write from Z2M times out while it sleeps). In event
mode it reports at most one rotate event every 1.5–2 s however many detents are turned, so a
quick multi-click turn moved the lamp one step (Z2M log, 2026-10-31). In command mode each turn
is one `brightness_step_up`/`_down` carrying `action_step_size`, about 13 per detent and growing
with the turn (25–85 seen), and that size is passed through 1:1. A press is `toggle`. The
event-mode actions (single/double press, `rotate_*` at 25) are still mapped, so the knob keeps
working if it falls back to event mode. MQTT triggers on the knob's topic rather than the EPMatt
blueprint, which reads only the action and drops the step size. `queued`, because each message
is a step and dropping one loses it.
Holding the centre while turning sends `color_temperature_step_up`/`_down` instead; those step
the hue round the colour wheel (Z2M `hue_step`, in degrees, twice the knob's step size, so about
26° a click). Like the brightness step, it does not switch the lamp on. The Torchère reports xy
and colour temperature, not hue, and on 2026-11-01 a few hue steps (and Z2M's read-back of the
hue after one) timed out at 10 s each, stalling every later command; the timeouts stopped within
two minutes and later hue steps landed cleanly. If they come back, send absolute xy colours
computed in HA instead, which need no read-back.
The steps go to Zigbee2MQTT as `brightness_step`, not through `light.turn_on`: Z2M sends that
as a plain ZCL `step`, which a lamp that is off ignores. `light.turn_on` with a step becomes
`moveToLevelWithOnOff`, which turns the lamp on, so a step decided on a stale "on" state, or
retried by Z2M after a timeout, lit lamps that had just been switched off (2026-10-30). The
Aladdin lamp is out of the network for now; add it back here when it is re-paired. The topic
uses the Z2M friendly name, so renaming the lamp in Z2M breaks the turn actions.

## `energy-digest.json`

At 00:10, yesterday's consumption over the Energy dashboard's own meters, from the same
long-term statistics, into three helpers: the total, the AC share, and how many meters
reported. There is no whole-house meter, so it is "the metered devices", never "the house".
The meter list must match the Energy dashboard's (`tests/climate/wiring.py`). No anomaly flag:
ten days of history did not support a threshold (`docs/energy-digest.md`). (Issue #8.)

## `house-morning-briefing.json`

One push at `input_datetime.house_briefing_time`, only while `input_boolean.house_briefing_push`
is on. The helper is created off. It reads the roll-ups (batteries, silent safety sensors,
lights on, the health risk, yesterday's energy) and derives nothing (`docs/house-briefing.md`).
(Issue #6.)

## `house-alarm-sync.json`

Keeps Alarmo (`alarm_control_panel.home`) and the Paradox EVO192 panel (through the Paradox Alarm
Interface add-on over MQTT) in step, both ways, so the house can be armed from Home Assistant or
the keypad. Home and Night both show as Stay on the panel (since 2026-12-27; from 2026-10-15 to then only
Away was carried), because night is a house mode, and Away maps to Away. A keypad disarm leaves Home and
Night alone. Leaving Away disarms the panel first and then shows Stay. A panel that does not take Stay is
written to the logbook and the house mode stays. The panel does not say what it is arming to, so when the
house changes during its exit delay it is disarmed and armed again. When the panel refuses Away, Alarmo is put
back where the panel is and both adults are told why: open zones, a trouble, or the panel being
offline. An Alarmo trigger (leak sensors, once they are added) sends the panel a panic.

A panel arm reported straight from Disarmed is not followed (2026-11-14). A real arm always passes
through the panel's exit delay. PAI once reported Away for ten seconds right after a keypad disarm;
the house went to Away and every light switched off as people came in. An ignored arm that
disagrees with the house is written to the logbook and is not reconciled later. The same holds
if PAI ever drops an armed report for a moment (armed, disarmed, armed): the house follows the
disarm and ignores the return. A panel coming back from offline already armed is still followed.

It has been live since 2026-11-14. The panic mapping is untested against the panel. The notification targets are neutral placeholders.

## `kitchen-workarea.json`

Switches the workarea light with presence at the counter: on when someone is there, off after 5
minutes with nobody. Does nothing while Kitchen Light Control is off. See
`docs/presence-lighting.md`.

## `house-away.json`

Leaving means arming Away, and Away turns the house's automations off (2026-10-14). Each room's
presence lighting is paused, but only in rooms where it was on, so a room someone switched off by
hand stays off on return. The paused list is kept in a text helper, so a restart while away loses
nothing. Then every indoor light and media player is switched off, and both adults at once get one
note naming anything still open. There is no wait in it (2026-11-14): a one-minute wait before the
note held the queued run, so a disarm right after an Away restored nothing for a minute. The corridor keeps its presence lighting, because
it is the way in to the keypad. Coming back (Disarmed, Home or Night) restores exactly the rooms
that were paused. Climate is not here: the climate loop already has its own away band.

## `climate-stop-ac-at-once.json`

Night AC switched off at night, or Sleeping here on, sends OFF to that room's AC directly, re-sent twice while
it still runs. Only where HA controls the climate. Why the climate loop alone was too slow:
`docs/climate-control-design.md`, v6.17.

## `house-front-door-away.json`

The front door is a zone of the EVO192 panel, but the Alarmo → EVO sync is still disabled, so
arming Away from Home Assistant (the everyone-left offer) leaves the panel disarmed and nothing
watching the door. This tells both adults, time-sensitive, when the SwitchBot lock unlocks or jams (a
jammed lock may have left the door unlocked) or the door opens (the panel's wired contact alone since 2026-12-27; the lock's sticks at open) while the house is armed Away.
It stays quiet when the panel itself is armed Away, because the panel raises its own alarm, and
while a tracked phone is home: someone coming back opens the door before disarming, and that
was the commonest trigger by far (review 2026-10-20). An
offline panel watches nothing, so that case is told. It only notifies. A returning person whose
phone has not yet reached the home zone still gets the note, and it says so: "If that is you,
disarm". (Issue #7.)

## `house-lock-door-away.json`

That note fires only on a *change* to unlocked. On 2026-12-05 the house was armed Away with
the door already unlocked, and it stayed unlocked for two hours with nothing said. This
locks it, on four triggers:

- the house becomes armed Away;
- the door closes (10 s) while armed Away, for someone who arms and then walks out;
- the lock has sat unlocked for 5 minutes while armed Away;
- a **watchdog** after 10 minutes armed Away (review #103 F1). Every other run tries to lock only
  when the lock reads `unlocked`. A lock that reads `unavailable`, `unknown` or `jammed` at arm
  time would make them all exit silently, which is the incident again. The watchdog says so
  whenever the door is not `locked` for any reason, and names what the lock and door read.

It only throws the bolt when the lock reads `unlocked` and `binary_sensor.house_front_door` reads
closed. That is the alarm panel's contact, with the lock's own only while the panel is offline
(2026-12-26: the lock's contact stuck at open for hours, which would have held the bolt back). It waits up to 60 s for `locked` and tries once more, but only while
the door is still closed and the house still armed Away. A failed attempt tells both adults at
once (time-sensitive, tag `door-lock-away`, separate from the while-away note's tag because it
is a different fact).

It is not gated on `zone.home`: a phone still counted home for a minute after the door shuts
must not keep the door unlocked. Someone coming home unlocks and opens within seconds, well
inside the 5-minute window. If they shut the door before disarming, the 10-second close trigger
locks it behind them. That is harmless from the inside (thumbturn) and accepted.

`single`, `silent`: the triggers can land together on one arm, and one run (at most about
2 minutes) covers them. A close dropped during a run is caught by the 5-minute trigger or the
watchdog. A failed attempt and the later watchdog can both send a note; they share the tag, so
the phone shows the newer one. A lock that is already jammed or offline at arm time is first
said at the watchdog, 10 minutes in. Accepted: a Home Assistant restart resets the `for` clocks, so the 5-minute and
watchdog triggers measure from the restart and not from the arm.

## `house-everyone-left.json`

Ten minutes after the last phone leaves home, one notification to both adults: which lights are
still on, and an offer to arm Away unless the alarm is already Away, arming or going off. Nothing
happens without a button. Arm Away is honoured only if the house is still empty when the button is
pressed, and someone coming home clears the notification. A child's phone counts, so a child home
alone is not an empty house.

Not everyone has a phone. A child can be at home with a sitter while every tracked phone is away,
so the names of anyone who can be home without one are kept in a text helper on the instance (not
here). When it names someone, the offer becomes a question ("Is <name> with you?") and the arm
button is the yes. No answer means no: the alarm is left as it is. Any future automatic arming
must ask the same way.

## `house-welcome-home.json`

The way back from Away (operator, 2026-11-21: "make sure the alarm switches back automatically to
home mode once we come back home"). When any tracked phone arrives in the home zone after at least
five minutes away, and the alarm is Away or still in Away's exit delay, the alarm goes to Night
inside the night schedule and to Home otherwise. Both adults get a note saying who arrived.

Leaving Away also disarms the physical panel (the alarm sync), so this is an automatic disarm, and
it is built narrowly on purpose. It acts on arrival in the home zone, not on approach. It ignores a
person restored after a restart, a tracker reconnecting, someone already home, and a phone that
blips out of the zone and back within five minutes (a phone left at home). It never touches an
alarm that is Home, Night or Disarmed, counting down an entry delay, or going off.

After switching it checks the alarm really reached Home or Night. If not (the exit-delay path has
to disarm before it can arm), both adults get a critical alert saying what state it is in. A phone
in the wrong hands is the risk left open: the note has a "Not us - arm Away" button for exactly
that. The button arms only from Home, Night or Disarmed (otherwise it says why it did not), and
confirms only if arming worked. "Worked" means the target mode, or an exit delay towards it:
Away's own exit delay still running after a failed cancel counts as a failure, not a success.

After a restart a person's away time may count from the restart, so the first arrival soon after
one can need the keypad. That is the safe direction and is accepted.

Not covered by a test: the alarm calls, the panel following, the failure alert and the button. The
decision is tested in `tests/climate/cases.py` (welcome home) against the live expression.

## `house-night-mode.json`

The alarm is the house's day/night switch (2026-10-11). `alarm_control_panel.home` in `armed_night`
is night for the climate loop, the lights and Adaptive Lighting's sleep mode. The night schedule
only moves the alarm at its edges, so a manual switch to day or night wins until the next edge.
Alarmo has no sensors, codes or sirens here, so arming it is a mode switch and nothing else.

## `purifier-after-cat-toilet.json`

Runs the corridor air purifier after the litter box reports a completed visit,
for up to 30 minutes or until PM2.5 returns to baseline.

Two things in it are less obvious than they look:

- **"Until PM drops back to 1" cannot be implemented directly.** The purifier
  reports a floor value whenever its fan is off, because it only draws air over
  its laser sensor while the motor turns. Testing the stop condition immediately
  after starting would be true at once and the unit would stop before doing
  anything, so there is a deliberate settle delay before the sensor is trusted,
  and the clear must hold rather than register once.
- **It only ever turns off a purifier it turned on.** A persistent ownership
  flag records that, the run abandons if somebody switches the unit off by hand,
  and a visit that arrives while the purifier is already running is left alone.

- **"Unreachable" is never read as "off".** The fan drops off the network for
  up to a minute every few minutes, so starts are retried until the fan holds `on`,
  and every stop goes through `purifier-stop-reliably.json`, which waits for the
  device to be reachable and retries until it reports off.

Guard expressions are covered by `tests/climate/`; the sequencing is not, and
the suite's README says why.

## `magic-areas.json` and `night-schedule.json`

Magic Areas is configured in config entries and the night schedule in `.storage/schedule`, so
neither appears in `automations.yaml` or a dashboard. These two files are exported so the repo shows
which lights each area switches, in which states, and when night starts (21:00–06:00 since
2026-10-21). The schedule only moves the alarm at its edges (`house-night-mode.json`); the alarm
is what decides night. Reasoning: `docs/presence-lighting.md`.

## `power-solix-grid-watch.json`, `house-vacuum-away.json`, `lights-retry-off.json`

Added 2026-11-23, each decision in one named `want`/`stuck` variable with cases in `tests/climate/`.

- **Power cut.** The Solix C2000 is the office UPS. Grid input under 5 W for two minutes while it
  still feeds a load is a cut: one push, then another when the grid holds for a minute. A battery
  under 20 % with no grid warns. An unreachable Solix (cloud integration) is never a cut, and one
  with nothing plugged in cannot tell a cut from an idle grid, so it stays quiet.
  Since 2026-12-22 there is a local witness too, `binary_sensor.house_mains_lost`: four of ten
  metered Zigbee plugs unavailable while Zigbee2MQTT runs. That day the access point lost power with
  the house, the Solix cloud kept its last reading (235 W in), and a two-hour cut went unannounced.
  The plugs overrule a Solix reading that says the grid is there, for the cut and for its end.
  Replayed over 12-22.12, four plugs match the two real cuts (16.12, 22.12) and nothing else.
  Limits: Zigbee2MQTT needs about ten minutes to call a plug gone, so on 22.12, with the house going
  dark in stages from 14:34, the push would have come at about 15:00; a cut under ten minutes is
  missed. Not covered by cases: the triggers, the helper's delays (2 min on, 1 min off), the push.
- **Vacuum while away.** Ten minutes into Away, the robot starts from the dock once a (local) day,
  08:00-20:00; it is sent home when the house leaves Away. The Roborock and Matter vacuum entities
  are the same robot: Roborock first, Matter when the cloud path is down.
- **Retry an OFF.** Magic Areas switches a room's lights off when it clears. A light still on 90 s
  later that has not changed since is a failed Zigbee OFF, or HA holding a wrong state; left alone,
  Magic Areas skips the next turn-on (2026-10-25). It gets one more OFF and a logbook line, no push.
  So does one that came back on within 60 s of the clear with neither a person (`user_id`) nor an
  automation (`parent_id`) behind the change: a device or poll report undoing the OFF (2026-12-15,
  the office Govee desk lamp read back ON 26 s after MA's OFF and stayed on all evening). Members
  come from the group's `entity_id` attribute, because `expand()` of a Magic Areas group returns the
  group itself; `wiring.py` renders that live. 60 s is two polls of Govee local (its
  `SCAN_INTERVAL` is 30 s). An HA restart cannot cause a retry: it cancels the 90 s `for:` countdown.
  Accepted: a wall switch, a power restore, or a Zigbee button bound to a bulb that turns a light on
  within 60 s of the clear, in a room still clear 90 s later, has that one light switched off once.

Not covered by the cases: the waits, the actual commands, and notification delivery.
## `air-changes-decay.json`

Added 2026-12-07 (operator: "do you really need people to be away or the room unoccupied to
measure?"). Air changes need only the CO2 room empty, not the house: nobody breathing in it, the
window shut. A run starts when a room has been empty 10 minutes with CO2 at 900 ppm or more and no
window flagged, and ends when someone comes back, a window opens, CO2 nears outdoors, or after 6 h.
The rate is the leak meter's formula and goes into the same `input_number.leak_ach_<room>`.

- A run cut by a window is discarded; so is one faster than 3 /h (an airing the detector missed).
- Under an hour, or a fall of under 15 % of the excess, is noise, not a figure.
- CO2 that rose means someone was breathing in the room unseen: not a decay.

Cases in `tests/climate/` (`air changes:`) cover every start, end, store and next-run decision; `wiring.py` (`decay_rooms`) fails
if a CO2 room is left out or a presence or window entity it names does not exist.

## `house-leak-meter.json`

Added 2026-11-23. Away sets every room to 16 °C, so from an hour into Away the flat cools unheated:
a free airtightness test each time the house is empty. A snapshot is stored in an `input_text`
(it survives a restart); when Away ends the meter records, per room, the share of its
indoor-outdoor gap lost per hour, and for each CO2 room the air changes per hour (CO2 decay toward
the meters' 400 ppm floor).

- A room losing heat at twice the flat's median is the **leakiest**: structure, not an event.
- If it is also 1.8x its own last run, it is probably a **window** left open: one push, and that run
  is not kept as the room's baseline.
- A room that warmed with the heating off (the office, from its IT gear) is reported as kept warm
  and left out of the comparison.

Both floors share air over the open stairs, so the CO2 rate is the flat's, not one room's. The
first measurements (11-16, 11-21): about 0.5-0.8 air changes per hour; one child's room cooled 2-4x
faster than the rest. Cases in `tests/climate/` cover the maths; the snapshot and the writes are
checked against live state, not by a case.

## `energy-degree-days.json`, `energy-gas-interval.json`

Added 2026-11-23: heating energy and an indicative A–G class (`docs/heating-energy-rating.md`,
reviewed twice). Degree-days accumulate nightly; each weekly gas reading is judged against the
model and either counted, held out for the operator (**Count it**), or marked a gap. The
`Energy *` template sensors in `resolved-sensors.json` carry the coefficients, the between-reading
estimate, the kWh/m²·year figure and the class.

## `hot-water-schedule.json` (not exported yet)

The Tado hot-water zone's active timetable, as set in the Tado app. Until the first run, the
schedule is recorded in `docs/hot-water.md`. Home Assistant cannot read
Tado schedules, so `tests/tado/export.py` reads it from the Tado API. The script signs in with its
own device login, because Tado's refresh tokens rotate and borrowing Home Assistant's would log
the integration out. Run it after changing the schedule in the app. Reasoning: `docs/hot-water.md`.

## `hot-water-flush-reminder.json`

Two pushes on the days of the 65 °C legionella cycle (Wednesday and Sunday 18:30-21 h), skipped
while the hot water is off: at 18:30, an adult runs the children's water tonight (no mixer); at
20:45, children out of the bath, then run every hot tap. The two pushes carry different tags, so
the flush does not replace the warning on the phone. `tests/climate/wiring.py` checks the times,
their trigger ids, the days, the off-guard, one push per trigger and the distinct tags. Reasoning: `docs/hot-water.md`.

## `house-hot-water-by-hand.json`

A tank set by hand (a temperature, or off) goes back to its Tado schedule after
`climate_manual_hold_hours`, like a valve or an AC touched by hand. Checked every 15 minutes. HA's own
Away pause and 65 °C hold (`house-hot-water-away.json`) are left alone. Reasoning: `docs/hot-water.md`.

## Pushes kept in HA, and the arm offer answered both ways (2026-11-24)

- `house-push-mirror.json`: every `notify.mobile_app_*` call is copied to a persistent notification
  (the bell), one entry per tag (else per title), kept until dismissed. A tapped iOS push opens HA
  without its text; this is where it is read again. `clear_notification` dismisses the copy.
- `house-everyone-left.json`: the arm offer gains a second answer, "<name> is at home" /
  "Someone is home", which clears the note and leaves the alarm and lights alone; tapping the note
  opens the Security view. iOS shows the buttons on a long press or pull-down of the banner.

## One message to both phones (2026-12-25)

- `house-message-both-phones.json`: `script.notify_both_phones` takes `message`, and `title` and
  `data` when wanted, and pushes exactly that to both adults' phones. Seven automations held the
  same push twice, 19 pairs in all; they call the script now, and a new phone is one edit.
  Six are exported here; the seventh, *House — new Home Assistant login*, is live only.
- Both pushes go out at once. A failed push is logged as an error and costs neither the other phone
  its message nor the automation its next steps. Before, the alarm sync's pairs had no such guard:
  a failed first push skipped the second and the steps after it.
- **Not contained:** a phone whose `notify` action no longer exists (renamed or re-added). The other
  phone still gets the message, but the automation stops there, `continue_on_error` or not (tested
  2026-12-25; the direct pushes stopped too). After changing a phone, run the script once.
- The pushes are still `notify.mobile_app_*` calls, so the push mirror (above) keeps its copies.
- A push for one phone only (the climate, gas and water notes) stays a direct `notify` call.
- `tests/climate/wiring.py` fails on a pair written into an automation, a call without a message, a
  misspelt field, or a script that no longer reaches two phones. `cases.py` has six cases for the
  payload itself.

## Mould risk and frost night target (2026-11-24)

- `climate-mould-risk.json`: a room's mould figure (humidity at its coldest wall) above 80 % for
  6 hours pushes once.
- `climate-coldest-hour-ahead.json`: hourly, the coldest of the next 12 forecast hours, read by
  `sensor.climate_night_target_<room>`, which both climate automations now use as the night target.

Design: `docs/mould-and-frost-setback.md`.

## Arrival pre-heat (2026-11-24)

- `climate-arrival-preheat.json`: after a long Away, someone heading home within 15 km lifts the Away
  floor (input_boolean.climate_arrival_preheat) until they arrive, turn back or two hours pass.
  Design: `docs/mould-and-frost-setback.md`.
