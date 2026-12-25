# Heating energy and an indicative A–G class: design

Operator request, 2026-11-23: a sensor for the energy the heating uses (gas as an estimate between
the weekly readings, checked against each reading) and for the AC, and the A–G class the flat most
likely falls in.

## What is measured, and what is not

| Source | Character | Resolution |
|---|---|---|
| Gas (`sensor.gas_total`, m³) | the operator's weekly manual reading | one value a week |
| AC electricity (5 × Samsung `*_ac_energy`, the units' own counters, kWh) | measured per unit; matched to the house meter's Phase A on 2026-12-21 | continuous, since 2026-11-06 |
| Outdoor temperature (`sensor.climate_temp_outdoor`) | measured | continuous |
| Boiler run time, modulation, flow | **nothing** — no OpenTherm, no burner signal | — |

The boiler heats the radiators and the hot-water tank; gas does nothing else (operator: induction
cooktop). So gas between two readings is heating, which follows the weather, plus hot water, which
does not.

## Degree-days

The Czech convention (ČSN 38 3350): a day counts when its mean outdoor temperature is below 13 °C,
and contributes `19 − t_mean` K·day. The normal Prague season (Karlov, 1961–1990) is **3 235 K·day
over 225 days**. That is the reference year everything is annualised to.

*Which normal (2026-11-26).* 3 235 K·day is the 1961–1990 normal used by the Czech degree-day tables
(tzb-info, ČHMÚ); the older value in ČSN 38 3350 change a is 3 308. Winters have warmed since, and recent
seasons come out lower, so annualising to this normal makes `E_year` higher than a recent average year
would. Kept: it is the published reference and it errs towards a worse class. It does not affect
comparisons between our own intervals.

- `sensor.energy_outdoor_daily_mean`: a `statistics` helper, time-weighted (`average_step`),
  `max_age` 24 h. Read at 23:59 its window is 23:59 yesterday to 23:59 today: the calendar day,
  one minute off. (Review F7 suspected a half-day offset; that applies to a window read at noon,
  not at 23:59.)
- `input_number.energy_hdd_total` and `input_number.energy_hdd_days`: at 23:59 an automation adds
  that day's `19 − mean` when `mean < 13`, and adds 1 to the day count whether or not the day was
  cold. The day count is the audit: an interval between readings must contain as many counted days
  as calendar days, or a 23:59 run was missed inside it (F8) and the interval is a **gap**.

## The gas model (revised after review F1–F6)

`gas_kWh(interval) = a · HDD(interval) + b · days(interval)`

`a` (kWh per K·day) is the heating, `b` (kWh per day) the hot water and standing losses.

**They are not fitted jointly.** Winter weeks are all about seven days long with similar weather,
so `HDD` and `days` move together and a two-term least-squares fit on a handful of weeks is
ill-conditioned (F1, F2). Each term is measured where it is alone:

- **`b` from summer intervals**: an interval whose HDD is 0 is all hot water: `b = ΣG_s / ΣD_s`.
  Until a summer interval exists, `b = 0`.
  **Seeded 2026-12-19 from the supplier's bills** (operator): June–August 2025, 15 + 14 + 16 m³
  over 92 days, no heating (May and September had some: 59 and 30 m³). `ΣG_s` = 45 × 10.89 =
  490.05 kWh, `ΣD_s` = 92: `b` = 5.33 kWh/day. The flat has no other gas load, so this is hot water
  and the boiler's summer standby. The hot-water schedule has changed since (a 65 °C cycle twice
  a week from December 2026), so `b` may now be a little higher; real summer intervals add to the
  same sums and dilute the seed. With `b` in place, `a` fell 3.41 → 3.08 kWh/K·day: hot water no
  longer counts as heating.
- **`a` from winter intervals**: `a = (ΣG_w − b · ΣD_w) / ΣH_w`, recomputed from the running sums
  whenever `b` improves, so the first summer corrects every winter estimate retroactively.

With `b = 0` all winter gas is counted as heating: `a` over-states heating, the class can only come
out worse than the truth, and it says so (`hot water not yet separated`).

**One trust condition** (F5), used by the validation and the class alike: `ΣH_w ≥ 300 K·day`
(three to four winter weeks).

**Estimate between readings:** `gas_total + (a · rate · Δdays + b · Δdays) / calorific`, where
`rate` is the degree-days closed since the reading per closed day (`ΔHDD / Δclosed days`), or before
the first 23:59 close the running day's own `19 − mean` (0 at a mean of 13 °C or more). Before the first
summer interval it under-reads summer weeks by the whole hot-water term (F6): accepted, because
the first summer reading measures `b` and ends it.

*2026-11-25 validation:* the first form added `a · ΔHDD`. The 23.11 reading was taken at 23:36 and 23
minutes later the 23:59 close added that whole day's 16 K·d, although the meter already held its gas:
the estimate read 7.6 m³ high, and every later day was charged only at its close. Charging the closed
days' mean rate for the time actually elapsed removes the 7.6 m³ over-charge and the lump added at each
later close. Cases straddle 0.1 day after a close, the day before the first close, and the 13 °C rule.
A missed 23:59 close (no daily mean) adds neither degree-days nor a closed day, so the rate is the mean
of the days that did close, applied to the whole elapsed time; with none closed yet it is the running
day's own rate (review #62 F2, intended: an estimate, corrected by the next reading).

