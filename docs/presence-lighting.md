# Presence lighting (2026-10-07)

Magic Areas runs the room lights from presence. Until now it only ever switched them **off**: each
room's "turn on" groups (`overhead_lights` etc.) were empty, so occupancy changed nothing, while the
all-lights group still switched off when the room cleared.

## What turns lights on

A room's lights come on when Magic Areas reports it **occupied** and **dark**, and its *Light
control* switch is on. Only rooms with a real presence sensor take part — a room whose only
"presence" is a media player playing would light up whenever the TV is on.

| room | presence sensor | on-group | dark gate | state |
|---|---|---|---|---|
| Closet | Closet Motion (Zigbee motion) | none since 2026-12-06: its bulb moved to the corridor | — | **on** (2026-10-11), nothing to switch |
| Corridor | Corridor Presence (Aqara FP1 mmWave, zones since 2026-12-06) + the entrance PIR + the front-door contact + the Stairs Motion sensor | Wardrobe Light = FP1 zone 1; entrance light = FP1 zone 2 or the entrance PIR; corridor light = anyone (see the 2026-12-06 zones section) | none — interior | **on**. The corridor ignores night since 2026-12-06: its *accented* and *sleep* states are the FP1's two zones |
| Living room | FP2 (zones) + kitchen motion, since 2026-10-11 | The Moon, Aurora (+ Beam Lights accent) | `living_room_bright` — the FP2 itself, real time (2026-10-20) | **on** |
| Kitchen | FP2 zones + kitchen motion | see the 2026-10-11 and 2026-10-14 sections | accent gate `kitchen_dark` = NOT `living_room_bright` | **on** |
| Hallway | Hallway Presence (FP300) | Hallway | `lighting_hallway_bright` — the FP300 lux (2026-10-20) | **on** |
| Stairs | Stairs Motion (IKEA, at the foot of the stairs) + Hallway Presence (the top) | Stairs Light | `lighting_hallway_bright`, like the hallway | **on** (2026-10-25) |
| Office / guest room | Office FP2 (mmWave), since 2026-11-24 — the Bebecam is no longer in the area, and media players no longer count as presence here | Office Main (overhead, day); Hugo (accent, day and night) | `lighting_office_bright` — the office FP2 against its own slider, like the hallway (2026-12-01) | **on** (2026-11-24) |
| Kids room 1 | SwitchBot Presence Sensor (mmWave, BLE), since 2026-11-30 | Bookshelves, desk, lamp (accent: occupied, extended, sleep; acts on entry only). Main ceiling light and the desk as task light have no states: presence never switches them on | `lighting_daylight` (outdoor) until the sensor's own light level is calibrated | **on by day, off at night** (2026-11-30) |

**The symptom of a room that is not set up:** Magic Areas switches its lights OFF when the room
clears but never ON. "On" needs the room's lights in *overhead_lights* with state *occupied*; an
empty list is the default. That is what the closet and corridor showed on 2026-10-11.

To add a room: put a presence sensor in its area, assign its lights to *overhead* (state
*occupied*) in the area's Magic Areas options, set its dark entity, turn on its *Light control*.

## Darkness: `binary_sensor.lighting_daylight`

Magic Areas treats a room as **dark around the clock** unless it is given a dark entity, so without
one the living room's lamps would come on at noon. `binary_sensor.lighting_daylight` is that
entity: `on` = bright enough, no lights.

- Source: the terrace's outdoor illuminance, against `input_number.lighting_dark_below_lux`
  (400 lx; the helper's minimum is 50, so a "never dark" 0 cannot be set). When that Zigbee
  sensor drops, the sun's elevation decides — **with its own hysteresis**: a dark room needs the
  sun above 12° to turn bright, a bright one stays bright down to 6°. Without it, a dark, occupied
  room whose sensor died at noon flipped straight to BRIGHT and lost its lamps (review 2026-10-07).
  No lux and no sun elevation at all reads as dark.
- **It is an OUTDOOR proxy, uncalibrated against the living room.** Drawn curtains or a dull
  north-facing room are dark indoors while the terrace reads bright; then presence will not light
  the lamps and BRIGHT will switch them off. Tune the threshold from experience; it is a house-wide
  helper. Do not reuse this entity for a room with very different windows without checking it.
- **Hysteresis is the point.** Magic Areas reacts to a room turning BRIGHT by switching an
  *occupied* room's lights off — with someone in it. So the sensor goes dark below the threshold but
  needs **twice** the threshold to come back bright; a cloud at dusk cannot flick the lamps.
- After a restart it starts on the dark side: the failure is a lamp left on, not one switched off.
- It is a template rather than a `threshold` helper or Magic Areas' own illuminance threshold
  because both need the lux sensor alive (no sun fallback), and the latter needs a light sensor in
  the room itself.

Tests: `tests/climate/cases.py` (*daylight:* cases straddle every edge, lux and sun, in both
directions; a missing threshold helper; no sun elevation) and `mutate.py` (lux hysteresis removed or
inverted, sun hysteresis removed, 0 lx treated as dead, no sun fallback, bright after a restart).

## Known behaviour

- A manual switch-off while the room is occupied is respected until the room next clears.
- At sunrise an occupied room's lamps switch off (BRIGHT). That is Magic Areas' design.
- Night walks through the living room switch the lamps on at their last brightness. If that is
  unwanted, a *sleep* entity and *sleep_lights* are the native fix.
- **A group that reads on is not switched on.** Magic Areas skips the turn-on when its group
  already reports `on`, and a group is on if any member is. When a Zigbee command to switch a
  light off fails, Home Assistant keeps showing it on, and the next occupancy lights nothing in
  that group, not even its other lights. Seen in the corridor 2026-10-25 (an OFF to the corridor
  light failed at 11:21; at 17:04 the corridor stayed dark). The cause is the mesh, not the config.

## Day and night in the corridor (2026-10-11; both lights at night since 2026-10-22)

*2026-10-22 (operator): both corridor lights now come on at night too. The entrance light moved
from* overhead *into* task *beside the corridor light, so it has the `sleep` state as well;*
overhead *is empty. The original split is kept below for the reasoning.*

Two Magic Areas light groups: *overhead* = entrance light, state `occupied`; *task* = corridor
light, states `occupied` + `sleep`. Under `sleep` (a priority state) MA drops the non-priority
`occupied` match, so only the corridor light comes on at night. If night begins while someone is
there, the entrance light is switched off; at 06:00 it comes back on if the corridor is occupied.
Since 2026-10-11 the night is the ALARM'S night mode for the whole house (climate, lights,
Adaptive Lighting sleep); the schedule only moves the alarm at 22:00 and 06:00, and switching the
alarm by hand wins until the next edge. See climate-control-design.md v5.12.

## Kitchen (2026-10-11)

Kitchen Motion (motion + lux). **Kitchen Top** is the task light: on with motion at any light level.
**Gallery** (overhead) and **Beam Lights** (accent) only when the kitchen is dark. Magic Areas
cannot gate one group on darkness (a dark entity gates the whole room, and `dark` is not a group
state), so darkness enters as the *accent* state: `accent_entity` = `binary_sensor.kitchen_dark`, a
native `threshold` helper on the kitchen lux (on below 15 lx, off above 35 lx). Task = states
occupied + accented; overhead and accent = accented only. Accented is a priority state, so in the
dark all three are on; when it brightens, gallery and beam go off and the top stays.
- The lamps add only a few lux at the sensor (0–8 lx measured with all three on), well inside the
  20 lx hysteresis, so they cannot switch themselves off. Re-check after a sunny day's data.
- Light control is OFF by the operator until presence sensing arrives; a motion sensor clears on a
  person standing still at the counter. The Echo Dot playing also counts as presence here.

## Living room and kitchen, measured in the room (2026-10-11)

The living room now has an **Aqara FP2** (HomeKit): presence zones 1–4 in the living room, zones 5–6
in the kitchen (the space is open, with a bar in the middle), and its own light sensor. The kitchen
gained a second motion + light sensor at the dining table.

- **Living room darkness is measured in the room**, not outdoors: `sensor.living_room_light_level`
  (native `statistics`, 10-minute mean of the FP2 light level, which jumps 40–80 lx within seconds as
  people move) feeds `binary_sensor.living_room_bright` (native `threshold`: bright above 200 lx,
  dark below 100 lx; "Show as: Light", the only class Magic Areas accepts as a dark entity). Lamps
  come on only when the room is dark, and Magic Areas switches them off when daylight makes it bright.
