# Mould risk and the frost night target: design

Operator request, 2026-11-24: watch for mould, and stop a night setback from chilling a cold wall
in frost. Measured inputs only: room temperature and humidity (`sensor.climate_temp_<room>`,
`sensor.climate_humidity_<room>`), the measured outdoor temperature, and the hourly forecast.

## The wall model

Mould grows on a surface that stays above 80 % RH for hours (DIN 4108-2 uses the same 80 %). The
surface is colder than the air: `θsi = θe + (θi − θe) / f`, where `f = 1 / fRsi`. An unknown wall is
taken as fRsi 0.7 (`f = 1.43`). The kid 1 room, the building's corner under a sloped roof with the
least sun, was taken as fRsi 0.6 (`f = 1.67`) until its probe was read; it is 0.7 since 2026-12-01 (below).
Surface RH is the room's vapour pressure over the saturation pressure at `θsi` (Magnus).

## Mould figures

`sensor.climate_mould_<room>`: Home Assistant's Mould Indicator helper for the living room, office,
corridor, bedroom and both kids' rooms, with the factors above. The **bathroom** is a template with
the same physics. A helper inherits the device of the sensor it reads; the bathroom's sensor sits in a
Magic Areas room, so Magic Areas would average a wall humidity into the room's air humidity (the
dashboard lint caught it before it shipped). Cases pin the template against the helper's own reading.

The **corridor** is watch-only: it has a mould figure and can push, but no radiator or AC target to
raise. A corridor push is a prompt to air it and check the litter-box corner, not an automatic remedy.

**Push** (`automations/climate-mould-risk.json`): a figure above 80 % for 6 hours, once per crossing;
a return from `unavailable` is not a crossing. **Climate view**, section *Mould risk*: one meter per
room, the worst room in words, and the rooms whose night target is raised.

`binary_sensor.climate_health_risk` judges the air (humidity, temperature, CO2, outdoor AQI) and,
since 2026-12-01, the wall: any room's mould figure, or any `wall_probe`-labelled humidity, at
**75 %** or more turns it on. It drives the Home banner and the morning briefing's damp line. Before
that the banner's damp lines judged only the air (70 % RH, or air within 3 °C of its own dew point),
which in winter stays quiet while a cold wall is already wet: the banner was blind to the very figure
the push watches. The banner now lists each wall at 75 %+ with its estimated surface temperature
against the dew point (the Mould Indicator's `estimated_critical_temp` and `dewpoint` attributes; the
bathroom template has neither and shows the figure alone), and says what to do. 75 is a watch line,
5 points under the 80 % at which mould grows; the 6-hour push stays at 80. In the week to 1.12 it
would have shown on three days: the bedroom (peak 80), the bathroom after a bath (85), and the kid 1
corner under the old factor (88).

**No persistence, on purpose (review 2026-12-01 F2).** The line fires on a single reading, so the
bathroom shows after a bath. That is accepted: "air it now" is the right advice then, and a delay
would hold back the bedroom's real nights too. The push keeps its 6 hours.

**One watch line, one act line (F1).** 75 and 80 appear in the sensor, the banner and two
automations. `wiring.py` fails when the banner's lines are not the sensor's watch line and the pushes'
act line. The banner's own row selection and wording are not under cases; that check is their guard.

## Frost night target

`sensor.climate_night_target_<room>` replaces `input_number.climate_target_night_<room>` in both
consumers (`Climate — maintain per-room targets` and `Climate — radiators`, rooms lists and
triggers). The operator still sets the input_number; the sensor is

```
night = max(operator night, min(day target, ceil½(required)))
required = te + f · (θsi(80 %) − te)        te = min(measured outdoor, coldest of next 12 h)
```

