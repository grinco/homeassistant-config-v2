# Humidity trend and airing advice: design

Operator request, 2026-12-02. The Home banner told the household to air a room at 28 % RH. In
frost that is backwards: outdoor air holds less water than indoor air, so airing dries the room
further. The operator asked for three things:

1. advice that takes the indoor/outdoor **absolute** humidity difference into account and says
   **how many minutes** to keep a window open;
2. a per-room sensor that says whether the room is **gaining or losing** moisture;
3. whether what the household is doing **improves** things (a pot of water boiling in a dry room,
   say), and what an **open window** does, judged by absolute humidity.

Measured inputs only: `sensor.climate_temp_<room>`, `sensor.climate_humidity_<room>`,
`sensor.climate_mould_<room>`, `sensor.climate_temp_outdoor`, and the outdoor relative humidity
from `weather.home`. That is the same pair the window detector uses.

## Why absolute humidity

Relative humidity changes when the temperature changes even if no water enters or leaves the
room: a radiator coming on lowers RH, and a night setback raises it. Absolute humidity (AH, g of
water per m³ of air) moves only when water does: a person breathing, cooking, a shower, the air
changed through a window or by infiltration. Every "gaining / losing" judgement below is on AH. RH
is used only to decide what the room **needs**.

`AH = 6.112 · e^(17.67·T/(T+243.5)) · RH · 2.1674 / (273.15+T)` (Magnus, g/m³). This is the same
formula as the window detector.

## What a room needs

