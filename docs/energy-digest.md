# Energy: a daily digest, and why there is no anomaly flag yet

*2026-10-20, issue #8.*

## What was asked

A daily line, "the house used X kWh, the AC was Y % of it", and an anomaly flag, "the AC ran
9 h today against about 3 h typical". Read-only, on the meters the house already has. Any
anomaly threshold measured from history first, not guessed.

## The house meter is dead (since 2026-12-22)

The rewiring on 2026-12-22 killed the Shelly; its last reading is from 14:46. Until a new one is in,
the Energy dashboard's grid is again **the sum of the metered devices**, as it was before 2026-12-16
(*A made-up grid*, below):

- `sensor.metered_grid_import` counts again: the same trigger template and `metered_total` macro, with
  their tests back in `tests/energy/`. Both grid sources stay on the dashboard; the Shelly's holds
  16-22 December.
- The devices are flat again: *Whole house* is off the device list. Without statistics of its own it
  would leave everything under it as negative untracked use. A flat list is right for the Shelly's
  days too: the dashboard draws untracked as grid less devices.
- **Backfilled from 2026-12-22 15:00** with `recorder/import_statistics`, each hour the sum of the
  device meters' own hourly changes. It is a **lower bound**: the oven, the hob and unmetered lights
  and outlets are in no device meter, so these days read lower than the Shelly's.
- The digest still reads the Shelly, so the house day is -1 (no reading) and the briefing falls back
  to the metered devices.

`tests/climate/wiring.py` (`grid_problems`) holds that exactly one grid source counts at a time. **When
the new meter is in**: make it the grid, freeze `sensor.metered_grid_import` at its reading then (and
set `FROZEN_GRID_KWH`), put *Whole house* back on top of the devices, and point the digest's
`house_id` at it. Until the freeze the devices are in the grid twice.