### Each weekly reading

When `sensor.gas_total` rises, the interval since the previous accepted reading is classified:

| verdict | when | effect |
|---|---|---|
| `first` | no previous snapshot | snapshot only |
| `gap` | counted days ≠ calendar days in the interval (F8) | snapshot only, push |
| `count` | model not trusted yet, or the reading is within tolerance | added to the sums |
| `flag` | trusted, prediction ≥ 50 kWh, actual differs by > 30 % **and** > 40 kWh | held out; push with a **Count it** button |

The prediction floor and the absolute term stop a mild or summer week, where the prediction is
small, from being flagged for arithmetic reasons (F3). A flagged interval is **not** added (F4): a
mistyped reading or a week away must not move `a` and `b` for good. The relative error is kept in
`input_number.energy_gas_model_error_pct`.

**The pending record** (round 2, FA1 and FA3). `input_text.energy_gas_pending` holds the whole
interval as JSON, `{"id", "g", "d", "h", "a"}`: its gas kWh, days, degree-days and AC heating kWh,
so a late **Count it** adds exactly what was measured. `id` is the reading's timestamp and is also
in the button's action (`ENERGY_GAS_COUNT_<id>`); a press counts only when the ids match, so a stale
notification can never count a different week. A new flag replaces a pending record and the
push says that the earlier week was dropped: never a silent loss. A gap leaves a held week alone. A gap is not recoverable; that is
accepted (FA5).