- **The lamps cannot switch themselves off.** Measured 2026-10-11 12:22: both lamps off for 19 s and
  the FP2 reported no change at all — their contribution is below its reporting step, far inside the
  100 lx band.
- **Kitchen presence bleeds into the living room, on purpose** (operator, 2026-10-11: "so that the
  ambient lights stay on"): the living room's Magic Areas counts FP2 zones 5–6 (kitchen and work
  area, on the living-room device) and, via `include_entities`, both kitchen motion sensors. Someone
  at the bar, the worktop or the dining table keeps the living-room lamps on. One way only: the
  living room does not light the kitchen. The lamps still only come ON when the living room is dark.
- **Kitchen light level** = mean of both kitchen light sensors (native `min_max`); `binary_sensor.kitchen_dark`
  now reads it (dark below 15 lx, bright above 35 lx). The worktop sensor reads ~3x the dining one.
- `binary_sensor.lighting_daylight` (outdoor) is no longer used by any room; it stays, tested, for
  rooms without a light sensor of their own.
- The **FP300** presence sensor is paired but unnamed and unplaced — not in use yet, left alone.

### One darkness for the open space (2026-10-11, evening)

The operator: kitchen lit, living room dark, "despite it being essentially the same space —
separated by the bar", and "the current amount of light is already a little too dark".

- **Cause 1 — two sensors, two scales.** The living room judged darkness by the FP2 (100/200 lx), the
  kitchen by its corner sensors (15/35 lx). All report lux — it was not a unit problem — but they sit
  in different light: at noon the FP2 read ~290 lx while the kitchen sensors read ~50. Now ONE signal
  decides for both: the FP2's 10-minute mean (`sensor.living_room_light_level`), which sees both
  halves. `binary_sensor.living_room_bright` (bright above 300, dark below 150) and
  `binary_sensor.kitchen_dark` (its exact mirror) read it, so the two halves always agree. Thresholds
  raised from 100/200 at the operator's request. The kitchen corner sensors remain for presence and
  display; `sensor.kitchen_light_level` no longer drives anything.
- **Cause 2 — Magic Areas' manual latch.** Any light change Magic Areas did not make sets the room's
  groups to `controlling: false` until the room next EMPTIES. The lamp measurement at 12:22 (lamps
  off/on by hand) tripped it, and the open-plan room — TV, FP2 zones, kitchen bleed — never emptied,
  so at 17:08 the room went dark and nothing came on. **Never toggle a room's lights to test or
  measure while it is occupied**; the lamps were switched on by hand for the evening and the latch
  releases at the next empty room.
- Risk: the FP2 is now a single point of failure for open-space darkness. Unavailable reads as dark
  in the living room (lamps may come on) and as not-dark in the kitchen (gallery/beam stay off).

### Outdoors wins; worktop and kitchen motion switch the Workarea (2026-10-12)

*Outdoors-wins was removed on 2026-10-20 — see the last section.*

The operator: kitchen and living room "dark" while it was bright outside. The FP2 sits in the dim
half of the space (58–167 lx all morning against 16 000+ lx on the terrace), so a darkness judged by
the FP2 alone called a sunny noon dark.

- `binary_sensor.living_room_bright` and `binary_sensor.kitchen_dark` (the entities Magic Areas
  reads) are now template helpers over two inputs: outdoor `binary_sensor.lighting_daylight`
  (hysteretic) and the old FP2 thresholds, renamed `binary_sensor.open_space_indoor_bright` /
  `_dark`. Bright outside = bright inside, whatever the FP2 says; otherwise the FP2 decides, as
  before. Tested in tests/climate (`open space:` cases, prefix `Lighting`).
- Not covered on purpose: a sunny day behind closed curtains reads bright.
- **Workarea** (`light.h1ab2_2`, on/off): `automation.kitchen_workarea_on_with_worktop_presence`
  turns it on when FP2 zone 6 (worktop) or `binary_sensor.kitchen_motion_occupancy` goes on. Not the
  kitchen area state, the dining-table sensor or FP2 zone 5. Off stays with Magic Areas (task group).
  *Superseded 2026-10-14, see below: Workarea follows the counter only.*
  Not testable by the suite (actuation); the trigger entities were checked against live state.
- Room pages open with an **Occupancy** tile (Magic Areas sensor: state and time since), tap = more-info
  with the active sensors and history. Lint C23.

## Hallway (FP300), battery watchdog, lights left on (2026-10-12)

- **Hallway presence lighting.** The FP300 ("Hallway Presence", Aqara, Z2M) is the hallway's only presence
  sensor. Magic Areas: `overhead_lights` = `light.hallway`, state `occupied`, light control ON, no dark
  entity — lit at any hour, like the corridor (*a dark entity was added on 2026-10-20, see the last section*). A dark entity was deliberately not added: the sensor's
  lux is noisy (60–210 lx at noon) and sits near the bulb it would switch, so the lamp itself could
  read the room BRIGHT and switch it off under someone. **The bulb is on a wall switch.** With the switch
  off the bulb is `unavailable` and Home Assistant cannot light it; presence lighting only works while
  the switch is left ON (manual control then needs a battery button/dimmer, or a relay behind the switch).