so a room is raised only as far as its wall needs at the coldest hour ahead, never above its day
target, and an operator night set above the day target is never lowered. A missing room reading or
both outdoor readings missing gives the operator's night; a missing night target gives `None`, and the
consumers keep their own fallback (19 °C for a radiator, 21 °C in the AC loop), exactly as when the
input_number itself was missing; cases pin both (review #55 F2). Template sensors render during setup,
before the start event the consumers trigger on, so a restart does not see a blank target.

**Hold (review #55 F1).** One per cent of room humidity moves the requirement by about half a degree,
so jitter would flip the half-degree target, and each flip can cost a Tado call (about 100 a day on
the free tier). A raised target is therefore held (`this.state`) until the requirement falls 0.75 below
it: a fall needs about 1.5 % RH of real drying, while a rise is never held back. Worst case: one step up
and one step down per room per real humidity swing, so a handful of calls a night across four zones,
and none outside frost, where the operator's night wins outright.

On 24.11 (dry air, forecast −5 °C) nothing was raised; at −10 °C the bedroom (48 % RH) would go 21 → 22
and the kid 1 room 20 → 21. It costs heat only where and when a wall is at risk.

**The cap leaves the worst corner at risk (2026-11-26, review of the field guide).** The kid 1 room's
20 → 21 is the day-target cap, not the requirement. With f = 1.67, −10 °C and 48 % RH the requirement is
about 27 °C, and at the room's 20.2 °C the modelled corner reaches about 105 %: condensation. The cap is
deliberate (a child's room is not heated to 27 °C at night); in that case the remedy is lower room
humidity and the furniture off the wall. The corner probe is not the safeguard this once said it was:
it measures the corner's air, not the plaster (see *The corner probe*), so its 80 % fires only after
the wall is already wetter than that.

`input_number.climate_outdoor_min_12h` is written hourly at :05 and at start by
`automations/climate-coldest-hour-ahead.json` from `weather.get_forecasts`; fewer than 6 forecast hours
or a failed call writes the measured outdoor instead. A stale value is bounded by the measured outdoor
temperature, which the target always takes when it is colder; a stale *cold* value over-heats for at
most an hour, or for as long as the measured outdoor reading is also missing (the forecast is then the
only outdoor figure). The helper was seeded with the forecast minimum within a minute of its creation
(a new input_number starts at its minimum, −40, which would have read as deep frost).

**Away (2026-12-04).** The same requirement now also lifts the Away floor:
`sensor.climate_away_floor_<room>` is this sensor with `climate_away_min` in place of the operator's
night, and both climate automations heat to it while Away. See climate-control-design.md, v6.4.

## The corner probe (2026-11-24)

The operator fixed a thermo-hygrometer in the kid 1 room's coldest corner (labels `wall_probe` and
`not_on_room_pages`; lint C33 accepts the label).

**It measures the corner's air, not the wall (operator, 2026-12-03).** The calibration below had already
inferred as much from the 0.97. So its humidity is a lower bound for the wall's: the plaster is colder
than the air beside it, and colder means a higher relative humidity at the same water content. Where
it is used as a wall reading (the 80 % pushes and the 75 % banner line) it can only fire late, never
falsely, so those triggers stay. It is no longer shown in the Climate view's Mould risk section, where
"39 %" beside the wall estimates read as a dry corner wall; it sits under *Floors* as "<kid1>' corner
air", temperature and humidity. The room's mould figure (model, fRsi 0.7) is what watches that corner.
The entities are named *Corner air temperature / humidity*. The label keeps its name: the banner's
health sensor reads it.

The two uses it was installed for:

- **Measured fRsi.** `sensor.climate_corner_frsi_<kid1>` = (corner − outdoor) / (room − outdoor), only
  when the room is at least 8 °C above outdoors and the result lies in 0..1 (a sunlit or handled probe
  is not a wall reading); a 48-h mean beside it. The first reading in place was **0.71**, not the 0.6
  assumed for that corner. After two days of data the room's factor (night target and Mould Indicator,
  kept equal by `wiring.py`) is set from the mean: a reviewed calibration, not a live-adapting factor.
- **Measured mould risk.** The probe's own humidity joins the 6-hour/80 % push and the Mould risk
  section, so the corner is watched directly, not only through the model.

**Calibrated 2026-12-01: fRsi 0.7 (`f = 1.43`), not the measured 0.97.** The probe's 48-h mean sat
flat at 0.96-0.97 from 27.11, across nights when the model (at 0.6) read 86-88 % and the probe
measured at most 49 %. A real exterior corner under a roof at 0.97, barely colder than the room, is
not plausible for a 1997 build, and is what a probe coupled to the air rather than the plaster would
read. So the measured value is **floored at the unknown-wall default 0.7**. The evidence says this
corner is no worse than the other walls; nothing yet proves it is better. Taking 0.97 would
switch off two safeguards on one unverified instrument: if the probe is air-coupled, the frost raise
and the model watch both go blind. To move it
above 0.7: an IR thermometer on the corner on a frosty morning, against the probe's reading.

## Wall rescue (2026-12-01)

Option C2 of the review that put the wall in the banner. Heat is a weak lever against a damp wall
(one per cent of room humidity is worth about half a degree, and at −10 °C and 48 % RH the worst corner
would need about 27 °C), so nothing heats a room above its targets unasked. Instead:

- **Offer** (`automations/climate-wall-rescue-offer.json`): a room's mould figure or the corner probe
  above 80 % for 30 minutes pushes to Vadim: air it wide for 5 minutes. Where a heated room's targets can
  be raised (heating season, climate auto on, not Away, not already warmed) the push carries a
  **Warm +1 °C for 2 h** button. The corridor gets the push without the button. The
  6-hour push stays as the stronger alert.
  **The bathroom is not watched here (2026-12-02).** A bath keeps its wall above 80 % for about two
  hours (26.11: 85 %), so the 30-minute offer would push after every bath. The 6-hour push still
  watches it: a bathroom wall that stays wet that long is a real problem. `tests/climate/wiring.py`
  checks both halves.
- **Warm** (`climate-wall-rescue-warm.json`): the button raises the room's day and night input_numbers
  by 1, capped at each helper's max. Both climate automations read those (the night target through its
  sensor, whose frost raise is capped by the day target, so +1 on both is +1 whichever binds); neither
  automation changed. The stamp `input_text.climate_wall_boost_<room>` holds `old day|old night|new
  day|new night|until`. A second press while warmed does nothing; so does an action naming no heated room. The press
  re-checks the offer's gates (heating season, climate auto on, not Away): a button pressed hours
  later must not heat a house that has since gone Away (review 2026-12-01 R2 F1). A warm-up and its
  return each cost what an operator's target change costs: one change per target, so at most four
  radiator commands per warm-up.