Calorific value: `input_number.gas_kwh_per_m3`, **10.89** since 2026-12-19, from the supplier's
bills: gross calorific value 10.965998 kWh/m³ × volume coefficient 0.9933 = 10.8925 kWh per metered
m³ (the helper's step is 0.01). The unrounded figure reproduces every billed row (480 m³ → 5,228.40 kWh); the stored 10.89 runs 0.02 % below the bills. It was 10.6
until then; the gas kWh already summed (`ΣG_w`, and the held record's `g`) were rescaled by
10.89 / 10.6, so `a` did not jump: 3.32 → 3.41 kWh/K·day.

## AC

`sensor.energy_ac_total`: a `min_max` sum of the five unit meters (native). The 23:59 automation
also splits the AC by day, like the degree-days (round 2, FA2): a day's AC increase is added to
`input_number.energy_ac_heating_total` only when that day's mean is below 13 °C, so a warm day's
cooling inside a mixed week never counts as heating. Over a winter interval that total's increase
joins `ΣA_w`; `c = ΣA_w / ΣH_w` (kWh of electricity per K·day).

**Restored 2026-12-21.** The unit meters are the AC's own counters again: a controlled run on the
corrected house meter matched them to Phase A, and showed the power sensors about 12 times low
(docs/energy-digest.md). The 2026-12-19 correction below is therefore undone, from the counters'
daily statistics:

- `ΣA_w` (`energy_gas_w_a`) 13.673 → **112.12 kWh**: the 110.49 the live bookkeeping held before
  2026-12-19, plus 1.63 kWh for 2026-12-18, the cutover day it lost. That day lies inside the
  14.12–19.12 gas interval whose gas is already in `ΣG_w`.
- The held 12–14.12 record's `a` 0.828 → **7.69** (12.12 + 13.12 from the counters, 5.38 + 2.31,
  the record's original figure).
- `energy_ac_heating_total` 96.141 → **99.98**: the snapshot's 95.64 (taken at the 2026-12-19
  00:14 reading, counter-based) plus 2.69 + 1.65 for 19.12 and 20.12, both below 13 °C. The
  snapshot is untouched.
- `energy_ac_at_midnight` → 220.82, the counters' total at 2026-12-21 00:00.

`c` went 0.027 → **0.22 kWh/K·day**; `e` 73 → **77**, class B. All-in 110 → 114, class C. The
28-day mean of the other electricity still holds 18–20.12 with the Integral's too-small AC
subtracted (about 1.3–2.4 kWh a day too much "other"); that washes out with the window and was
left (about +1 on the all-in figure until then).

*(Superseded, kept as history.)* **Corrected 2026-12-19.** Until 2026-12-18 the unit meters were the vendor counters, which ran
about ten times the units' power (docs/energy-digest.md). `ΣA_w` was recalculated from the hourly
statistics of `climate_ac_power_<room>` (0 while off), each hour's time-weighted mean W ÷ 1000;
HA leaves `unknown` stretches out of an hour's mean, and an hour with no number at all has no row
and counts 0. Day by day over the counted intervals
(14.11–11.12 and 14.12–18.12; every day below 13 °C): 110.49 → 13.673 kWh. The held 12–14.12
record's `a` went 7.69 → 0.828 the same way. `energy_ac_heating_total` and the snapshot's `a`
were left unscaled: the gas-interval run reads them only as `energy_ac_heating_total − snapshot a`
for the interval after the snapshot, which starts after the change; **Count it** adds the held
record's own `a` to `ΣA_w` and compares it with nothing. These figures rest on the units' power
sensors, which are estimates and which moved no phase of the house meter in a test
(docs/energy-digest.md): the AC term may still be wrong, now in the other direction. `c` went 0.217 → 0.027 kWh/K·day.

## The indicative class

```
E_year = (a + c) · 3235 + b · 365          kWh   (b = 0 until a summer interval)
e      = E_year / 164.41 m²                kWh/m²·year
```

Placed on the fixed **apartment-building** scale of the former vyhláška 148/2007:
A < 43, B ≤ 82, C ≤ 120, D ≤ 162, E ≤ 205, F ≤ 245, G > 245 kWh/m²·year.
(Checked 2026-11-26: the C/D boundary of 120 for apartment buildings is confirmed by a tzb-info worked
example; the other boundaries are as transcribed from the decree's annex and were not re-checked.)

**This is not a PENB.** A current certificate (vyhláška 264/2020) rates against a reference
building computed from the geometry, and counts primary energy, lighting and auxiliary energy,
none of which HA knows. The figure here is delivered heating + hot-water energy per m², on a scale
that was in law until 2013. It is labelled "indicative" everywhere it appears.

Two biases, named (F9): the 2007 scale rated **whole buildings** (stairwells, roofs, shared
losses), and one flat inside a block reads better against it than its building would; lighting
and appliances are not counted. Both flatter. So does `b` measured in summer: winter hot water
(colder mains water, longer showers) costs more, and the class applies the summer rate all year
(FA4). Gas and AC electricity are added as delivered energy,
the basis of the 2007 bands, not primary energy. The `b = 0` fallback errs the other way.

Until the trust condition holds the class reads `not enough data` rather than a letter from two
readings.

### All-in, with the other electricity (operator 2026-12-05)

The first trusted class read B (76) on 2026-12-05, and the operator doubted it: an AC, gas, and
appliances that never switch off. The class is right about what it counts, but every other
appliance's electricity ends up as heat indoors and displaces gas (the office rack alone is about
500 W during a bench run, 12 kWh/day). Counted as gas saved and never as electricity spent, it
flatters. A cross-check holds: the 1997 permit's 7.95 kW design loss implies roughly 19 MWh/year
before free heat. Subtracting ~6 MWh of appliance electricity, plus people and sun, gives the
12–13 MWh measured.

```
other_day = max(0, energy_yesterday_house − energy_yesterday_ac)  sensor.energy_other_electricity_yesterday
m         = 28-day time-weighted mean of other_day (average_step) sensor.energy_other_electricity_daily_mean
all_in    = e + m · 365 / 164.41                                 sensor.energy_all_in_per_m2_year
```

`sensor.energy_class_all_in` puts `all_in` on the same bands. The ACs are left out of `other_day`
because the heating figure already holds them. A digest with no meter reporting gives no figure, not
a zero day. `all_in` waits until the mean covers 7 of its 28 days (`age_coverage_ratio ≥ 0.25`): one
day of a bench run is not a year. The 28-day helper started empty on 2026-12-05, so `all_in` first
shows a figure around 2026-12-12. On 2026-12-05 the estimate was 76 + 16.3 · 365 / 164.41 ≈ 112, class C.

**The house meter (2026-12-16).** Until then `energy_yesterday` covered the metered devices only,
so unmetered loads (lights, oven) were missing and the figure was a floor. A Shelly Pro 3EM in the
distribution box now meters the whole house. `other_day` reads `input_number.energy_yesterday_house`
(the house day, written by the digest) less the ACs. The mean, `all_in` and the class read it
unchanged. A house day of -1 means no whole-day reading, and gives no figure, not a zero day: the
statistics helper then keeps its last sample. The first house day is 2026-12-17; the install day is
partial and is skipped.

For the 28 days after the swap the mean blends the two regimes (devices only, then the whole house)
and reads low. That is accepted, not fixed (review #105 F2): the blend washes out by about
2027-01-14, and clearing the helper instead would hide the all-in class for a week. The AC meters
sit inside the house meter, so subtracting them stays right. Summer appliance use is assumed equal
to December's; the electricity is delivered energy, on the 2007 basis like the gas.

Accepted (review 2026-12-16 #3 F3): the figure still needs a device meter to have reported, because
the AC share comes from the device meters; with none reporting it reads 0 and the ACs would be counted
inside the house day. On such a day the all-in class runs on the mean's last sample, not on a gap.

Accepted (review #105 F1; since 2026-12-16 the house day is written the same way): the digest writes the total before the AC share, so for a moment
`other_day` is the new total less the old share, and the statistics helper samples it. `average_step`
weights a sample by how long it holds, and it holds for milliseconds. Only a restart between those two
writes would give it weight.

## First figure (2026-11-23, two readings, NOT the class)

11-14 → 11-18: 33.6 m³ in 4.4 days ≈ 80 kWh/day at outdoor ≈ 5–10 °C. A rough check, not a fit.

## Seeding and the rolling readouts (2026-11-24)

**Seeded from the recorder.** The winter sums were filled from the two intervals already on record,
14.11→18.11 and 18.11→23.11, with degree-days computed per calendar day from the recorded outdoor
temperature by the same rule as the nightly run. The two weeks disagree by 2× (7.1 vs 3.2 kWh per
K·day): the 18.11 reading is likely mistyped, so the per-week figures are not used. The sums only add intervals, so the pooled
figure (4.95 kWh/K·day over 111 K·day) equals one interval 14.11→23.11 and does not depend on the
middle reading at all. Do not read anything into the per-week split.

**Last 24 h / last 7 days, kWh/m².** `a · HDD + b · days + AC`, divided by the area. HDD comes from
the 24 h and 7-day time-weighted outdoor means (`19 − mean`, times 7 for the week), not from the
nightly counter, so the readout works before a week of counting exists. For the week this ignores
the per-day 13 °C cut-off, which only matters in a week that mixes heating and non-heating days. The
error is bounded and pinned by a case (review #53 F6): four days at 6 °C and three at 16 °C average
10.3 °C and count 61 K·day where the daily rule gives 52, so the week reads 1.96 kWh/m² instead of
1.69, 16 % high. Only spring and autumn produce such weeks; the class never reads this readout.

## Window detector (2026-11-24)

`binary_sensor.climate_window_<room>` for the two rooms with a VOC sensor (bedroom, kid 1 room). A
room aired in the cold shows two things together: its VOC index drops (fresh air), and its moisture
falls toward the outdoor level while the rest of the flat keeps it. On: outdoor below 12 °C, the
flat's moisture excess over outdoors above 0.8 g/m³, VOC below 40, and the room's excess below 0.75 of
the flat's. 5 min on-delay, 15 min off-delay. Backtested on 13.11–23.11: it caught the 23.11 airing
and a 20-minute one on 16.11 and nothing else; a temperature-drop rule had fired 57 times, almost all
on the kid 1 room's radiator on/off cycle (its sensor sits by the radiator; the valve started 172
times in ten days against 66 in the kid 2 room, so the temperature rule chased the radiator, not
windows). Twenty minutes open is a push to Vadim
(`automations/climate-window-open.json`); hours open per week feed **Aired most**, shown apart from
**Leaks most** so ventilation and structure are never confused.

### Review #53 follow-ups (2026-11-24)

- **A room drier than outdoors (F4).** The ratio goes negative when the room's moisture is below the
  outdoor air's, and a negative ratio passed `< 0.75` on its own: a radiator-dried room on a damp day
  needed only a VOC dip (a baseline reset after a power cut) to read as an open window. Airing brings
  a room *to* the outdoor moisture, never below it, so the room must also be within 0.5 g/m³ of it
  (`a − ao > −0.5`, about the RH sensors' accuracy at 20 °C). Cases straddle −0.44 / −0.56.
- **A blind detector (F1, F3).** A missing input makes the detector read closed: right for the push,
  silent for the household. `binary_sensor.climate_window_detector_blind` (problem class) is on when
  any of the eleven inputs (three per room, four shared) is not a number for 30 minutes; **Aired
  most** then reads `detector blind` instead of `none this week`. Each input has a case for both.
- **Two copies of one formula (F2).** A shared Jinja macro is the usual cure, but `run.py` substitutes
  the reads in the sensor's own text and cannot reach into an imported macro. So the copies stay, every
  case runs against both, and `tests/climate/wiring.py` fails when they differ after the header.
- **The flat reference includes the room (F5).** `sensor.indoor_temperature` / `indoor_humidity` are
  `min_max` means of the six rooms, the tested room among them. With a true ratio *q* against the other
  five, the detector sees 6q/(5+q): the 0.75 limit is *q* ≈ 0.71 against the rest of the flat. Slightly
  less sensitive, never a false alarm, and the 0.75 was backtested on the mean as it is. Using a mean
  of the other rooms would mean a third copy of the room list; not worth it.

### The valve's own window flag (2026-11-24)

The first live airing (bedroom, 24.11 ~09:44-10:01) showed both limits of the air signal: the detector
came on at 09:52 (VOC and moisture take minutes to fall, plus the 5-min on-delay) and stayed on after
the window shut, because the VOC index recovers over tens of minutes; the 20-min push went out at
10:12, eleven minutes after the close. Each detector room has a Tado valve that flags an open window
itself (by its temperature drop): on at 09:46, off at 10:01:33. So the valve's flag now decides first:
**on** is an opening; **off within the last 30 min** is a close the air may not contradict; otherwise
(no flag, the valve unreachable, or a later second opening) the air decides as before. The off-delay is
2 min, not 15: the valve now covers the flicker the long delay was for. A Home Assistant restart
re-stamps the valve's state, so for 30 min after one the air cannot open the detector (accepted).

### A dry room is not an open one (2026-12-06)

A push said the kid 1 room had been aired for 20 minutes; nobody had opened it. The room was
radiator-dry (32 % against the flat's 35 %, ratio 0.54) and its VOC index had drifted to 38, while it
held 20.1-20.2 °C for over an hour at 1 °C outside. The cause, from the operator: nobody had been in the
room for two days. An empty room makes no VOCs and a heated one dries out, which are exactly the two
signs of an airing; only its temperature told it apart. The air signal alone cannot tell a dry room from an
aired one. Every real airing on record in that room (27.11 twice, 28.11) pulled it 1.5-3 °C down within
minutes. So the air reading now also needs the room **0.5 °C under its own 30-minute maximum**
(`sensor.climate_temp_30min_max_<room>`, a native `statistics` helper, `value_max`). It can only remove
detections, never add one: unlike the rejected drop-only rule above, which fired on every radiator
cycle, this is an extra AND on the air reading. The radiator cycle can still satisfy it, so it
stops a steady dry room, not every false reading. The valve's own flag is not gated. The bedroom sensor
reports whole degrees, so there any 1-degree step passes and the gate is nearly a no-op.
A missing maximum fails closed like every other input. Known limit, accepted: after a restart the helper
is `unavailable` until the room's temperature next changes, so an airing in the first minutes after a
restart of a room held steady for 30+ minutes is missed by the air path (the valve still sees it).
The detector-blind sensor does not count the maximum: it is a statistic of the room temperature, which
the blind sensor already counts, and counting it would call the detector blind after every restart.
Also accepted: an airing that cools the room by less than 0.5 °C in any 30 minutes (a trickle, or a room
held up by its radiator) is never reported by the air path; no such airing is on record. The drop is
rounded to 0.1 °C before the compare, so the real edge is 0.45 °C.

The push now reads as a report, *"Window open? Looks like a window has been open for 20 minutes…"*, with no instruction in it:
the old *"Fresh air for 20 minutes now"* read as an instruction to open one.

### Leaderboards (2026-11-24)

`sensor.energy_leak_ranking`: every room with a measured Away cooling rate, leakiest first, as a
multiple of the median room, a room the last run flagged as a window marked `(window?)`.
`sensor.energy_airing_ranking`: hours aired this week per detector room, most first; `detector blind`
when the detector cannot see. Both replace the single-name tiles on the Energy view's Airtightness
section with numbered lists; *Leaks most* / *Aired most* remain as sensors for the briefing.

**A blind detector no longer hides the week (operator, 2026-11-28).** Review #53 F1 had a blind
detector replace the list with `detector blind`, on the reasoning that hours from a half-blind week
are not the week. In practice one room's VOC sensor dropped out at 23:39 on 27.11 and hid the two
airings it had counted at 22:23 and 23:46. The `history_stats` counters are already a rolling 7 days
and keep what they counted, so the list now always shows them; `detector blind` appears only when
nothing was counted. *Aired most* appends `(detector blind)` to the room it names, and the Energy
card adds a small line with the time the detector went blind.

### When the leak meter measures (2026-11-25)

The first live run (Away 25.11 11:41-14:55) stored the living room, kid 2 room and corridor at
0.9 / 0.2 / 1.3 %/h against 2.8 / 2.2 / 3.7 from 21.11. Two reasons, both timing. The radiators drop
to the Away floor 30 min into Away, so the 1 h snapshot came 30 min after setback, on warm radiators;
and arrival pre-heat raised the setpoints at 14:18, so the last 37 of 134 minutes were heated. The
snapshot now waits an hour after the setback (1 h 30 min into Away), and pre-heat switching on ends
the run as Away ending does. A run with under 1.5 h between the snapshot and its end is reported as
skipped, which is what today's would have been (snapshot 13:11, pre-heat 14:18). Accepted: short trips
with pre-heat will often skip, so baselines come mostly from long Aways (review #62 F6). `tests/climate/wiring.py` reads both delays from the live
radiator and leak-meter automations and fails if they drift apart. The three baselines were put
back to the 21.11 values. Not covered: a restart still resets the 1 h 30 min `for:` (F3, accepted).

### Air changes and outdoor CO₂ (2026-11-26)

The air-change rate takes outdoor CO₂ as 400 ppm. The global mean is now about 425 ppm (NOAA), so the
rate reads somewhat low (about 9 % for a decay from 900 to 600 ppm). Kept as an accepted bias: every
stored baseline was computed the same way, the 1.8× comparison is between runs of one formula, and the
sensors' own ±30–50 ppm drift is the larger error.

### A door or window opened during Away (2026-12-25)

On 25.12 the cats opened the bedroom door about 14:50, mid-run. The bedroom's CO₂ fell from 873 to
511 ppm in 40 minutes, its CO₂ window detector fired from 15:02 to 15:27, and the run that ended at
16:08 stored 0.79 /h for a room that usually measures 0.1–0.36. The empty-room decay below discarded
its own run on that flag; the Away meter never read it.

The Away meter now reads the same window flags as the decay (`windows` in the automation; `wiring.py`
fails if the two lists differ). A room gets no air-change figure when a flag is on at the end or
changed since the snapshot, because a detector is usually off again by then. A flag that cannot be
read counts as open. The verdict then says `bedroom aired` in place of a figure. It does not say
`bedroom:window`, which the Energy view reads as a window left open.

- **Heat loss is still measured.** The door barely cooled the room, and a real window already has its
  own rule (2× the flat's median and 1.8× the room's last run).
- **Not caught:** the room the air went to. The living room's CO₂ rose about 50 ppm and its run read
  0.03 /h, too tight. No flag marks that.
- **Accepted:** a restart during the run resets the flags' timestamps, so that run stores no air changes.

The two figures from that run were set back by hand to about their rates before the door opened:
bedroom 0.3, living room 0.15.

### Air changes from an empty room (2026-12-07)

The operator asked whether a measurement really needs everyone away. It does not. The heat-loss
figure does, because it needs the heating down. The air-change figure needs only its own room to be
empty: CO2 falls towards outdoors at the rate the air is replaced, as long as nobody breathes into
it and no window is open. An empty bedroom in the morning, starting near 2000 ppm, is the best case
the flat has.

`automation.air_changes_empty_room_decay` runs alongside the Away meter and writes the same helpers.

| Rule | Value | Why |
|---|---|---|
| Empty for | 10 min (Magic Areas state off) | someone may only have stepped out |
| Start at | CO2 >= 900 ppm | below that the 30-50 ppm sensor noise is a large share of the excess |
| End | someone back, a window flagged, within 150 ppm of outdoors, or 6 h | near outdoors the log amplifies noise |
| Store only | >= 1 h, the excess fell >= 15 %, <= 3 /h, ends >= 100 ppm above outdoors, no window | short or flat runs are noise; faster is an airing; nearer outdoors the noise sets the figure (review #118) |
| Formula | ln((c1-400) / max(c2-400, 30)) / h | the Away meter's, so the figures compare |

Not seen, accepted: an open door. To an occupied room, CO2 flows in and the room reads too tight. To
the rest of the flat, the figure is the exchange with the flat, not with outdoors. Nothing records the
doors, so the verdict line (`input_text.air_change_verdict`) gives each run's start and end ppm and
hours to judge by. A sleeper the presence sensors miss raises CO2, and a rise is never stored.

A run ended by the floor (150 ppm) clears the 100 ppm bar and is stored: it is the longest, best run.
A Magic Areas state that goes unavailable counts as someone back, so the run is discarded, never
stored. A corrupt `input_text.air_change_runs` reads as no runs instead of failing every trigger.
`wiring.py` checks that each room's entities exist, not that they belong to that room.

The Away meter's "air:" signal (a room at 1.8x its own last figure) now compares against the latest
figure from either source.

### Socket heat (2026-11-27)

Operator: "you're not taking into account the heat produced by devices when nobody is home: the rack
with a few servers in the office, the network PoE power supply in the living room". A room with a
steady heat source P does not cool toward outdoors but toward outdoors + P/H, where H is the room's
heat loss in W/K. Measured against outdoors, it looks tighter than it is. On 21.11 the office read
1.2 %/h, the flat's tightest at 0.4× the median, with about 225 W of rack and desk in it.

**H per room** comes from the flat's 1997 heating design (the building-office file of the loft
conversion, kept privately): a total design heat loss of 7 950 W (ČSN 06 0210, Prague's −12 °C design
outdoor, 20 °C rooms, so a 32 K difference), with each room's radiator sized to its own loss. A room's
share of the 7 950 W is its radiator's rated output over the sum of all twelve (approximate catalogue
outputs at 75/65/20 °C for 500 mm panels: type 11 ≈ 780, 21 ≈ 1 100, 22 ≈ 1 460 W per metre; towel
rails ≈ 550 and 1 000 W; installed ≈ 10.7 kW, 1.34× the loss). Only the shares matter, so the
catalogue figures' absolute error cancels.

| Room | Radiator | Design loss | H (W/K) |
|---|---|---|---|
| Living room + kitchen (one space) | 2 × 21 / 1200 | 1 960 W | 61 |
| Corridor (lower hall) | 22 / 900 | 980 W | 31 |
| Office | 21 / 900 | 740 W | 23 |
| Bedroom | 11 / 1200 | 700 W | 22 |
| Kid 1 room | 11 / 500 | 290 W | 9 |
| Kid 2 room | 11 / 500 | 290 W | 9 |

**Socket heat per room** is the energy of every metered socket in the room between the snapshot and
the end, as mean watts (`rooms_heat`, read into `input_text.leak_meter_heat` at the snapshot). The
office rack sits behind the Solix battery, whose charging goes through the same plug: energy stored is
not heat, so the battery's charge is subtracted and its discharge (and any solar input) added
(`sensor.solix_battery_in_energy` / `_out_energy`). On 21.11 the plug drew 1.57 kWh over the run, 0.96 kWh of it into the battery.
The rate is then `100 ln((T1 − g) / (T2 − g)) / h` with `g = outdoor + W / H`. The living room's
~75 W (PoE, media) moves `g` up by 1.2 °C.

Rules: a room whose own sockets hold it within 3 °C of its temperature (`T1 − g < 3`) is reported kept
warm, not measured: its cooling is then mostly the equipment, and the result swings with an H nobody
measured. A metered room whose meters could not be read at both ends is reported `no meter` and not
measured (an uncorrected office would be stored ~3× too airtight). A meter that went backwards (a
reset) counts as unread. A room whose air conditioner drew over 50 W on average is reported `AC on`
and not measured: a heat pump delivers 3–4× its electricity, and standby is about 1 W. No AC
specification is needed for that rule. `tests/climate/wiring.py` fails when a metered socket or an
air conditioner in a measured room's area is missing from `rooms_heat`, or when `rooms_heat` and `ua`
name different rooms.

**21.11 recomputed with the rule as built.** Living room 2.8 → 3.0 %/h. The office is kept warm: the
rack plug drew 1.57 kWh over the run while the Solix stored 0.96 kWh (it was charging), so the room
held 0.63 kWh, 355 W, and `g` = 5.7 + 355 / 23 = 21.1 °C, above the office's 20.4 °C. The office
cooled anyway, by 0.3 °C, so its real H is above 24 W/K: the radiator figure misses the heat it gives
the cooler rooms next to it through the plasterboard walls, which the other rooms barely have, since
they cool together. The office is therefore not measurable by this method on a run like that one; its
baseline was cleared (0, "not measured") rather than kept at the uncorrected 1.2, and the living room's
set to 3.0. Ranking from 21.11: kid 1 room 7.1, bedroom 3.8, corridor 3.7, living room 3.0, kid 2 room
2.2; office not measured.

Accepted: H is the 1997 design (radiators may have been changed since, and the design loss includes
heat to the unheated stairwell and neighbours); interior exchange between rooms is ignored, which is
fair for rooms that cool together and wrong for one with its own heat source (above); unmetered heat
(the fridge, about 40 W in the living room) is not counted. The kid rooms' small H means a desk PC
left on (100 W) moves their equilibrium by 11 °C: such a run reports the room kept warm. A per-room H
fitted from several runs with different socket heat (the office's varies by ~150 W with the Solix
charging) would replace the 1997 figure; it needs a winter of runs and is not built.

### One temperature per room: the mean of its air sensors (2026-11-27)

Operator: "use the average for the leak meter (same for all rooms that have multiple sensors)". The
office's two desk sensors read 21.3 and 20.1 °C at the same moment: one desk is not the room. The leak
meter now reads a room with several air sensors as their mean (`room_temps`), and the others by their
`climate_temp_` sensor as before. Only air sensors count. Not counted: AC indoor units (they read near
the ceiling, 1–2 °C warm), radiator valves (they read their radiator), the motion and presence sensors'
chip temperatures, and the kid 1 room's corner probe (it measures the wall surface, for mould).

| Room | Sensors averaged |
|---|---|
| Office | the CO₂ meter on one desk, the thermometer on the other |
| Living room | the CO₂ meter, the Tado wall thermostat |
| Kid 1 room | the furniture thermometer, the air-quality sensor |
| Bedroom (2026-12-06) | the CO₂ meter, the air-quality sensor |

A room with one of its sensors unreadable at either end has no reading, and is not measured: a mean
of the one left would step to that sensor's level. Climate control keeps its own sensors; this is the
leak meter only. `tests/climate/wiring.py` fails when an averaged sensor is missing, is not a
temperature sensor in that room, or sits on an AC unit or a valve (a wall thermostat is allowed).

## Not covered by cases

The 23:59 write itself, the statistics helpers' windows (including the all-in 28-day mean), notification delivery, and the blind
sensor's 30-minute delay. The interval
verdict, the coefficients, the estimate and the class are templates with cases; the sum update is
the verdict's `count` branch.

### CO2 window detector, living room and office (2026-11-28)

The two rooms with a CO2 meter have no VOC sensor, and the moisture rule does not carry over: run on
14-28.11 it would have fired 137 times in the living room, nearly always because the room is drier
than the flat mean, not aired. The usable signal is CO2 falling fast. `binary_sensor.climate_co2_window_<room>`
is on when the reading is at least 100 ppm **and** at least 50 % (30 % until 2026-12-06) of its excess
over outdoor air (420 ppm) below its 20-minute maximum (`sensor.climate_co2_<room>_max_20min`, a statistics helper),
with outdoor air below 12 °C. 5 min off-delay.
Missing inputs read closed. A person leaving with the door open decays the excess by roughly 15 % in
20 min; an open window takes most of it. In the backtest this rule fired about 10 times in 10 days in
the living room and 15 in the office, with no record yet of which were real airings.

**Provisional.** It feeds only `sensor.airing_<room>_last_7_days`, and through it *Aired most* and the
ranking. It is **not** in the climate loop's `win` (an error there would turn a room's heat off) and
not in the 20-minute push. It graduates once a few logged airings per room confirm the thresholds.
The office meter reported only every ~30 min until it was wired (28.11); at that rate a 20-minute
maximum holds a single reading and the office detector cannot fire. The blind sensor still covers
only the VOC rooms.

**The valve flags join the tally (2026-12-11).** The living-room, kitchen and office valves sit right
under the windows, so `sensor.airing_living_room_last_7_days` and `sensor.airing_office_last_7_days`
now count `binary_sensor.climate_airing_<room>`: a group of this CO2 rule and the room's valve flags
(the kitchen counts for the living room). The CO2 rule itself still reads no flag and is still not
in `win`; the flags are (docs/climate-control-design.md v6.8). Both tallies restarted on 2026-12-11.

**Glitches and an empty room (2026-12-06).** The living room read 1.1 h aired this week; it had not
been aired in weeks. Of the seven openings since 28.11, two were the thermostat's own window flag
(02.12 10:16, 03.12 12:21, 15 min each) and five were the CO2 rule. Four of those were one reading
90-220 ppm low that came back within a minute (04.12 15:06: 706, 543, 626, 677 ppm), held open by the
5-min off-delay. The fifth was the empty room leaking: 820 to 698 ppm in 16 min (03.12 20:39), 30.5 % of
the excess against the 30 % limit. The "airing" this rule was calibrated on (26.11 20:07, 791 to
557 ppm) was the same glitch: 753, 557, 689, 747 ppm within four minutes. No real airing of the
living room is on record. Unoccupied, the room loses CO2 on its own, as the guest room does.
Two changes:
- The fall is read from the **highest reading of the last 3 minutes** (`sensor.climate_co2_<room>_max_3min`,
  a statistics helper, `value_max`), so a fall must last 3 minutes; a one-reading dip never counts.
  The cost: an airing that ends and bounces back within 3 minutes is not counted either, since it has
  the same shape as a glitch; a longer one is counted about 3 minutes late. `run.py` cannot test this
  property: it lives in the helper, and the cases feed one value. It rests on the backtest below,
  which replays the readings through both windows. A newly created helper read `unavailable` until the
  sensor's next reading (observed 2026-12-06); the detector reads closed meanwhile.
- The share is **50 %**. The 03.12 decay is about 1.4 air changes an hour, ~36 % of the excess over a
  full 20 minutes. A window open in winter changes most of a room's air within minutes, well past
  50 %. With no real airing on record this is reasoning, not a measurement: check it against the
  first logged one.
- Backtest 26.11-05.12 on the recorded readings: the old rule fired 7 times (all glitches or the leak),
  the new one never.
**The thermostat flag is no longer read (operator, 2026-12-06).** Both of its openings this week were
false, so the CO2 detectors read the air only; the office never had a flag. `run.py` would miss a
removed read, so `tests/climate/wiring.py` fails if a CO2 window template reads a window flag again.
The climate loop and the radiator automation still read the flag, on purpose: the thermostat acts on
its own flag (it shuts its valve), and HA must not fight it or call it a person.

### The bedroom's CO₂ meter (2026-12-06)

The bedroom now has a SwitchBot Meter Pro CO₂ of its own (area `bedroom_2`, next to the VINDSTYRKA).
It is the room at most risk of mould and the one that cools fastest, and the operator's question is
**how** it loses heat: through air (a draught or a leak) or through the walls (poor insulation). The
leak meter answers that once the bedroom has both figures from the same Away run:

- `leak_k_bedroom`, the % of its indoor-outdoor gap lost per hour. This was already measured.
- `leak_ach_bedroom`, its air changes per hour from the CO₂ decay. This is new.

**Reading the two figures.** If heat loss is high and air changes are low, the heat goes through the
envelope. If both are high, it goes out with the air. The living room's rate is the flat's, because
air moves freely over the open stairs. The bedroom has a door, so its rate is its own when the door
is shut, and close to the flat's when it is open. Nothing records the door, so the verdict line is
the reference: it lists every CO₂ room's air changes side by side, and a bedroom figure near the
living room's means the door was open. This document sets no threshold for "high" until two or
three runs exist to compare. The meter reads about 1 °C warm (see below), so the bedroom's averaged
temperature sits about 0.5 °C high. Over a 20 °C gap that understates its heat loss by about 2.5 %,
small next to the differences between rooms.

What changed:

| Feature | Before | Now |
|---|---|---|
| `sensor.climate_co2_bedroom` | none | resolved from the meter, same shape as the other two; on the room page (label `on_room_page`) and the Climate view's CO₂ tiles, line and graph |
| Health risk (CO₂ ≥ 1400 ppm) | already looped over the bedroom, read nothing | reads it, no template change |
| Leak meter `room_temps` | the VINDSTYRKA alone (whole degrees) | the mean of the meter and the VINDSTYRKA |
| Leak meter air changes | living room, office | also the bedroom: `input_number.leak_ach_bedroom` (0–5 /h) |
| Energy view air-change tile | the living room only | the living room's rate stays the headline (the flat's, with its rating); the office's and bedroom's follow in the small line, `–` until measured. Lint C53 fails if a measured room is shown nowhere (operator, 2026-12-06) |
| CO₂ window detector | living room, office | also the bedroom, identical copy plus its two statistics helpers |

**The bedroom's CO₂ window detector is a bench, not a source.** The bedroom keeps the VOC/valve
detector that the airing counter, the 20-minute push and the AC loop read. Its CO₂ copy feeds none of
them, and `sensor.airing_bedroom_last_7_days` still tracks the VOC detector. This is the one room
where both rules watch the same air, so each logged airing shows whether the provisional CO₂ rule
(50 % of the excess within 3 minutes held, 100 ppm minimum) agrees with the graduated one. Only after
that would the rule graduate in the living room and office.

**Not changed: `Climate temp bedroom` / `Climate humidity bedroom` still read the VINDSTYRKA first.**
At install the meter read 22.3 °C against the VINDSTYRKA's 21. The office's identical meter reads
about 1 °C warm and 10 RH points low (self-heating, `climate-control-design.md`). Switching the
climate loop's source to it would be a calibration question. That needs a week of side-by-side data,
which InfluxDB is now collecting.

**A bug found while adding it.** The leak meter found its rooms by entity-id prefix:
`sensor\.climate_temp_` for temperatures, `sensor\.climate_co2_` for the snapshot. Both prefixes also
match helpers added later: the 30-minute temperature statistics (`climate_temp_30min_*`, 2026-12-04)
and the CO₂ window detector's maxima (`climate_co2_*_max_20min` / `_max_3min`, 2026-11-28). As a
result, the 05.12 verdict listed `living_room_max_20min` as a room, and the snapshot was heading for
its 255-character cap, past which a run is skipped. The rooms are now the keys of `ua`, the flat's
six rooms. `tests/climate/cases.py` holds a case for each discovery, with mutations in `mutate.py`. `wiring.py`
fails when a key of `ua` has no `climate_temp_` sensor, and when a CO₂ window detector's 3- or 20-minute
maximum is missing or set wrongly: the detector reads them by a built-up id and would read false for ever.

**The Home banner named the bedroom four times.** Its air line swept every `carbon_dioxide` sensor. That
also catches each meter's raw entity and the two maxima, so at 1439 ppm the bedroom appeared four times.
The banner now reads `sensor.climate_co2_<room>` for the rooms it already lists. Dashboard lint C52
fails any card that finds CO₂ by device class.