**A false 222.54 kWh on 2026-12-21 is out.** When the five AC meters went back to the vendor counters
(#180), the recorder took each counter's lifetime reading at 18:45 as an hour's use.
`recorder/adjust_sum_statistics` took off exactly those readings; the day now shows 1.72 kWh for the ACs.

## The whole-house meter (2026-12-16)

A Shelly Pro 3EM in the distribution box (in HA, "Distribution Box" in the corridor) now meters all
three phases. It is the Energy dashboard's grid: `sensor.corridor_distribution_box_energy`, import
only. Nothing in the house can export (the Solix is not grid-tied and sits behind the mini rack
plug), so the meter's *energy returned* is not wired as export. On the day it was installed, phase A
read −67 W at PF 0.85, and it was first taken for a reversed clamp (`reverse.a` set in the Shelly,
2026-12-16). A kettle test on 2026-12-17 showed the real fault: the Phase A clamp sat on Phase C's
conductor, and Phase A's own wire was not measured at all. So A's apparent power matched C's sample
for sample, at PF ~0.5. The operator moved the clamp onto its own wire and `reverse.a` was turned off; readings
are right **from 2026-12-18 00:02** (superseded on 2026-12-21, below): in the recorder, A's apparent power mirrors C's until 00:00
and leaves it at 00:02. Before that, the A and C power and the house total are wrong.
That was still not the whole fault. On 2026-12-21 the operator found the clamps had been installed
in the wrong place. Some devices therefore moved no phase at all: the ACs, corridor and kitchen
lights, the microwave. They were re-installed that afternoon: C about 14:50, A about 15:40. C then
read backwards (−638 W at PF 0.93), so `reverse.c` was set at 15:47; A and B are not reversed. In
those minutes C booked 0.023 kWh as returned; `recorder/adjust_sum_statistics` moved it back to the
house and Phase C import statistics. Phase data from **before 2026-12-21 15:48** is
wrong for A and C, and every phase conclusion drawn from it is to be re-checked.
The 0.15 kWh booked as returned stays in the meter's counter, harmlessly, because nothing reads it.

- **The made-up grid is frozen, not removed.** `sensor.metered_grid_import` stays a second grid
  source, so the days before the meter still balance. Its trigger list is gone and its state is a
  literal, the last reading at the cutover (14:00 on 2026-12-16, the Shelly's first whole hour). It
  can never rise again. Still counting, it would add the device meters on top of a house meter
  that already holds them. `tests/climate/wiring.py` checks both: the two grid sources, and a
  frozen sensor with no trigger. The `metered_total` macro and its tests went with the triggers
  (and came back on 2026-12-24, above).
- **Untracked use is now real**: the house meter less the device meters is the oven, the hob, the
  unmetered lights and outlets.
- **The digest also reads the house day**, into `input_number.energy_yesterday_house`, from the
  meter's hourly statistics. A day counts only if its hours run from midnight to midnight: the
  install day, or a day the meter dropped out before midnight and stayed out, would read low as if
  it were whole (review 2026-12-16 F4). A gap inside the day is fine: the meter's counter keeps
  running, so the next hour's change carries what the gap missed. A day without a
  reading writes **-1**, outside the measurement's range, so a measured 0 stays a day (review
  2026-12-16 #2 F1). The helper also starts at its minimum, -1, so a fresh one reads as no reading.
  `house_id` in the digest must be the dashboard's grid meter (`wiring.py`).
- **Energy tab**: *Whole house* power graph on top of *Load now*, then *By phase* (A, B, C, each
  phase's watts in the legend); *House yesterday* replaces *Metered yesterday* once there is a
  house day.
- **Built-in Energy dashboard's devices** (operator, 2026-12-16): *Whole house* (the house meter)
  is the top device and every other device hangs under it (`included_in_stat`), so the Sankey
  shows what is untracked. The three phase meters are enabled and will sit between the house and
  the devices once each device's phase is known (inferred from a few days of data); beside the
  devices they would count the same energy twice. The digest's device list is the house's
  children (`wiring.py` `digest_meters`); the house itself is read apart, as `house_id`.
- **Which phase each device is on** (operator, 2026-12-16): mapped in waves, as labels on the
  device: *Phase A*, *Phase B*, *Phase C*. The names are the Shelly's own; its three phase
  sub-devices carry the same labels, so a label's page lists that phase's meter and everything on
  it, and patterns by room show up there. `tools/energy_phase_map.py` (read-only, on the HA host)
  compares each device's 60-second power changes with each phase's and proposes a label only when
  one phase follows the device (slope at least 0.4, correlation at least 0.3, 30 changes or more)
  and neither other phase does (slope under 0.15). A slope above 1 is allowed: other loads on the
  circuit switch with it. Its self-test pins the rule with the first wave's shapes. A proposal is
  applied by hand with ha-mcp; the tool also flags a label the data now contradicts. It reads from
2026-12-21 15:48 (just after the clamps were re-installed) unless `--since` says otherwise, and
warns when asked for earlier data. Wave 1
  (7.5 h of data): TV socket, media corner, Janka's desk and the mini rack are on B, which carried
  92% of that day's energy. The ACs, the small loads and the lights wait for more activity.
- **No phase layer on the built-in Energy dashboard, for now** (operator, 2026-12-18). From
  2026-12-16 the dashboard ran *Whole house* → *Phase A/B/C* → the devices with a phase label, with
  unmapped devices left directly under *Whole house*. The three phases add up to the house, so
  every unmapped device was counted twice. The house's *untracked* went negative on both the
  *Energy flow* card (−2.23 kWh by noon on 2026-12-18) and the *Current power flow* card. The
  light group spans several phases and will never sit under one, and the ACs are not mapped
  yet. So the phase meters are off the dashboard and every device hangs
  directly under *Whole house* again. The phase labels stay on the devices, and the Energy tab's
  *By phase* graph stays. `tools/energy_phase_map.py` still checks the labels against the data
  (it flags a label the data contradicts). The layer comes back once every device has a phase. `wiring.py`
  `phase_layer` fails while a phase meter, or anything under one, is on the dashboard.
  `digest_meters` still takes the house and the phase meters alike as parents (its self-test case
  *phases between the house and the devices*), so the layer can come back without touching the
  digest.

- **The AC energy is each unit's own counter again** (operator, 2026-12-21). With the house
  meter's clamps finally on the right wires, a controlled run settled it. Four units heated from
  18:29 to 18:39 with nothing else large switching. Phase A rose from about 55 W idle to 2.5 kW
  and fell back within a minute of the units going off, while B and C stayed flat. Phase A above
  idle came to about 0.17-0.22 kWh. The units' own counters summed to 0.17 kWh, a match. The
  Integrals over the power sensors summed to 0.014 kWh, about 12 times low (12-16 times against the Phase A range). The 2.5 kW is the peak: the inverter ramps up over minutes, so the run averaged about 1 kW. One unit alone
  (18:16-18:19) took A up by about 2.8 kW while its power sensor read under 130 W. The counters
  measure electricity, and the power sensors do not. The two bullets below are the reasoning that
  led to the Integral. They are kept as history and were wrong: the clamps were not where the
  meter assumed (*Phase data from before 2026-12-21 15:48*, above), so "the house meter backs the
  power sensors" and "no phase stepped" were artefacts of the install. The live change:
  each Integral helper was deleted and its statistics cleared (they held only its own figures from
  2026-12-18). Each `<room>_ac_energy_counter` was renamed back to `<room>_ac_energy` and unhidden,
  and its statistics moved with it, so every reader keeps its id and the Energy dashboard has one
  unbroken counter history from November. `energy_ac_at_midnight` was set to the counters' total
  at 2026-12-21 00:00 (220.82 kWh). The heating model's AC figures were restored the same day
  (docs/heating-energy-rating.md). *Energy AC last 24 h* reads the jump from the Integral's total
  to the counters' until 2026-12-22 evening; it only feeds a dashboard tile. The
  `climate_ac_power_<room>` templates stay, as the zero-when-off power on each unit's device, and
  feed nothing that counts energy. `wiring.py` `ac_energy_from_counter` fails unless each
  `<room>_ac_energy` is the AC integration's own entity, on the same device as its power, not
  hidden, with no `_counter` copy left over.
- *(Superseded 2026-12-21, above.)* **The AC energy is calculated from each unit's power** (operator, 2026-12-18). The AC
  integration's own energy counters ran 8 to 10 times what the units' power sensors add up to,
  every day and for all five (since 2026-11-20 the living-room unit counted 15.5 kWh against 1.6).
  The house meter backs the power sensors: on 2026-12-18 05:20-06:35 the living-room counter
  climbed at 1.6 kWh an hour while the whole house drew about 0.4 kW, and the AC's start showed as
  about +50 W on one phase. Each `<room>_ac_energy` is now an Integral helper over
  `<room>_ac_power` (left Riemann sum, a 5-minute maximum sub-interval, kWh). The vendor counters
  were renamed `<room>_ac_energy_counter` and hidden, and their statistics moved with them (checked
  in the recorder). So the Energy dashboard, the digest, the leak meter and *Energy AC total* kept
  their ids, and each id now reads the Integral helper without an edit. A power sensor reads
  `unknown` while its unit is off, so a helper over it stayed `unknown` until its unit first ran,
  and *Energy AC total* (a `min_max` sum) stayed `unknown` until all five had: on 2026-12-18 the
  digest booked no AC and the 23:59 run kept the old counters' 214.85 kWh as its midnight
  baseline, which would have clamped the next day to 0 as well. Since 2026-12-19 each helper
  integrates `climate_ac_power_<room>` instead, the existing template that passes the unit's power
  through and reads 0 while the AC is `off` with no power reading. All five start at 0 at once, the
  total is a number, and `energy_ac_at_midnight` was set to 0 to match. While a unit is on and
  its power reads `unknown`, the template passes the `unknown` on: the Integral keeps its value
  and stays available, it only does not count that stretch (a missing reading, not zero), and the
  total stays a number. Only `unavailable` (the climate entity itself gone, as at a restart) makes
  the Integral and so the total unavailable for that moment. If that falls on 23:59, the run books
  nothing and keeps its midnight baseline, so the next cold night books both days at once; nothing
  is lost. No guard can see AC drawn during a missing reading; it is simply not counted.
  Every AC figure before 2026-12-18 came from the old counters and is about ten times too high.
  The heating model's AC sums were recalculated on 2026-12-19 from the hourly power statistics
  (docs/heating-energy-rating.md).
  `wiring.py` `ac_energy_from_power` fails unless each of the five is a left sum in kWh,
  with a 5-minute sub-interval, over a template that reads its own unit's power and is 0 while
  the AC is off.
- **The AC load moved no phase** (2026-12-19 00:40-00:50). Four units heating, their power
  sensors summing to 310 W, and Phase A, B and C each stayed within about 40 W, the house
  total too. Either the AC is fed outside the three clamps, or the units' power sensors (already
  known to be estimates: three rooms report identical values) are wrong. Open; no phase label.
  Again on 2026-12-20 05:20-06:33 (morning warm-up, Bedroom and Living Room heating, their power
  sensors at 100-200 W together): no phase stepped at either start or stop. Operator: inconclusive,
  keep watching. `tools/energy_phase_map.py` sees the ACs again since that day: an Energy-dashboard
  entry that is a helper counts as the device it measures (now also attached directly, below) (Integral → template → the unit's own
  power sensor, on the unit's device). Over 2026-12-18 to 12-20 every AC's correlation with every
  phase was under 0.16, so it proposes nothing.
- *(Wrong; see 2026-12-21 above.)* **The AC is inside the clamps; it is just efficient** (operator, 2026-12-20). The outdoor unit
  (about 11 kW, one unit for all five rooms, which also feeds the indoor units) is on the main
  breaker, so the Shelly measures it and the power sensors stand, as #173 chose. On a mild night it
  draws too little to stand out from the rest of a phase; expect it to show on a freezing night or
  in summer heat. The vendor counter is not electricity: on the 2026-12-20 warm-up the living-room
  counter rose 1.44 kWh (about 1 kW average) against 0.15 kWh from its power sensor, the bedroom's
  0.18 against 0.019, the same 9-10x as before. The operator's reading is that it counts heat moved;
  1 kW is plausible as heat delivered, and implausible as electricity with no phase stepping.
- **The AC helpers sit on their units' devices** (2026-12-20). Each `climate_ac_power_<room>`
  template has the AC's device set in its options. Until 2026-12-21 each `<room>_ac_energy`
  Integral inherited it; since then `<room>_ac_energy` is the unit's own counter, on its device anyway.
  Entity ids unchanged; the display names are the device's plus *Power 0 if off* and *Energy*.
  The same day the Solix's four derived templates (battery net, charge, discharge, DC load out)
  went onto the Solix device, their two battery Integrals following, and the Geiger dose rate onto
  its counter. Room- and house-level helpers that happen to read one device today (room
  temperature, CO2, airing, brightness, presence) stay off devices by design.

- **AC heat ratio: built 2026-12-20, removed 2026-12-21.** It divided each unit's daily heat
  (vendor counter) by its daily electricity (power Integral). On 2026-12-21 the counters proved to
  measure electricity, not heat (see above), and #180 pointed both meters at the same counter, so
  the ratio read about 1. The ratio and its five heat-daily meters are deleted; nothing replaces it.

What follows is the history: how the house was measured before the meter.

## Before 2026-12-16: there was no whole-house meter

The Energy dashboard has **no grid source**, only 14 device meters: five AC units, the light
model, seven sockets and the PoE switch. "The house used X kWh" cannot be measured. What can
be said, and what the digest says, is **what the metered devices used**. The wording in the
briefing is exact for that reason.

### A made-up grid, so the Energy dashboard balances (2026-11-15)

> "the energy dashboard doesnt display correctly ... it looks like the battery supplies energy
> non stop. also the devices are consuming but also returning energy"

With no grid source, the dashboard's only sources were the Solix C2000: solar (0 kWh) and its
battery (about 0.03 kWh a day, the USB trickle). It computes the house's use as grid + solar +
battery out − battery in, so it believed the house used ~30 Wh a day while the device meters
reported ~13 kWh. The difference was drawn as a large negative *untracked consumption*, which
reads as devices returning energy, and the battery was the only thing that could have supplied
any of it.

**The fix is a grid that is the sum of the device meters.** `sensor.metered_grid_import`, a
trigger template in `configuration.yaml`, is the dashboard's one grid source. With it, untracked use is only what the Solix's battery and panel
add or take, which is what it really is: the Solix is plugged in **behind the mini rack socket**
(operator), so whatever it draws from the wall is already inside `sensor.mini_rack_energy`. Its
battery and solar stay as sources. Charging it from the wall shows briefly as negative untracked
(the mini rack meter counted energy that went into the battery), discharging as positive; they
cancel over a cycle.

What it is not: a mains meter. Anything not on a metered plug is invisible, so "grid" is a lower
bound, and a real meter (a clamp meter in the panel, or the utility meter's P1/HAN port if it has
one) replaces it the day one exists.

**It adds increases, never the raw sum.** The meters' readings add up to ~14 000 kWh. A sum of
them breaks the first time a plug resets its counter: one plug going to 0 takes ~1000 kWh off,
which the recorder books as a ~1000 kWh negative day (a `total_increasing` drop under 10 % is a
"dip", not a reset), and a drop over 10 % is taken as a meter reset that re-counts the whole sum.
So `custom_templates/metered_total.jinja` keeps each meter's last reading in an attribute and
adds only what it rose by:

| new reading | added | remembered |
|---|---|---|
| first ever for this meter | 0 | the reading |
| unavailable, not a number, negative | 0 | unchanged (the gap is counted on return) |
| higher than last | the difference | the reading |
| below a tenth of last (a counter reset) | the reading | the reading |
| otherwise lower (a group meter losing a member) | 0 | unchanged, so the recovery is not counted twice |

Tests (back with the macro since 2026-12-24): `tests/energy/run.py` (19 cases
against the deployed macro, both sides of the tenth), `tests/energy/mutate.py` (10 mutations). Until then `tests/climate/wiring.py` also held the template's meter list to the
dashboard's device list.

**History is backfilled.** The sensor went live at 22:53 on 2026-11-15. Its hourly statistics
before that (from 2026-09-17, where the device statistics stop being continuous) were imported
with `recorder/import_statistics`: each hour is the sum of the device meters' own hourly changes,
and the imported sums end exactly at the sensor's first live row, so the join books no jump. Daily
grid then equals the daily device total on every day checked. The database was copied to
`home-assistant_v2.db.bak-20261115-prebackfill` first.

**Corrected 2026-12-25: the start of the backfill was wrong, and two hours were short.** The import
was anchored at its end: the sums were counted back from the first live row, so they began at
-418.807 kWh on 2026-09-17 23:00. Home Assistant counts a series' first row as a change from 0, so September showed about -380 kWh.
All fixes are `recorder/adjust_sum_statistics` on `sensor.metered_grid_import`:

| From (local time) | Added to the sum | Why |
|---|---|---|
| 2026-09-17 23:00 (first row) | +418.807 kWh | the series now starts at 0; September reads 39.27 kWh |
| 2026-10-30 23:00 | +0.4748 kWh | the hour had missed most of the device meters' use |
| 2026-10-31 14:00 | +0.7198 kWh | the hour had missed the media corner's 0.72 kWh |

No other hour's change moved. The old rows are in `~/dashboard-backups/`
(`metered-grid-import-stats.before-*-2026-12-25.json`). **After any backfill, check the first row as
well as the join:** its sum is booked as that hour's use, so it must be 0 or that hour's real use,
never negative. To make the join meet, raise the live rows by the imported total.

**A slightly negative "Untracked consumption" is not export.** It is home use less the device
meters. On 15 days up to 2026-12-25 it is still below zero, by less than 1 kWh:

- 2026-11-21, 12-06 and 12-16 (0.5 to 1 kWh): the Solix battery was charging. The dashboard takes
  the charge out of home use, while the mini rack socket still counts it.
- 2026-12-20 (0.12 kWh): the house meter read less than the ACs, most likely because its clamps
  were in the wrong place until 2026-12-21.
- The other 11 (0.11 kWh at most): mostly rounding, a meter's first hour, or a reading that lands in
  the next hour.

Checked hour by hour from 2026-09-17 to 2026-12-25: neither the grid nor the home total is
negative in any hour.

**Restart.** The sensor restores its state and `last` after a template reload (checked
2026-11-15: 0.1 kWh and all meters kept; `last` came back as a mapping, which the macro accepts
as well as JSON text). If either were ever lost, the meters re-seed: an undercount until each
reports again, never a double count.

**Accepted:**
- a group meter that falls **below a tenth** of its last reading is taken for a reset: the small
  reading is added, and the recovery to the old level is added again. A powercalc group losing
  90 % of its members at once is the case; it has not been seen;
- a meter whose counter jumps by a glitch is counted, exactly as the recorder counts that
  device's own `total_increasing` statistics;
- trigger renders are serial today; if the sensor ever renders from two paths at once, one
  increase could be lost.

## The digest, as built

`automations/energy-digest.json`, at 00:10. It calls `recorder.get_statistics` for yesterday
(local midnight to 23:59) over the Energy dashboard's device list and writes three helpers:

| helper | |
|---|---|
| `input_number.energy_yesterday` | sum of every meter that reported, kWh (the all-in class reads the house day instead since 2026-12-16) |
| `input_number.energy_yesterday_ac` | the meters whose id ends `_ac_energy`, kWh |
| `input_number.energy_yesterday_meters` | how many meters reported |
| `input_number.energy_yesterday_house` | the house meter's day, kWh; -1 = no whole-day reading (since 2026-12-16). Read it through `sensor.energy_other_electricity_yesterday` or a `>= 0` / `above: -0.5` test, never averaged raw |

- **One source per fact.** These are the long-term statistics the Energy dashboard itself
  draws, so the digest and the dashboard cannot disagree about a day. The meter list has to be
  copied into the automation, because an automation cannot read the Energy preferences.
  `tests/climate/wiring.py` fails if the two lists differ, in either direction. A meter the
  dashboard counts inside another device (`included_in_stat`, the Solix AC charging inside the
  mini rack) is left out of both. A device directly under the whole-house meter (2026-12-16) is a
  separate use; the house holds them all and is not one.
- **It also runs at Home Assistant start**, so a restart over 00:10 does not leave the day
  before yesterday's figures standing; running twice recomputes the same day. Day boundaries are
  local midnight on DST days too: `today_at() - timedelta(days=1)` is zone-aware (checked on
  2026-10-25/26 and 2027-03-28/29).
- **An offline meter is left out, not counted as zero.** A meter with no statistics for the day
  (the PoE switch while UniFi is disabled) is skipped, and `energy_yesterday_meters` says how
  many reported. A day with no meter at all reads 0 meters, and the briefing then says nothing
  about energy instead of "0 kWh".
- **Shown on the Energy tab** (*Load now*: "Metered yesterday", "ACs yesterday"), and in the
  morning briefing (`docs/house-briefing.md`), which reports the house meter's day since 2026-12-16.
- Seeded on creation with 2026-10-20: 6.85 kWh over 14 meters, ACs 2.20 kWh. The values were
  computed by rendering the automation's own expressions against a live `get_statistics`
  response; the automation was not triggered.

Tests: `energy:` cases in `tests/climate/cases.py` (the sum, the AC share, an offline meter,
a stray meter, an empty day) and three mutations.

## The anomaly flag: measured, and not built

The recorder holds ten days of AC states (2026-10-10 to 2026-10-20). Daily hours with any AC
running, and daily AC energy from the long-term statistics:

| day | AC running | AC energy |
|---|---|---|
| 10-10 | 2.8 h | 2.51 kWh |
| 10-11 | 2.7 h | 2.40 kWh |
| 10-12 | 1.3 h | 1.18 kWh |
| 10-13 | 1.1 h | 0.84 kWh |
| 10-14 | 0.8 h | 0.69 kWh |
| 10-15 | 0.6 h | 0.47 kWh |
| 10-16 | 1.3 h | 1.24 kWh |
| 10-17 | 0 h | 0 kWh |
| 10-18 | 1.4 h | 1.38 kWh |
| 10-19 | 2.2 h | 1.70 kWh |
| 10-20 | 2.5 h | 2.21 kWh |

Hours come from state history (any AC in a mode other than `off`), energy from the five AC
meters' daily statistics. The two agree day by day, so either is a usable measure of AC use.

**Why no threshold can be set from this.** The median is 1.3 h. A flag at 2 × the median
(2.6 h) would have fired on 2 of these 11 days, and at 1.5 × on 4, and nothing was wrong on any of them. The
spread is the weather, and a change of system: from 2026-10-11 the radiators took over comfort
heating at night (climate v6), which by itself moved the ACs' hours. A "typical" measured over
two weeks in which the heating moved from one system to another is not a baseline.

**What it would take.** Normalise by the weather before comparing: AC hours per heating or
cooling degree-day (outdoor temperature from `sensor.climate_temp_outdoor`). Then measure the
spread of that ratio over a settled month, once the heating season is under way, and set the
flag from that spread. Same rule as the radiation alert: the threshold comes from a
measurement, and the measurement comes first.

## A baseline that moves with the house (operator, 2026-10-20)

> "can the baseline be calculated with a helper? i'm adding devices and appliances in the
> apartment, so over time it would change and would be triggering frequently"

A fixed "typical" would go stale with every new appliance, and it already has: the mini rack
socket fell from about 4.4 kWh a day to about 1.4 kWh on 2026-10-17. So the baseline must be
computed, not set. Two ways to compute it, and only one survives a restart:

- **A native `statistics` helper** (a rolling median of `input_number.energy_yesterday`) is the
  obvious shape, and it does not hold up here. The helper rebuilds its window from the
  recorder's state history at start-up, and this recorder keeps **10 days** (the default; no
  `purge_keep_days` in `configuration.yaml`). A 28-day window would quietly become a 10-day one
  after every restart.
- **The long-term statistics do hold up.** They are permanent, hourly and daily, and they are
  what the digest already reads. The digest can ask `recorder.get_statistics` for the last 28
  days instead of the last one, and write the baseline into a helper itself.

**Per meter, not per house.** Summing first and comparing the total is exactly what the operator
describes: a new appliance raises every day's total from the day it is plugged in, against a
baseline that has not seen it yet, and the flag fires until the window fills. Comparing each
meter with **its own** 28-day median avoids that by construction:

- a new meter has no history, so it cannot be flagged until it has (say) 7 days of its own;
- a meter that changes for good (the mini rack) is flagged until its own median catches up:
  a median moves only when half the window has the new level, so that is **about 14 days** on a
  28-day window. It is only that meter, and the message says which. A shorter window catches up
  sooner and is noisier; the window is the first thing to measure;
- the message can say which device: "Mini rack used 4.4 kWh, usually 1.4".

**The ACs stay out of it** until they are weather-normalised (kWh per degree-day, above). Their
spread is the weather, so their own median would fire on every cold snap. Concretely, the
per-meter loop runs over `ids | reject('search', '_ac_energy$')`, the same id rule the digest
uses for the AC share.

**A meter with no history.** `recorder.get_statistics` returns no key at all for a meter with no
statistics in the window, and a bucket whose `change` is null for one with metadata but no data.
Both mean "no reading". The digest already treats them that way (`change is number`, cases
*an offline meter…* and *a bucket with no change…*), and the baseline must apply the same rule
day by day before it counts a meter's days.

Still to measure before building: the factor. The long-term statistics already hold 20 days
per meter (since 2026-10-01), so the day-to-day spread of each socket against its own median can
be computed now. The factor is then set from that spread, not chosen.