- **Restore** (`climate-wall-rescue-restore.json`): every 5 minutes and at start, a stamp past its end
  puts each target back, **only where it still holds the raised value**: an operator change while warmed
  wins. The stamp is then cleared; a stamp that cannot be read is cleared too, so it cannot block later
  warm-ups. The end is a timestamp, so a restart cannot strand a raised target; a due stamp waits
  while either target reads unavailable, because at start the stamp can load before the targets and
  clearing it then would strand the raise (R2 F2).

The Climate view's one-line summary uses the same lines as the banner: damp wall from the 75 % watch
line (it said 70 until 2026-12-02), and at the 80 % act line it gives the worst room's own advice from
`airing_push` (the room's minutes, or "outdoor air is as damp") instead of a fixed "air it briefly".
`tests/climate/wiring.py` checks the Climate view's one-line summary against the health-risk sensor's
75 % watch line and the 80 % act line of both pushes, in that order (the act branch must come first,
or a wall at 82 % would read 'damp wall'). It finds the two pushes by alias and requires exactly one
of each, so a re-created automation cannot make the bathroom check pass with nothing checked; a
self-test feeds it a swapped summary and a renamed or missing rescue and expects each to fail
(review 2026-12-02 M1, M2).

If the walls stay wet, the next step is the dehumidifier from the basement (it has an HA integration):
on at 75 % wall figure, off at 65 %, in the room that keeps tripping this.

Not covered by cases: the 30-minute `for`, notification delivery, the button round-trip from the phone,
and the `set_value` calls themselves.

## AC and open windows (2026-11-24)

The AC loop now has a window entity per room (the window detector where there is one, else the Tado
valve's flag; none for the office). An open window turns the AC off: comfort heat, cool, the boost
and the air-filter toggle stand down. Frost and pet-floor safety, and a person's manual hold, still win.

## Pre-heat on the way home (2026-11-24)

Proximity (`zone.home`, the three tracked people; entities renamed `sensor.home_*` because the
integration names them after the zone) gives the nearest distance and direction of travel. After more
than 2 h of Away in the heating season, someone heading towards home within 15 km turns
`input_boolean.climate_arrival_preheat` on; both climate automations then drop the Away floor for
comfort targets. Off on arrival (the alarm leaves Away), when the trip turns back past 25 km, or after
2 h. One push says it started. 15 km is roughly half an hour in town; the radiators need about that
to lift a room a couple of degrees.

**Heading away for 5 minutes also ends it (2026-11-26).** That afternoon the nearest phone sat about
3 km out, drove past at 0.6–1.5 km and went back to 3.6 km. The short 'towards' leg started the
pre-heat, and inside 25 km only arrival or the 2 h limit could stop it: the flat heated for 1 h 50 min
for nobody, and the leak meter's run ended 31 minutes after its snapshot. Daily errands here are all
within a few km, so the distance limits cannot tell a drive-past from a return; the direction can.
Five minutes, not at once: a bend in the road can read 'away_from' for a sample or two. A long
'stationary' (a shop, traffic) does not end it. If the trip really does turn home again, the start
rule fires again (a second push). A state trigger at 5 min ends it on time; the 10-minute pattern is
the backstop, and a restart re-stamps the direction's `last_changed`, which only delays the stop.

## Copies and checks

The five night targets are one formula behind a `{% set room %}{% set f %}` header; `wiring.py`
fails when they differ after it, and when a factor differs from its room's Mould Indicator.

## Not covered by cases

The helpers' own arithmetic (cases pin the bathroom template against it), the 6-hour `for`, the
forecast call, notification delivery, and the consumers' use of the new entity (a rename of the
entity each reads; the decision logic is unchanged and its cases still pass).