| Condition | Need |
|---|---|
| mould figure ≥ 75 % (the banner's watch line), or RH > 60 % | **drier** |
| RH < 40 % | **moister** |
| otherwise | **fine** |

The mould figure outranks dry air. A room at 38 % RH whose coldest wall reads 76 % needs to be
drier, not moister. A dry room with a wet corner is the corner's problem first.

## Sensors per room

Rooms: living room, office, bedroom, kid 1, kid 2. These are the rooms with a resolved temperature,
humidity and mould figure.

| Entity | Kind | State |
|---|---|---|
| `sensor.climate_absolute_humidity_<room>` | template helper | g/m³, 2 dp; unavailable when an input is not a number |
| `sensor.climate_humidity_rate_<room>` | **derivative** helper on the above | g/m³ per hour, 30-min window |
| `sensor.climate_humidity_trend_<room>` | template helper | `gaining` / `losing` / `steady` |
| `sensor.climate_humidity_verdict_<room>` | template helper | `helping` / `hurting` / `neutral` |
| `sensor.climate_airing_effect_<room>` | template helper | RH points the room would end at after a full air change, minus its RH now (negative = airing dries) |
| `sensor.climate_airing_minutes_<room>` | template helper | minutes to keep a window wide open, for the room's need |

The derivative is HA's native Derivative helper, not a template (repo rule: native first). AH has
no native helper, and the existing Mould Indicator does not expose AH, so AH is a template. All
the decisions are **macros** in `custom_templates/humidity.jinja`. The helpers only read state
and call them. The macros are tested with literal inputs (`tests/humidity/`), the same pattern
as `water_meter.jinja`. The helpers are tested through the climate harness, so a helper that
reads the wrong entity turns a case red.

### Trend: `humidity_trend(rate, t)`

`gaining` when the rate is at least the threshold, `losing` when it is at most minus the threshold,
else `steady`. A rate or temperature that is not a number gives `unknown`. The resolved RH comes in
1 % steps and flips between neighbours (the bedroom's 39/40 sawtooth on 2026-12-02 made ~100 changes
in 6 h). One step is worth `AH_sat(t) / 100` g/m³, so it is worth more in a warmer room: 0.18 g/m³ at
21 °C (0.37 g/m³/h over a 30-min window), and 0.22 at 24 °C (0.44 g/m³/h). The threshold is therefore
**1.2 steps per window at the room's own temperature**, `2.4 · AH_sat(t) / 100`: 0.44 g/m³/h at
21 °C, 0.52 at 24 °C. A first draft used a fixed 0.4, which read a single flip as a trend above
23 °C (review 2026-12-02 #1). A person in a closed 24 m³ room adds about 1.5 g/m³/h. A pot boiling in
the 104 m³ living room adds several. A window open in frost removes tens. All of those clear the
threshold comfortably.

### Verdict: `humidity_verdict(rh, mould, rate, t)`

| Need | gaining | losing | steady |
|---|---|---|---|
| drier | hurting | **helping** | neutral |
| moister | **helping** | hurting | neutral |
| fine, above 50 % | hurting | **helping** | neutral |
| fine, below 50 % | **helping** | hurting | neutral |

A fine room is judged against the middle of the band, 50 % (operator 2026-12-02: the direction
should show in every case, so any action's effect is visible); at exactly 50 % it is `neutral`.

This answers (3a) directly: a pot boiling in a dry living room makes it `helping`, and a shower
door left open into a damp corridor makes it `hurting`. It also answers (3b) *as measured*: while a
window is open, the room's rate is the window's effect, and the verdict says whether that effect is
the one the room needs.

### Effect of a window, predicted: `airing_effect(t, rh, ot, oh)`

The outdoor air's AH, warmed to the room's temperature, is the RH the room tends towards while
the window is open: `rh_end = AH_out / AH_sat(t) · 100`. The effect is `rh_end − rh`, in RH points,
rounded to whole points. On 2026-12-02 at 20:30 (−3.2 °C, 86 %, AH 3.3 g/m³) the bedroom at
21 °C/37 % (6.8 g/m³) gives `rh_end` 18 %, an effect of **−19**. The living room at 22 °C/29 %
gives −12. A negative effect means airing dries the room. A positive one (a humid summer day into an
air-conditioned room) means airing adds moisture.

This is the air alone. Plaster, textiles and furniture hold far more water than the air in a room,
and they give it back within about an hour after the window shuts. So a short burst costs much less
moisture than the full effect, and a long airing costs it for real. The banner says so with the
minutes, not with a second number.

### How long: `airing_minutes(t, rh, mould, ot, oh, vol, area, height)`

**Air change model.** The room is ventilated through one wall or roof plane, driven by the warm/cold
density difference and with no wind. This is the single-sided buoyancy formula (CIBSE AM10,
Warren): `Q = Cd · A / 3 · sqrt(g · H · ΔT / T̄)`, with Cd 0.6, `A` the open area in m², `H` its
height in m, `ΔT = t − ot`, and `T̄` the mean in kelvin. Leaving out wind and cross-draught makes it
conservative: real airings are faster, and through an open door much faster. The time constant is
`τ = V / Q`. After `τ` about 63 % of the air is outdoor air, and after `3τ` 95 %.

**Room geometry** (the building file of 1997-98, room areas and window schedule; heights from
section A-A: 7.NP clear 2.60 m, 8.NP knee wall about 1.2 m rising to 2.5 m):

| Room | Volume | Openings (from the drawings, operator 2026-12-02) | A (m²) | H (m) | τ at ΔT 24 K |
|---|---|---|---|---|---|
| Living room (kitchen + living) | ~104 m³ | 4 × VELUX 78×118 | 4 × 0.35 | 0.85 | ~7 min |
| Office | ~51 m³ | 2 × VELUX 78×118 | 2 × 0.35 | 0.85 | ~7 min |
| Bedroom | ~28 m³ | terrace window ~1.6 × 1.25 m, one sash taken as 1.0 m² | 1.0 | 1.25 | ~2.5 min |
| Kid 1 | ~24 m³ | 1 × VELUX 78×118 | 0.35 | 0.85 | ~7 min |
| Kid 2 | ~23 m³ | 1 × VELUX 78×118 | 0.35 | 0.85 | ~7 min |

A VELUX 78×118 pivot sash opened fully leaves about 0.35 m² of free area. That is an estimate, and
so is the bedroom's sash. These constants live in each room's minutes helper. They are calibrated
once real airings are logged: the window detector marks the airing, and the AH decay during it gives
the measured `τ` (follow-up, see below).

**What the minutes are for**, by need:

- **drier**, and outdoor air is drier than the room (`effect < 0`): the minutes to bring the room to
  **50 % RH** at its own temperature, `τ · ln((AH − AH_out) / (AH_t − AH_out))`. When the mould
  figure is a number, the target `AH_t` is the lower of 50 % RH and the AH that puts the wall at
  70 % (`AH · 70 / mould`). The answer is capped at `3τ`, a 95 % change. As the target approaches
  the outdoor AH, the logarithm runs to infinity, so without the cap the answer would jump from
  "15" (just reachable) to "3τ" (just out of reach). When the outdoor air cannot get the room to
  the target (`AH_t ≤ AH_out`), the answer is `3τ`.
- **drier**, and the effect in whole points is not negative: **0**. Airing will not dry it. The
  banner says to heat or dehumidify instead. The test is on the same rounded effect the banner
  shows, so an effect of −0.3 points (shown as 0) never pairs "airing will not dry it" with a
  number of minutes (review #3).
- **moister** or **fine**: a fresh-air burst only, for CO₂ and smell: `τ`, which replaces about
  two-thirds of the air. In a dry room that is the most to give away.

In frost, a damp room's answer is short. At −3 °C, 21 °C and 62 % RH, the logarithm is 0.32, so it
works out to 1–3 minutes in every room. That is the physics, not the floor: cold outdoor air is
very dry, so a little of it goes a long way. The walls then give moisture back, so a damp room
needs that short burst repeated, not one long airing.

Each answer is rounded up to a whole minute and clamped to **2–15 min**. Under 2 minutes is not a
real airing, and past 15 minutes in frost you are cooling the walls (the mould design's concern),
not drying the air. When it is 12 °C or warmer outside, airing costs no heat (the window detector's
season line), and the minutes do not matter. The minutes sensor still computes them, but the banner
does not show airing advice then.

Missing input gives `unknown` everywhere, never a number. A mould figure that is not a number is
treated as "no wall concern"; RH alone decides.

### Banner: `airing_line(need, effect, minutes, verdict, ot)`

The Home banner's damp and dry lines currently end with fixed text: "air it wide 5 min" and "air in
short bursts, not tilted". They now end with the macro's phrase:

| Need | effect | Phrase |
|---|---|---|
| drier | < 0 | `air it wide open N min` |
| drier | ≥ 0 | `outdoor air is as damp — airing will not dry it; heat it or run the AC dry` |
| moister | < 0 | `outdoor air is drier — keep windows shut; for stale air only, wide open N min` |
| moister | ≥ 0 | `outdoor air is not drier — airing adds a little moisture` |
| fine | any | (nothing) |

When the verdict is `helping`, the line adds `, improving now`. At 12 °C or warmer outside (`ot`),
or with no outdoor temperature, the macro says nothing. The season rule lives in the macro, not
in the dashboard, so that it is tested. Text in the banner is allowed
because the banner is live state, not explanation; the rationale stays here. Rooms whose airing
effect is unknown keep the old wording without minutes.

### The pushes (operator 2026-12-02)

The two **pushes** (6-hour mould, and the wall-rescue offer) fire only when a wall is above 80 %,
so the need is always drier. Their first sentence is now `airing_push(effect, minutes)`, read
from the room's airing helpers:

| Room's helpers | Push says |
|---|---|
| effect < 0 and minutes > 0 | "Open the window wide for N minutes, then close it." |
| effect ≥ 0 | "Outdoor air is as damp: airing will not dry this wall. Warm the room or run the AC dry." |
| no helpers (corridor, bathroom), or either not a number, or 0 minutes | the old 5 minutes |

With drier outdoor air and 0 minutes (the helper saw no need), the push still says 5 minutes
and the room page's line says only `Damp`: the push fires on the wall at 80 % for 30 min or
6 h, which outranks a helper that disagrees, while the page line never invents a number
(review 2026-12-02 F4).

The corner probe's mould push names its room `<kid 1>_corner`; it reads the kid 1 room's
helpers. The minutes are uncalibrated (see Follow-ups), so they can be off by the same factor as
the banner's.

### On the room pages (operator 2026-12-02)

Each room page's **Environment** heading carries the room's humidity line as a badge, on the
right like the Lights and Automation states: `OK`, `Damp` or `Dry`, then the window advice below
12 °C outside for a damp or dry room (`air N min`, `don't air`, `keep shut`), then the direction in
every case: `improving` (helping), `degrading` (hurting) or `steady` (neutral). It is a sixth
helper per room, `Climate humidity line <room>` = `humidity_chip(need, effect, minutes, verdict,
outdoor t)`, in the room's area. Only a room with no humidity reading has an empty line. The
12 °C rule is one macro, `airing_season`, shared with the banner.

The heading is the same on every room page (lint C14). It picks the line by area and pattern,
and it carries the tiles' rules as badges that never display, so a room with no environment
reading has no bare heading (C51). A first version put the line on the Home room cards; the
operator did not like it there, and it was removed the same evening. Cases: `tests/humidity/`
(wording), `tests/climate/` (reads), `tests/dashboards/lint.py` C51 and `mutate.py`.

## Shower sessions: the start, and two showers back to back

### The start (bug, 2026-12-02)

A 2 L hand-wash at 20:03 opened a session after 30 min of rest. Draws of 1 L each followed at
20:10 and 20:17 (the meter is heard every 7 min 43 s in the evening), so the session never went 16
min still. A shower (+40 L at 20:24) and a second one straight after it joined that session. The
session's litres and minutes counted the hand-wash run-up, about 4 L and 20 minutes. The later
triggers were dropped on purpose (`mode: single`), as the design says.

**Fix:** the automation records every reading of its run, `[[unix time, m³], …]`, starting with the
trigger's `from_state`. At the end, `water_session_span(readings)` drops **trickle**
intervals at both ends and returns the start, end and timestamps of what is left. A trickle is
less than 3 L, **and** less than 0.5 L/min over the interval. Everything from the first to the
last non-trickle interval is kept, trickles between them included:

- evening 1 L in 7.3 min (0.14 L/min): trickle, dropped;
- a shower's first evening reading, 40 L: kept;
- a slow shower's first evening reading, 3 L after 23 min of rest (2026-11-30): kept by the 3 L rule;
- a daytime first reading, 2 L in 1.8 min (1.1 L/min): kept by the rate rule.

**Trailing trickles too (same evening).** That session closed as 79 L / 58 min from 20:03. Its
readings also carried sink draws after the showers (20:46, 20:54, 21:01: 1-2 L each, 0.1-0.3
L/min), which the 16-min end rule waits through. Trimming only the lead-in gave 75 L / 36 min;
trimming both ends gives 70 L / 15 min, which is the two showers.

**Draws before a bath (2026-12-03).** A bath recorded nothing at first because its run was still
open, then would have closed as 170 L / 68 min from 19:33. A 3 L draw after 36 min of rest opened
the run, and 2, 5 and 8 L draws, each under 16 min apart, kept it open until the fill (about
20:10-20:40, the bathroom humidity rising from 20:14). The 5 L interval ran at 0.67 L/min and the
3 L one sat exactly on the 3 L rule, so the trickle rule kept them all. Size alone cannot tell
them from the 30.11 slow shower's first 3 L, so the rule now looks at the session's own pace:

- **flow** is an interval of 3 L or more, or 0.5 L/min or more (the old non-trickle);
- the **core** runs from the first to the last flow interval at 15 % or more of the session's
  fastest interval, everything between them included;
- **one flow interval either side** of the core is kept too: it can hold the start or the end
  (the 30.11 slow shower's 3 L, a shower ending early in the last interval);
- anything further out is dropped.

The bath then reads 160 L / 30 min from 20:10 (the kept 8 L interval is partly lead-in). The
2026-12-02 showers still read 70 L / 15 min, and the 30.11 slow shower 56 L. Cases in
`tests/water/cases.py` straddle the 15 % line (1.4 and 1.6 L/min against a 10 L/min peak).

**The kept interval each side is one meter reading wide, so its width depends on the cadence:**
about 110 s by day, 7.7 min in the evening. In the evening it can therefore hold a whole hand-wash
or sink draw next to the shower. It is bounded: a kept side interval runs below 15 % of the peak
(at or above it, it would be core), so it holds at most 0.15 x the session's fastest pace x one
reading's width. When a 10 L/min fill is the fastest, that is about 12 L over 7.7 min (1.5 L/min);
the 2026-12-03 bath's kept 8 L interval is that case. A faster burst in the same session raises it. Accepted: narrowing it
would cut the start of a slow shower whose first reading is its only sign (30.11).

**Shapes pinned after the PR #95 review** (cases in `tests/water/cases.py`, with the numbers).
A shower beside a bath fill keeps all of the shower: 4 L per 110 s is 2.2 L/min, 21 % of a
10.4 L/min fill, and the 25 % mutation turns it red. An evening shower at 20 % of its fill's pace
catches the same drift at the evening cadence. The 15 % line itself is straddled by the 1.4 and
1.6 L/min cases against a 10 L/min peak (above). A 6 L spike in 10 s sets the peak, and the 10 L after it
survives as the kept side (16 L of 16). A duplicate timestamp is rate 0, not a division error. A
step back inside a session stays in. A session with no core (every interval a trickle) is reported
whole, as before: nothing disappears.

The dropped litres are not reported anywhere. They stay in the meter's daily and monthly
totals, which are counted separately. A run with only trickles is reported as it is (all of it,
classified as usual), so a session never disappears. The
humidity baseline is still read when the run starts, which is before the shower, and that is the
right side of it. The end rule (16 min still) is unchanged.

### Two showers back to back: not separable from what is measured

On 2026-12-02 the second shower started about when the first ended. The meter read +40 L (20:17→
20:24), +13 L (→20:32), +17 L (→20:39). The shower room's humidity sat at 99.99 % from 20:25,
because the sensor saturates. There was no quiet reading between them and no humidity dip. With a
7.7-min reading interval and cumulative counts, a pause shorter than one interval is invisible. The
flow rate per interval differs between people (5.5 vs ~2 L/min tonight), but it also differs within
one shower, and a 2-point series is no evidence.

Nothing here invents a split. A session of two showers is recorded as one shower with both
showers' litres. What would make it separable is a **door contact** on the shower room. A door
opening in a session whose humidity is above 90 % is a changeover. Its timestamp would split the
readings, and each part would be classified with the shared humidity rise. That needs hardware,
and is noted for the operator.

## Tests

- `tests/humidity/cases.py`: each macro with literal inputs, and each threshold straddled from
  both sides (trend ±0.4, need 40/60/75, the 50 % target crossing the outdoor AH, the 2/15 clamp,
  effect sign). `run.py` evaluates them against the deployed macros; `mutate.py` reintroduces bugs.
- `tests/climate/cases.py`: the helpers, through the harness, with every state read substituted.
  This catches a helper that reads the wrong room or forgets the mould figure.
- `tests/water/cases.py`: `water_session_span` with tonight's readings and 2026-11-30's.

## Follow-ups

- Calibrate `τ` per room from the window detector's logged airings, and update the geometry
  constants. `τ` is not constant during an airing. The room cools, `ΔT` shrinks and the flow falls,
  so a long airing runs slower than computed. The logged airings measure an effective `τ`
  including that effect.
- A door contact on the shower room, to split back-to-back showers.

## Review 2026-12-02 (companion, design stage)

AMBER, physics confirmed (AH, the single-sided formula, `τ`, the logarithm, the effect's sign,
the trickle rule at both cadences, the not-separable argument). Taken:

- #1 trend threshold fixed at 0.4: one RH flip above 23 °C read as a trend. Now
  temperature-scaled; cases at 21 °C and 24 °C.
- #2 room below 50 % with a wet wall: did not arise once the wall target (AH × 70 / mould) went in
  (the reviewer saw the draft before it). A case pins it.
- #3 effect rounded, minutes not: both use the rounded effect now; cases at −0.27 and −0.62.
- #5 "airing will not dry it further" for a room that wants moisture: rewritten.
- #4, #6 (short answers in frost, `τ` drifting during an airing): written down above.
- #7 erratum: the living room is −12.
- #9 nit (the lead-in litres): said explicitly.