- **`sensor.any_low_battery`**: lists every battery sensor under 20 % by entity id (state `none` when
  there is nothing to say; ids since 2026-10-20, issue #3, so Home shows each as a tile that opens
  it, and the watchdog's message turns them into names and levels). Phones (`mobile_app`) and the car (`volvo`) are skipped by
  integration, and the vacuums by device (every entity of a device that has a `vacuum.*`): they are
  charged, not replaced. *Audit 2026-10-20: the Roborock is also bridged over Matter, and that copy of
  its battery belongs to no `roborock` entry, so skipping it by integration missed it.* This is the
  only battery list: Home's Needs attention opens on it and renders it (lint C29). The binary
  `Any battery low` and the card's own copy (15 %, a `volvo` substring skip) were retired the same
  day, after a leak sensor at 15 % was named by this sensor and hidden on Home. The list stops before 240
  characters and ends `+N more`: Home Assistant rejects a longer state, and `unknown` would hide the note. `automation.battery_watchdog` notifies Vadim's phone at
  09:00 daily and the moment the first sensor drops under 20 %. An unavailable battery is a different
  alert and is NOT listed (a dead smoke/CO alarm battery reads unavailable today).
- **`sensor.lighting_left_on`**: how many lights are still on; their entity ids are the `lights`
  attribute (an empty list when none). Group lights (Home Assistant groups carry `entity_id`,
  Zigbee2MQTT groups `group_entities`) and the UniFi `*_led` indicators are skipped.
  *(2026-12-20: the state used to be the comma-joined ids. With 18 lights on that passed Home
  Assistant's 255-character state limit, the state fell back to `unknown`, and the push said nothing
  about the lights exactly when most were on. A UI template helper cannot carry attributes, so the
  sensor is now a `template:` sensor in configuration.yaml; `tests/climate/harness.py` reads those
  too, so its filter stays under test.)*
  `automation.lights_left_on_when_everyone_leaves`: `zone.home` below 1 for 10 minutes -> both adults'
  phones get "Still on: …" with a **Turn them off** button; the button is honoured for two hours and
  turns off whatever the sensor lists at that moment. Nothing is switched without the tap.
  *(2026-10-14: that automation was folded into House — everyone left,
  `automations/house-everyone-left.json`, which carries the same list in its one note. The battery
  watchdog is exported as `automations/battery-watchdog.json`.)*
- Not reachable by tests: the notifications and the button. Both roll-ups' expressions are covered in
  tests/climate (`battery:` and `left on:` cases, mutations in mutate.py); the automations were
  checked by rendering their message templates against live state, never by `automation.trigger`.

### The indoor level is a slider (2026-10-12)

*The slider stays; the 10-minute mean and the two indoor helpers were removed on 2026-10-20 — see the last section.*

The operator: changing a light level should not need a code change. The living-room and kitchen
darkness decision is now `binary_sensor.open_space_indoor_bright` / `_dark` (template helpers, with the
same entity ids the wrappers already read) judging the FP2's 10-minute mean against ONE number,
`input_number.lighting_indoor_dark_below_lux` (default 150): dark below it, bright above TWICE it, held
in between, exactly the outdoor rule. Both sliders are in the admin panel, System -> *Lighting levels*,
next to the live readings. A slider that is missing, unavailable or <= 0 falls back to 150 (a new
input_number starts at its minimum, 20). A dead FP2 reads as not bright and not dark, as before.
This replaced two native `threshold` helpers: those only take literal limits, so they cannot follow a
slider. The cost is two templates where there were two helpers; the band is no longer independent of
the slider. The old helpers' held state was lost in the swap: inside the band a first evaluation
starts dark / not-dark. The hallway has no darkness check and no slider.

## Zigbee groups, the counter, and a Magic Areas bug (2026-10-14)

- **Living Room Main and Gallery are Zigbee2MQTT groups** (ids 1 and 2; Kitchen Beams joined as 3 on
  2026-10-24, Kitchen Main as 4 on 2026-11-30), not Home Assistant groups.
  A Home Assistant group sends one command per bulb, so the bulbs switched one after another; a
  Zigbee group is one broadcast, so they switch together. Each took over the old entity id
  (`light.living_room_main`, `light.gallery`), so Magic Areas, Adaptive Lighting, the dashboards and
  Alexa needed no edits. The member bulbs are hidden.
- **Beam Lights belong to the living room** (operator: they hang between the two rooms and the
  living-room side is used more): living-room accent group, states occupied/extended. The kitchen's
  dark-only accent group is Kitchen Top alone.
- **Workarea follows the counter.** It left the kitchen task group (it is back in it since
  2026-10-21, `occupied` + `sleep`, so Magic Areas drives it too); the counter automation turns it
  on with FP2 zone 6 or kitchen motion and off once both have been clear for 5 minutes.
  Since 2026-12-31 it does nothing, on or off, while Kitchen Light Control is off
  (`automations/kitchen-workarea.json`). The operator had turned that switch off to keep the kitchen
  as set, and the automation switched the workarea off twice anyway. An unavailable switch also
  stops it. A light left on when the switch comes back goes off the next time the counter, or the
  whole kitchen, empties. `wiring.py` (`presence_autos_obey_light_control`) checks the condition.
- **Magic Areas 4.4.2 leaks listeners on reload.** Its light groups and presence sensor subscribe to
  area-state changes without registering the unsubscribe, so every reload (any options change, and
  every registry edit with `reload_on_registry_change`) left the previous objects running with their
  old configuration. The kitchen had five overhead groups, one of them still turning the gallery on
  by day after it had been set to dark-only. Fixed upstream (jseidl/magic-areas #635) but not yet
  released; the same two-line fix is applied locally and a restart cleared the leftovers. Do not
  re-download 4.4.2 from HACS: it would restore the bug.
- **A bulb switched off at the wall is not an alarm.** Wall-switched bulbs read `unavailable`;
  nothing alerts on that, by the operator's decision.

## The room decides: real-time darkness with a fallback (2026-10-20)

The operator: the upstairs hallway lit "even when it's a lot of sun outside and in the room", and the
living room "was very dark before the lights turned on". Asked to simplify the set-up and use
real-time data where there is any, with a fallback.

**Why the living room stayed dark.** It was occupied and the FP2 read 150 lx at 16:49 and about 50 lx
by 17:13 — dark by the room's own slider. The terrace still read 1469 lx, and the 2026-10-12 rule
"bright outside is bright inside" held the lamps off until the terrace fell below 400 lx at 17:40:57.
Fifty-one minutes in a dark room. The 10-minute mean of the FP2 would have added lag on top. The kitchen
motion sensors (which report light only on motion or at an interval) were not involved: they had not
fed the open space's darkness since 2026-10-11.

**One rule, used by every room that has a light sensor.** A template binary sensor, *Show as: Light*
(the only class Magic Areas accepts as a dark entity), on = bright:

- the room's own lux, as reported — no statistics in between;
- bright above TWICE the room's slider, dark below it, held in between;
- native `delay_off` 1 min: a dip has to last a minute before lamps come on. The FP2 dips for single
  seconds (83 lx for one second at 16:10 between readings of 220–260); the 10-minute mean used to
  absorb that, the delay now does, without the lag;
- native `delay_on` 5 min: Magic Areas switches an OCCUPIED room's lights off when it turns bright, so
  a passing sunbeam must not do that;
- the sensor dead or unknown -> outdoor `binary_sensor.lighting_daylight` decides. Outdoors is only
  the fallback now, never an override.

| room | dark entity | sensor | slider (default) |
|---|---|---|---|
| Living room | `binary_sensor.living_room_bright` | FP2 light level | `input_number.lighting_indoor_dark_below_lux` (150 -> bright above 300) |
| Kitchen | accent gate `binary_sensor.kitchen_dark` = NOT `living_room_bright` | — one decision for one open space | — |
| Hallway | `binary_sensor.lighting_hallway_bright` | FP300 illuminance | `input_number.lighting_hallway_dark_below_lux` (30 -> bright above 60) |
| Office (2026-12-01) | `binary_sensor.lighting_office_bright` | FP2 light level | `input_number.lighting_office_dark_below_lux` (30, floor 30 -> bright above 60) |
| Bedroom | `binary_sensor.lighting_daylight` | outdoor (the new air-quality sensor has no lux) | `input_number.lighting_dark_below_lux` |

**The hallway's 2026-10-12 objection, measured.** A dark entity was left out because the FP300 sits
near the bulb it switches. Measured: the lamp adds 10–20 lx at the sensor (06:27 0 -> 11 lx, 17:39
12 -> 32 lx), while the hallway reads 30–500 lx by day and the lamp had been switching on at 126–250
lx. With the band at twice the slider, the lamp alone cannot carry a dark hallway past the upper edge.
That only holds while the slider is at least 20 lx, so the template raises anything lower to 20 —
the floor is in the logic, not just in the helper's bounds.

**Removed:** `binary_sensor.open_space_indoor_bright` / `_dark` (folded into the two room sensors).
`sensor.living_room_light_level` (the 10-minute mean) and `sensor.kitchen_light_level` are no longer
read by anything; deleting them was left to the operator. The admin panel's *Lighting levels* section
shows the FP2 reading live and has the hallway slider and reading.

**Accepted:** a closed-curtain afternoon now reads dark in the living room (the FP2 sees the room as it
is), so the lamps come on behind drawn curtains — that is the point of measuring indoors. The open
space still has one light sensor; when it dies, outdoors decides for both halves.

Tests: `tests/climate/cases.py` — *open space:* and *hallway:* cases straddle both edges, the held band
in both directions, the slider moving the edge, a missing or too-low slider, the dead-sensor fallback
by day and by night, and the 17:40 case itself (FP2 80 lx, terrace bright -> dark). `mutate.py`
reintroduces outdoors-wins, the missing floor, no hysteresis, a dead sensor reading dark, an ignored
slider and a kitchen that stops mirroring; each is caught by a case failing on its value. The delays
are native helper options and are not reachable by the suite; they were read back from the live
config entries.

## Night starts at 21:00; the open space stays dark towards the bedroom (2026-10-21)

The operator moved `schedule.climate_night` to start at 21:00, trimmed what Magic Areas lights at
night, and asked for two things: no bedroom lights after nine, and less light reaching the bedroom
from the open space at night. The gallery is right in front of the bedroom's glass door; Aurora and
the kitchen top are strong enough to see from bed.

**Night is still the alarm.** At 21:00 the schedule moves the alarm to Night (from Home or Disarmed),
and `binary_sensor.lighting_night` follows the alarm, so a manual Home/Night switch moves the lights
and the heating together. Nothing about that changed.

**Bedroom.** The lamps (Aladdin, torchère) are accent lights on `occupied`, with `lighting_night` as
the sleep entity. `sleep` is a priority state in Magic Areas, so with the alarm in Night the bedroom's
`occupied` is ignored and the lamps never switch on; entering Night switches them off. With night now
starting at 21:00, that is "no bedroom lights after nine". The lamps came on at 21:13 on 2026-10-21
only because the alarm was still Home then.

**Kitchen: `accented` outranked night.** Magic Areas 4.4.2 has two priority states, `sleep` AND
`accented`. When either is present it drops `occupied`/`extended` but keeps every priority state a
group is assigned to. The kitchen's accent entity was `kitchen_dark`, so on a dark night the kitchen
was `sleep` + `accented`, and the gallery and the kitchen top (both assigned `accented`) stayed
eligible. Seen at 22:05 on 2026-10-21, with the alarm in Night: gallery, kitchen top and workarea all on.

The accent entity was a 2026-10-11 workaround for a kitchen that had one ungated group. Now every
kitchen group is gated on dark, so the kitchen uses Magic Areas' own dark entity instead, the same
`binary_sensor.living_room_bright` the living room reads (one open space). Kitchen top and gallery
are assigned `occupied`, and the workarea `occupied` + `sleep`. At night, `sleep` drops `occupied`,
so the workarea is the kitchen's one night light. The accent entity is cleared.

**Kitchen Beams (2026-10-24, operator).** Two Hue GU10s, KTL and KTR, are Zigbee2MQTT group 3,
`light.kitchen_beams`, with the members hidden and excluded from the area. They are the kitchen's sleep
group, state `sleep` only: they light with presence at night (alarm in Night) and never in the
evening or by day. The workarea stays the task group (`occupied` + `sleep`). `kitchen_dark`
(NOT `living_room_bright`) is read by nothing; deleting it was left to the operator.

**Kitchen Main (2026-11-30, operator).** Five E14 candles above the kitchen table, KD1–KD5, are
Zigbee2MQTT group 4, `light.kitchen_main`. The members are hidden, kept off the room page, and on the
Kitchen exclude list, so Magic Areas sees only the group (operator: it controls the group, never a
bulb). The group is in none of the category groups, so presence never turns it on. It comes on only
by hand, from the Kitchen page or a voice assistant, and that cannot latch the other kitchen lights:
no category group contains it. It is in the area's all-lights group, so it goes
off when the kitchen clears. Presence at the table is planned as a separate change.

**Bedroom mornings.** The operator sleeps in: at 06:00 the alarm leaves Night, the bedroom lost
`sleep`, and turning over in bed (the bedroom is PIR-only) lit the lamps while it was still dark.
The bedroom now has its own sleep entity, `binary_sensor.lighting_bedroom_sleep` = `lighting_night`
OR before noon. In the evening, before night, the lamps still come on with presence. After noon on a
dark day they do too. A side effect, accepted: after midnight with the alarm switched back to Home,
the bedroom still counts as asleep. It is a template because no native helper ORs a binary sensor
with a time window.

**Living room.** Aurora and Beam are accent lights on `occupied` + `extended`, so they drop out at
night already. Only The Moon (sleep group: `occupied`, `sleep`, `extended`) lights at night. The
Moon was also in the accent group. When night started, the accent group turned it off while the sleep
group turned it on, and which one won depended on the order in which the event was handled. It is now only in the
sleep group. That changes nothing by day, because the sleep group is also assigned `occupied`.

Tests: `tests/climate/cases.py` *bedroom sleep:* straddles noon (11:00 sleeps, 12:00 does not) and
covers 06:00 with the alarm out of Night. `mutate.py` moves the noon edge both ways, and each change
is caught by a case failing on its value. The Magic Areas side cannot be reached by the suite: the
priority handling was read in `light.py` (`state_change_secondary`), and the options were read back
from the live config entries.

## Pets at night: sensitivity first, then observe (2026-10-23)

The animals (all under 8 kg) were switching lights on around the house at night and early in the
morning. Three nights of history (2026-10-20 to 10-23) were read for every sensor that lights a
room at night. A **lone** trigger means a sensor fired at night (23:30–05:30) with no other sensor
firing within 3 minutes. A person walking somewhere trips a chain of sensors along the way; an
animal moving around one spot does not.

| Sensor | Lights | Night triggers | Lone | Setting |
|---|---|---|---|---|
| Corridor FP1 (mmWave) | corridor + entrance | 21 | **9** | sensitivity medium → **low** (confirmed by the device) |
| Living room FP2, zones 4–6 (mmWave) | moon lamp, kitchen top | ~80 | 5 | already **low** in the Aqara app (only settable there; HomeKit exposes occupancy only) |
| Living room Reolink camera, motion | moon lamp | 5 | 0, but re-lit the lamp 5 times in 5 min with the corridor | was already at the least sensitive setting (HA's 1–50 is `51 − sensDef`, so 1 = least). **Disabled** with its sensitivity entity, which takes it out of Magic Areas |
| Hallway FP300 (mmWave + PIR) | hallway | 15 | 1 | sensitivity medium → **low requested, not yet applied**: a battery device, and Zigbee2MQTT reported `INDIRECT_TRANSACTION_EXPIRY` twice. Wake it with its button and resend |
| Kitchen, dining Aqara PIRs | kitchen top | 21 | **0** | no setting; fine |
| Paradox entrance / bedroom PIRs | corridor, bedroom | 21 | **0** | pet-immune in practice |
| Bedroom Aqara PIR | none at night | 74 | 59 | people moving in bed; it lights nothing at night, so harmless |

**What the data rules out.** A delay filter (presence must hold N seconds) would not help. Lone
corridor detections last a median 20 s, people's 14–20 s, and about half of all daytime FP2
detections are 15 s or shorter. A cat crossing the open space also trips several FP2 zones in a
row, which looks just like a person. mmWave cannot tell an animal from a person; the PIRs, in
practice, can.

**Decision (operator): change nothing further, observe.** The lower sensitivities get a few nights
before anything structural is tried. To measure them, rerun the same lone-trigger count over the
new nights and compare against the table above.

**In reserve, not built,** in the order they would be tried:
1. Kitchen at night reacts only to the kitchen/dining PIRs, not FP2 zones 5–6. Magic Areas cannot
   change its presence sources by state, so this needs a small night-gated presence helper. That is
   the documented reason a template would be justified over the native option here.
2. Living room dark at night: drop the moon lamp's `sleep` state. The room has no PIR to gate on.
3. Corridor at night needs the FP1 **and** a recent Paradox entrance PIR. Only worth doing if that
   PIR actually sees the night route.
4. Keep every trigger, but hold night lights at the lowest sleep brightness.

## Stairs: their own area, and the corridor light lights them (2026-10-25)

The operator gave the staircase its own area and an IKEA motion sensor at its foot. The stairs are
lit by two lamps: the stairs light (`light.stairs_light`, renamed from `light.stairs` and moved
out of the hallway's group) and the corridor light. The corridor is long, and its mmWave and the
alarm PIR do not cover all of it, so the stairs sensor has to light the corridor light. It should
not light the entrance light.

**Stairs area.** *overhead* = stairs light, state `occupied`, dark entity `lighting_hallway_bright`
(as when the stairs bulb was in the hallway group). Presence = the stairs sensor plus the hallway's
FP300 (`include_entities`), so coming down from upstairs lights the stairs before the bottom sensor
sees you. Adaptive Lighting *Stairs* drives `light.magic_areas_light_groups_stairs_all_lights`.

**Corridor area.** Magic Areas drives a light group only while its area is occupied, so the stairs
sensor is a corridor presence sensor too (`include_entities`). The groups are told apart by
`accented`, whose entity is `binary_sensor.lighting_corridor_presence`: some corridor presence
sensor *other than* the stairs one sees someone (read from Magic Areas' own list, so a new corridor
sensor needs no edit; delay_off 1 min, the clear timeout).

| group | light | states | lit by |
|---|---|---|---|
| *task* | corridor light | `occupied`, `accented`, `sleep` | any corridor sensor, including the stairs one |
| *overhead* | entrance light | `accented`, `sleep` | the corridor proper; by night anything (`sleep`) |

Each light is in **one** group. The operator's first version put the corridor light in *task* and
in an *accent* group; two groups switching one light give conflicting commands. At night `sleep`
lights both, as before (2026-10-22).

**The inverse accent was rejected before it shipped.** "Stairs only" (stairs sensor on, nobody in
the corridor) as the accent, with the entrance light on `occupied`, fails two ways in Magic Areas'
own logic (`light.py`, priority states). The stairs sensor makes the area occupied a moment before a
derived accent arrives, so the entrance light blinks on and off. And when the stairs sensor clears
inside the clear timeout, the accent falls away from an occupied area, which lights the entrance
light for that minute. With the accent on the corridor proper, the stairs sensor never reaches the
entrance light by day.

`binary_sensor.lighting_corridor_presence` deliberately has **no device class**. If it were an
occupancy sensor and someone put it in the Corridor area, Magic Areas would count it as presence
and it would hold the corridor occupied on its own.

Tests: *corridor presence:* cases in `tests/climate/cases.py` (the stairs sensor alone is not the
corridor; someone in the corridor while the stairs sensor is on still is; Magic Areas not loaded),
and two `mutate.py` rows (the stairs sensor counted; the logic inverted). The groups themselves are
actuation and cannot be reached by a test.

## Office / guest room (2026-11-24)

**One area since 2026-12-11.** The household uses the guest room as the office, and two names were
confusing, so the empty Tado-created `office` area was removed and the guest-room area was renamed
**Office** (area id unchanged, alias "guest room"). Magic Areas names its entities after the area
*name*, so every `*_guest_room_*` Magic Areas id was replaced by an `*_office_*` one: four automations
and the Alexa allow-list were repointed, and `tests/climate/wiring.py` now fails when an automation or
the allow-list names a Magic Areas entity that does not exist. Device-based ids such as the FP2's
`sensor.guest_room_office_fp2_*` kept their old names until the FP2 was replaced on 2026-12-16
(below); the new one's ids are `*.office_office_fp2_*`.

An Aqara FP2 went into the office, which is also the guest room. It is wired like the living room,
with two choices of the operator's:

- **One threshold for the household** (superseded 2026-12-01: the office has its own slider). "Use them for the whole household": the office reads its own
  FP2 lux against `input_number.lighting_indoor_dark_below_lux`, the same admin-panel slider as the
  living room, not a slider of its own. `binary_sensor.lighting_office_bright` is the living-room
  template on a different sensor: dark below the slider, bright above twice it, held in between,
  `delay_off` 1 min / `delay_on` 5 min, a dead FP2 defers to `lighting_daylight`. The room read
  about 50 lx at a November noon with the lamps off, which the operator wanted lit. **Moving that
  slider now moves the living room AND the office**; that is the point, not a side effect.

  The helper is a UI template (live config, not in this repo; the suite reads it from the instance):

  ```jinja
  {% set t = states('input_number.lighting_indoor_dark_below_lux') %}
  {% set raw = states('sensor.office_office_fp2_light_sensor_light_level') %}
  {% set low = (t | float) if is_number(t) and (t | float) > 0 else 150.0 %}
  {% if not is_number(raw) %}{{ is_state('binary_sensor.lighting_daylight','on') }}
  {% elif (raw | float) > 2 * low %}{{ True }}
  {% elif (raw | float) < low %}{{ False }}
  {% else %}{{ this.state == 'on' }}{% endif %}
  ```
- **Hugo only at night.** A guest sleeps here, and an FP2 that loses and re-finds a sleeper would
  otherwise switch on the ceiling light. Sleep entity = `binary_sensor.lighting_night` (the alarm in
  Night mode); Office Main is overhead on `occupied`+`extended`, Hugo is accent on
  `occupied`+`extended`+`sleep`. Because `sleep` is a priority state, Office Main is skipped at
  night and switched off when night starts, even with someone working; Hugo stays. The operator
  chose that trade (2026-11-24). Options read back from the live entry; the night switch-over itself
  is Magic Areas behaviour, as in the corridor and bedroom, and was not observed in this room yet. A sleeper the
  FP2 loses and re-finds still gets **Hugo** switched on, by choice: a dim wall sconce, not the
  ceiling light, and the same lamp lets someone work late.

**The lamps cannot read their own room bright.** Measured at fit-up: Hugo at full adds about 10 lx
at the sensor (41 -> 50 lx); Office Main, switched on at 13:19, left the FP2 at 41-50 lx for the
next 25 minutes. Both are far inside the 2x band at the 150 lx default, so there is no
lamp -> bright -> off -> dark -> on loop.

**Presence is the FP2 only.** The area also held the Echo Plus, and Magic Areas counted media
players: an announcement in an empty room would have lit it. `presence_device_platforms` is
`binary_sensor` only for this area.

Tests: *office:* cases in `tests/climate/cases.py` (the noon reading, both edges, the held band in
both directions, the household slider moving the edge, a missing or zero slider, 0 lx as a reading,
a dead FP2 by day and by night) and six `mutate.py` rows (outdoors overriding, 0 lx read as dead, no
hysteresis, a zero threshold, a dead sensor reading dark, the slider ignored). The groups and the night switch-over are actuation
and are not reachable by the suite; the options were read back from the live entry.

### 2026-12-01: the office reads the house-wide daylight, not its own FP2

Operator: "now isn't dark enough for main and accent lights to come on", and light levels must
follow the admin-dashboard settings like every other room, with no per-room tuning. The FP2 here
peaked at ~100 lx at noon with Office Main, Hugo and the desk lamp all on (daylight alone ~60 lx;
Main+Hugo add ~27 lx, the desk lamp ~14 lx), so against the 150 lx indoor slider the room read dark
all day. The Magic Areas dark entity is now `binary_sensor.lighting_daylight` (the outdoor proxy and
its admin slider `input_number.lighting_dark_below_lux`), the same as the bedroom and kids room 1.
`binary_sensor.lighting_office_bright` and its suite cases stay but nothing reads it.
Supersedes "One threshold for the household" above for the office.
Superseded the same afternoon by the next section.

### 2026-12-01, afternoon: the office gets its own slider, like the hallway

Operator: rooms with their own light sensor read it, the hallway being the model; only the three
bedrooms (the bedroom and both kids' rooms) follow outdoor light. The office's sensor was never the
problem, its threshold was: the office reads far less than the living room, so the household 150 lx
slider called it dark all day. `binary_sensor.lighting_office_bright` is back as the office's Magic
Areas dark entity, now on `input_number.lighting_office_dark_below_lux` (admin panel, *Office: dark
below*; default 30 lx, bright above 60) in the hallway's exact form.

**Why 30, and why a floor.** Recorder, 24.11-1.12: dark evenings read 0-9 lx; Office Main and Hugo
together add 18-27 lx at the FP2. Overcast daylight alone reads 14-60 lx, 50-95 with the lamps on.
The band between the slider and twice the slider has to be wider than what the lamps add. Otherwise
a room just under the slider at dusk switches its lamps on, reads bright five minutes later, switches
them off and starts again. At 20 lx (bright above 40) dusk at 19 lx plus 27 lx of lamps would do
exactly that: 46 lx is past 40. So the template raises any slider value below 30 to 30, and the
helper's minimum is 30. The margin is small: the FP2 reports in steps of about 4.5 lx (…23, 27, 32…),
so the worst dark reading is 27 and with the lamps it reaches about 54 against the 60 lx edge. If the
lamps get brighter, re-measure before trusting the floor.

**Accepted:** someone entering a dark-state office on a grey morning gets the lamps for about five
minutes: the lamps lift the reading past twice the slider, and Magic Areas switches an occupied room's
lights off when it turns bright. The hallway works the same way. The office desk lamps are not Magic
Areas lamps; their light counts as daylight to this sensor, which can only make the room read bright
earlier. They are not gated on darkness, so they only raise the base: a dark office still reads
under 30 with them on, and the margin above holds.

On the admin panel the old *Indoor* slider and reading are now labelled *Living room*: nothing else
reads that slider.

Tests: the *office:* cases now straddle 30/60, the floor (a slider at 20), the fallback for a missing
slider (30, not 20 or 150) and the dusk-plus-lamps reading; `mutate.py` adds the floor dropped, the
office slider ignored and the household fallback.

### Desk lamps follow their desk (2026-12-01)

Operator: the desk lamp is on while they sit at the desk and off when they are not, and the second
desk will get the same. The FP2 has a zone per desk. **Magic Areas cannot do this**: its states are
per area (occupied, extended, sleep, dark), with no notion of where in the room someone is, so a
desk lamp in a category group would light for anyone anywhere in the office. The lamps therefore
sit in no category group and follow `automation.office_desk_lamps_follow_their_desk`
(`automations/office-desk-lamps.json`), the same arrangement as the kitchen workarea:

- zone `on` -> that desk's lamp on (if it is off); zone `off` for 5 minutes -> lamp off (if on).
  `to:`-only triggers: a zone that drops to `unavailable` does nothing by itself; once it comes
  back as `off` (from `unavailable` too) and stays clear 5 minutes, the lamp goes off. A zone that
  returns during the 5 minutes cancels the off; `mode: queued` keeps on/off runs in order.
- One `desks` map, zone -> lamp. The second desk is not wired. Its light bar has its own motion
  sensor and switches itself off after 5 minutes, so HA does not control it (operator,
  2026-12-01). It sits in the office area but in Magic Areas' `exclude_entities`, so room clear
  does not switch it off either; `wiring.py` checks both. The plug at that desk stays unwired too:
  switching a plug off by presence could cut whatever else is on it.
- The operator's desk lamp is in the office area, so Magic Areas' all-lights group switches it off
  when the room clears, the same thing the desk automation does. It must stay out of every category
  group, task included, even one with no states. When an occupied room turns bright, Magic Areas
  4.4.2 switches each category group off first (`state_change_secondary`), before it reads the
  group's states. The lamp's own light can make the office read bright, so it would go off under
  someone sitting at the desk. `wiring.py` checks the desk automation's lamps against every area.
- No dark gate and no night gate, by choice: the operator wants the desk lamp whenever they sit
  there, day or night. **"Sleeping here"** (`input_boolean.sleeping_office`) stops it switching a lamp
  on; switching off after the desk clears still runs.
- It does not latch Magic Areas: the manual-change latch is per category group and the desk lamps
  are in none; the all-lights group only recomputes `controlling` from its children (read from
  `custom_components/magic_areas/light.py` 4.4.2, `handle_group_state_change_primary` /
  `_secondary`; the kitchen workarea has run this way since 2026-10-14). Magic Areas
  still turns the lamps off with the rest when the whole office clears, when light control is on.

Actuation only, so no suite case; the map was checked against live state with `ha_eval_template`.

### The FP2 replaced; Office Main had stopped switching on (2026-12-16)

"The office lights did not come on when I came in." Three causes, found together:

- **The office never emptied.** From 2026-12-12 the old FP2's zones reached Home Assistant
  unreliably through HomeKit. The desk zone never reported. The "general" zone stuck `on` for over
  three hours. Magic Areas lights only on an empty-to-occupied edge, so there was none. The
  operator replaced the sensor with a new FP2 with four zones: the whole room (`_1`), the operator's
  desk (`_2`), the second desk (`_3`) and the bed (`_4`), all `binary_sensor.office_office_fp2_presence_sensor_N`.
  Magic Areas picks them up from the area by itself. The desk automation now follows `_2`, the
  brightness template reads `sensor.office_office_fp2_light_sensor_light_level` (named "FP2 lx"
  for the room page, C38), and the leak meter counts the new FP2's Powercalc energy.
- **Office Main had no states.** Its overhead group held the light with `overhead_lights_states: []`
  from at least 2026-11-30, against this design (occupied + extended), so Magic Areas only ever
  switched it off with the room. Restored. A group with no states is a deliberate pattern in other
  rooms ("presence never switches the ceiling light on"), so `wiring.py` does not forbid it in
  general: `PRESENCE_LIT` lists the lights presence must switch on, with their states, and
  `ma_groups_have_states` fails when one is missing. A light belongs in `PRESENCE_LIT` when the area
table above says presence switches it on; add it when a room gets presence lighting.
- **The office reloaded every few minutes.** The print server announces over mDNS on several
  networks, each time with a different address, and each announcement reloaded the printer's IPP
  entry. The printer's device sat in the office area; each reload updated the device registry, and
  Magic Areas' `reload_on_registry_change` reloaded the office (about 500 times in three days,
  each one making the light groups briefly unavailable). The operator disabled the IPP entry; nothing
  in Home Assistant used it. Re-enabling it brings the reloads back unless the device leaves the area.

### The new FP2 dropped off HomeKit (2026-12-16, evening)

The household came home at 19:38 and the office stayed dark. The new FP2 had gone `unavailable` at
18:07 and Home Assistant had not reconnected in the 1 h 40 min since. No error was logged. With no
presence there was no empty-to-occupied edge, so Magic Areas lit nothing; the lights came on at
19:40 by voice. Disabling and re-enabling the FP2's HomeKit entry brought every zone and the light
level back at once, so the fault was in the HomeKit connection, not in the sensor or the network.
No watchdog exists yet. If the FP2 stays unavailable again, the next step is a watchdog that
reloads its HomeKit entry after a few minutes.

## Sleeping here: presence lighting pauses (2026-11-27)

Operator: "the lights might turn on as well while people are sleeping". It makes sense for visitors
sleeping in the office. A room's `input_boolean.sleeping_<room>` ("Sleeping here", the same toggle
that stops its AC, see the climate design v6.2) now also pauses the room's Magic Areas
`light_control`. The automation is `automation.sleeping_pause_presence_lighting` (1792400000011).

- **The switch is found by area.** Each sleeping toggle is in its room's area, and so is that
  room's `switch.magic_areas_light_groups_<slug>_light_control`. A new room needs no edit.
- **Only rooms whose presence lighting is on are paused.** They are remembered as area slugs in
  `input_text.sleeping_paused`, and only those are released when the toggle clears (by hand, or from 12:00 once the
  room is empty). A room whose presence lighting the operator switched off (the bedroom today) is never
  switched on by this automation.
- **Away is respected.** A room released while the alarm is `armed_away` is not switched on. It is
  added to `input_text.house_away_paused`, and Away's return restores it with the rest of the house.
- **Away's return cannot wake a sleeper.** If an automation switches a sleeping room's
  `light_control` back on, the room is paused again. A person who switches it on by hand
  (`context.user_id` set) is left alone until the next toggle change.
- **A press prepares the room (2026-12-26).** Once presence lighting is paused, the room's lights go off (its
  Magic Areas all-lights group, which leaves out switch and camera LEDs) and its media stops: a player that
  can be switched off is, a speaker playing is stopped, a paused one keeps its place. Only off -> on counts,
  so a restart restoring the toggle leaves a night lamp alone. What is switched on afterwards stays on. This
  replaces "lights already on are left as they are". The AC side is climate design v6.17.

Tests: `tests/climate/cases.py` *sleeping lights: …*; `mutate.py` has a mutation for each rule.
Verified live on 2026-11-27: the office toggle paused `guest_room`, recorded it, and clearing the
toggle restored it and emptied the record. The re-pause after an automation's switch-on is checked
by its condition only. It cannot be triggered from here without acting as a person.

**Room pages.** "Sleeping here" is the first tile under each room page's *Automation* heading,
above *Occupancy*. It is full width and turns deep purple when on, and the heading's presence
lighting badge reads *Off* while it is on. It is excluded from the Climate grid, where it first
appeared. Lint C48 enforces both.

## Kids room 1: presence lighting off at night (2026-11-30)

Operator: presence must never switch the lamps on at night, and must not switch them off either,
because a child lying still in bed can read as an empty room.

- **Off at night, on in the morning.** The automation *presence lighting off at night* turns the
  room's Magic Areas *Light control* off when `binary_sensor.lighting_night` goes on and on when it
  goes off. Its triggers name only `to:`, so an edge through `unavailable` (a restart) is not missed.
- **Switching control on by hand at night is respected** until morning, and gives full control:
  the accent group includes the *sleep* state, which matters only then (control is otherwise off
  at night), so lamps come on when someone enters and go off when the room clears. Overhead and
  task groups have no states; in Magic Areas' `light.py` a group with no states is a no-op, so
  presence never switches the ceiling light on.
- **The accent group acts on entry only** (`act_on: occupancy`, not `state`). Magic Areas tracks
  the sleep entity with its own state listener (`binary_sensor/presence.py`), on the same state
  change that triggers this automation, so which one acts first is not guaranteed. With `state`
  in `act_on`, a sleep edge on an occupied room can switch the lamps on before control is off.
  Acting on entry only removes the race rather than relying on its order. The cost: no automatic lamps at dusk for someone already in the room.
- **Dark gate** is the outdoor `lighting_daylight` for now. The sensor reports a unitless light
  level, which did not move with a lamp at full brightness on the first evening. It replaces the
  outdoor gate only after a day of readings has been compared with daylight and the lamps.
- Clear timeout 5 min (was 1): a child lying still can read as an empty room for a minute.
- The room's *Sleeping here* toggle still pauses light control as in every other room
  (`sleeping-pause-presence-lighting.json`); the two work side by side.

## The closet bulb moves to the corridor; a sensor swap that did not stay (2026-12-06)

The closet bulb now hangs at the far end of the corridor, as `light.wardrobe_light`.

- **The Wardrobe Light** first joined the entrance light's group; the same evening the corridor got
  zones (next section). The Closet's on-group is empty; the closet keeps its motion sensor and its
  all-lights group.
- Alexa (emulated_hue) lists `light.wardrobe_light` instead of the old closet light. It takes
  effect at the next Home Assistant restart. The power meter (Powercalc) already followed the bulb;
  its sensors keep the closet names, so the energy history stays continuous.
- **The hallway** had a SwitchBot presence sensor for one afternoon, in place of the FP300. It saw
  the cats, so the FP300 went back the same evening and its rule with it (the stairs include, the
  lux-and-slider darkness). The SwitchBot went to a kid's room. That room has no on-groups, so
  presence never switches a light on there; with its light control on, a clear room switches off. While the FP300 was down it kept reporting from where it
  lay and held the Stairs occupied: nothing in Home Assistant errors when a sensor moves.
- So `tests/climate/wiring.py` (`presence_inputs_placed`) now fails when a Magic Areas area or a
  `Lighting *` template reads an entity that no longer exists, or one whose device has no area.

## The corridor lights by zone (2026-12-06)

The FP2 did not work in the corridor (interference, the operator's guess), so the Aqara FP1
(Zigbee, `Corridor Presence`) went back. It reports *regions*: cells of a 4 x 7 grid grouped into up to
ten regions, each with enter / leave (fast) and occupied / unoccupied (slow, sure) events. Calibrated
by walking: **y is the distance from the sensor**, y1 nearest, y7 the farthest it sees (near the stairs
and the living-room door). The stairs are beyond its range.

| Zone | FP1 rows | Covers | Light |
|---|---|---|---|
| 1 | y1-y2 | the wardrobe end, nearer than the office/laundry door | Wardrobe Light |
| 2 | y3-y7 | the office/laundry door to the sensor's range | entrance light |
| stairs | Stairs Motion | the foot of the stairs | corridor light (with anyone) |

**Magic Areas, not an automation (operator's call).** Magic Areas gives an area two states that can
follow an entity of one's choosing: *accented* and *sleep*. The corridor ignores night, so:

- `accent_entity` = `binary_sensor.corridor_zone_wardrobe` (zone 1); accent group = Wardrobe Light,
  state *accented*.
- `sleep_entity` = `binary_sensor.corridor_zone_entrance` (zone 2); overhead group = entrance light,
  state *sleep*.
- task group = corridor light, states *occupied, accented, sleep*. *Occupied* is any corridor sensor,
  so the corridor light also comes on at the wardrobe (accepted by the operator). The other two
  states are listed because both are Magic Areas *priority* states: a group without them is dropped
  while either holds.

`Lighting corridor presence` (the old accent: the corridor proper, not the stairs) and the corridor's
use of `lighting_night` are retired; the template is left in place, unused.

**The zone sensors** are trigger-based template binary sensors in `configuration.yaml` (the regions
arrive only as MQTT events, which the UI template helper cannot take): on at `region_N_enter` or
`region_N_occupied`, off at `region_N_unoccupied`, and both off whenever the FP1's own presence goes
off. A missed "unoccupied", or a stray "enter", therefore clears when the FP1 sees nobody. While
someone is still elsewhere in the corridor, the zone stays on. Both zones can hold at once, for
example with one person at each end. Then the corridor is *accented* and in *sleep* together, and
both the wardrobe and the entrance light are on, which is right. The regions themselves live in the sensor
(`region_upsert` on `zigbee2mqtt/Corridor Presence/set`) and show in
`sensor.corridor_presence_configured_regions`.

**Adaptive Lighting had to change with it.** It used to adapt the corridor's all-lights group:
an extra command straight after a light came on, and every 90 s. Magic Areas reads any change it did
not make as a manual override and stops controlling that group until the corridor clears, and an
FP1 corridor rarely clears. In the walk test the Wardrobe Light stayed on after zone 1 emptied. Now
Adaptive Lighting adapts the three Magic Areas groups themselves (its intercept puts the brightness
into Magic Areas' own turn-on call) and only at turn-on (`only_once`). What remains is Magic Areas' own rule: a light
switched by hand, by the wall switch, Alexa or the app, drops its group's control until the corridor
clears. Once the corridor has been occupied for 5 minutes (*extended*), clearing takes 10 quiet
minutes. Switching a corridor light by hand to test it is what kept the Wardrobe Light off on
2026-12-06's second walk.

`tests/climate/wiring.py` (`corridor_zones`) fails if the corridor's accent or sleep entity, or any of
its three groups and their states, drift from this table, or if Adaptive Lighting adapts anything
but those three groups, or adapts more than once (it caught the first attempt, which saved
`only_once` but silently kept the old light list); `presence_inputs_placed` now also reads the
secondary-state entities, so a zone sensor that disappears fails it too.

### Zone 2 holds for 2 minutes (2026-12-07)

The operator stood talking in zone 2 and the entrance light went off, and stayed off until switched
by hand. History showed the cause: the light follows `corridor_zone_entrance` within 0.2 s, and the
FP1 called region 2 *unoccupied* after 10-60 s without movement, about 20 times in 80 minutes while
the corridor as a whole stayed occupied. Meanwhile the alarm's entrance PIR
(`binary_sensor.evo192_zone_entrance_pir_open`) fired a dozen times, but nothing read it. The press
by hand then released Magic Areas' control until the corridor cleared (the manual-override rule
above), which is why the light did not come back on its own.

The entrance zone sensor has since then **held 2 minutes** (`delay_off`) after the zone empties, and
counted the entrance PIR as zone-2 movement. The first version did both in one trigger-based sensor,
and believed the PIR only while the FP1 saw someone. That was wrong, see the next section. The doorstep
camera's PIR stays out: it sees people outside the door. The cost: the entrance light stays on up to
2 minutes after the zone empties. The wardrobe zone is unchanged.

### The PIR no longer needs the FP1 to agree (2026-12-25)

The entrance light went off again over people at the door. At 10:16:53 the entrance PIR saw them; the
FP1's overall presence had read *off* since 10:13, although its own region 2 had reported someone at
10:16:15. The sensor was trigger-based, so a PIR event without the FP1's agreement was not ignored: it
evaluated to *false*, and a false result **starts the off delay**. The light went off at 10:18:53,
120.0 s after the movement that should have kept it on, while the PIR was firing again.

Now there are two sensors in `configuration.yaml`:

- `binary_sensor.corridor_region_entrance`: the FP1's region 2 alone, latched from its MQTT events and
  cleared when the FP1 sees nobody, exactly like the wardrobe zone;
- `binary_sensor.corridor_zone_entrance` (what Magic Areas reads): **state-based**, that region *or* the
  PIR, with the 2-minute `delay_off`. It reads both as they are now, so a PIR event can no longer
  switch it off. It is in its own `template:` item, because triggers belong to the whole item.

The FP1 guard existed because a PIR *on* had nothing to clear it. Reading the PIR's state removes the
need: the PIR returns to *off* by itself after about 10 s. The PIR can now light the entrance alone,
which is wanted: it covers the door better than the FP1 does.

What is left: the FP1's *presence off* still clears its region, even when the region is occupied, because
it is the only way out of a missed "unoccupied" message. The PIR and the 2-minute hold cover that. If the
FP1 drops off the network with the region latched, the light goes off when Magic Areas clears the corridor. A person who stands still for more than
2 minutes, unseen by both sensors, still loses the light.

`tests/climate/wiring.py` (`corridor_entrance_hold`) fails if the hold is under 2 minutes, if either
source is missing, if the PIR is gated by the FP1, or if the sensor is trigger-based or re-reads itself.
The *corridor zone entrance* cases in `tests/climate/cases.py` test the expression.

## The bed keeps the bedroom occupied (2026-12-06)

The operator asked for the bedroom to stay *occupied* while they sleep there. Until now its presence came
from a PIR and the alarm's bedroom zone, and a sleeper lying still reads empty, so the room cleared
every night (15 minutes after the last movement).

The Withings sleep analyzer under the operator's side of the bed reports `binary_sensor.withings_vadim_in_bed`
(device class occupancy). That entity, and only that entity, is now in the Bedroom area (its device
has no area: it also carries weight and activity sensors), and it is a Magic Areas **keep-only**
source there, like the phones in the living room and the office. It holds an occupied bedroom while
the operator is in bed, and it never occupies an empty one: walking in does that, through the PIR. No
template: the sensor already has the right meaning and class, and Magic Areas reads it natively.

What it changes:

- *Sleeping here* (`input_boolean.sleeping_bedroom`) can no longer clear itself after noon while
  the operator is still in bed: the noon clear waits for the room to empty.
- If the operator is still in bed at noon on a dark day, the bedroom loses `sleep` while occupied and the
  lamps come on (accent, `act_on` includes `state`). Before, a still sleeper had usually let the
  room clear by then. Accepted for now; drop `state` from the accent's `act_on` if it bothers.
- The pad reports through the Withings cloud with a delay of a minute or two. It has gone
  `unknown` for hours at a time (always after getting up so far). Magic Areas skips an unknown
  sensor, so an outage clears the room as before; nothing is held on stale data. Once (2026-11-29)
  no "out of bed" arrived and the sensor stayed on until it went unknown 1½ hours later; that
  would hold the room occupied for that long.
- **Accepted risk (operator, 2026-12-06): no alert when the pad goes `unknown` at night.** An outage
  only brings back the old behaviour (the room clears 15 minutes after the last movement), and an alert
  sent to someone asleep cannot be acted on. Re-open only if a night outage ever causes a real problem.

`tests/climate/wiring.py` (`bed_keeps_room`) fails if the bed sensor stops being keep-only in the
Bedroom, leaves the area (keep-only works only on a sensor Magic Areas already tracks), or loses its
presence device class.

## The desk cube (2026-12-13)

**Ask (operator).** Control the desk lamp (`light.h60b1`, Govee H60B1) without picking up the
phone or standing up: brightness, colour, and on/off.

**Choice.** An Aqara Magic Cube (original MFKZQ01LM, Zigbee2MQTT topic `zigbee2mqtt/MagicCube`)
sits on the desk. The first setup used a community cube blueprint, which splits the cube into
38+ events across four overlapping groups and publishes its own MQTT `number` helper. It was
replaced the same night by a plain automation (`1797200000001`, "Office: desk cube controls the
desk lamp"): one trigger and a choose block with five branches, and no helper entity or
blueprint to maintain. The blueprint's helper device was removed.

| Cube | Lamp |
|---|---|
| rotate right / left | brighter / dimmer, half a percent per degree, 5–50 % a move; rotating right also switches it on, rotating left does nothing while it is off |
| flip 90° (any side) | on / off |
| slide | next of eight colours (45° hue steps, wrapping back to red) |
| flip 180° | next white: warm 2700 K → neutral 4000 K → cool 6000 K → warm |
| tap (double knock) | bright neutral white (4000 K, 100 %) |

Shake, fall and wake-up do nothing, so a knocked or dropped cube changes nothing. `mode: queued`
(max 10, silent) applies a quick run of rotations in order; an 11th waiting run is dropped
silently, and a fast spin can lag behind the hand while the queue drains. The cube sends one
message per gesture, not per detent, so ten waiting runs means ten separate twists.

**Alongside the desk automation.** "Office: desk lamps follow their desk" still switches the
lamp on when the FP2 sees someone at the desk and off 5 minutes after they leave. Its triggers are
the zone's `to: on` and `to: off` (5 min) edges only, so a lamp switched off with the cube while
seated stays off until the next arrival. This follows from its trigger list; no test covers the
pair. A missing or unavailable lamp does not stop the cube: `state_attr` and `is_state` on a
missing entity render `None`/`False` (checked in strict mode), so flip 90 still toggles.

Tests cover the three calculations (`step`, `next_hue`, `next_k`), not which branch a gesture
takes; the branches are single equality tests on the action name.

Tests: 18 cases in `tests/climate/cases.py` ("desk cube:"), 4 mutations. The cube's own payloads
and the lamp's response are not covered by any test; first hand check pending (2026-12-13).

## Magic Areas: local patches and upstream status (2026-12-16)

### Away left the living-room lamps switched off

The same evening, the living-room lamps (The Moon and Aurora) stayed off when the household came
home. Only Beam Lights came on.

- **What happened.** The Away routine (`automation.house_away`, 18:30) switches the room's
  `light_control` off, then turns the lights off. The room was still occupied, so Magic Areas took the switch-off as a manual change and
  set the lamp group to `controlling: false` (the manual latch, see "One darkness for the open
  space"). The room emptied at 18:56, and the latch should have been released then. Magic Areas
  4.4.2 returns from its area-state handler before the release step whenever `light_control` is
  off, so the release never ran. On return the switch came back on with the latch still set, and the next occupancy
  lit nothing in that group. Beam Lights came on: their group read `controlling: true` at 19:40
  (measured). Why it escaped the latch was not traced.
- **Who else hits it.** Everything that turns `light_control` off and then changes lights: Away
  (every room it pauses), and *Sleeping here*, if someone switches a light while paused.
- **Fix: a local patch to `custom_components/magic_areas/light.py`.** When light control is off and
  the room clears, the patch releases the latch and still switches nothing. The original is at
  `/config/magic_areas_light.py.orig-4.4.2`. Upstream: jseidl/magic-areas #659, whose test
  `test_light_group_control_resets_when_area_clears_with_light_control_off` (`tests/test_light.py`)
  failed 3 of 3 runs without the fix and passed 3 of 3 with it, run locally; upstream CI has not
  run it yet. Upstream's unreleased light-group
  rework (branch `feature/light-group-rework`) already releases the latch on clear regardless of
  `light_control`.
- **A latch set before the patch is not undone by it.** The living-room group stayed latched until
  the room next emptied.

### Magic Areas problems we work around

| Problem | Our workaround | Upstream | Action |
|---|---|---|---|
| Light groups and the presence sensor leak listeners on every reload, so old configurations keep acting (2026-10-14) | Local patch, identical to upstream #635 | #635 merged into `main` 2026-09-09; not in any release (4.4.2 is 2026-09-05) | Never reinstall 4.4.2 from HACS; drop the patch at the first release that has #635 |
| The latch survives a room clearing while `light_control` is off (above) | Local patch | #659 (ours) for `main`; the rework fixes it | Wait for #659 or the rework |
| Any registry update to a device in the area reloads the whole area (the printer, ~500 reloads in three days) | IPP entry disabled | #658 (open, by another contributor) ignores device updates that do not change area or enabled state; the rework still reloads | Review and back #658 |
| A group that reads `on` is not switched on, so a light left on by a failed Zigbee OFF blocks its whole group (2026-10-25) | `automation.lights_retry_an_off_that_did_not_take` (1792300000003) | Unchanged on `main` and in the rework; upstream's docs change #650 calls it intended | Open an issue if it recurs despite the retry |
| An occupied room turning bright switches every category group off, even one with no states (2026-12-01) | Desk lamps sit in no category group and follow their own automation | The rework replaces this with a per-group `turn_off_when` | None until the rework ships |
| Magic Areas takes every entity of a device into the device's area, ignoring an entity's own area (EVO192 zones) | `exclude_entities` on the Corridor | #651 respects entity-level areas, merged into the rework only | None until the rework ships |
| Saving Magic Areas options can turn a room's paused `light_control` back on; renaming an area recreates its switches off | Check the switches after an options save or a rename | Not reported; not checked against the rework | Check once the rework ships |

**Every local patch is lost on a HACS reinstall or update of Magic Areas, 4.4.2 included.** Before
updating, check the release notes for #635 and #659 (or the rework); if either is missing,
re-apply the patches and restart. Dropping a patch that a release has made redundant is a
manual step: the check sees only whether the fix is present, not where it came from. Recovery after an update has already overwritten them: check
the installed version's notes for the two fixes, re-apply only what is missing against that
version's own files (`.orig-4.4.2` is the base for 4.4.2 only), restart, and run `wiring.py`.

**Detection:** `tests/climate/wiring.py` (`ma_local_patches`) reads the running Magic Areas code
and fails when either patch is missing, so a reinstall that drops one shows up at the next wiring
run.

