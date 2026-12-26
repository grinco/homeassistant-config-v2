# Automatic per-room climate control — design

Status: **implemented and live** (2026-09-24). Version 5.10.
Written retrospectively after a v1 model that shipped and had to be replaced the same evening,
then revised through four adversarial reviews. v4 is a deliberate simplification of the control
model requested by the operator, and it closes the round-4 findings at the same time.
Instance: HA 2026.9.3 Supervised, Home.

> **Naming note.** The two children's rooms appear throughout this document and in the exported
> configs as **Kids room 1** and **Kids room 2** (`kid1_*`, `kid2_*`). The live instance uses the
> children's actual names. The substitution exists so this repository does not publish
> identifying information about minors, and it must be re-applied to any future export — see
> `automations/README.md`.

**Revision history**
| v | What changed | Why |
|---|---|---|
| v1 | One setpoint per mode ± symmetric deadband; forecast-high season guard | Shipped and failed — see §7 |
| v2 | Two thresholds per room, dead zone, outdoor lockouts, forecast removed | Fixed the cooling-to-19 incident |
| v3 | Exit hysteresis, unconditional frost override, away branch respects lockouts, persisted away stamp, sensor-bias correction in *all* branches, availability guards, mode-before-setpoint sequencing, per-room circuit breaker | Closed nine round-1 findings — see §9 |
| v3.1 | **Safety band made universal and unconditional**; breaker re-arms hourly | Round 2 found that v3's away-respects-lockouts change and its breaker both had holes — see §10 |
| v3.2 | **Manual changes at the wall win**; gas boiler recognised as a low baseline | Operator requirements — see §11 |
| v3.3 | Safety band outranks the manual hold; boiler flag no longer suppresses it; human-vs-fault detection rebuilt on the failure counter; hold now notifies | Round 3 found both v3.2 additions had safety holes — see §14 |
| v3.4 | **Per-room boiler flags deleted entirely** (5 helpers, dashboard section, automation references) | Operator: "the boiler settings per room are redundant… they complicate the setup and the dashboard" |
| v4 | **Heat/cool becomes a global HOUSE decision from the outdoor temperature; each room gets a day target and a night target instead of two thresholds; new per-room air-filter mode; human detection rebuilt on a real command timestamp; setpoints rounded and clamped to the unit's range; `climate_safety_always` becomes a true master hatch** | Operator simplification request, plus round-4 findings R4-1 through R4-7 — see §15 and §16 |
| v5.1 | **One resolved template sensor per room owns all sensor selection, bias and gating; the control loop, the graphs and the floor/household averages all read it. Tado TRVs become the bedrooms' preferred source, distrusted while the radiator is hot. Numeric-helper bounds and sensor-blackout alerting added.** | Tado valves installed; round-7 findings R7-3/5/6/9 — see §20 |
| v5.2 | **Blackout alert suppressed during the post-boot window; plausibility checks on the two calibration offsets** | Round-8 findings R8-1 and R8-4 — see §22 |
| **v5.3** | **Exit-only hysteresis on the house-mode boundary; the blackout grace keyed to the sensor instead of the uptime stamp; an implausible offset now distrusts its source; family view shows the newer safety symptoms. Fixes a LIVE bug where the automation read its own successful command as a person at the wall** | Operator report plus round-9 findings — see §23 and §24 |
| **v5.4** | **Offset distrust made symmetric (an implausible AC offset no longer poisons the fallback it falls back to); blackout grace re-keyed to a per-room persistent stamp that survives a restart and ignores sensor flapping; `human_moved` renamed `external_moved` and its notification stopped claiming the operator did it** | Round-10 findings R10-7, R10-6, R10-1 — see §26 |
| **v5.5** | **An implausible calibration offset is now REPLACED BY THE MEASURED DEFAULT instead of discarding the source — v5.4 cost a room its safety floor to avoid a wrong number; the boot grace is restored alongside the per-room blackout clock; a unit that keeps changing itself is escalated as possibly faulty** | Round-11 findings F11-1, F11-3, F11-4 — see §27 |
| **v5.6** | **The AC offset is no longer plausibility-checked at all — its helper range IS the envelope, and the extra check could only reject a *correct* large offset and fail cold; a calibration override now reaches the phone; the recurrence notice stopped naming a cause it cannot know and got its own notification id** | Round-12 findings F-1.1, F-1.5, F-4.2/3/4 — see §28 |
| **v5.7** | **A unit that goes to `off` for a reason we cannot identify is a stand-down, not a wall override** — quiet hold, no push, no breaker, and we do not re-command against the unit's own timer. A change to any other mode is still treated as a genuine outside override | The operator enabled the ACs' presence-based power saving — see §30 |
| **v5.8** | **Safety dispatch hoisted above the back-offs.** A freezing room that was stood down or overridden resolved to `heat` and then never sent the command, for up to 20 minutes | Round-14 F14-5 — see §31 |
| **v5.9** | **A hold now records WHY it exists** — `external` or `standdown` — and the label is cleared when the hold ends. The hold mechanism is untouched | Round-14 F14-2, round-15 A3; the decide/act split record was retired, its outcome is in §12 |
| **v5.10** | **Room hysteresis moved from an overshoot band ABOVE the target to a re-entry deadband BELOW it**, in both directions, and split onto its own helper | The exit could not be reached by the unit's own action, so a room sat in `heat` all day — see §32 |
| **v5.11** | **The house reads a resolved outdoor sensor** — a terrace thermometer first, the forecast integration's temperature second — instead of naming the forecast directly | A sensor went up on the terrace — see §33 |

---

## 1. Problem

Five Samsung split units, one per room, each a competent thermostat on its own but with no
coordination, no schedule, and no relationship to outdoor conditions. Every adjustment was
manual, at the unit or in the app.

The operator asked for, in their words:

> per-room target temperature maintained automatically … based on the outdoor and indoor
> temperatures, as well as season and forecast … a day/night setting, for more comfortable
> sleep … when the alarm is armed_away turn off the automations maintaining the apartment at
> 18C in winter to prevent cats freezing and pipes bursting and below 30 in summer

and a hard constraint:

> if any of the ACs are running or must start — they must be in silent + windfree mode

They had explicitly **rejected** manually-triggered routines ("I don't like routines that need
to be triggered manually"). Some rooms **do** have occupancy sensors, and they were left out of
the control loop deliberately, not for want of hardware. The original reasoning for that
decision is not recorded here yet — **operator to supply it**. Until it is, the control loop
decides from temperature, time, and alarm state.

### Non-goals

- Presence-based control from the room occupancy sensors. Deliberately excluded (see the
  correction at §30); the reason is to be recorded.
- Replacing the units' own PID loop. We choose a setpoint and a mode; the unit does the rest.
- Humidity, air quality or ventilation control.
- Scheduling around electricity price. The spot-price integration is installed but exposes no
  entities, so there is nothing to optimise against yet.

---

## 2. Constraints discovered from the hardware

Read from the live entities before designing anything — each of these changed the design.

| Finding | Consequence |
|---|---|
| `hvac_modes` includes **`heat`** | The units are heat pumps. Winter heating is in scope, so the system is not cooling-only. |
| `preset_modes` = `none, sleep, quiet, boost, motion_indirect, wind_free, wind_free_sleep` | `preset_mode` is a **single exclusive value**. "Silent + windfree" cannot be two settings; it is `wind_free` by day and `wind_free_sleep` at night, the latter already being the quiet+windfree combination. |
| `min_temp` 16, `max_temp` 30, `target_temp_step` 1 | Room-target helpers are bounded 16–30 with a step of **1**, matching the hardware. v3 used 0.5 "for UI feel, the unit rounds" — it does not round, it refuses, and the refusal is silent. See §3, Setpoint clamping. |
| AC `current_temperature` reads **~2 °C high** vs an independent meter in the same room, same moment (25.0 vs 23.1) | It is return-air temperature from a unit mounted high on the wall. Controlling on it would overcool in summer and underheat in winter by that error. **A dedicated room sensor must be preferred where one exists.** |
| `alarm_control_panel.home` `supported_features: 11` = arm_home + arm_away + **arm_night** | The alarm can supply the day/night signal, reusing a ritual the household already performs. |
| The integration is cloud-backed (SmartThings) | Every service call is a WAN round trip. Actuation must be idempotent and rare. |

### `set_preset_mode` TURNS AN OFF UNIT ON — verified 2026-09-19

Calling `climate.set_preset_mode` on a unit whose state is `off` does not merely stage a preset
for later. **It turns the unit on, in `cool`.** Observed directly on the Office AC: the unit was
`off`, a single `set_preset_mode(wind_free)` call returned `verified_state: "cool"`, and the unit
was running until it was explicitly commanded `off` again.

This is the single most dangerous service call in this integration, because it looks inert. Two
rules follow, and both are now load-bearing:

- **Never send a preset to a unit that is not already in an active mode.** The preset step is
  gated on `mode_ok and needs_temp`, so it only ever runs when the unit is confirmed to be in
  `heat` or `cool`. That gate was written to avoid a swallowed command; it turns out to be
  preventing an unwanted *start*.
- **"Start the unit in wind_free" cannot be implemented by sending the preset first, or by
  sending it alongside the mode.** The obvious implementation — set the preset so the unit comes
  up already in wind-free — is exactly the call that starts it in `cool`, which in heating season
  is the v1 incident again by a different route. Any future attempt at this must be tested
  against an `off` unit before it goes anywhere near the loop.

The cost today is that a unit the automation starts runs in its previous preset for one tick
(up to 10 minutes) before wind-free is applied on the following tick, once the mode is confirmed.

### Sensor assignment

| Room | Control sensor | Quality |
|---|---|---|
| Living Room | `sensor.meter_pro_co2_b5be_temperature` | SwitchBot Meter Pro CO2 over **BLE** — good |
| Office (was Guest Room) | `sensor.meter_pro_co2_5fe9_temperature` | SwitchBot Meter Pro CO2 over **BLE** — good |
| Bedroom | `sensor.master_bedroom_bedroom_ac_temperature` | **AC internal — known ~2 °C high** |
| Kids room 1 | `sensor.indoor_outdoor_meter_228b_temperature` | SwitchBot Meter Pro over **BLE**, far corner — good |
| Kids room 2 | `sensor.kid2_room_ac_temperature` | AC internal (room unused) |

Each room reads ONE resolved template sensor, `r.resolved` (`sensor.climate_temp_<room>`), which
owns source priority and per-source corrections. (The per-room `sensor` and `fallback` keys that
predate it were deleted on 2026-10-22; nothing had read them since v5.1.)

`-999` is a sentinel meaning *no usable reading*, which resolves to mode `skip` — the room is
left alone rather than actuated on a default.

#### Two transports to one instrument — BLE first, Matter second (v5.10, 2026-09-21)

*Superseded 2026-10-22: the Matter bridge was decommissioned (§ "v6.1 — the Matter bridge decommissioned").*

The living room and the office each hold a **SwitchBot Meter Pro CO2**, and that one physical
instrument reaches HA over **two independent transports**: directly over **BLE** through the
Bluetooth proxy, and over the **SwitchBot Hub Mini's Matter bridge**. They are not two sensors —
they are two paths to the same thermometer, and they disagree only by staleness.

The operator asked whether the Matter bridge still earns its place now that BLE carries the same
data. Measured before the change: living room **7.4 min** since the BLE update against **17.6 min**
over Matter; office **4.8** against **9.1**. BLE is consistently the fresher path, it is already
the source the CO2 sensors read, and Matter carries no CO2 at all. So BLE becomes the primary.

**Matter is demoted, not removed.** The resolved sensors now run a three-tier chain:

```jinja
{% set b = states('<ble>')    | float(-999) %}   {# 1. BLE — freshest #}
{% set m = states('<matter>') | float(-999) %}   {# 2. Matter bridge — same instrument, other transport #}
{% set f = states('<ac probe>') | float(-999) %} {# 3. AC internal probe + calibration offset #}
{% if b > -900 %}{{ b | round(2) }}
{% elif m > -900 %}{{ m | round(2) }}
{% elif f > -900 %}{{ (f + ac) | round(2) }}{% endif %}
```

The reasoning for keeping the middle tier is the **cost of the tier below it**. Drop Matter and a
BLE-proxy or Bluetooth-stack failure takes the room straight down to its AC probe — which needs the
global calibration offset, reports in whole degrees, and sits in the air the unit itself is blowing.
That is the A11 problem, and it is a materially worse reading than the *same meter arriving ten
minutes late over another radio*. A second transport to the same instrument is the cheapest
redundancy in the system; the only thing it costs is one `elif`.

**Why the tier order is tested rather than asserted.** Three tiers where the top two report the
same number is a chain that can silently collapse to two and still look correct in every
observation. `tests/climate/cases.py` therefore gives **every tier a different value**, so the
expected output names exactly one of them, and `mutate.py` carries two mutations — *"the Matter
bridge outranks BLE again"* and *"the Matter tier is dropped, not demoted"* — each caught by
exactly one case.

**Known stale, deliberately not fixed in this change:** the `sensor` and `fallback` keys in the
automation's room dicts still name the Matter entities. Nothing reads them — resolution moved into
the template sensors in v5.1 and a grep of the live automation finds **zero** references to either
key. They are dead documentation embedded in live config, which is the [two implementations drift]
class over again, so they should be *deleted* rather than re-pointed. That deletion is folded into
the next automation write instead of reloading a heating automation to correct a comment.

#### A real instrument in Kids room 1 (v5.11, 2026-09-21)

*Tier 2 (Matter) removed 2026-10-22 (§ "v6.1 — the Matter bridge decommissioned").*

The 3 °C swing measured in this room on 2026-09-21 was never a control problem. The operator
diagnosed the geometry: the AC is mounted **directly above the radiator**, and the slatted
ceiling directs its discharge air straight onto the TRV's thermometer. The valve was reporting
*the unit's own output*, so the loop was chasing a number the loop itself was producing —
which is why the room overshot to 24.9 against a 22 °C target and then undershot to 21.8.

The promised far-corner sensor is now in place: a SwitchBot Meter Pro (Indoor/Outdoor), the
same model as the living room and office, reachable over **both** BLE and the Hub Mini's
Matter bridge. The room's chain is now four tiers:

| # | Source | Correction |
|---|---|---|
| 1 | the meter over **BLE** | **none** |
| 2 | the same meter over **Matter** | **none** |
| 3 | the TRV, only while live **and** the radiator is cold | `+ trv_offset` |
| 4 | the AC internal probe | `+ ac_offset` |

**The meter takes no calibration offset, and that is the load-bearing part.** The offsets
exist to correct instruments sitting in the wrong air — a valve on a radiator, a probe inside
the unit. Applying one to a correctly-placed thermometer would inject precisely the error the
offset was invented to remove. Two mutations guard it: *"the room meter gets the AC offset
applied to it"* and *"the TRV outranks the room meter again"*.

**The TRV keeps tier 3 rather than being dropped**, because it is the only *independent*
instrument left once both meter transports are gone — tiers 1 and 2 are one thermometer. Its
hot-radiator gate still applies at tier 3; a third mutation checks that demoting it did not
quietly drop the gate along the way.

**A11 (per-room calibration) finally becomes measurable — but not yet measured.** A trusted
reference in the room means this room's AC probe can, for the first time, be calibrated against
something rather than assumed. **No number is recorded here yet**, deliberately: every reading
taken so far was taken while the meter was still equilibrating, and they moved a long way while
it did — 23.0 at 18:08, 21.8 at 18:22. A calibration derived from either would have been wrong
by more than the error it was meant to correct.

The shape of the answer is already visible and is unwelcome: the probe reports **22 °C raw**
in whole degrees, and the global `ac_offset` of −2 resolves that to **20.0**. Whatever the meter
settles at, the tier-4 fallback for this room is likely to be **1.5–3 °C low**, where the offset
exists on the assumption that probes read *high*. The measurement to take, once the meter has
been undisturbed for an hour or more: `meter − probe_raw`, per room, at a moment when the AC has
been off long enough not to be blowing on anything. That is the A11 work item, and it now has a
method instead of an argument.

**Acclimatisation, and the guard deliberately NOT added.** The meter was carried into the room
at 17:35 and spiked to **31.0 °C** from being handled, then fell steeply — 23.7 at 18:01, 23.0
at 18:08 — converging on the TRV's 22.37. A tempting guard would reject a meter reading that
disagrees with the other sources by more than some margin. **That guard must not be written.**
The TRV is the source we already know to be wrong in this room; a disagreement test would
reject the *correct* reading and keep the bad one, which is [[guard-both-directions]] and the
v5.5 mistake exactly. The transient is bounded, self-correcting within the hour, and fails in
the suppress-heating direction against a target well below the room, so it is ridden out rather
than guarded.

#### "3 AC running" with every AC off — the header card counted the radiator valves

Reported 2026-09-21: the Home view's header said **3 AC running** while all five air
conditioners were off. It was counting the **Tado TRVs**.

```jinja
{# was #}  states.climate | rejectattr('state','eq','off') | list | count
{# now #}  states.climate | rejectattr('state','eq','off')
             | map(attribute='entity_id') | select('search','_ac$') | list | count
```

There are **eight** `climate.*` entities in this house: five ACs and three radiator valves.
The valves sit in `auto` permanently — that is their resting state, not an active one — so
"not off" counted exactly the three of them, forever, and the number was wrong in both
directions at once: three phantom ACs, and a genuinely running AC would have been buried in
the same total.

**The fix matches positively rather than negatively.** `_ac$` counts things that *are* air
conditioners, instead of counting everything that is not a known valve. A negative filter
fails the wrong way: the next `climate.*` entity added to the house — another TRV, a
thermostat, a water heater — would silently become an air conditioner on the front page. The
same card already does this correctly one line above, where it excludes light *groups* from
the light count.

**The class, again.** This is the third instance of a dashboard asserting something about the
system that the system itself does not assert: the card had its own idea of what an air
conditioner is, and the automation's room list — which names each room's `climate` entity
explicitly and has never once confused a valve for a unit — was right there. The rule stands:
*a card should read what the automation decided, not re-derive it.* Where no such value
exists, the card's own derivation has to be as narrow as the automation's would be.

**Bias correction (v3).** The three AC-internal rooms are flagged `biased: true` and have
`input_number.climate_ac_sensor_offset` (default −2.0 °C) applied **before every comparison,
including the safety band**. v2 applied no correction, which meant the Bedroom reading 18 °C —
the away/frost trigger — was a *true* ~16 °C room. The 18 °C floor the operator specified for
the cats was therefore really a 16 °C floor in exactly the room they sleep in. The offset is a
calibration constant, not a comfort setting, which is why it is one global helper rather than
five.

---

> **Note on §2's resolution expression.** From v5.1 the sensor resolution no longer happens in the
> automation at all — it lives in `sensor.climate_temp_<room>`, a template sensor. Any resolution
> template shown above §3 is the **pre-v5 form**, kept as history. The current behaviour is
> described in §21 and the live implementation is the template entity itself.

## 3. Control model

### The house decides heat or cool; the room decides how warm

v2 and v3 gave every room *two* numbers — a heat-below and a cool-above with a dead zone
between them. That worked, but it asked the operator to express one idea (how warm do I want
this room) as two numbers, and it let five rooms disagree about what season it was.

v4 splits the decision along its natural seam:

```
        HOUSE  (one decision, from the outdoor temperature)

          outdoor unreadable                ──►  SHOULDER   (tested first)
          heat below ≥ cool above           ──►  SHOULDER   (tested second)

          then, from the season we were in last (v5.3, exit-only hysteresis):

            was HEATING    hold heat until  outdoor > heat below + hysteresis
            was COOLING    hold cool until  outdoor < cool above − hysteresis
            no memory      outdoor ≤ heat below ──► HEATING
                           outdoor ≥ cool above ──► COOLING
                           between the two      ──► SHOULDER, nothing runs


        ROOM   (one number, the one you actually want)

          day target   22°          night target  20°
```

The house is **never in both modes at once**, so a single target per room is now safe: there is
no second threshold for it to collide with. The 3-degree shoulder band between the two global
numbers is what stops the house flipping mode on a mild day — it is the seasonal equivalent of
the per-room dead zone it replaces.

Two properties worth stating explicitly:

- **The mode is a property of the weather, not of a room.** Cooling a room to its target when
  it is 13 °C outside is the v1 bug (§7). Making the season a single global fact makes that
  class of bug unrepresentable rather than merely guarded against.
- **If the outdoor sensor is unusable the house falls to SHOULDER**, not to a guessed season.
  v3 defaulted the reading to 15 °C, which would have put the whole house into heating on a
  fabricated number. The safety band does not read the outdoor sensor and still runs.
  Since v5.11 "the outdoor sensor" is `sensor.climate_temp_outdoor`, which is only unusable when
  the terrace sensor **and** the forecast are both down (§33).

### Night

**v5.12 (2026-10-11, operator): night IS the alarm's night mode** — `alarm_control_panel.home`
in `armed_night`, nothing else. `schedule.climate_night` (22:00–06:00) no longer decides; it only
MOVES the alarm at its edges (automation *House — night mode*: on → Night from Home or Disarmed,
off → Home from Night; Away and Triggered are left alone). Before this, night was "schedule OR
armed_night", so a manual switch to day was overruled by the schedule — the opposite of the control
the operator asked for. Alarmo here has no sensors, codes or sirens: arming it is a mode switch.
The same alarm state drives the lights (`binary_sensor.lighting_night`) and Adaptive Lighting's
sleep mode, so the whole house agrees on one night. Tests: *night is the alarm's night mode*,
*the schedule alone no longer makes it night*, and the *House* cases. While the alarm ITSELF is unavailable or unknown (an Alarmo reload, a restart), and only then,
the schedule stands in — otherwise a reload at night computed DAY targets (review 2026-10-11, F12);
the climate loop, the lights and Adaptive Lighting share that one expression. *Audit 2026-10-20:*
it is one expression in four copies (climate, radiators, Adaptive Lighting, `Lighting night`),
deliberately: the automations trigger on the alarm changing, and a template helper re-renders on
that same state change, so a run that read the helper could still see the old night. The
hazard copies bring is drift, and that is now tested: every copy runs the same truth table, and
`tests/climate/wiring.py` fails on a live definition missing from `harness.NIGHT_CONSUMERS` (the
radiators' copy had no case until then). Dashboard cards have no trigger race, so they read
`binary_sensor.lighting_night` (lint C22). By design and
recorded: a restart does not re-sync the alarm to the schedule, a missed edge stays missed, and
coming back from Away in the small hours gives day mode until the operator sets Night — all of
them "manual wins until the next edge", which is what the operator asked for. Away is unchanged:
armed_away held 30 min stops comfort entirely; only frost and the away band (pets) act.

Earlier: night was the `schedule.climate_night` helper, or the alarm armed night. v3 expressed night as a *setback*, a shift applied to both thresholds. v4
expresses it as what it is: a second target. Cooler at night for sleep, warmer by day, both set
directly.

The operator goes out with the dog inside that window, so night must not be inferred from
presence, and it is not: it is a schedule.

> **Measured consequence of hysteresis, 2026-09-21.** With hysteresis raised to 2.0, lowering a
> room's target does not stop a unit that is already heating until the room reaches
> `target + hysteresis`. Observed: the target was lowered from 22 to 20 while the room was
> mid-heat; the unit ran on and stopped at 22, sixteen minutes later. A room in steady state
> therefore settles roughly `hysteresis / 2` above its target. At 1.0 that was half a degree and
> nobody noticed; at 2.0 it is a degree, and a target change takes visibly longer to bite. This
> is the cost of the R8-2 mitigation and it is the trade round 16 is being asked to weigh.

### Air filter

Per room, optional, default off. When the house has a season but the room has no thermal work
to do, air filter still starts the unit **in the house mode at the room's target** — heat at 22
in a room already at 24. The unit will not do much thermally; the point is that the fan and the
filter run. In shoulder season there is no house mode to borrow, so it runs `fan_only`, the one
mode that guarantees airflow with no thermal intent.

It sits *below* the room's Maintain toggle in precedence: a room that is off stays off, and it
never overrides away or the safety band.

**The unit's own thermostat decides when it heats and when it idles, and that is deliberate.**
Air filter mode puts the unit into the season's mode at the room's target; whether the fan then
runs is left to the unit. Measured on 2026-09-21 with the filter on in the office: the unit
cycled between 1 W and 20–90 W, heated the room from 22.9 to 24.6 °C, and then sat at 1 W for
half an hour once its own probe was satisfied. So filtering is **duty-cycled by a thermostat
that does not know filtering is the point**, and airflow is not continuous.

Running `fan_only` whenever filtering is the only job would guarantee continuous airflow, and
that was proposed. The operator declined:

> "I'd leave it to the unit's internal thermostat the decision when to heat and when to run on
> idle."

So the coupling stands. **A reviewer will otherwise flag it**, because "the air filter does not
reliably move air" reads like a defect and the design's own prose once claimed "the point is
that the fan and the filter run", which is not what the hardware does. It has been measured,
raised, and declined. Note the second-order effect: the unit's internal probe and this system's
resolved temperature disagree by the AC-offset amount, so the unit keeps heating past our target
until *its* probe is satisfied — which is why the office reached 24.6 against a target of 22.

**It is also below the comfort master, and that is the operator's explicit ruling, not an
oversight.** `not comfort` short-circuits above the house branch, so switching
`climate_auto` off stops the air filter as well as the heating. On 2026-09-21 a family member
switched the master off while two rooms had the filter on; nothing moved, and nothing on the
dashboard said why. Asked whether filtering — an air-quality function — should survive a
*comfort* switch, the operator was unambiguous:

> "I expect that the automation being off is a master switch — including the filter mode."

So the coupling stands by design. **A reviewer will otherwise flag it**, because "air quality
is not comfort" is a reasonable-sounding argument; it has been made and it has been declined.
What *was* wrong was the silence: the family view now names the rooms whose filter is on and
inert while the master is off, so the switch explains its own scope rather than the household
having to remember it.

> Open question for the operator: whether these units actually move air in `heat` while sitting
> above setpoint is a property of the unit's idle-fan behaviour, not of this automation. If the
> filtering turns out not to happen, the fix is to use `fan_only` for the in-season no-work case
> too, which is a one-line change to the `mode` template.

### Mode resolution

Branch order is load-bearing; the first match wins.

```
if temp is unusable                    -> skip     (issue nothing at all)
elif safety_on and temp < frost        -> HEAT to frost        # unconditional
elif safety_on and temp < away_min     -> HEAT to away_min     # unconditional
elif safety_on and temp > away_max     -> COOL to away_max     # unconditional
elif manual hold is live               -> MANUAL   (issue nothing at all)
elif not comfort                       -> off
elif away OR room disabled             -> off
elif house == heat                     -> HEAT to target  if temp < target
                                                          or (already heating and temp < target + hyst)
                                                          or air filter on
                                          else off
elif house == cool                     -> COOL to target  if temp > target
                                                          or (already cooling and temp > target - hyst)
                                                          or air filter on
                                          else off
else  (shoulder)                       -> FAN_ONLY if air filter on else off
```

`target` is the night target while night is in effect, the day target otherwise.

Precedence is **frost > away floor > away ceiling > manual hold > comfort**. Round 3 (M7)
established that a manual hold must not be able to leave a room at 8 °C for two hours, so safety
outranks it. Round 4 (R4-4) then pointed out the mirror harm: a person airing a room in winter
would be fought every ten minutes, indefinitely, with no way out. v4 gives that two answers,
both in §16.

### Hysteresis

Exit-only, and it applies to the single target: a room enters heating below the target and
leaves it at target + hysteresis. A room sitting exactly on its target therefore does not flap.
The same logic mirrored for cooling.

### Presets are per-mode (2026-09-23)

Operator request: *"make sure that the ac will start in quiet preset at night when heating, and
windfree at any time when cooling."*

Cooling already asked for wind-free at every hour — `wind_free` by day, `wind_free_sleep` at
night — so that half was a confirmation. The heating half is new.

```
want_preset := cool                 -> wind_free_sleep if night else wind_free
               heat AND night       -> quiet
               anything else        -> now_preset          (i.e. no opinion)
```

**Expressing "no opinion" as `now_preset` is what makes silence free.** `will_set_preset`
compares want against now, so *no opinion* and *already correct* are the same condition and
neither issues a command. Without that, a "none" default would fight whatever the unit was set
to, every ten minutes.

**The decision had to move into the room loop.** It used to be a house-level variable depending
only on `night`. A preset that depends on the mode cannot be decided before the mode is, and
`mode` and `now_preset` are per-room.

**The safety interlock generalised rather than widened.** It was
`{{ will_set_preset and is_state(r.climate, 'cool') }}`; it is now
`is_state(r.climate, mode)`. The hazard it guards is unchanged and still the reason it exists:
`set_preset_mode` on a unit that is **OFF turns it ON, in COOL** (verified 2026-09-19). Sending a
preset only to a unit already sitting in the mode we believe it is in preserves that protection
for heat exactly as it did for cool.

**Measured on the office unit, 2026-09-23, with the operator watching it.** Three things, none of
them reasoned about:

1. **`set_preset_mode` on a HEATING unit does not flip it to cool.** The state stayed `heat`, the
   preset became `quiet`, and `last_changed` did not move — only the attribute changed. The
   OFF-turns-on-in-COOL hazard really is specific to OFF, so one interlock
   (`is_state(r.climate, mode)`) covering both modes is sound rather than assumed.
2. **The preset does not survive a power cycle.** Switching the unit off reverted `preset_mode` to
   `none` and `fan_mode` to `auto`. It therefore has to be re-sent on *every* start, not once.
3. **Timing is the whole thing.** Sent ~30 s after the mode, the operator's words were *"unit
   started in heating mode with fan setting to auto, then the fan was set to quiet — this would
   have woken us up at night."* Sent ~2 s after: *"now it looks like it started in silent
   immediately."*

### The preset rides along with the start

Points 2 and 3 together broke the first design. The standalone preset step waits for `mode_ok`
*and* for `in_flight` to clear, so the earliest it can fire after a unit is switched on is **one
settle window — 240 s**. In a bedroom at night that is four minutes of full fan before it quiets,
which is precisely the opposite of "start in quiet".

So the preset now goes out **in the same run that turns the unit on**:

```
may_act -> set_hvac_mode
        -> if preset_with_start:
               wait for the unit to report the mode   (max 10 s)
               if it did: set_preset_mode
```

`preset_with_start := may_act and mode in ['cool','heat'] and want_preset != now_preset`.

**The wait is not politeness, it is the interlock.** Right after `set_hvac_mode` the unit has not
caught up — it reports about 1.5 s later — and sending a preset to a unit still reading `off`
turns it on in cool. `wait_template` rather than `wait_for_trigger` for two reasons: the entity is
a loop variable and a trigger's `entity_id` is not reliably templated, and `wait_template` is
documented to return immediately when already true, which is the harmless case. On timeout the
guard simply declines and the standalone step corrects it on the next tick — degrading to "no
preset this time, the room still heats" is the right failure.

The standalone step is now **the correction path only**: a unit already in the right mode whose
preset is wrong.

**Still not covered by any test:** the step *ordering* itself. `tests/climate/` is an expression
oracle with no step order, no restart and no triggers, and the standing rule forbids
`automation.trigger`. What is covered is the decision (`preset_with_start`, six cases, four
mutations) and the physical behaviour (measured above). The two meet only when a real turn-on
happens.

**Clearing the preset at daybreak is still deliberately not done.** It matters less than it looked:
a unit that switches off loses its preset anyway. It only applies to a unit that heats through the
night and keeps running into the day, which then stays on a quiet fan and warms more slowly. A
`heat AND NOT night -> none` branch is one line if that turns out to matter.

### Setpoint clamping

The units advertise `min_temp: 16`, `max_temp: 30`, `target_temp_step: 1`. Two consequences that
v3 got wrong and shipped:

- The frost branch commanded a setpoint of **7 °C**, which the hardware cannot accept.
- Room helpers had a 0.5 step, so **half-degree values** were also unacceptable.

In both cases the unit keeps its old setpoint and every later tick reads as divergence — a
permanent, silent fault that would eventually trip the breaker for a reason nobody could see.
v4 rounds every commanded setpoint to a whole degree and clamps it into the unit's own
advertised range, so frost commands `heat` at **16**. The frost *trigger* stays at 7: the
threshold at which we act and the setpoint we are able to send are different things.

### Actuation discipline

- **Mode first, setpoint second, and never in the same tick.** These units reject setpoint
  changes while off, so a setpoint sent alongside a mode change is swallowed and then reads as
  a fault. The setpoint step requires the mode to already match.
- **Preset last, cooling only, and outside the convergence test.** Wind-free is a
  **cooling-only** feature on these units: it is not offered in heat mode, most plausibly so the
  plastic diffuser mesh never sits behind hot coils. The automation therefore asserts
  `wind_free` / `wind_free_sleep` **only when the unit is confirmed to be in `cool`**, and in
  heat, dry and fan-only it leaves the preset exactly as it found it — that setting is not ours
  to own outside cooling.

  There is also nothing to clean up: **the units manage the transition themselves**, switching to
  a different preset on a heat start so the mesh opens (operator-confirmed, and observed live on
  the Living room unit moving `none` → `quiet` after a heat start). A guard here would have meant
  issuing a preset call — the most dangerous call in this integration, §2 — to defend against a
  state that cannot occur.

  The preset is also not part of `converged`: a unit that silently drops wind-free should not be
  isolated from temperature control over it.
- **Nothing at all is issued** for `skip` (no usable temperature) or `manual` (a person has the
  room). These are not "command off" — they are "do not touch".

## 4. Data model

68 helpers plus 11 template entities, split across two pages by how often they are touched. The **Climate** view carries
only the day-to-day controls: the master switch, the house-mode band, and per room its Maintain
toggle, Air filter toggle and Day/Night targets. Everything set once — the night window, the away
safety band, the safety master and frost/hysteresis, sensor calibration, the circuit breaker and
the manual-hold list — lives on a **subview** at `/lovelace/climate-advanced`, reached by one
button and absent from the tab bar.

The split deliberately leaves the *live state* behind on the main view: a single status line that
names any isolated room, any live manual hold, an inverted house band or a disabled safety master,
and otherwise renders one reassuring line. Moving the controls out of sight must not move the
symptoms out of sight with them.

The ones an operator is meant to tune are on the Climate view; `climate_ha_started`, `climate_cmd_<room>` and `climate_safety_alert_<room>` are **machine-written bookkeeping** and are deliberately NOT on it — hand-editing them would make the restart guard, the in-flight clock or the alert throttle classify on fiction. **No helper sets `initial:`** — that would
discard the restored value on every HA restart and silently reset the operator's settings.

| Group | Helpers | Default |
|---|---|---|
| Master | `input_boolean.climate_auto` | on |
| Safety master | `input_boolean.climate_safety_always` | on |
| Per room, enable | `input_boolean.climate_room_<room>` ×5 | on for Living room / Office |
| Per room, air filter | `input_boolean.climate_air_filter_<room>` ×5 | off |
| Per room, AC at night (v6.5) | `input_boolean.climate_ac_night_<room>` ×5 | off (a room without a radiator heats at night regardless) |
| Per room, day target | `input_number.climate_target_day_<room>` ×5 | 22 °C |
| Per room, night target | `input_number.climate_target_night_<room>` ×5 | 20 °C |
| House mode | `input_number.climate_heat_below_outdoor` | 17 °C |
| House mode | `input_number.climate_cool_above_outdoor` | 20 °C |
| Away band | `input_number.climate_away_min` / `_away_max` | 18 / 30 °C |
| Frost | `input_number.climate_frost_override` | 7 °C |
| Hysteresis | `input_number.climate_hysteresis` | 1 °C |
| Sensor bias (AC probe) | `input_number.climate_ac_sensor_offset` | −2 °C |
| Sensor bias (TRV) | `input_number.climate_trv_sensor_offset` | 0.0 °C, unmeasured |
| Breaker | `input_number.climate_breaker_threshold` | 3 ticks |
| Settle | `input_number.climate_command_settle` | 240 s |
| Manual hold | `input_number.climate_manual_hold_hours` | 2 h |
| Per room, failures | `counter.climate_fail_<room>` ×5, `restore: true` | 0 |
| Per room, manual until | `input_datetime.climate_manual_until_<room>` ×5 | past |
| Per room, last command | `input_datetime.climate_cmd_<room>` ×5 | 2000-01-01 |
| Away stamp | `input_datetime.climate_away_since` | — |
| Night | `alarm_control_panel.home` = `armed_night` (v5.12); `schedule.climate_night` 22:00–06:00 only moves it | — |
| HA start stamp | `input_datetime.climate_ha_started` | 2000-01-01 |
| Per room, safety alert stamp | `input_datetime.climate_safety_alert_<room>` ×5 | 2000-01-01 |

Room targets use a **step of 1 °C**, matching `target_temp_step` on the hardware. A half-degree
value is not a setpoint these units can hold, so offering one in the UI would be a lie.

`input_datetime.climate_ha_started` is written by a second, one-line automation
(`automation.climate_stamp_ha_start`) on the `homeassistant` `start` event. The loop needs it
because a climate entity's `last_changed` does **not** survive a restart — see §16, P1. It is
seeded to 2000-01-01 so that on a long-running instance the restart guard is inert, and it
becomes accurate the first time HA restarts.

**Since v5.5 it has TWO readers** (round 12, F-3.2): the restart guard inside `unit_moved`, and
the boot half of the blackout grace. Round 9 killed an earlier two-consumer arrangement because
the two needed *opposite* things from the stamp; these two do not — both tolerate a stale stamp
in the same direction, which is why the coupling is benign here. It is still a coupling: **when
R10-8 is closed, both readers must be updated**, or the grace silently breaks. Round 13 flagged
this prose as the only place that still described a single consumer.

`input_datetime.climate_cmd_<room>` is seeded to **2000-01-01**, not left at its creation
default. A freshly created `input_datetime` reports *today 00:00* and is never `none`, so "we
have never commanded this room" is otherwise indistinguishable from "we commanded it at
midnight" — which would make any mode change earlier the same day look like a person at the
wall, and would make the in-flight window briefly true just after midnight every night.

### The room list is an allow-list

The automation addresses exactly five `climate.*` entities, named literally in `actions[0]`. The
gas boiler and its thermostatic valve entities are configured entirely outside this automation
and must never be added. The boiler is the winter failsafe: it holds a low baseline (~18 °C) and
the AC lifts rooms to comfort on top. The two do not fight, because the TRV closes once the room
is above its own setpoint.

## 5. Implementation shape

One automation, `automation.climate_maintain_per_room_targets`, `mode: single`,
`max_exceeded: silent`.

**Triggers:** `time_pattern` every 10 minutes; state triggers on the master switch, the five
room toggles, the schedule and the alarm; and state triggers on all 16 numeric helpers so that
moving a dashboard slider applies immediately rather than at the next tick.

**Condition:** `input_boolean.climate_auto` is on.

**Actions:** compute globals → `repeat.for_each` over a literal list of five room dicts
(`climate`, `sensor`, `fallback`, `enable`, `heat`, `cool`) → per room, resolve temperature,
thresholds and mode → three guarded service calls.

One looped automation rather than five copies. This costs a templated `target.entity_id` and
template conditions, which the config API flags as best-practice warnings. The trade is
deliberate and recorded in the automation's `description`: five duplicated automations drift
apart the first time someone edits one.

### Circuit breaker (v3)

The integration is shared across all five units, so a single unit that stops obeying can keep a
failing command in flight every 10 minutes forever and risk rate-limiting the other four.

Failure is detected by **divergence, not by exception**: HA's service calls do not reliably
report whether a cloud device actually complied, so the breaker compares *commanded* against
*observed* on the following tick.

```
converged := unit's reported mode == the mode we want
may_act   := mode != skip AND unit reachable AND NOT converged
             AND NOT in_flight          ← our own command has had its settle window
             AND NOT external_moved     ← something outside the automation is driving it
             AND (fail_count < breaker_threshold OR this is the frost override)

on every command issued:      counter.increment
when fail_count+1 == threshold: notify once (persistent notification + phone)
on the first converged tick:   counter.reset, dismiss the notification
```

Properties:

- **Counting is independent of commanding** (v3.1). The counter advances on every divergent
  tick whether or not a command went out, so it measures the *age* of the divergence. It is
  cleared by the first tick where the unit reports the mode we asked for.
- **Throttle, not lockout** (v3.1). Past the threshold the room retries every 6th tick
  (~hourly) instead of never. v3 suppressed commanding entirely once tripped, which was a
  **liveness trap**: no command meant the unit could never converge, which meant the counter
  could never clear, which meant a slow-but-compliant unit was locked out permanently. Round 2
  caught this; the claim "recovery is automatic" was false as written.
- **The safety band bypasses the breaker entirely**, at full rate. Giving up on a room outside
  the operator's hard limits is the one failure that actually matters.
- **Recovery needs no manual reset**, though the counters are on the dashboard with
  `counter-actions` so one can be cleared by hand.
- **Notification fires exactly once** per trip, because the counter only resets on convergence, so
  counter stops advancing.
- Notification uses `notify.send_message` with `entity_id: notify.operator_phone`. The bare
  `notify.operator_phone` *service* does not exist — that name is an entity of the newer
  entity-based notify platform, and the config API's service-registry validation catches the
  mistake.

---

## 6. Verification method

The automation is gated on a master switch and was first handed over **off**. Every change is
proven by replicating the decision expression in `ha_eval_template` against live state and
printing the per-room verdict — **no actuation**.

**Never dry-run with `automation.trigger`.** It skips conditions by default, so it runs the
actions *and ignores the master switch* — actuating the hardware you were trying not to touch.

v2 was signed off on a single all-off sample, which the review correctly called out: it proved
the lockout and dead-zone paths and exercised none of the branches under attack. v3 is verified
across the whole matrix.

> **The table below is the v3 record and its verdicts are v3 verdicts.** It is kept because the
> reasoning behind each case is still the reasoning, but the setpoints in it (`20.5`, `25.0`,
> `HEAT→7`) belong to the two-threshold model and do not exist in v4: the day target is 22, the
> night target 20, frost clamps to 16 and the away floor is 18. **The v4 verification record is
> the 17-case table in §16**, plus the live pass above it. Round 5 (P7) was right that leaving
> this table unlabelled made the document appear to prove v4 with v3 evidence.

| Case | Input | Verdict |
|---|---|---|
| Heat entry | 20.4 °C, currently off | `HEAT→20.5` |
| Heat hold (hysteresis) | 20.6 °C, currently heating | `HEAT→20.5` — no longer flaps |
| Heat exit | 21.6 °C, currently heating | `off` |
| Cool entry | 25.1 °C, outdoor 28 | `COOL→25.0` |
| Cool hold | 24.9 °C, currently cooling | `COOL→25.0` |
| Cool exit | 23.9 °C, currently cooling | `off` |
| Away + cold outdoors | away, 31 °C, outdoor 12 | `off` — v2 gave `COOL→30` |
| Away + hot outdoors | away, 31 °C, outdoor 28 | `COOL→30` |
| Away + warm outdoors | away, 17 °C, outdoor 24 | `off` — v2 gave `HEAT→18` |
| Away + genuinely cold | away, 17 °C, outdoor −5 | `HEAT→18` |
| Master off, frost | comfort off, 5 °C | `HEAT→7` |
| Master off, mild | comfort off, 15 °C | `off` |
| Master off, overheat | comfort off, 31 °C, outdoor 28 | `COOL→30` |
| Disabled room, frost | disabled, 5 °C | `HEAT→7` |
| Disabled room, safety band | disabled, 15 °C, outdoor −5 | `HEAT→18` |
| Frost beats everything | comfort off + away + disabled, 3 °C, outdoor 25 | `HEAT→7` |
| Bedroom bias, comfort | raw 20.0 → corrected 18.0 | `HEAT→20.5` |
| Bedroom bias, safety | raw 19.9 → corrected 17.9, disabled | `HEAT→18` |
| Breaker, below threshold | fail_count 0–2, not converged | commands, increments; notifies at 2→3 |
| Breaker, tripped | fail_count ≥ 3, not converged | no command issued |
| Breaker, frost room | fail_count 9, below frost floor | commands anyway |
| **Manual — human at the wall** | converged (fc 0), unit turned off, we want heat | `human_moved` → hold stamped + notified |
| **Manual — human picks another mode** | converged (fc 0), unit set to `dry`, we want off | `human_moved` → hold stamped |
| **Manual — our own command in flight** | fc 1, unit still reports `cool`, we commanded `heat` | **not** human — keep trying |
| **Manual — still in flight** | fc 2, same | **not** human |
| **Manual — gave up** | fc ≥ breaker, unit will not move | treated as human/back-off either way |
| **Manual — hold live, comfort** | hold live, 21.0 °C | `MANUAL` — nothing issued |
| **Manual — hold live, below floor** | hold live, 17.0 °C | `HEAT→18.0` — safety outranks the hold |
| **Manual — hold live, frost** | hold live, 8.0 °C | `HEAT→18.0` (and `HEAT→7` below 7) |

Live confirmation after each deploy: both automations on, all five units `off`,
`sensor.ac_power_total` 12 W standby, 12–13 °C outdoors, all five failure counters at 0, no
manual holds, no persistent notifications, and no climate errors in the core log.

---

## 7. What v1 got wrong

v1 shipped with **one setpoint per mode** (day 22, night 19) and a symmetric deadband, plus a
"season guard" derived from the day's forecast high.

Enabled at 23:11 with **13.6 °C outdoors and a clear sky**, it set Living Room (23.7 °C) and
Office (23.4 °C) to **cool, target 19 °C**.

Four compounding errors:

1. **One number doing two jobs.** The night value of 19 was authored as a sleep *floor* — don't
   let the room fall below this — and read by the code as a cooling *target*. A single setpoint
   silently makes the heating target double as the cooling target. This is the root cause.
2. **No outdoor lockout.** Nothing in the logic knew that 13.6 °C air outside makes a compressor
   the wrong tool.
3. **The season guard keyed off the forecast daily high**, which is meaningless at 23:00. It saw
   ~20 °C, classified a "shoulder day", and permitted cooling on a cold night.
4. **The target was the setpoint**, so a room 1 °C outside the deadband was driven all the way
   across the dead zone rather than just back to the threshold.

The lesson, stated generally: *when a system can both add and remove a quantity, model the two
thresholds separately and treat the gap between them as a first-class "do nothing" region.* And
gate any actuator against the free alternative — ventilation, solar gain, thermal mass — before
running it.

---

## 8. Rejected alternatives

| Option | Why not |
|---|---|
| **Single setpoint + deadband** | Shipped as v1; failed as above. Conflates two independent decisions. |
| **Forecast-driven season guard** | Wrong signal for a cold night, and redundant once outdoor lockouts exist. Removing it also removed a dependency on `weather.get_forecasts` and one failure mode. The operator's underlying want — hot days cooled, cold nights warmed — is served better by current outdoor temperature plus separate thresholds. |
| **Per-room night thresholds** (20 helpers) | Doubles the helper count and the dashboard for a setback that is uniform in practice. |
| **`generic_thermostat` helper** | Designed to bang-bang a dumb switch. These units are already thermostats; wrapping them would fight their own control loop. |
| **Five separate automations** | No templated targets, no API warnings — but they drift apart under maintenance. |
| **Controlling from AC internal sensors throughout** | Measured ~2 °C high. Would bake the comfort error the project exists to fix. |
| **Presence-based control** | No sensors. Alarm state is the available proxy and the household already arms it. |

---

## 9. Review findings closed in v3

An adversarial review of the v2 document (`review-20260918-f974.md`) raised nine findings. Eight
were valid and are closed; one was disputed with evidence.

| # | Finding | Disposition |
|---|---|---|
| F1 | Dead zone has no hysteresis at its edges; writing the threshold as the target makes the unit hold exactly the boundary, so a room resting there hunts | **Fixed** — exit-only hysteresis, default 1.0 °C |
| F2 | Mode is recomputed on a 10-min tick and on helper changes, but **not** on the control sensors changing, so a real crossing waits up to 10 min | **Fixed** — state triggers on the two good meters. AC probes excluded: too noisy to trigger on |
| F3 | The away branch bypassed *both* lockouts, so it would cool a 31 °C room at 12 °C outdoors with nobody home to open a window | **Fixed** — only the frost override bypasses lockouts now |
| F4 | The "fails in the safe direction" claim covered only the dog-walk case; a restart during a genuine long absence re-arms the hold and runs comfort control in an empty house | **Fixed** — persisted `input_datetime` stamp; both failure directions now documented |
| F5 | The Bedroom's +2 °C bias propagates into the *safety* band, so the 18 °C cat floor was a true ~16 °C | **Fixed** — offset applied before every comparison |
| F6 | "The frost floor is alarm-gated for enabled rooms" | **Disputed.** Verified false: enabled room, alarm not armed, outdoor −5 °C, room 10 °C → `HEAT→18.5`. Enabled rooms are covered by the comfort heat threshold, which sits *above* the 18 °C floor. **Its secondary point was valid and is fixed**: everything hung off `climate_auto`, so switching it off silently removed every floor |
| F7 | No availability check before actuating; no isolation for a persistently failing unit | **Fixed** — guards skip `unavailable`/`unknown`; per-room circuit breaker added |
| F8 | Mode-then-setpoint race: these units reject `set_temperature` while off, so the setpoint is silently dropped | **Fixed** — setpoint and preset only issued once the unit is already in the commanded mode |
| F9 | `night_cool_setback` accepted a positive value, which would invert the intended night direction | **Fixed** — max clamped from +2 to 0 |

---

## 10. Round-2 review: what it found in v3

The v3 document was re-reviewed (`review-20260918-28a8.md`) with an explicit instruction not to
confirm its own fixes. It found that two v3 "fixes" had **moved** their finding rather than
closed it, and that the new circuit breaker introduced three problems of its own.

| # | Finding | Disposition |
|---|---|---|
| A3 | Making away respect the lockouts opens an empty-house overheat/overcool gap with no recourse — the lockout premise "open a window" assumes a human present | **Fixed in v3.1** — safety band made universal and unconditional |
| A8 | The F6 dispute was literally right about the *frost* floor but missed that an enabled room with heating locked out has no floor between 7 °C and 20.5 °C | **Fixed in v3.1** — same change; verified `enabled, 12 °C, outdoor 20 → HEAT→18` |
| A5 | Breaker liveness trap: once tripped no command is issued, so the unit can never converge, so the counter never clears — recovery was **not** automatic | **Fixed in v3.1** — counting decoupled from commanding, hourly re-arm |
| A1 | Hysteresis uses the unit's reported mode as state memory, so it silently assumes the unit reports within one tick; cloud latency can produce a HEAT→OFF→HEAT flap | **Open** — needs a per-room "commanded since" stamp |
| A2 | A human changing the mode at the wall is co-opted as hysteresis state, so the automation overrides them silently | **Open** — needs an explicit manual-override policy |
| A4 | A human wall change looks identical to a failing unit, so it can trip the breaker and send a false alert | **Open** — related to A2 |
| A6 | `converged` is defined on mode only, so a unit that accepts the mode but silently drops the setpoint (the F8 failure) never trips the breaker | **Open** |
| A7 | The safety bypass re-opens unbounded retry for a genuinely broken unit, and the one-shot notification then goes silent on an ongoing safety failure | **Open** — wants backoff plus escalating re-alert |
| A9 | Away-stamp lifecycle unspecified in the doc | **Doc gap only** — verified the stamping automation triggers `to: armed_away`, so it does re-stamp on every re-arm. Behaviour correct, documentation wasn't. |
| A10 | F2's "fixed" overstated coverage: sensor triggers exist only for the two metered rooms | **Accepted** — see limitations |
| A11 | One global −2 °C offset applied to three different units assumes uniform bias, measured on only one | **Accepted** — see limitations |

The lesson from A3 in particular: **a hard limit and an efficiency heuristic must not share a
code path.** v2 had the safety band bypassing the lockouts, round 1 said that was wrong, v3
subordinated safety to the lockouts, round 2 showed that was worse. The resolution is that they
are different *kinds* of rule — limits are absolute, lockouts are optimisations — and the design
now separates them structurally rather than ordering them.

---

## 11. Manual control, and the gas boiler (v3.2, corrected in v3.3, rebuilt in v4)

### Manual changes at the wall win

If someone walks to a unit and changes it, that person is standing in the room and this
automation is not. Their change wins for `climate_manual_hold_hours` (default 2 h), during
which the room gets **no mode, no setpoint, no preset** — only the safety band still acts, and
only on the terms in §16.

The hard part is telling a person apart from a unit that will not comply. Both present
identically: the unit reports something other than what we asked for.

**v3.3 used the failure counter as a "command in flight" clock** — `fail_count == 0` meant
converged so any divergence was external, `0 < fc < breaker` meant our command was still landing.
Round 4 (R4-2) showed this is not what the counter measures. It counts the **age of divergence**,
regardless of cause. It can read non-zero with nothing of ours pending, and zero with a command
genuinely in flight across a restart, because the counter has `restore: true` and the increment
that would have recorded the command can be lost. Worse, R4-1 showed the two mechanisms sharing
that counter were incompatible: at `fc >= breaker` the rule stamped a 2 h hold, the hold
suppressed all commanding including the hourly re-arm, the counter kept climbing, and on expiry
the same condition re-stamped a fresh 2 h hold — forever.

**v4 records the thing the design actually needs.** Every command writes
`input_datetime.climate_cmd_<room>`. From that:

```
since_cmd   = now - cmd_stamp                     # how long ago WE commanded
in_flight   = since_cmd < settle                  # our command has not had time to land
lc          = now - climate.<room>.last_changed   # how long ago the UNIT changed state
uptime      = now - ha_started                    # how long HA has been up

unit_moved  = lc < since_cmd        # the unit changed AFTER we commanded
          and lc < human_window     # ...and recently, in absolute terms
          and lc < uptime - 60      # ...and not merely because HA restarted

human_moved = diverged and not in_flight and unit_moved
fault       = diverged and not in_flight and not unit_moved
```

The third term is the v4.1 restart guard and is not optional; it was added after round 5 (P1)
and proved necessary in production the same hour — see §18.

The asymmetry that makes this work: **a unit that is ignoring us never changes state.** It
cannot produce `unit_moved`, so it can never masquerade as a person. A person, by definition,
changes the unit's state after our last command.

`human_window` (1200 s, two ticks) is the second term and is not optional. Without it, a room we
have never commanded reads its stamp as today 00:00 — an `input_datetime` is never `none` once
created — and any mode change made earlier that day looks like someone at the wall.

The third term bounds the asymmetry above, which holds only **within one continuous uptime**: a
climate entity's `last_changed` does not survive a restart, so after a reboot every unit looks
like it "just changed". See §18 for the production measurement.

Consequences of the rebuild:

- **The counter is now reset when a human is detected.** v3.3 deliberately did not, because it
  could not tell a fault from a person and a stuck unit would otherwise have masqueraded as one
  on every cycle (M3). v4 can tell them apart, so the reset is correct — and it is what removes
  the R4-1 trap at the root: a breaker trip no longer stamps a hold at all, so there is nothing
  to re-stamp on expiry and the hourly re-arm is never starved.
- **Divergence is only counted after the settle window** and never on a tick where we issued a
  fresh command, so the counter measures the unit failing to comply and nothing else.
- **Convergence now includes the setpoint** (see §16, R4-5).


### The gas boiler is a baseline, and this automation knows nothing about it

The boiler is configured **entirely outside** this automation and is the winter failsafe. Its TRVs
hold a **low baseline (~18 °C)**; the AC still lifts rooms to the comfort target on top.

> the boiler will be set to a lower temperature than comfortable - i still expect heating via the
> climate control automation - i.e the valves will be set for 18C but ill want 22 during the day

The two do not fight: the TRV simply closes once the room is warmer than its own setpoint. No
coordination is required, and **no per-room boiler configuration is kept here** (v3.4).

That last point took two wrong turns to reach:

1. **v3.2** added `climate_boiler_heats_<room>` and had it suppress the AC's own 18 °C safety-band
   heating, on the grounds that the boiler already covered it.
2. **Round 3 (M5)** rejected that: the flag is a *claim* about the boiler, not *evidence*. It knows
   nothing about whether the boiler is running, powered, off for the summer, or whether a TRV's
   battery is dead — and the boiler was not even installed. Flipping the toggle would have left the
   7–18 °C band unprotected, and with the Bedroom's sensor bias a **true 8 °C** room reads corrected
   8, above the 7 °C frost override, so nothing would have heated it. v3.3 made the flag inert.
3. **v3.4** deleted it. An inert toggle on a dashboard is worse than no toggle: it invites someone
   to flip it expecting an effect. The operator called it correctly — the setting was redundant
   with what the boiler already knows, and it complicated both the config and the UI.

The general lesson, which is the same one §14 draws from three rounds: **a configuration flag that
asserts something about the world is not evidence about the world.** If the automation needs to
know whether the boiler is heating a room, that must come from an entity it can observe. Until such
an entity exists, the correct amount of boiler configuration here is none.

**One invariant the automation still cannot enforce** (M6): the no-fight property holds only while
each TRV setpoint stays *below* the room's own AC target — in v4 terms, below the **night target**
(20 °C), since that is the lower of the two and applies while the TRV is most likely to be the
active heat source. Set a TRV to 22 °C and the two heat sources alternate: the AC heats to its
target and stops, the TRV opens and drives higher. **Operator constraint: keep every TRV setpoint
at or below the room's night target.** This automation cannot see TRV setpoint drift, which the
containment note below makes a safety property and a blind spot at the same time.

**Containment.** The room list is an explicit **allow-list** of the five `climate.*` AC entities,
stated in a `note` on the variables block. No boiler or TRV entity is reachable from this
automation, and none may be added to that list.

---

## 12. Known limitations and next steps

- **Bedroom has no independent sensor.** It controls on its AC's internal reading and will be
  ~2 °C off until a real sensor is added. Living Room and Office are fine.
- Two unplaced SwitchBot Outdoor Meters are earmarked for Kids room 2's and Kids room 1's rooms. Placing them
  upgrades two more rooms from AC-internal to measured — now a functional requirement, not
  tidiness.
- **Stale unit setpoints.** Living Room and Office still hold `target: 19` from the v1 incident.
  The units reject `climate.set_temperature` while powered off, so this clears only when the
  automation next actuates, or by hand. A manual power-on before then would cool to 19. (This is
  the same behaviour F8 documents; v3 defers the setpoint by one tick rather than losing it.)
  *Closed 2026-12-21 (v6.15): the target now rides along with every start and is left in the
  unit before every stop.*
- No electricity-price awareness. The Czech spot-price integration is installed but produces no
  entities.
- The dead zone is wide by design (4.5 °C by day). If rooms feel unattended, narrow the gap
  before touching anything else — that is the intended tuning knob.
- Cloud dependency: a SmartThings outage means no actuation. The units keep their last setpoint,
  which is a safe failure mode. The circuit breaker limits the blast radius of a *single* failing
  unit but does nothing for a whole-integration outage — every room simply trips in turn.
- The breaker counts divergence, not HTTP failures, so a unit that reports the commanded mode but
  does not physically act (a mechanical fault) is invisible to it. It is also blind to setpoint
  and preset divergence (A6) — only `hvac_mode` is compared.
- Hysteresis state still lives in the unit's reported mode, so it assumes the unit reports back
  within one tick (A1) — the same assumption the override detector had until v3.3 fixed it there.
  A per-room "commanded since" stamp would close both properly. A2/A4 are resolved: a human change
  is now recognised and can no longer trip the breaker.
- **The TRV-setpoint invariant is unenforceable** (M6): the automation cannot see a TRV set above
  its own heat threshold, which would make the two heat sources alternate.
- The 18 °C floor now outranks a manual hold. That is a deliberate reading of two requirements
  that conflict ("manual should win" vs "18 °C for the cats") and is trivially reversible if the
  operator prefers the other side.
- ~~Sensor state triggers cover only the two metered rooms (A10).~~ **Closed in v4** — all five
  room temperature sensors are state triggers, so the three AC-probe rooms no longer wait for the
  tick.
- The −2 °C AC offset was measured on one unit and is applied to three (A11). Return-air bias
  depends on mounting and airflow, so per-unit calibration would be more honest.
- Safety retries are unbounded by design; a permanently broken unit in a freezing room will be
  commanded every 10 min forever and will alert only once (A7).
- `schedule.climate_night` must be edited in 14 places (7 days × 2 blocks) because HA schedules
  cannot express a window crossing midnight. There is no single editable night range.
- ~~The stated day comfort target is 22 °C but every room is seeded at 20.5.~~ **Resolved by v4** —
  the two-threshold pair is gone and every room is seeded at the stated 22 °C day / 20 °C night.
- **68 helpers and one ~115-step run.** The automation is at the size where a decide/act split — a
  template entity publishing each room's verdict, with a thin automation applying it — would make
  the decision continuously inspectable instead of only visible in a trace. See §13. **Partly done
  in v5.1**: the per-room *temperature* now resolves in a template entity, so the input to the
  decision is inspectable. The verdict itself still only exists inside a trace.
- Thermostatic valve entities are coming. If they are read-only they become the best control
  sensor for the three rooms still on AC return-air probes, closing the single-offset assumption
  and the tick-bound latency for those rooms at once.
- **Open findings, carried from the retired finding index** (`climate-finding-status.md`, written
  against design v4.3; not re-verified in the 2026-11-07 merge):
  - A1: hysteresis assumes the unit reports within one tick. Bounded by `settle` (240 s), not eliminated.
  - A7: a prolonged safety failure alerts on a repeating throttle, not an escalation.
  - A11: largely resolved by the Tado valves (v5). The AC-probe offset still applies to the AC
    fallbacks; `climate_trv_sensor_offset` is 0.0 and unmeasured, so it asserts nothing yet.
  - P2: a setpoint-only change at the wall is classed as a fault, not a person, because
    `last_changed` does not move for attribute-only changes. Bounded: `will_set_temp` is gated on
    `not tripped`, so the breaker halts the fight after about three ticks and alerts.
  - R5: a SmartThings re-emit of an unchanged `hvac_mode` within `human_window` can still read as a
    human. Narrowed by the 1200 s cap, not closed.
  - Observation: whether `heat` above setpoint moves air, which decides whether the in-season
    air-filter case should use `fan_only`. Needs watching, not a redesign.
- **Corridor template sensors still emit an empty string.** `Climate temp corridor` and
  `Climate humidity corridor` end in a bare `{% endif %}`, so when the purifier is unreachable they
  render `''` and Home Assistant logs "Received invalid sensor state". The consumers read them with
  `| float(-99)`, so nothing misbehaves. The fix (`unknown` for no value) starts with a failing case
  in `tests/climate/cases.py`. Found 2026-09-23; still present in `automations/resolved-sensors.json`.
- **When to revisit the custom component** (from the retired decide/act split record, 2026-09-21).
  The trigger was presence work, because presence touches both the decision and the dispatch, the
  timing-sensitive names where the worst bugs lived. Check whether that has landed before deciding.
  The question then is whether a component is the right vehicle for presence. The old record's
  counts were found stale across fourteen review rounds, so treat any design record written that
  way as a hint, not a transfer medium.

---

## 13. Should this be a blueprint?

Considered and **declined**, for now. HA's own guidance is explicit: *"Author a blueprint only when
a pattern will be instantiated more than once or shared/distributed. A one-off automation should
stay a plain automation."* Its decision table lists *"a single automation for one specific set of
entities"* as a **No**.

The motivation was size, and a blueprint does not reduce size — it adds an input schema on top of
the same logic. Three specific frictions make it a poor fit here:

1. **`!input` cannot appear inside a template.** It is a YAML tag, not a value; every input must
   first be bound to a `variables:` entry. This automation is almost entirely Jinja — the whole
   decision law is one expression — so every parameter would need a binding layer that buys
   nothing.
2. **The room list is a list of records**, eight fields each. No selector expresses that. The only
   blueprint shape that works is *one instance per room*, which turns one 87-step run into five
   automations that each re-evaluate the shared globals (night window, alarm, outdoor temp,
   lockouts) — five runs per shared-entity change instead of one.
3. **The globals would have to be inputs too**, repeated across five instances, or hardcoded by
   entity_id inside the blueprint — which defeats the portability that is the only reason to
   blueprint in the first place.

A blueprint would be right if this logic were going to other houses. It isn't.

### The decomposition that would actually help

Split **decide** from **act**:

- A template entity per room (or one with per-room attributes) publishes the verdict — `mode`,
  `target`, and why.
- A thin automation applies it: for each room, if the verdict differs from the unit's state, issue
  the guarded calls.

This is worth doing because it converts the thing that has been hardest all along — *seeing what
the logic decided without actuating anything* — from a manual `ha_eval_template` exercise into a
permanently visible entity. Every verification table in §6 was produced by hand-replicating the
decision expression; a template entity makes that the live artifact instead of a copy that can
drift from the automation it claims to describe.

**One correction to that framing**, from round 3: a template entity is *read-only*, so it cannot
own any of this system's state. The circuit-breaker counters, the manual holds, the away stamp and
the counter resets all stay on the act side. The split is therefore smaller than "thin automation"
suggests — it moves the *decision* out, not the *state machine*. Plan it against that real
surface, or the act automation will end up nearly as large as today's with a template entity
bolted on beside it.

Deferred, not rejected: it is a rewrite of a safety-relevant automation that has been through
three adversarial reviews, and it should be done deliberately rather than at the end of a long
night.


---

## 14. Round-3 review: what it found in v3.2

`review-20260918-ff7e.md`. Both v3.2 additions — the manual override and the boiler flag — were
found to have safety holes, and two round-1/round-2 fixes were found to have been regressed.

| # | Finding | Disposition |
|---|---|---|
| M1 | The override detector read the automation's **own in-flight command** as a human, because mid-round-trip the unit still reports its old mode. A sensor-triggered run would stamp a false 2 h hold. | **Fixed in v3.3** — detection now keyed to the failure counter as a command-in-flight clock |
| M2 | "Anything that isn't `off`" swept in `auto` / `dry` / `fan_only`, which these units genuinely report | **Fixed** — subsumed by the same change |
| M3 | Detection **reset the failure counter**, so a unit stuck reporting an active mode masqueraded as a human forever: breaker never tripped, alert never fired | **Fixed** — the counter is no longer reset; it freezes during a hold and clears on genuine convergence |
| M4 | A wall-off was fought for 30 min before being respected | **Fixed** — respected on the first divergence from a converged state |
| M5 | The boiler flag suppressed the 18 °C floor on a **claim**, with the boiler uninstalled and zero TRV entities in existence — leaving 7–18 °C unprotected, and (with the Bedroom bias) a true 8 °C room unheated | **Fixed** — the flag no longer suppresses anything; it records intent until a TRV entity can serve as evidence |
| M7 | `manual > safety` let an aired room sit at **8 °C for two hours** | **Fixed** — precedence is now frost > safety > manual > comfort |
| M8 | `manual` appeared in the predicate but not in the §3 control law, so the precedence claim was unverifiable from the spec | **Fixed** — §3 pseudocode now carries the branch |
| M9 | The verification matrix had **no v3.2 cases** — the doc's own method was not applied to its newest behaviour | **Fixed** — 12 manual/boiler cases added to §6 |
| M10 | §4 omitted all 11 v3.2 helpers and quoted "23/34" against a real 45 | **Fixed** — table and count reconciled |
| M11 | A 2 h blackout was invisible; combined with M3 a fault could be silent *and* look deliberate | **Fixed** — hold now notifies, and says whether it followed failed commands |
| M6 | The AC/TRV no-fight property depends on the TRV setpoint staying below the AC heat threshold, which this automation cannot see | **Accepted** — documented as a hard operator constraint in §11 |

**The pattern worth naming.** Three rounds, and the same shape each time: a rule that is correct
in the common case is given authority over a rule that is absolute. v1 let one setpoint serve as
both a heating and a cooling target. v3 let an efficiency lockout outrank a hard limit. v3.2 let a
human's convenience outrank the same limit, and let a *claim* about equipment outrank it too.

The invariant this design keeps re-learning: **absolute limits sit at the top of the precedence
order and take no arguments** — not from an optimisation, not from a person's last click, not from
a configuration flag asserting that something else has it covered. Everything else negotiates
below them.

---

## 15. Round-4 review: what it found in v3.3

Review artifact `review-20260919-2a9b.md`. It was asked, as every round has been, to assume the
previous round's fix had *moved* the finding rather than closed it. It had.

| # | Finding | Status in v4 |
|---|---|---|
| R4-1 | The counter-clock reintroduces A5's liveness trap: at `fc >= breaker` a 2 h hold is stamped, the hold suppresses all commanding including the hourly re-arm, the counter keeps climbing, and expiry re-stamps a fresh hold — permanently | **Closed at the root.** The breaker no longer stamps holds at all; `human_moved` has no `fc >= breaker` arm. See §11 |
| R4-2 | `fail_count` is not a command-in-flight clock; it measures divergence age. A human change arriving while `fc > 0` is fought to saturation | **Closed.** Replaced with a real command timestamp per room. See §11 |
| R4-3 | Command and counter-increment are not atomic; an HA restart between them leaves `fc == 0` with a command in flight, and the automation stamps a hold on its own command | **Closed** by the same mechanism — the stamp is written with the command, and a restart cannot make it lie about *when* |
| R4-4 | Safety > manual with no escape hatch: a person airing a room in winter is fought every 10 min, indefinitely, silently | **Closed**, two ways. See §16 |
| R4-5 | `converged` is mode-only, so a unit that accepts the mode and silently drops the setpoint looks converged forever — no breaker trip, no alert | **Closed.** `converged` now covers the setpoint |
| R4-6 | §5's "notification fires exactly once *because commanding stops at the threshold*" contradicts two other stated properties; commanding does not stop | **Closed.** The one-shot property comes from the counter not resetting without convergence, and the doc and the automation now say so |
| R4-7 | Three reachable cases missing from the 33-case matrix: hold-expiry-with-fc-still-over-threshold, restart-with-command-in-flight, human-change-racing-in-flight | First two are **unrepresentable in v4**; the third is covered by the settle window. New matrix in §16 |
| R4-8 | The boiler flag is an inert dashboard control that lies about a capability | **Moot** — deleted in v3.4, before this review was read |
| R4-9 | §4 lead-in said "23 helpers" where the count was 45; away-age test ambiguous between the persisted stamp and `last_changed` | **Fixed.** §4 states 50 and the count is derived from the live helper list; the away test reads the persisted stamp, with `last_changed` only as a fallback when no stamp exists |

Two findings were **not** accepted as stated:

- R4-2's suggested fix and R4-5's were treated as one mechanism, not two, because the command
  stamp closes both.
- R4-7's framing assumed the cases needed to be *added*. Two of them describe states v4 cannot
  reach, and a verification case for an unreachable state is not a test, it is a comment.

---

## 16. What v4 changed

### The control model (operator request)

Stated as: *"the heat below and cool above values — they can be global — measured against the
outside/forecast values to decide whether the home should be in cooling or heating mode… the
target temperature per room should be what we are aiming to achieve, and there should be a day
and a night setting per room… and finally, there should be a per-room option whether the AC will
start with the configured target to filter the air — even if it will do nothing."*

All four delivered, in §3. The two global numbers were not new helpers: v3's outdoor lockouts
(`no heating above` / `no cooling below`) were already exactly this test, used only to *veto*
rather than to *decide*. v4 promotes them to the decision and renames them to match what they
mean. Night stopped being a setback and became a second target. Day 22, night 20, everywhere.

**On the forecast.** The request mentioned "outside/forecast". v4 reads the live outdoor sensor
only. The 3-degree shoulder band already provides the seasonal stability a forecast would, and
`weather.get_forecasts` is a service call with a response variable — a network dependency inside
a control loop that runs every ten minutes, which would need its own failure handling. If the
house is seen flipping mode around dawn or dusk, widening the band is the cheaper fix and the
first thing to try.

### The safety escape hatch (R4-4)

Safety still outranks a manual hold — M7's reasoning has not changed, a room must not sit at
8 °C for two hours because someone pressed a button. But v4 stops that being a silent,
unbounded fight:

1. **While a manual hold is live, the safety band re-asserts at most once per `retry_throttle`
   (3000 s)**, not every ten minutes, and sends a notification saying so and naming the way out.
   Airing a room in winter now costs one interruption roughly hourly instead of six.

   The throttle is measured **from our own last command to that room**, not from a wall-clock
   window. The first attempt used `now().minute // 10 == 0`, which is wrong for a reason worth
   recording: this automation is triggered by state changes as well as by the `/10` time
   pattern, so a "`:00`–`:09`" window can be *entered many times*, and the only thing limiting
   the repeats would have been the 120 s settle — about five commands per hour, not one. A rate
   limit has to be measured against the thing being rate-limited. The circuit breaker's re-arm
   uses the same interval, for the same reason.

   The *notification* went through two further corrections, both recorded because the second
   reverses the first. Gating it on the throttle alone was wrong: when the unit already complies
   no command is sent, so no stamp is written, the throttle never closes, and the push would have
   repeated every ten minutes while nothing was being overridden. Gating it on `may_act` — "a
   command was actually issued" — fixed that and introduced a worse fault, because `may_act` is a
   statement about the automation rather than about the flat: it is false when the unit is
   unreachable and false when the unit is nominally converged, which are exactly the two
   situations a person most needs to hear about. **The alert is now driven by the safety
   condition itself**, throttled by its own per-room stamp. See §19, R6-4.
2. **`climate_safety_always` is now a true master hatch.** In v3 it was documented as disabling
   the frost override only, leaving the 18/30 band undisableable. In v4 all three safety branches
   are gated on it. One switch turns off every unconditional action in the system.

The general principle, unchanged since §14: absolute limits sit at the top of the precedence
order and take no arguments. What v4 adds is that an absolute limit still owes the person in the
room an explanation and a way out.

### Verification

Method unchanged and still the rule: **replicate the decision expression in `ha_eval_template`
against live state and print a per-room verdict, actuating nothing.** Do *not* dry-run with
`automation.trigger` — it skips conditions and ignores the master switch.

Live pass at 2026-09-19 09:1x, automation disabled during the migration, outdoor 14.1 °C
(house = HEATING), all five rooms 22–23 °C against a day target of 22:

```
Living room: 23.0  off@19 => off   converged, nothing to do
Office:      22.9  off@19 => off   converged
Bedroom:     23.0  off@20 => off   converged, room disabled
Kids room 1:         22.0  off@20 => off   converged, room disabled
Kids room 2:         22.0  off@20 => off   converged, room disabled
```

This is the v1 incident's exact weather and room temperatures, and v4 runs nothing. Then 17
synthetic cases over the decision expression:

| # | Case | Verdict |
|---|---|---|
| 1 | Heat season, room 24, target 22, **air filter on** (the operator's own example) | `heat@22` |
| 2 | Same, air filter off | `off` |
| 3 | Heat season, room below target | `heat@22` |
| 4 | Heat season, inside exit hysteresis while heating | `heat@22` |
| 5 | Heat season, past hysteresis while heating | `off` |
| 6 | Shoulder season, air filter on | `fan_only` |
| 7 | Shoulder season, air filter off | `off` |
| 8 | Cool season, room above target | `cool@22` |
| 9 | Night target 20, room 21, heat season | `off` |
| 10 | Safety floor, master switch **off**, room 17.5 | `heat@18` |
| 11 | Frost, room 5 °C — setpoint must clamp to the unit's min | `heat@16` |
| 12 | **Hatch:** `safety_always` off, room 5 °C | `off` |
| 13 | Manual hold live, room inside the safety band | `manual` (nothing issued) |
| 14 | Manual hold live, room **below** the safety floor | `heat@18`, throttled, notified only when a command is issued |
| 15 | Room disabled, air filter on | `off` — filter never overrides Maintain |
| 16 | Away, heat season | `off` |
| 17 | Sensor dead | `skip` — nothing issued |

Cases 11, 12, 14 and 15 are the ones worth keeping: 11 is a bug v3 shipped, 12 and 14 are R4-4,
and 15 is the precedence question the air-filter feature raises.

### Still open

- **A11** — one `ac_sensor_offset` is applied to three units that were never individually
  calibrated. Unchanged; it is a single number standing in for three measurements.
- **Accepted risk (operator, 2026-10-15): a room whose meter is lost on both paths falls
  straight to the AC probe.** Observed in the office that day: the Matter copy of its meter was
  down, so each routine BLE dropout (one to eight minutes, every half hour or so) left only the
  probe. The probe read 22, the offset made it 20.0 against a real 25 °C, and the AC heated for
  4–7 minutes three times in an hour before the meter came back. The automation decided
  correctly on what it was given. The gap is that a single brief dropout reaches the probe with
  no hold on the last good reading. The operator chose more air-quality sensors around the house
  over a hold. Do not reopen it as an oversight; revisit if it recurs once those are in.
- **M6** — the TRV-setpoint invariant cannot be enforced while zero TRV entities exist.
- **A7** — a safety fight is now alerted hourly rather than once, which is better than v3 but
  still not an escalation.
- Whether `heat` above setpoint actually moves air on these units, which decides if the
  in-season air-filter case should use `fan_only` instead. Needs an observation, not a decision.
- **The counter used to count our own in-flight setpoint command.** `diverged` excluded the
  tick on which a *mode* command was issued but not the tick on which a *setpoint* command was
  issued, so a room whose mode already matched and whose setpoint we were actively correcting
  scored a failure against the unit on the very tick we were fixing it. Caught live on
  2026-09-19: the Living room setpoint moved 19 → 22 and `counter.climate_fail_living_room` went
  to 1, clearing itself on the next tick. Fixed by excluding `will_set_temp` as well. Same class
  as R4-2/M1 — the automation reading its own command as the unit's fault — which had been
  closed in the mode path and left open in the setpoint path. **Third time a fix has moved a
  finding rather than closed it; assume it has happened again somewhere.**
- **A setpoint-only change at the wall is classified as a fault, not as a person.** `last_changed`
  on a climate entity moves for *mode* transitions only; a setpoint is an attribute, and attribute
  updates move `last_updated`, which the cloud integration bumps on every poll and is therefore
  useless as a human signal. So someone who leaves a unit in `heat` and only nudges the
  temperature does not trigger a manual hold — the automation re-asserts its own setpoint, the
  divergence counts, and after three ticks the breaker throttles that room to roughly hourly and
  sends an alert. The room is not fought indefinitely and the operator is told, but it is told
  "unit not obeying" when the truth is "a person disagreed". This is the honest residue of
  R4-2/M4: mode changes at the wall are now handled correctly, setpoint-only changes are
  degraded-but-bounded. Closing it properly needs a signal the integration does not currently
  expose.

---

## 17. Round-5 review: what it found in v4, and v4.1

Review artifact `review-20260919-dd64.md`. Eleven findings, P1–P11. It was the strongest round so
far, and it was right about the one that mattered.

| # | Finding | Status |
|---|---|---|
| **P1** | **The human-vs-fault test misclassifies after a restart.** A climate entity's `last_changed` does **not** survive a restart — every entity is re-created at boot and the timestamp resets to the boot instant — while the command stamp, an `input_datetime`, *is* restored. A unit that never complied then shows a tiny `lc` against a large `since_cmd` and reads as a person: a 2 h hold stamped on a fault, which starves the retry. A5 on the restart path | **Fixed.** `unit_moved` gains a third term, `lc < uptime − 60`, fed by `input_datetime.climate_ha_started` (written by `automation.climate_stamp_ha_start` on the `homeassistant` `start` event). If `last_changed` is as old as the uptime, the reboot manufactured it |
| P2 | A setpoint-only wall change is classified as a fault, because `last_changed` does not move for attribute changes | **Accepted, already documented.** The reviewer's "fights the person forever" is not accurate: `will_set_temp` is gated on `not tripped`, so the breaker halts it after ~3 ticks and alerts. Bounded and visible, but mislabelled as a unit fault. Using `last_updated` instead is not viable — the cloud bumps it on every poll |
| **P3** | The air filter commands `heat@target` in a room above target, which "heats an already-warm room" | **Rejected on the physics.** A heat pump at setpoint 22 in a 24 °C room is above setpoint and will not heat; it idles. This is also the operator's explicit specification. The open question — whether an idling unit moves any air — is unchanged and needs an observation, not a redesign |
| **P4** | The `now().minute // 10 == 0` gate is true for a whole ten-minute window, and the automation is state-triggered as well as time-triggered, so "once an hour" was really ~5 commands | **Already fixed before the review returned**, independently and for the same reason. See §16. The review also exposed a *second-order* bug in that fix — the notification was gated on the throttle, so a complying unit would have re-notified every tick. That was corrected to a command gate, which round 6 then showed was itself wrong; the alert is now condition-driven (§19, R6-4) |
| P5 | Past the breaker threshold there is no re-alert on an ongoing setpoint fight | **Confirmation of A7**, already on the open list |
| **P6** | §5 still read "notification fires exactly once *because commanding stops at the threshold*" — the R4-6 closure claimed the text was amended and it was not | **Fixed.** Correct: I marked a finding closed on the strength of an edit I had not made. The sentence now attributes the one-shot to the counter not resetting without convergence |
| **P7** | §2 still claimed 0.5° helper steps; §12 said 45 helpers where §4 said 49; the 33-case §6 table asserts v3 setpoints (`20.5`, `25.0`) under a v4 heading | **Fixed.** Step row corrected, counts reconciled to 50, and the §6 table explicitly labelled as the **v3** record with a pointer to §16 for v4. The reviewer was right that an unlabelled table made the document appear to prove v4 with v3 evidence |
| **P8** | `heat_below_outdoor` and `cool_above_outdoor` are independent sliders with no enforced relationship. Drag them into overlap and at 21 °C outdoor both tests pass; first-match-wins heats the house at 21 °C outdoor — the v1 incident re-entered through a dashboard slider | **Fixed.** An overlapping band collapses to `shoulder`: comfort control stands down, the safety band (which reads neither helper) keeps running |
| P9 | A misconfigured `away_min` above the unit's max would clamp to 30 while triggering at a higher value | **Not reachable.** `climate_away_min` is bounded 5–22 and `away_max` 24–35; the helper bounds are the enforcement. Noted rather than coded |
| P10 | Mode and preset both stamp `cmd`, so the second write wins and the in-flight clock keys off the wrong command | **Not reachable.** Mode and preset are mutually exclusive per tick by construction: the mode command requires `not mode_ok`, the preset requires `mode_ok` |
| P11 | `settle` of 120 s may be shorter than a real SmartThings round trip, making our own in-flight command read as a fault | **Fixed.** Default raised to 240 s |

### Found outside the review, during the same session

- **The counter counted our own in-flight *setpoint* command.** `diverged` excluded the tick on
  which a mode command was issued but not the tick on which a setpoint command was issued.
  Observed live: the Living room setpoint moved 19 → 22 after a wall change and the counter went
  to 1. Same class as R4-2/M1, relocated from the mode path into the setpoint path. Fixed by
  excluding `will_set_temp` as well.

- **`climate.set_preset_mode` on an `off` unit turns it on, in `cool`.** See §2. Found by probing
  the hardware before implementing "start the unit in wind-free", and the reason that feature
  cannot be implemented the obvious way.

- **Wind-free is a cooling-only feature** on these units. The automation now asserts the preset
  only when the unit is confirmed in `cool`, and leaves it alone in heat, dry and fan-only.

### The pattern, five rounds in

Every round so far has found that the previous round's fix **moved** a finding rather than closing
it: A5 → R4-1 → P1 are the same liveness trap relocating through the counter, then the hold, then
the restart path. R4-2/M1 → the setpoint counter is the same "our own command read as the unit's
fault" relocating through the mode path into the setpoint path. The working assumption for round 6
is that this has happened again, most probably around `unit_moved`, which now carries three terms
and two implicit assumptions (continuous uptime, and `last_changed` meaning a mode change).

P6 is the one worth keeping in view as a process failure rather than a code one: a finding was
recorded as closed on the strength of a doc edit that was never made. A closure claim is itself an
assertion that needs checking.

---

## 18. v4.2 — the TOCTOU interlock, and P1 confirmed in production

### P1 was proved by an unplanned restart, within the hour

Home Assistant auto-updated 2026.9.2 → 2026.9.3 at 09:32 on 2026-09-19, roughly an hour after the
round-5 guard went in. That restart is the exact scenario P1 described, and the measurement is
unambiguous — immediately after boot, every one of the five units reported `last_changed = 41 s`:

```
                       lc     since_cmd     OLD 2-term rule   NEW 3-term rule
  Living room         41 s        526 s          True              False
  Office              41 s   843121985 s         True              False
  Bedroom             41 s   843121985 s         True              False
  Kids room 1                 41 s   843121985 s         True              False
  Kids room 2                 41 s   843121985 s         True              False
```

Under the v4.0 two-term rule **all five rooms would have been classified as "a person at the
wall"**: five 2-hour manual holds and five push notifications, on a system with zero faults and
nobody in the flat, caused by nothing but a version bump. With the guard: all five `False`,
counters 0, no holds, no notifications.

Worth noting *why* the guard holds rather than just that it did. The stamp automation fires on the
`homeassistant` `start` event, which is raised **after** entities are restored, so `ha_started` is
a few tens of seconds *later* than the entities' boot `last_changed`. That makes `lc` slightly
**larger** than `uptime` for any entity that has not genuinely changed since boot, and the guard
holds by a comfortable margin rather than by a hair. The 60 s subtraction is belt-and-braces on
top of that.

This is the most valuable single data point in six rounds: a reviewer's theoretical finding,
reproduced in production by accident, with the fix already in place to catch it.

### The TOCTOU interlock (found while briefing round 6)

`now_mode` is sampled at the top of each room's iteration. The setpoint and preset calls execute
~17 steps and several cloud round trips later. `mode_ok` is therefore a **stale reading** by the
time it is acted on, and for the preset call that staleness is dangerous rather than merely
untidy: `set_preset_mode` on an `off` unit **starts it cooling** (§2). If a unit went off in that
gap — someone at the wall, a cloud push, a power blip — the cached `mode_ok` would have us start
an AC cooling, in winter, unasked.

Both actuating steps now re-read live state in their own condition, which HA evaluates at
execution time:

```
setpoint:  {{ will_set_temp   and is_state(r.climate, mode)   }}
preset:    {{ will_set_preset and is_state(r.climate, 'cool') }}
```

The residual window is the microseconds between the condition and the call, which is not
closeable from a YAML automation and is orders of magnitude smaller than the one removed.

A native `condition: state` would be the idiomatic form and the linter asks for it, but the entity
is `r.climate`, a loop variable, and native conditions cannot take a templated `entity_id`. This
is one of the few places where a template condition is the only correct construction.

### Safety notification: widened to any issued command — then abandoned entirely in v4.3

Corrected here, and then corrected again one round later; both steps are kept because the
sequence is the lesson. The notification was gated on `may_act`, which covers only *mode*
commands, so a unit already in the right mode but at the wrong setpoint had its safety setpoint
corrected through `will_set_temp` and could override a live manual hold **in silence**. v4.2
widened the gate to `may_act or will_set_temp`.

That was still wrong, and round 6 (R6-4) said why: every one of those predicates is a statement
about *whether the automation managed to act*, and the cases that matter most are the ones where
it cannot act at all. **v4.3 stopped gating the alert on commanding altogether** — it now follows
the safety condition. See §19.

---

## 19. Round-6 review: what it found in v4.1, and v4.3

Review artifact `review-20260919-556b.md`. Six findings. Its central prediction — *"assume the
last fix relocated the finding again"* — was right once, in the place that mattered most.

Note on scope: the artifact reviewed was uploaded at 09:30, **before** the v4.2 TOCTOU interlock
(§18) went in. R6-3 was therefore already closed by the time the review was read.

| # | Finding | Verdict |
|---|---|---|
| R6-1.1 | The restart guard depends on a **separate** automation the climate loop cannot observe. Disable, delete or break it and the third term silently degrades to the pre-v4.1 two-term form — the P1 misclassification, back again | **Valid, fixed.** The loop no longer trusts the claim; it checks the evidence. If `uptime` exceeds 400 days the stamp cannot be real, and a persistent notification says so by name. This is the boiler-flag lesson (§11) applied to our own machinery |
| R6-1.2 | Seeded to 2000-01-01, so the guard is **inert until the first restart** — absent exactly when an instance is most likely to be trusted unexamined | **Valid, now moot in fact and covered in principle.** The 09:32 restart made the stamp real (§18). On a fresh deployment it would still be inert, and the staleness check above now makes that visible instead of silent |
| R6-1.3 | Double restart within 60 s leaves a boot-manufactured `last_changed` mismatched against the newer stamp | **Rejected — not reachable.** The scenario requires an entity's `last_changed` to survive from the first boot into the second. Every entity is re-created on *every* restart, so `lc` always measures from the latest boot, the same boot the stamp records. The two move together by construction |
| R6-1.4 | `climate_ha_started` is hand-editable from the Climate view, so the guard can be made to classify on fiction | **Half right, and the doc was wrong.** The helper is not on the Climate view — but §4 claimed *"every one editable from the Climate view"*, which stopped being true the moment machine-written bookkeeping helpers were added. §4 now distinguishes operator helpers from bookkeeping |
| R6-2 | `diverged` excludes `will_set_temp` but not `will_set_preset` — the third relocation of "counts our own command" | **Rejected, with proof.** `converged = mode_ok and target_ok`; preset is deliberately not part of it. A preset-only difference therefore leaves `converged` true and `diverged` false. For both to be true at once you need `mode_ok` and `not target_ok` — but that is exactly `will_set_temp`, which *is* excluded. The two predicates cannot both hold |
| R6-3 | TOCTOU: the preset gate is evaluated at loop top but dispatches ~17 steps later, and a unit that went off in the gap is **started in cool** | **Already fixed in v4.2** (§18), independently, before the review was read. Both actuating steps re-read live state in their own condition |
| **R6-4** | The `may_act` notification gate makes real safety failures **silent**: an `unavailable` unit fails `reachable` so a freezing room with an offline AC alerts nobody; and a unit reporting the commanded mode is `converged`, so a room losing to an open window or a mechanical fault also alerts nobody | **Valid, and the most important finding of the round. Fixed** — see below |
| R6-5 | Shoulder-collapse on an inverted band stands comfort down, leaving the safety band as the only floor — and that band is itself a toggle the operator can switch off. Two individually reasonable toggles compose into a fully unprotected flat, with no warning | **Valid, fixed.** The health check notifies on an inverted band and says explicitly when `climate_safety_always` is also off |
| R6-6 | A `wind_free` preset set by us during cooling season survives into a heat start, putting the plastic diffuser mesh behind hot coils | **Closed — the hardware already handles it.** The operator confirmed the units switch to a different preset themselves on a heat start, which opens the mesh. There is nothing for this automation to do, and the correct action was the one already taken: leave the preset alone outside cooling. See §2 |
| Minor | `retry_throttle` is 3000 s (50 min) but the prose says "roughly hourly" in places | Intentional and now stated: one interval, named, used by the breaker re-arm, the safety throttle and the alert throttle alike |

### R6-4: the alert now follows the condition, not the command

This is the finding worth internalising. Every previous round moved the *command* logic around;
this one caught the **alerting** logic inheriting the same mistake. The notification had been
gated on `may_act` — "did we send something?" — which is a statement about the automation, not
about the flat. The two cases it silenced are precisely the two where the operator is the only
remaining actuator:

- **Unit unavailable.** `may_act` requires `reachable`. A room at 5 °C whose AC is offline —
  SmartThings outage, WAN down, unit unplugged — produced no alert at all, because we could not
  command it. The one situation where a human *must* be told was the one situation guaranteed to
  be silent.
- **Converged but losing.** A unit reporting `heat` at 18 is `converged`, so `may_act` is false —
  even while the room goes on falling because a window is open or the compressor has failed.
  Nominal compliance masked a real thermal failure.

The alert is now driven by `is_safety` — the room is outside the band — throttled per room by its
own stamp, and it names which of the three situations applies. It deliberately uses a separate
stamp from the command stamp: when nothing is commanded the command stamp never advances, so a
throttle keyed to it would never close. That is the same class of bug as the wall-clock gate in
§16, and worth stating as a rule: **a throttle must be keyed to the event it is throttling.**

### The pattern, six rounds in

A5 → R4-1 → P1 → R6-1 is one liveness hazard that has now relocated four times: from the counter,
to the hold, to the restart path, to the stamp's own dependency chain. It has not been closed so
much as pushed steadily further from the control path, each time into a place where its failure is
less likely and more visible. R6-4 suggests where to look next: the parts of the system that
*observe* rather than *act*. Six rounds of scrutiny went into the command path, and the alerting
path quietly inherited a command-shaped assumption the whole time.

### A note on scope, recorded deliberately

R6-6 is worth keeping as an example of the opposite failure mode to the one this document mostly
catalogues. Six rounds of adversarial review train a habit of assuming every hazard needs a guard
in *our* code. The units already protect their own mesh. Had that guard been written, it would
have added a preset call — the single most dangerous call in this integration (§2) — to defend
against a condition that cannot occur.

The rule that follows: **before building a guard, establish whether the hardware already has one.**
A guard for an impossible state is not free; it is new code on the actuation path, and on this
system the actuation path is where every serious bug has lived.

---

## 20. v5 — Tado radiator valves as room sensors

Three Tado Smart Radiator Thermostats arrived in the bedrooms on 2026-09-19. They are the first
independent temperature sensors those rooms have ever had. The boiler is still configured entirely
outside this automation and is still never commanded by it; what changed is that it now has
**instruments** we can read.

### The AC return-air probes were worse than the design admitted

Measured side by side with the radiators cold (`heating = 0 %` on all three):

| Room | TRV | AC probe raw → corrected | Δ |
|---|---|---|---|
| Bedroom | 23.04 | 25.0 → 23.0 | +0.04 |
| Kids room 1 | 24.16 | 25.0 → 23.0 | +1.16 |
| Kids room 2 | 24.16 | 25.0 → 23.0 | +1.16 |

**All three probes reported exactly 25.0.** They resolve to whole degrees, so the automation has
been treating three rooms as the same temperature when two of them were genuinely ~1.2 °C warmer
than the third. That is finding **A11** — one shared offset standing in for three uncalibrated
units — showing up as data rather than as an argument. The TRVs resolve to 0.01 °C and are not
sitting in the return airflow of the very unit being controlled, which is a feedback path the
probes always had.

So the bedrooms now read **TRV first, AC probe as fallback**.

### Bias belongs to the sensor, not the room

The old model carried one `biased` boolean per room. That was wrong in a way that would only ever
have shown up during a failure: Living room and Office were flagged *unbiased* because their
primary is a SwitchBot meter — but their **fallback is the AC probe**, which reads ~2 °C high. If a
meter had died, those rooms would have silently controlled on an uncorrected reading and
under-heated by 2 °C, with nothing in the logs to say why.

Each sensor now declares its own bias (`none`, `ac`, `trv`) and the correction is chosen by
whichever source actually supplied the reading.

### The TRV offset is 0.0, and that is a measurement, not an omission

The valves sit on the radiator, so they will read high once it is hot. But with the radiators cold
they agreed with the corrected probes to within those probes' own 1 °C resolution — there is no
honest number to write down yet. `climate_trv_sensor_offset` exists, defaults to **0.0**, and is to
be calibrated during the heating season against `sensor.<room>_trv_heating`, which reports the
valve's output percent and is precisely the signal that says when the bias is active.

> **A new `input_number` does not default to zero — it defaults to its minimum.** Created with
> `min: -5`, this helper came up at **−5.0**, which made all three bedrooms read 5 °C cold. The
> Bedroom landed at 18.04 °C against an 18 °C safety floor: 0.04 °C from starting an AC at
> midnight on a fabricated reading. Nothing actuated, because those rooms are disabled and only the
> safety band applies to them. This is the same class as the `input_datetime` that reports *today
> 00:00* rather than `none` (§4). **Seed every new helper explicitly and read it back.**

### Liveness comes from the valve, not from a timestamp

"Available but not updating" is a failure this hardware genuinely has — it is exactly why the
HomeKit-local path was abandoned. If the cloud path ever did the same, the entity would stay
available holding a stale number and the automation would control on it.

That cannot be caught with timestamps. Home Assistant dedupes, so `last_reported` tracks *changes*,
not polls, and a stable room is indistinguishable from a stuck sensor. Measured 2026-09-20 with
everything healthy:

| Sensor | Since last change |
|---|---|
| TRVs | 1370 s |
| Office meter | 2715 s |
| Living room meter | 4085 s |
| Bedroom AC probe | **43723 s** (12 h — it only resolves to whole degrees) |

Any threshold loose enough to tolerate the probe would catch nothing; any threshold tight enough to
be useful would fire on a healthy meter at 68 minutes. So liveness is taken from **Tado's own
`connectivity` binary sensor** — evidence rather than inference. When it drops, the room falls back
to the AC probe *with the probe's own correction*; if both sources are dead the room reports `skip`
and is left alone.

Rooms with no liveness sensor pass the gate unconditionally, so the SwitchBot meters are unaffected.

### M6 is checked instead of asserted

M6 has been open since round 3: the AC and the boiler do not fight *only while* each TRV setpoint
stays at or below that room's night target. It was recorded as a prose constraint because no entity
existed to verify it. The valves expose their setpoint, so the config-health check now compares
each one against its room's night target and names the room if it drifts above.

This is §11's boiler-flag lesson applied the right way round. The flag was rejected because a
configuration value asserting something about the world is not evidence about the world. The TRV
setpoint **is** evidence — so it is read, and still never written.

### Not wired in, deliberately

- **`binary_sensor.<room>_trv_window`** — Tado's open-window detection. An obvious candidate for
  suppressing heating, and surfaced read-only on the advanced view, but not in the control path.
- **`sensor.<room>_trv_heating`** — surfaced for calibration, not consumed.

Both are there to be watched first. The rule from §19 applies: establish what the hardware actually
does before building anything on top of it.

### HomeKit local: disabled, and its entities removed

The operator found the `homekit_controller` path was not updating device values and disabled it.
That left **16 entities stranded as `unavailable`**, 15 of them still assigned to the three bedroom
areas — and because the room views are strategy-generated from area membership, they would have
rendered as dead tiles beside each working valve, including a duplicate `climate.*` per room. The
disabled config entry was deleted, which removed them. Re-pairing is a zeroconf rediscovery if it
is ever wanted.

Running both the cloud integration and `homekit_controller` against the same hardware produces two
entity sets for one device, so keeping only the cloud path is also the right call independent of
the update problem.

---

## 21. v5.1 — one resolved temperature per room, and round 7

Round 7 (`review-20260919-59bc.md`) made the strongest single finding of the series, and it was
mine: **v5 moved the bias hazard into the safety band of the three disabled bedrooms.**

Those rooms have comfort control switched off, so the safety band is their *only* automated
protection. v5 switched their primary sensor from an AC probe corrected by −2 to a TRV corrected by
**0** — and the valve sits on the radiator. During precisely the condition the cat floor exists for
(cold weather, boiler running) the reading would have been radiator-local, biased high by an
unmeasured amount, corrected by nothing. A genuinely 17 °C bedroom could read ≥18 and get no heat.
That is F5 and A11 relocated out of the calibrated path and into the uncorrected one, landing in
the rooms with nothing else to catch it.

### The fix, and the structure that came with it

Every room now has **one resolved template sensor**, `sensor.climate_temp_<room>`, which owns:

- **source priority** — meter, else TRV, else AC probe
- **per-sensor bias** — each source carries its own correction
- **usability gating** — the TRV is used only while its `connectivity` is on **and** its
  `heating` is 0 %. A valve driving a hot radiator is distrusted and the room falls back to the
  calibrated AC probe.

The automation reads that entity and nothing else. So does every graph. So do the floor and
household averages. There is one implementation, it cannot drift, and the number the loop acted on
is a real entity with history rather than a variable visible only inside a trace — which is what
§13 has wanted since round 2.

It also makes the system improve cheaply: **adding a better sensor to a room means editing one
template**, and the graphs, both floor averages and the household average all get better at once.

### The aggregates were wrong, and nobody could see it

`indoor`, `downstairs` and `upstairs` temperature and humidity were `min_max` means built
**entirely from AC probes**. Because those probes resolve to whole degrees and read ~2 °C high,
every one of them was pinned at 25.0.

| | before | after |
|---|---|---|
| Household temperature | 25.0 | **23.7** |
| Household humidity | 37.2 | **48.5** |
| Downstairs | 25.0 / 36.0 | 23.9 / 44.0 |
| Upstairs | 25.0 / 38.0 | 23.6 / 51.4 |

The humidity figure was **11 points low** — 37 % reads as "dry, consider humidifying" when the
truth is an unremarkable 48.5 %. All six were repointed in place, so their long-term statistics
history survives.

### Other round-7 findings

| # | Finding | Status |
|---|---|---|
| **R7-3** | TRV bias relocated into the disabled bedrooms' safety band | **Fixed** — TRV distrusted while `heating > 0`, falls back to the corrected probe |
| **R7-4** | `trv_heating` observed but not consumed | **Fixed** — it is now the gate, so the observable that says "the bias is live" actually drives behaviour |
| R7-5 | M6 compared against the night target always, so a fine daytime valve setting would flag | **Fixed** — compares against the target actually in force |
| **R7-6** | The min-default hazard is general, not creation-only | **Fixed** — config-health range-checks `command_settle`, `hysteresis`, `away_min` and `frost_override`. `float()` catches non-numeric, never wrong-numeric |
| R7-7 | A10 regression: were the triggers repointed? | **Not a regression** — they were repointed in v5; now they point at the resolved sensors, so a room re-evaluates the moment its best reading moves |
| R7-8 | §2 and the status line still specified v4 | **Fixed** |
| **R7-9** | A safety room with no usable temperature is silent — `skip` sits above every safety branch, so no command *and* no word | **Fixed** — a blackout now alerts. The bedrooms are two clouds deep (Tado, SmartThings) and one WAN outage takes both |
| R7-1 | The doc showed the pre-v5 resolution template | **Resolved differently** — the template no longer lives in the doc at all; it lives in `sensor.climate_temp_<room>`, which is inspectable directly |
| R7-2 | Source flap steps the corrected temperature and hysteresis cannot tell that from a real crossing | **Open, and now more likely** — the heating gate makes the bedrooms switch source as the radiator cycles. It matters only for an *enabled* bedroom; all three are currently disabled. Watch when one is enabled |

R7-2 is worth stating plainly rather than burying: the fix for R7-3 makes R7-2 more probable. That
is an accepted trade — reading a radiator-warmed valve in a safety band is a wrong number, while a
source step is a timing artefact on a room whose comfort control is off.

---

## 22. Round-8 review, and v5.2

Review artifact `review-20260919-b64a.md`. Its verdict on the v5.1 structure was that the
concentration was right and that it moved the hazard rather than removing it: the resolved sensor
is now the sole input to control, display *and* aggregates at once, and the bedrooms' resolved
sensors — four dependencies, two behind clouds — are the most fragile ones in the system while
protecting the rooms with no comfort control to fall back on.

| # | Finding | Status |
|---|---|---|
| **R8-1** | The R7-9 blackout alert fires on **every routine restart**. A bedroom's resolved sensor depends on cloud entities that initialise late, so it reads `unknown` for minutes after boot, resolves to `skip`, and pushes "no usable temperature" — on a version bump. R7-9 traded a silence failure for a cry-wolf failure, and cry-wolf destroys the alert it added | **Fixed.** The blackout arm is suppressed until `uptime > 600 s`. The *other* arm — the room is out of band on a reading we do have — is not suppressed, because that is real from the first tick |
| R8-2 | The measured 1.2 °C source step **exceeds the 1 °C hysteresis**, so a single TRV↔probe flip can traverse the whole band in one sample; and the resulting churn is **invisible to the breaker**, because every oscillating command is one the unit obeys | **Open, and stated more honestly than v5.1 did.** Still gated by all three bedrooms being disabled. The review is right that "watch when enabled" is too weak given the numbers — before enabling a bedroom, either widen hysteresis past the step or add a dwell on source switching |
| R8-3 | `min_max` mean over resolved sensors: a mean of [23, 23, 18, 23, 23] looks fine while one room sits at the cat floor, and the aggregates now inherit the two-cloud fragility the AC probes never had | **Open.** A `min` alongside the mean would surface the cold room. Not added — the safety band already alerts per room, so this is a display improvement rather than a protection gap |
| **R8-4** | The R7-6 bounds check covered four helpers and **omitted the one that actually demonstrated the hazard**: `climate_trv_sensor_offset` came up at −5.0, which is *inside* its valid range | **Fixed.** Both calibration offsets now get **plausibility** checks, not range checks — an offset is wrong long before it is out of bounds. This matters more since v5.1, because the offsets are applied inside the resolved sensor, ahead of everything: one wrong number moves the safety band, the graphs and the household average together, where no downstream guard can see it |
| R8-4 (part) | `breaker_threshold = 0` re-opens the A5 liveness trap through a slider; `manual_hold_hours = 0` disables human detection | **Rejected — not reachable.** Verified live: `breaker_threshold` has `min: 2.0` and `manual_hold_hours` has `min: 0.5`. The helper bounds already prevent both |
| R8-5 | §2 still showed the pre-v5 resolution template unannotated, so a reader cannot tell which is current | **Fixed** — §2 now carries a note pointing at §21 |

### The pattern, eight rounds in

R8-1 is the one worth carrying. Round 7 closed a *silence* by adding an alert; round 8 found that
the alert fires on a routine event, which would have taught the operator to mute it — converting a
fixed silence into a worse one. Every previous relocation moved a hazard between mechanisms. This
one moved it between **a system property and a human one**: the alert is technically correct and
practically useless, and nothing in the code would ever have shown that.

---

## 23. v5.3 — the house boundary gets hysteresis

Every *room* decision had exit-only hysteresis from v3 onward. The *house* decision never did: it
was a bare comparison of the outdoor reading against two thresholds, with nothing damping it.

The operator hit this on 2026-09-20. Outdoor climbed past `heat_below` (17.0) to 17.3 — a margin of
0.3 °C — and the whole house flipped from heat to shoulder, taking a room that had just been
switched to air-filter mode with it, from `heat` to `fan_only`.

That instance was benign, but the shape is not: a reading that wanders either side of the line
flips the season, and with it every air-filter room, one cloud round trip per crossing. Walked
against the morning's real readings:

| | old rule | new rule |
|---|---|---|
| at outdoor 17.3 | flips to shoulder | holds heat |
| at outdoor 18.1 | shoulder | shoulder |
| on a day hovering at 17 | **8 mode flips** | **0** |

Entering a season uses the bare threshold; leaving it requires clearing the threshold by the
hysteresis margin. The previous mode is remembered in `input_select.climate_house_mode`, whose
options are ordered **shoulder first** so a reset defaults to the season that does nothing — the
min-default hazard, applied deliberately this time. If the helper holds anything unexpected the
expression falls through to the memoryless comparison, so a bad value costs stickiness, never
correctness.

It reuses `climate_hysteresis` rather than adding a knob. The coupling is real and deliberate:
widening room hysteresis also makes the season stickier.

---

## 24. The automation blamed the operator for its own command

This is the most instructive bug in the whole series, because it was found by the operator, in
production, and the automation's report of it was actively false.

**What they saw.** A push notification saying a unit had been changed at the wall and that control
was backing off for two hours, plus a manual hold on the Living room. They had touched nothing.

**What happened.** When the loop commands a unit, the unit obeys about **1.5 seconds later**. The
human-detection test asked:

```
unit_moved := lc < since_cmd        # did the unit change AFTER we commanded it?
```

A unit that *obeys* changes state a moment after the command, so its `last_changed` is permanently
a hair more recent than our command stamp. **`lc < since_cmd` is therefore true for ever after any
successful command**, not briefly.

It stayed hidden for four versions because `human_moved` also requires `not mode_ok`, and a command
that succeeded leaves the mode matching. The two halves could not be true together — until the
*wanted* mode changed for an unrelated reason. The operator switched an air filter off, so a room
holding `fan_only` should have gone `off`; `mode_ok` went false while `unit_moved` was still stale
from our own command. The automation stamped a two-hour hold and told the operator they had done
something they had not.

**The fix** subtracts the settle window:

```
unit_moved := lc < since_cmd - settle
```

which asks the right question: did the unit change **more than one cloud round trip** after we
commanded it? Our own command landing 1.5 s later cannot qualify. A person pressing a button
minutes later always does. Verified against the live data at the time: old rule `True`, new rule
`False`, and a simulated wall change 100 s ago against a command 900 s ago still `True`.

**This is the third appearance of one idea** — the automation reading its own command as somebody
else's doing. M1 caught it on the in-flight command. R4-2 caught it on the divergence counter. This
is the first time it has been the *successful* command, which is why none of the previous fixes
covered it. The lesson worth carrying: *a command that works still leaves evidence, and evidence of
our own action must never be counted as evidence of someone else's.*

A secondary observation from the same incident: a state-triggered change arriving inside the settle
window is evaluated but not acted on, so it waits for the next tick — up to ten minutes. Correct
under the in-flight rule, but the operator experiences it as the switch not working. Recorded, not
changed.

*Experienced in practice on 2026-09-23, and reported as "the toggles do not trigger the
automation".* The office air-filter toggle fired its run 1.4 s after it was pressed and the run
declined to act, because our own command to that unit was 84 s old against a 240 s settle. The unit
moved 4 m 32 s after the press. See the re-open note below.

**The gap the fix opens, accepted 2026-09-20.** Subtracting `settle` buys correctness at the edge of
the window: a person who presses a button at the wall *inside* the settle window, immediately after
we commanded that same unit, now falls outside the test and is not detected as a manual override —
the loop reads their change as its own command landing and may correct them on the next tick. The
old rule caught that case, at the price of the false holds in this section.

The operator's call: **not worth guarding.** It requires someone to be standing at a specific unit
in the ~120 s after the automation happened to command that same unit, which is a coincidence rather
than a pattern of use, and the cost of being wrong is one corrected setting rather than an unsafe
one. Re-open it if a hold is ever missed in practice.

### The re-open condition fired — 2026-09-23 — and the acceptance was re-affirmed

**A hold was missed in practice.** The operator meant to switch the living room off by hand and hit
the office instead. Evidence, all from live history:

| local time | event |
|---|---|
| 11:59:44 | office air filter **on** → automation commands office `heat`, `cmd` stamped 11:59:46 |
| 12:00:23 | office unit **off**, by hand — 37 s after our command |
| 12:05:43 | automation commands office `heat` again |

`input_datetime.climate_manual_until_office` still read 2026-09-19 and
`input_select.climate_hold_reason_office` still read `none`. No stand-down, no hold, no
notification — the press was invisible, and the room was put back exactly as this section predicted.

**Two things the 2026-09-20 acceptance got wrong, both making the gap larger than priced.**

**1. It is permanent, not delayed.** The phrasing "is not detected" reads as *not detected yet*. It
is not. Write `p` for the press, `c` for our command, `t` for the moment of evaluation. The test is

```
lc < since_cmd - settle   ⟺   (t − p) < (t − c) − settle   ⟺   p > c + settle
```

`t` cancels. Whether the press is visible depends only on `p` and `c`, so a press inside the window
is invisible at 12:05, at 12:15, and at every evaluation thereafter — `lc` and `since_cmd` grow
together and the inequality never turns over. Waiting does not rescue it; nothing does.

**2. The coincidence argument does not hold for a toggle.** The acceptance priced "someone standing
at a specific unit in the ~120 s after the automation happened to command that same unit" — two
independent events meeting by chance. On the dashboard they are not independent. **Flipping an
air-filter toggle is itself what makes the automation command that unit**, which opens the blind
window on precisely the unit the operator is about to touch next. The chain is causal, and it is
therefore *most* likely to fire exactly when someone is actively working the climate controls —
which is when a missed hold is least excusable. The window is also **240 s** today, not the ~120 s
the acceptance was reasoned against, so the exposure is twice what was priced.

**The operator re-affirmed the acceptance on 2026-09-23**, with both corrections on the table and
two closing options offered (shorten `settle`; or make the detector compare *what* the unit changed
to rather than only *when*, test-first). The cost is still one corrected setting, never an unsafe
one, and safety limits are unaffected in every case. **This is a priced, re-confirmed risk, not an
oversight — do not re-derive it.** The one thing that would change the answer is a missed hold whose
consequence is not merely "the automation put it back": a hold missed while somebody is airing a
room in winter, say, where the correction fights a person with the window open.

**What is NOT the explanation, and was checked.** The report that arrived with this incident was
that the automation needed triggering on every change of the *automatic climate*, *maintain* and
*air filter* toggles. It already is: trigger block 2 names `input_boolean.climate_auto`,
`climate_safety_always`, all five `climate_room_*` and all five `climate_air_filter_*`. Both office
air-filter presses produced their own trace — runs at 12:01:10.686 and 12:01:11.351, ~100 ms each.
The toggles fire; what the operator experiences as a dead switch is the `in_flight` suppression
described two paragraphs above, and the exit hysteresis described in §4: switching the living-room
filter off at 12:00:11 did **not** stop the room, because at 22.9 °C against a 22.0 target it was
still inside `target + hyst` (24.0 °C) and a room already heating stays heating to the top of its
band. Both behaviours are correct and both read, from the outside, as the switch doing nothing.

This is the shape of every trade in this document worth restating: the fix is not free, the price is
named, and the decision to pay it is recorded next to it rather than discovered later by whoever
wonders why the window has a hole in it.

---

## 25. Round-9 review

Review artifact `review-20260919-e3a6.md`.

| # | Finding | Status |
|---|---|---|
| **1** | The boot grace made the blackout alert a **second consumer of `climate_ha_started`**, the same stamp the restart guard reads — and the two need *opposite* things from it. A stale stamp makes `uptime` enormous, defeating the restart guard *and* making the suppression pass trivially, re-arming the cry-wolf it was added to stop. A spurious mid-run write makes `uptime` tiny, disabling human detection *and* silencing a real blackout | **Fixed.** The grace is keyed to how long *that room's own resolved sensor* has been unusable. **This claim was wrong and round 10 withdrew it** — the threshold was still a flat 600 s, and `last_changed` resets at a restart exactly as the stamp does. Superseded by the per-room stamp in §26 |
| 2 | 600 s was an unvalidated constant, and it violated the rule this design coined — *a throttle must be keyed to the event it throttles* | **Fixed by the same change.** The review was right that v5.2 broke v4.3's own rule |
| 3 | The offset bounds encode an unmeasured assumption; the AC check is one-sided and would miss a wrong-sign entry | **Partly rejected.** Wrong sign is **unreachable**: `climate_ac_sensor_offset` is bounded −4…0, so a positive value cannot be entered. The TRV bound stands because the heating gate means the offset only applies while the radiator is *cold*, where a 3 °C valve bias is not plausible |
| **4** | The plausibility check **notified but still applied** the bad offset, so a fabricated reading could still drive the safety band | **Fixed.** An implausible offset now makes the resolved sensor distrust that source and fall back to the calibrated probe |
| **5** | The dashboard split honoured "do not move the symptoms out of sight" for the 2025-era symptoms and broke it for every symptom added since — blackout, stale stamp, calibration, valve drift were phone-only | **Fixed.** All four now render on the family view |
| 6 | R8-3 (household mean hides a cold room) leans on a per-room alert that R8-1 made boot-fragile | **Open**, and the dependency is now weaker since the grace no longer depends on the stamp |
| 7 | R8-2 source-step churn is invisible to the breaker because every oscillating command is obeyed | **Open**, still gated on the bedrooms being disabled |
| 8 | Stale header (2026.9.2), revision table out of order | **Fixed** |

Round 9 predicted the relocation correctly and in the right place. It did not find §24 — the
operator did, an hour later, from a notification that accused them of something they had not done.

---

## 26. Round-10 review, and v5.4

Review artifact `review-20260920-fa8f.md`. The round was told not to re-derive the settle-window
gap the operator had already accepted, and to find what else the v5.3 fixes hid. It did.

Every finding below was re-checked against the live instance before being actioned, because the
reviewer had only this document. Two of its predictions were **wrong about the code and right about
the document** — the behaviour was already safe and the doc simply did not say so. That distinction
is worth keeping: a review of a design record can only find what the record claims.

| # | Finding | Verified against live state | Status |
|---|---|---|---|
| **R10-7** | An implausible offset makes the resolved sensor distrust the **TRV**, but the fallback still applies `ac_offset` **ungated**, so round 9's fix is reopened through the fallback path | With `ac_offset = −9` the Bedroom's real 24 °C probe emitted **16.0 °C** — below the 18 °C away floor, so the safety band would have started heating a warm room on a fabricated number | **Fixed** |
| **R10-6** | The blackout grace was *relocated*, not fixed: `last_changed` resets at a restart exactly as the shared stamp did, and every `unknown`↔`unavailable` flap resets it too | Confirmed on all three traces | **Fixed** |
| **R10-1** | A unit that changes *itself* is classified as a person | Command 3600 s ago, unit self-changes 30 s ago → hold + accusation. **The old predicate did this too** — the reviewer called it newly opened; it is pre-existing, previously drowned in the permanently-true bug | **Fixed** (the claim, not the behaviour) |
| R10-3 | Widening room hysteresis erodes the house shoulder | Arithmetic right, scale wrong: the live band is **17→28, 11 °C wide**, not the 17→20 this document showed. Erosion needs 5.5, elimination 11, against a hysteresis of 1 | **Guarded** — config health warns at half the shoulder width |
| R10-5 | Exit-hysteresis can pin the house when the band is inverted, regressing P8 | **Wrong against the code.** The inverted-band branch is tested *before* `prev` is consulted, so it falls to shoulder unconditionally | Doc fixed (§2) |
| R10-4 | A dead outdoor sensor either loses the pin or freezes the season, and the doc does not say which | **Already safe** — same branch-order argument; the dead-sensor test also precedes `prev`, and the write-back clears the memory | Doc fixed |
| R10-2 | `settle` does three jobs whose correct values differ; raising it for cloud latency silently widens the human- and fault-detection dead zones | Confirmed. Also: `may_act` **does** include `not in_flight` in the code — the §11 pseudocode omitted it, which is what made the document contradict itself | **Open**, doc fixed |
| R10-8 | `climate_ha_started` still feeds the restart guard, so R6-1.1 is only half closed | Confirmed | **Open** |
| R10-9 | The outdoor sensor is not a state trigger, and the new house-mode helper has no symptom | Confirmed — no `climate.*` or outdoor entity appears in the trigger list | Symptom **added**; trigger gap **open** |
| minor | Revision table still out of order after R9-8 claimed it fixed | Confirmed — v5.1–v5.3 sat between v3.3 and v3.4 | **Fixed**, sorted properly this time |

### R10-7 — distrust has to be symmetric or it is not distrust

Round 9 added a plausibility check and had the resolved sensor *refuse* an implausible source rather
than apply it. It applied that refusal to exactly one of the two sources. The fallback kept consuming
`ac_offset` unconditionally, so a bad AC offset fabricated a reading through the path that exists
precisely for when the primary has failed.

All five resolved sensors now gate **both** sources. If every source for a room is untrustworthy the
sensor emits nothing, which resolves to the existing `skip` sentinel: command nothing, and let the
blackout alert say so. **Refusing to answer is a valid answer; inventing one is not.**

The blast radius is why this mattered: `ac_offset` is a single global helper and the probe is the
*last-resort* source for every room. One bad number took out the fallback for all five rooms at
once. The config-health notice now says what has been switched off rather than that a number looks
odd.

### R10-6 — the third clock, and why the first two were the wrong kind

This grace has been keyed to three clocks, and the progression is the lesson:

1. **`uptime` from the shared restart stamp** (v5.2). Round 9 killed it: one helper gating two safety
   mechanisms that need opposite things from it.
2. **The resolved sensor's `last_changed`** (v5.3). Looked stamp-free, and §25 claimed it "lasts as
   long as a slow restore actually takes." Both halves were false. `last_changed` **resets at a
   restart** exactly as the stamp does, so a sensor dead for days came back from a restart with its
   grace re-armed. Worse, during a slow cloud restore the bedroom sensors flap between `unknown` and
   `unavailable`, and **every flap resets `last_changed`** — the age never reaches the grace, and a
   real blackout is suppressed *indefinitely*. A silence failure, strictly worse than the cry-wolf it
   replaced.
3. **A per-room `input_datetime`, written on the transition into unusable and cleared on the
   transition back** (v5.4). It has neither property: flapping between two unusable states does not
   touch it, because both sit on the same side of the only question it asks; and an `input_datetime`
   survives a restart with its value intact, so the grace expires on schedule instead of restarting.
   Two writes per outage rather than one per tick.

The threshold is still 600 s and this document no longer pretends otherwise. What changed is that
600 s is now measured from **the event being throttled** — the rule §16 coined and v5.2 broke.

The sentinel deserves its own line. "Never been bad" is stored as the year 2000 and tested as
`timestamp > 1e9`, not as `none`, because a freshly created `input_datetime` reports **today 00:00**
and is never `none` — a value that is plausible, wrong, and would read as "bad since midnight." The
fail direction is deliberately the safe one: an unseeded helper makes the alert arm early, never
late.

### R10-1 — the automation was never in a position to make that claim

`human_moved` is now `external_moved`, and the notification no longer says the operator changed
anything.

The predicate can see exactly one thing: the unit changed state for a reason that was not our
command. It cannot distinguish a person at the wall from the Samsung app, a cloud push, a timer on
the unit itself, or a power restore — and there is no presence signal in this flat that could. The
name asserted a fact the code could not establish, and the notification repeated that assertion to
the operator, which is how §24 produced a message blaming them for something they had not done. The
honest response is to report what was observed: *this unit is in a mode we did not ask for, something
outside the automation is driving it, backing off.*

**The behaviour is unchanged and that is deliberate.** Backing off is correct whatever moved the unit
— if something else is driving it, fighting it is wrong regardless of whether that something has
hands. Only the claim was wrong, so only the claim was fixed.

One correction to the review: it presented this as a door the §24 fix opened. It was not. The old
predicate classified self-changes the same way; the permanently-true bug simply hid them. The fix
made the predicate selective, which made a pre-existing misclassification visible rather than
creating it.

The naming point generalises past this automation. **A variable name is an assertion, and a name that
claims more than the code can know will eventually be repeated to a human as fact.**

### Still open after round 10

- **R10-2.** `settle` does three jobs — in-flight window, command-echo dead zone, config-health lower
  bound — and the echo needs seconds where the round trip needs minutes. Raising it for cloud latency
  silently widens the human- and fault-detection dead zones in proportion. Splitting it is the right
  fix and is not done.
- **R10-8.** `climate_ha_started` still feeds the restart guard, so R6-1.1 is only half closed.
- **R10-9.** The outdoor sensor is not a state trigger, so a season crossing waits up to ten minutes.
- **R8-2, R8-3, R9-6/7**, unchanged, still gated on the bedrooms being disabled.

---

## 27. Round-11 review, and v5.5

Review artifact `review-20260920-2a65.md`. This round found that **my round-10 fix made the system
less safe**, and it is the most important finding in the series so far, because it is the first time
a fix traded a bounded failure for an unbounded one.

| # | Finding | Verified against live state | Status |
|---|---|---|---|
| **F11-1** | Symmetric distrust converts a *wrong number* hazard into a *no protection* hazard. `skip` is tested above every safety branch, so a room with no reading loses its frost and cat floors too | Confirmed, and worse than stated. `ac_sensor_offset`'s slider reaches **−4.0**, past the −3.5 line, in one drag; and the bedrooms' TRV is distrusted whenever the radiator is driving, so **in heating season the probe is their only source**. One bad slider → three rooms with no safety floor, in the weather it exists for | **Fixed** |
| **F11-3** | v5.4 silently dropped the boot grace | Confirmed. After a restart the sensors come up `unknown`, the new clock arms, and any cloud restore slower than 600 s cries wolf — the R8-1 shape, re-armed and unstated | **Fixed** |
| **F11-4** | A unit that self-changes on a recurring timer is invisible to *both* detectors and held in a rolling hold forever | Confirmed: every external move resets the breaker counter, and during the hold the room is `manual` so `active` is false and the breaker cannot count at all | **Fixed** |
| F11-8 | A self-change *inside* the settle window is read as our own command, so the breaker blames the unit for an external override | Confirmed. Bounded and visible, but mislabelled | **Documented**, open |
| F11-2 | The arm/clear steps never run when the automation does not fire, so an outage inside a comfort-off window is never alerted | **Mostly wrong.** The condition is `climate_auto OR climate_safety_always`, and safety_always is on, so the loop runs regardless of comfort. The residue needs *both* off — a state config health already shouts about | Doc noted |
| F11-5 | The new guards can cry wolf, and the config-health channel has no throttle | **Half right.** The `input_select` transient point is real and is fixed. The fatigue point is not: this check writes one notification with a **fixed id**, so it replaces rather than stacks, and never pushes to a phone | Transient **fixed** |
| F11-6, F11-7 | §19 prose stale (the stamp now has one consumer); §4 helper table missing the new helpers | Confirmed | Doc fixed |

### F11-1 — the direction a thing fails in matters more than whether it fails

Round 9 said: do not apply an implausible offset. Round 10 implemented that as: refuse the source.
Round 11 showed refusing the source is worse than applying the bad number, and the reason is the
precedence order this design has had since v3:

```
        skip  (no usable reading)      ← tested FIRST
        frost / away floor / away ceiling
        manual hold
        comfort
```

`skip` sits **above** the safety band. That is correct — you cannot act on a reading you do not
have — but it means *anything that destroys the reading also destroys the floor*. v5.4 put a single
global configuration number on that path.

Compare the failure directions with the live numbers. The Bedroom probe reads 25; the true room is
about 23:

| | emitted | against an 18 °C floor |
|---|---|---|
| v5.3, applied the bad offset (−9) | 16.0 °C | heats a 23 °C room — wrong, wasteful, **fails warm** |
| v5.4, refused the source | nothing | no reading, no floor — **fails cold, silently** |
| **v5.5, substitutes the measured default (−2)** | **23.0 °C** | correct reading, correct decision |

`ac_sensor_offset` is bounded at or below zero, so a bad value can only ever subtract, which is why
v5.3's failure was always toward over-heating. That is a tolerable failure in a flat with cats and
water pipes. Having no reading at all is not.

**The fix is to refuse the number without refusing the source.** An implausible offset is replaced
by the measured default — −2 for the AC probe, 0 for the TRV — so the sensor keeps producing a
reading built on the best knowledge available, and config health says loudly which knob is wrong.
That satisfies what round 9 actually wanted (never act on a fabricated correction) without what
round 10 mistakenly paid for it (act on nothing).

**The review's own suggested fix was wrong, in the opposite direction.** It proposed falling back to
the *raw uncorrected* probe, reasoning that a probe reading ~2 °C high "over-heats, which is the safe
direction for a frost floor." It does not. A probe that reads high makes the room look *warmer* than
it is, so we heat *less* — raw would under-protect by exactly the bias. The sign matters, and it is
worth recording that a reviewer arguing correctly about failure *direction* can still get the
*sign* of a specific correction backwards. Checked against live values before implementing.

The general rule this earns: **when a guard sits above a safety interlock in a precedence order,
that guard must never be able to fire on a configuration value.** Configuration is the thing most
likely to be wrong and least likely to be noticed.

### F11-3 — two graces, two questions

v5.2 suppressed the blackout alert on `uptime`. Round 9 killed that. v5.4 replaced it with the
per-room clock and, without saying so, deleted the boot suppression entirely. Round 11 caught it:
after a restart the sensors come up `unknown`, the per-room clock arms on the first tick, and 600 s
later the alert fires — R8-1, back, for any cloud restore slower than ten minutes.

The two graces answer genuinely different questions and v5.5 keeps both:

- *Has this room been genuinely unreadable for ten minutes?* — the per-room stamp.
- *Is this just boot noise?* — `uptime`.

Round 9's objection to `uptime` does not apply now, and the reason is worth stating precisely: it
objected to `uptime` being the **only** gate, where a stale stamp made the suppression pass
trivially. Here it is ANDed with the per-room clock, so a stale stamp makes `uptime` enormous, which
simply **stops suppressing** and lets the per-room clock govern — the safe direction. A spurious
mid-run write delays a genuine alert by at most 600 s. Verified across all four cases.

### F11-4 — a diagnosis, not a new policy

The predicate cannot tell a person from a unit-side timer (§26), so the hold stays: backing off is
right whatever moved the unit. But *recurrence* is observable even when *cause* is not, and the old
design was blind to it in a way that compounded:

every external move reset the breaker counter; during the resulting hold the room is `manual`, so
`active` is false and the breaker could not count at all; the hold expired; the timer fired again; a
fresh hold was stamped. A unit with its own hourly schedule sat permanently outside comfort control
while the operator got an identical "backing off" notice each time and was never told it was
recurring.

`r.ext` records when the last external change happened. A second one inside six hours escalates the
same notification to a different message naming the likely causes — a timer set on the unit, a
recurring power interruption, a failing control board. The hold behaviour is unchanged. This adds a
diagnosis, not a policy.

### Still open after round 11

- **R10-2 / F11-8.** `settle` does three jobs, and the command-echo dead zone it provides means a
  unit self-change *inside* 240 s of our command is read as our own command — so the breaker counts
  it as a unit fault rather than an external move. Bounded and visible, but mislabelled.
- **R10-8.** `climate_ha_started` still feeds the restart guard. It now has that one consumer.
- **R10-9.** The outdoor sensor is not a state trigger, so a season crossing waits up to ten minutes.
- **F11-2 residue.** With *both* master switches off nothing runs, including the stamps — the state
  config health already calls out as fully unprotected.
- **R8-2, R8-3**, unchanged, still gated on the bedrooms being disabled.

---

## 28. Round-12 review, and v5.6

Review artifact `review-20260920-3ff4.md`. Round 11 found my fix made things worse. Round 12 found
the *replacement* fix had an unexamined direction — and it is the same mistake twice, which is the
most useful thing in this document.

| # | Finding | Verified | Status |
|---|---|---|---|
| **F-1.1** | The failure-direction analysis in §27 is one-sided. It covers the operator *over*-correcting; it never covers the operator **correctly** setting a large offset that the plausibility check then rejects and replaces with a smaller one — which under-corrects and **fails cold** | Confirmed. The rejectable-but-in-range window is `[−4.0, −3.5)` — **five reachable slider positions** silently overridden. A unit genuinely reading 4 °C high, correctly set to −4, was read 2 °C warm than truth | **Fixed** |
| **F-1.5** | The whole F11-1 safety case rests on config health, which §27 itself says never reaches the phone | Confirmed | **Fixed** |
| **F-4.2** | The recurrence text asserts "the unit keeps changing itself" and lists only equipment faults — the R10-1 over-claim, reintroduced one section later, in the opposite direction | Confirmed | **Fixed** |
| **F-4.3** | A person adjusting their own AC twice in an afternoon is told their hardware may be failing | Confirmed | **Fixed** |
| **F-4.4** | The escalation shares a notification id with the per-event message, so an ordinary later change overwrites it | Confirmed | **Fixed** |
| F-1.7 | Independent check of my rejection of the "raw probe" proposal | **Confirms I was right**, and goes further: substitution fails warm for all three bedrooms while raw fails cold for all three, so it dominates raw regardless of which room | — |
| F-3.1 | The ANDed two-grace is safe in both directions | **Confirms the argument** | — |
| F-3.2 | …but `climate_ha_started` has two consumers again, so R10-8's eventual fix must touch both or the grace silently breaks | Confirmed | **Documented** in the code |
| F-1.6, F-4.1, F-4.5, F-3.3 | Substitution leans on A11; 6 h is unvalidated; a unit cycling faster than `settle` evades the recurrence detector; "verified" claims should show their cases | Confirmed | Documented; F-4.5 **open** |

### F-1.1 — I made the same mistake twice, in opposite directions

Round 11 caught me trading a bounded failure for an unbounded one. The fix I wrote to correct it has
the identical flaw, mirrored. Both times I analysed one direction of a two-directional hazard and
declared the fix safe.

- **v5.4:** analysed "what if the offset is wrong" → refuse the source → never analysed that refusing
  destroys the reading, and the reading is what the safety floor stands on. **Fails cold.**
- **v5.5:** analysed "what if the operator over-corrects" → substitute the default → never analysed
  that the operator might be *right* and the check wrong. **Fails cold**, again, for the five slider
  positions between −4.0 and −3.5.

The concrete case: a unit whose return-air probe genuinely reads 4 °C high. The operator measures it
and sets −4.0, which is inside the helper's own range. v5.5 rejected that correct value, substituted
−2, and read the room **2 °C warmer than it is** — so heat came late, exactly the silent cold
failure v5.5 existed to prevent.

**The fix is to delete the check.** The AC helper's range is `[−4, 0]`. That range *is* the
plausibility envelope: a wrong sign is unreachable, and a wrong magnitude is bounded at 4 °C and
errs toward heating. The −3.5 line rejected nothing unsafe — it only created a way to override a
legitimate value. An in-range offset is now always honoured.

What replaces it is a *report*, not an override: sitting exactly at the helper minimum is what a
never-set helper reads, so that is called out — while the value is still used, because honouring it
fails warm.

**The TRV check stays**, and the asymmetry is the point. Its range is `[−5, 5]`, `−5.0` was a real
incident, and the offset only applies while the radiator is **cold**, where a valve bias above 3 °C
is not physically possible. There the check tests something the range does not.

> **The rule, stated so the third instance does not happen.** A plausibility check earns its place
> only when it rejects values the helper's own bounds allow *and* physics forbids. If the bounds
> already exclude everything unsafe, an extra check cannot improve safety — it can only override the
> operator. And whenever a guard replaces an operator's value with the system's own, **work both
> directions**: what if the operator is wrong, *and* what if the check is wrong.

### F-1.5 — a silent override of an operator's value has to leave the building

§27's safety case was "bounded-warm failure plus a loud config-health notice," and §26 had already
recorded that config health never pushes to a phone. Bounded-warm is only bounded if somebody
notices.

A calibration offset is the one value that moves the safety band, the dashboard and every aggregate
from a single place. When one is being overridden or sits at a never-set default, that now pushes to
the phone, throttled to `retry_throttle` off its own stamp — a throttle measured against the thing it
throttles, per §16.

### F-4.2 / F-4.3 / F-4.4 — I re-broke R10-1 one section after writing it

§26 removed a notification that told the operator they had changed a unit, on the principle that
*a name that claims more than the code can know will eventually be repeated to a human as fact*.
§27's escalation then said **"the unit keeps changing itself"** and listed only equipment faults.
`external_moved` cannot tell a person from a timer — §26 says so explicitly — so the escalation
asserted a cause from a predicate that cannot establish one. Same error, opposite direction, one
section later.

It now reports what is observable — twice within N hours — and puts the innocent explanation
**first**: if somebody is using the remote or the app, nothing is wrong. Only then does it name the
equipment causes, for the case where nobody is.

It also has its own `notification_id`. Sharing one with the per-event message meant an ordinary later
change overwrote the recurrence notice, so the rarest and most diagnostic signal was the one most
easily erased.

### The four grace cases, shown (F-3.3)

Round 12 is right that "verified" should show its work:

| `uptime` | room unusable for | `no_temp` | why |
|---|---|---|---|
| 120 s | 700 s | **false** | boot noise, suppressed |
| 5000 s | 700 s | **true** | genuine, fires |
| 5000 s | 120 s | **false** | per-room grace still holding |
| enormous (stale stamp) | 700 s | **true** | a stale stamp cannot suppress — it only stops suppressing |

### Still open after round 12

- **F-4.5 (new).** A unit cycling faster than `settle` (240 s) is read as our own command, so
  `r.ext` is never stamped and the recurrence detector cannot see it — the new visibility path
  inherits the settle blind spot and can be evaded by exactly the fast fault it was built to surface.
- **F-1.6 / A11.** Per-room calibration. The substitution that remains (TRV) falls back to a value
  this document records as unmeasured.
- **F-4.1.** 6 h is a judgement, not a measurement; now stated as such in the code.
- **R10-2 / F11-8, R10-8** (now with F-3.2's coupling noted in the code), **R10-9**, **R8-2**, **R8-3**.

---

## 29. Round-13 review: the closing round

Review artifact `review-20260920-c720.md`. **The first round in the series that
found no new open item of its own in the automation** — and the first whose most
valuable finding was about the *tests* rather than the code.

### v5.6 stands

The F-1.1 deletion was checked and upheld, including the question it was most
exposed on: *is deleting a safety check ever right?* Yes — when the check guards
a value the bounds already exclude and its only effect is to override a correct
operator input. The asymmetry between the two offsets holds, on three grounds
the AC case lacks: the TRV range admits a wrong sign, `−5.0` was a real incident,
and the offset applies only while the radiator is **cold**, where a bias above
3 °C is physically impossible. That is the §28 criterion exactly — a check earns
its place when it rejects what the bounds allow *and* physics forbids.

F-1.5 and F-4.2/3/4 were confirmed as closing real defects without reopening the
set, and no prior finding regressed.

Two items recorded rather than fixed:

- **`retry_throttle` now has a fourth consumer** (breaker re-arm, safety throttle,
  alert throttle, and now the calibration push). The "one interval, named" rule
  still holds, but changing it now also changes how often the operator hears
  about a bad calibration. Name it when the interval is next revisited.
- **The TRV substitution still falls back to an unmeasured default** (0.0). Correct
  today because the heating gate means it only applies to a cold radiator — and
  the same "substitute a value we have not measured" shape that F-1.1 attacked on
  the AC side. It goes live the moment radiators run. On the heating-season list.

### The test suite is a regression net, not a discovery tool

This is the finding worth carrying. The suite is an **expression-level** oracle:
it evaluates decision expressions against supplied inputs. It has no step order,
no second evaluation after a write, no restart, and no triggers. The review
mapped every round's headline bug against it, and the result is uncomfortable
in the right way:

> **It would not have found the two bugs that mattered most** — §24 (the
> automation blaming the operator for its own command) and P1 (`last_changed`
> resetting at restart). Both are plumbing and persistence defects. It *would*
> have caught the four most recent findings, all of which were expression-level.

The trend that reveals matters more than the tally: **the suite's coverage rises
as the remaining bugs move out of the state machine and into the arithmetic, so
it is weakest exactly where this system has historically been most dangerous.**
Reporting "53 cases, all five shipped bugs detected" without that sentence would
manufacture the confidence the suite exists to replace. It is now the first thing
`tests/climate/README.md` says.

Two of the review's criticisms were actioned in the harness:

- **Substitution is a source-to-source rewrite and can change meaning, not just
  inject a value.** My substitutions happened to be type-correct — `states()`
  replaced by quoted strings, `is_state()` by bare booleans — but only by
  discipline; nothing enforced it. The harness now rejects a mismatched literal,
  and a case was added that only passes under a type-preserving rewrite (a source
  reporting `'unavailable'` must still travel the `| float(-999)` path to reach
  the skip sentinel). `mutate.py` now also proves both guards *fire*, since a
  guard that never triggers is indistinguishable from a broken one.
- **"The tests never contain the logic" was overstated.** The expected-output
  column encodes the intended behaviour as examples, and golden examples drift.
  The claim is narrowed to "never duplicate the *expression*", with the caveat
  stated.

The review's highest-value suggestion is **not** done: a thin *wiring* layer that
fires the loop and asserts side effects on the bookkeeping helpers, covering the
plumbing class. That is the one remaining gap worth building, and it needs care —
the standing rule forbids `automation.trigger`, which skips conditions and
actuates real hardware.

### Stopping criterion

Thirteen rounds, and the returns are now genuinely declining: R10 found three
real bugs, R11 one severe, R12 one, R13 none in the automation. **The review
cycle stops here.** Not on a calendar — resume when one of these fires:

1. **Heating season starts in anger** — sustained outdoor below `heat_below`,
   radiators running. Highest priority: *the heating paths have never run under
   load*, and the open findings cluster there (A11/F-1.6, R8-2, the TRV
   unmeasured default, the untested heat actuation discipline).
2. **Before enabling the first bedroom** — not after. R7-2 and R8-2 are
   explicitly gated on this, and the suite gives false comfort against exactly
   the class that then goes live.
3. **Any observed misbehaviour** — a false or missing notification, an
   unexpected hold, a unit started in the wrong mode. §24 is the model: the
   operator found it, and no review round would have.
4. **A HA major-version bump or a SmartThings/Tado integration change** — P1 was
   triggered by an auto-update, and the restart-guard and grace logic is
   version-sensitive.

The state machine has converged for the cooling and shoulder paths that have
actually run. The remaining risk is concentrated in the unexercised heating
paths and in the plumbing class the suite does not cover — so the next review
budget is worth more spent on the first cold week with a bedroom enabled than on
another round now.

---

## 30. v5.7 — the units now switch themselves off, and v5.8 — the safety dispatch hole it exposed

The operator enabled the ACs' own presence-based power saving: a unit powers down after its
room has been empty for a while. Their instruction was exact — *"make sure that this wouldn't
count towards wall overrides."*

It would have. Walked against the live expressions before changing anything: unit goes `off`
while we want `heat`, `lc` is recent, our command is older than `settle`, so `unit_moved` is
true and `mode_ok` is false. **`external_moved` fires — a two-hour hold and a push telling the
operator they changed a unit they had not touched.** That is the 2026-09-20 incident exactly,
re-entered through a feature they had just switched on.

And the obvious narrow fix is worse. Merely excluding it from `external_moved` makes it
`diverged` instead: the breaker counts it, and after three ticks the unit is "isolated" with a
notification. The automation would also keep re-commanding it, fighting the unit's own timer in
a slow loop.

### What the device tells us: nothing

There is no `hvac_action`, and the `drlc_*` attributes are utility demand-response, not this.

Area presence exists, and would be the *honest* discriminator — a unit that switches off while
its room is empty is power saving, full stop.

> **Correction, 2026-11-08.** The earlier text here said the house had no occupancy detectors
> and that the `magic_areas` sensors were hand-set placeholders awaiting hardware. Both are
> wrong for some rooms: the Bedroom has a real motion occupancy sensor, and the Corridor and
> Hallway have presence sensors. Those were **deliberately not used** by the control loop; the
> operator is to supply the rationale. The `magic_areas` aggregates are still not a
> substitute for them.
>
> The units' own presence power saving is trusted. It is slower to switch off than an empty
> room warrants, and the away safety band is **allowed to conflict with it** on purpose: the
> band re-commands a unit that the unit has powered down, and the operator accepts that. The
> conflict is recorded here so a reviewer does not reopen it as an oversight.

The shape-based rule below needs nothing beyond what exists, and it is the current design. The
open limitation remains: the design cannot resume a room when it is occupied again. Using the
existing occupancy sensors for that is a question for the operator, not something the rule
below decides.

### The discriminator is the shape of the change, not its cause

Power saving **always ends at `off`**. It never selects another mode and never moves a setpoint.

```
unit changed to 'off'        →  STAND-DOWN   quiet hold, no push, no breaker, do not re-command
unit changed to any other    →  OVERRIDE     hold + notification, exactly as before
```

A person switching the unit off by hand also lands in the quiet path. **That is the better
error**: they just pressed off, they do not need to be told why the automation stopped. Wall
detection still works for every change that selects a mode, which is the case it can actually
establish.

**The hold mechanism is unchanged**, deliberately — back off, let safety still win, expire. The
right response to *"something else is driving this unit"* is the same whatever the something is.
Only the claim and the paging differ. A UI notification remains so a room that stops heating is
still explainable; `r.ext` is not stamped, because a recurrence of the operator's own power
saving is expected behaviour rather than a fault worth escalating.

~~Safety is untouched and was verified: `skip > frost > away floor > away ceiling > manual`.~~
**That claim was half right, and the wrong half was the one that mattered — see §31.**

**The known limitation.** Comfort control resumes when the hold expires, not when somebody walks
back in. With no presence input there is nothing to resume *on*, so a room re-heats on a timer
rather than on demand — and if it is still empty the unit will simply stand down again, which is
the correct outcome at the cost of one command. This is the part that gets better when the
detectors arrive.

### What the tests caught, and the order I got wrong

The suite went red **after** the change was deployed, which is the wrong way round and the
operator said so. Three of the four failures were real consequences of the change:

- `may_act` and `diverged` gained a new input. Cases that did not bind `standdown` rendered to
  template source instead of passing — the harness refusing to run rather than guessing.
- One case represented "a genuine external change" using `now_mode: off`, which is now precisely
  the *stand-down* case. It had to be re-expressed with an active mode.

The fourth was a harness limit: at 94 cases the single batched render reached ~52 KB and one
`UndefinedError` inside it poisoned the whole batch, so the sentinel split misaligned and an
unrelated health-risk case appeared to fail. Evaluation is now **chunked**, with a guard that
raises when a case renders to source. The lesson is the same one this document keeps learning:
*a test harness that fails confusingly will be misread as a code regression.*

---

## 31. v5.8 — a precedence order is a claim about the decision, not the dispatch

Round 14 asked whether a stood-down unit can reach a state the safety band cannot recover. It
can, it could before v5.7 as well, and §30's reassurance was the kind of claim this document
has spent fourteen rounds learning to distrust.

**What I checked, and what I skipped.** The mode law puts the safety branches *above* the manual
branch, so a freezing room that is stood down or overridden resolves to `heat`, not `manual`. I
verified that, wrote "safety is untouched", and moved on. But resolving the mode decides **what
we want**. `may_act` decides **what we send** — and there, `not external_moved` and `not
standdown` sat as top-level `AND`s while the `is_safety` bypass was buried inside the breaker
clause:

```
may_act := … and not external_moved and not standdown
           and (fail_count < breaker OR is_safety OR throttle_ok)
                                        ↑ the only safety bypass, in the wrong clause
```

So the frost command was **computed and never dispatched**, for as long as `unit_moved` stayed
true — bounded by `human_window`, about **20 minutes**. Verified against the live expressions:
room at 5 °C, unit stood down 5 minutes ago → `mode = heat`, `may_act = False`.

**This was pre-existing for `external_moved`, since v3.2.** v5.7 did not create it; it widened
it to a second trigger that now fires routinely, because the units power-save themselves several
times a day. A rare 20-minute hole became a frequent one, which is how a latent defect becomes a
live one.

The fix hoists the bypass:

```
may_act := … and not in_flight and not safety_throttled
           and (is_safety OR (not external_moved and not standdown))
           and (fail_count < breaker OR is_safety OR throttle_ok)
```

Safety still respects `in_flight`, because double-commanding is never right, and still respects
`safety_throttled`, which is a rate limit rather than a suppression. Both are locked by cases.

> **The rule, stated so it is not relearned a fifteenth time.** A precedence order is a claim
> about **the decision**. It says nothing about **the dispatch**. Every guard that sits between
> deciding and sending must be checked for whether safety passes through it — and "safety is
> untouched" is not a finding, it is a hypothesis, until a case proves the command is actually
> sent.

### Round 14's other findings

| # | Finding | Status |
|---|---|---|
| **F14-5** | Safety resolved but never dispatched under a stand-down or an override | **Fixed** — §31, with four cases and two mutations |
| **F14-1** | The rule is really *"any → `off` is silent"*, not *"power saving is silent"*. A power blip, a cloud push to off, or a failing board all take the quiet path | **Valid.** Named as accepted blindness below rather than implied away |
| **F14-3** | Not stamping `r.ext` means a unit cycling itself off pathologically is invisible to *every* detector — F11-4 re-opened for the non-power-saving causes | **Valid and open** — see below; the fix depends on a fact about the hardware I do not have |
| F14-2 | Stand-down reuses the manual-hold stamp, so the two are indistinguishable afterwards | **Valid**, deferred with F14-3 |
| F14-4 | Resume-on-expiry wastes a command per cycle; resuming on *the unit leaving `off`* would not | **Valid**, and blocked on the same hardware question |
| F14-6 | §30's title repeated the R10-1 over-claim at heading level | **Fixed** — the rule cannot know it was "itself" |
| F14-7 | Chunking is correct containment; the guard has its own failure modes | Partly actioned; see `tests/climate/README.md` |

### Accepted blindness, stated plainly

The stand-down path catches **every** cause that drives a unit to `off`: presence power saving,
a person pressing off, a power blip and restore, a cloud or SmartThings routine, a failing
control board. The rule cannot tell them apart, and it treats them all quietly.

That is a deliberate trade — optimise for the common case at the cost of visibility into the
rare one — and §30 presented it as no trade at all. It is a trade. The cost is that a unit
failing by repeatedly switching itself off is now invisible to the push, to the breaker, and to
the recurrence detector simultaneously. **F14-3 is open and is the most important thing left
here.**

### Answered, 2026-09-21: the unit does not resume on its own

> **"The AC won't power back on automatically as it appears, so you still control the climate
> controls."**

That settles both findings, and not in the direction F14-4 assumed.

**F14-4 is withdrawn.** The review proposed dropping the timer and resuming when the unit leaves
`off`, on the assumption that presence power saving turns the unit back on. It does not. The
hold expiry is therefore **not a wasted command — it is the only path back to comfort.** Remove
it and a room that power-saved would stay cold until somebody intervened by hand. The one
"wasted" command per cycle is the mechanism, not waste.

**A consequence worth naming, because it will be felt in winter.** With a two-hour stand-down
hold and no auto-resume, a room that power-saves at 14:00 and is occupied again at 14:10 does
not start heating until 16:00. In shoulder season nobody notices. In a cold snap it is the
difference between a warm room and a cold one, and it is the kind of thing that gets blamed on
the automation being broken when it is behaving exactly as designed.

There is no good fix without occupancy: a shorter hold means faster recovery *and* more cycles
of heating an empty room, which is the thing the operator enabled power saving to stop. The
trade is real and it is theirs to make — the hold duration is `climate_manual_hold_hours`.
**When the presence detectors land this stops being a trade at all**, which is the strongest
argument yet for finishing that work.

**F14-3 remains open, but is now solvable without presence.** If the unit does not resume
itself, then the shape of a *repeat* carries information the single event does not: after the
hold expires we command the unit on, and the question is how long it stays on.

- Presence power saving: the unit runs for its own empty-room timeout — tens of minutes — and
  then stands down. `since_cmd` at stand-down is large.
- A failing board, or a repeating power interruption: the unit drops out within seconds or
  minutes of being commanded. `since_cmd` at stand-down is small.

So `since_cmd` at the moment of stand-down separates the benign case from the pathological one
using data the loop already holds, with no new sensor and no guess about the hardware. That is
the proposed fix for F14-3 and it is **not yet implemented** — it needs a threshold, and picking
one before seeing a few real stand-down cycles would be inventing a constant, which §28 is about.
The instrumentation to choose it honestly is the next step: record `since_cmd` on every
stand-down and look at the distribution.

---

## 32. v5.10 — the exit the unit could never deliver

*2026-09-24. Found in production, not in review.*

> "check why living room heating is working pretry much all day"

### What was actually happening

Not what the complaint implies, and the distinction is the whole diagnosis. The living room AC
was **in `heat` mode** from 10:53 until it was fixed at 17:59. It was **not heating** for most of
that:

| window | energy |
|---|---:|
| 11:00–13:00 | **1.13 kWh** — genuinely heating, room 21.9 → 22.6 |
| 13:00–17:30 | **0.011 kWh** — about 3 W. Idle. |

The unit reached its own setpoint and stopped, exactly as a thermostat should. What never
happened was the automation turning it **off**.

### Why `off` was unreachable

The heat branch read:

```jinja
temp < target or (now_mode == 'heat' and temp < target + hyst) or filter_on
```

The second clause is exit hysteresis expressed as an **overshoot band above the target**: once
heating, keep heating until the room reaches `target + hyst`. With the operator's
`climate_hysteresis` at 2.0 and a target of 22, that exit wanted **24.0 °C**.

But the setpoint this automation commands is `target` — 22 — and the unit stops at its own
setpoint. **The room can only reach `target + hyst` if something other than the unit warms it.**
So the off branch was not merely rarely taken; it was unreachable by the system's own action.
It had in fact fired the previous afternoon, when solar gain pushed the room to 24.1.

The band was not wrong because it was set to 2. At the documented default of 1 the exit wanted
23 and was equally unreachable. **Raising the slider widened a hole that was already there**, and
it is the kind of bug a synthetic review does not find because every case it was tested against
straddled the entry threshold, never the exit.

Both other heating rooms were in the same state; the operator attributed the bedroom to an open
window, and the window explains why that room could not reach its target — but it would have sat
in `heat` regardless, for this reason, once it entered.

### The fix, in both directions

```jinja
heat:  filter_on or temp < target - (0 if now_mode == 'heat' else room_hyst)
cool:  filter_on or temp > target + (0 if now_mode == 'cool' else room_hyst)
```

Keep going until the room **reaches** its target; once stopped, wait until it drifts `room_hyst`
past it before restarting. The exit is now something the unit actually delivers, because it is
the same number the unit is commanded.

`v5.4` and `v5.5` each corrected one direction of a two-directional hazard and shipped the mirror
of the bug they were fixing. Four of the nine new cases are the cooling mirror, and one of the
three new mutations is the cooling mirror of the reintroduced bug, so a one-sided fix here fails
the suite.

### One slider was doing two jobs

`climate_hysteresis` governed both the **house season** exit band and this **per-room** exit band.
Raising it to widen the first silently widened the second. It is now split:

| helper | governs | range |
|---|---|---|
| `climate_hysteresis` | the house heat/cool season boundary, exit-only | as before |
| `climate_room_hysteresis` | the per-room re-entry deadband | **0.2**–3.0, step 0.1, seeded 0.5 |

**The minimum is 0.2 rather than 0 on purpose.** A zero deadband makes a room flap at its
setpoint, and the range is this system's established way of making an unsafe value unreachable —
"the range is the plausibility envelope", as §28 puts it about the AC offset. That is why no new
logic guards it and no test asserts it: the value cannot be entered.

The config-health notice was corrected in the same pass. It had said a low `hyst` means "rooms
will flap at their target", which stopped being true the moment the room band moved to its own
helper — a health check asserting something it can no longer know is the defect class this
document keeps naming.

### The 1 °C step does not apply here

The operator's caution, and worth writing down because it is a natural objection:

> "dont forget that the ac has a 1c step, doesnt discriminare betweem 21 and 21.5"

Correct about setpoints, and `room_hyst` is not one. It is compared against the **measured room
temperature**, which comes from the SwitchBot meter at 0.1 °C resolution, and decides only
whether the unit is switched on or off. Every commanded setpoint still goes through `set_target`,
which rounds to a whole degree and clamps to the unit's range — unchanged. A 0.5 °C deadband on
the measurement is meaningful even though a 0.5 °C setpoint would not be.

### Verified

- **Nine new cases, written before the change and failing against the live expression** — four
  red for the right reason, five green, because the cases that must *not* move are the guard
  against over-correcting. After the fix, 163/163.
- **Three new mutations**, all caught: the heat band put back above the target, the cooling
  mirror, and the deadband removed entirely.
- The fix was applied to a **copy** of `automations.yaml` first and the suite run against it via
  `HA_AUTOMATIONS`, before anything was written live.
- **In the house:** the living room AC went `off` at 17:59:01, on the first tick after the
  deploy, with the room at 22.6 against a target of 21.

### Not fixed here, deliberately

**The commanded setpoint carries no sensor bias.** The unit is told `target` while its own probe
reads 1–2 °C high, so the room settles slightly *below* what was asked for — the living room sat
at 22.6 against a target the operator had just lowered to 21, and the AC's own sensor said 23.
Operator's call, asked and answered: one change at a time, watch this one through some real
heating weather first. It touches every room and both directions, which is precisely the shape
that has gone wrong twice.

**The AC power sensors under-report badly.** `sensor.living_room_livingroom_ac_power` averaged
65 W across the hour in which the energy counter gained 743 Wh. The energy counters are the
trustworthy ones; the live power tiles and the Energy tab's AC meters understate reality. Noted
here because the meter ceilings in the retired room-views record (in git history) were set from this data.

## 33. v5.11 — an outdoor thermometer at the house

On 2026-09-24 the operator moved the Hue outdoor motion sensor — until then the front-door
motion sensor, paired under its IEEE address — onto the terrace, named it *Outdoor Motion*, and
asked for its temperature to drive the season decision, with the forecast as the fallback.

### One resolved outdoor sensor, like the rooms

The automation no longer names an outdoor source. `outdoor` reads `sensor.climate_temp_outdoor`,
a template helper in the same family as `sensor.climate_temp_<room>`, and the source order lives
there:

1. `sensor.outdoor_motion_temperature` — measured, at the house;
2. `sensor.house_temperature` — the forecast integration's current temperature, which was
   the only source before this change;
3. nothing — the helper goes `unavailable` and `outdoor` becomes the -999 sentinel, which the
   house decision already turns into SHOULDER (§3).

Step 3 is gated by the helper's **availability** template, not by rendering an empty state: the
radiation sensor showed that HA keeps the previous number when a state template renders empty.

### Staleness is Zigbee2MQTT's job, not the template's

A freshness test on `last_reported` looked like the obvious guard and would have been wrong. The
sensor reads in steps of about 0.14 °C, and HA's MQTT sensors skip the state write when a report
repeats the previous value, so `last_reported` does not move. On a still night a healthy sensor
can hold one value for hours; an age test would flip the house to the forecast — 2.5 °C away on
the first night — and back again when the reading moved.

Instead, Zigbee2MQTT marks **this device** unavailable after **180 minutes** with no message of
any kind (`availability.timeout: 180` on the device; the global default for a battery device is
25 hours). The device reports four clusters (temperature, illuminance, occupancy, battery) at
least hourly, so three missed hours is a dead sensor, not a quiet night. That arrives in HA as
`unavailable`, which the helper already falls back from, and it is visible on every card that
shows the sensor. The setting lives in the Zigbee2MQTT configuration, not in this repo.

### Not guarded, deliberately — morning sun (operator's call, 2026-09-25)

The sensor is mounted by an **east-facing window, so it takes direct sun in the morning** and will
read warm then. A warm-reading morning can take the house out of `heat` early (the `heat_below_out`
exit is 17 + house hysteresis). This is **accepted for now**: the operator intends to re-site the
sensor later, and asked for no sun guard in the meantime.

**Do not reach for the sensor's illuminance as the sun signal.** The operator's judgement: the lux
sensor is very sensitive and is better suited to tracking cloud cover than to telling "sensor in
direct sun" from "bright day". A gate keyed on it would fall back to the forecast on most bright days.
If a guard is built later, it is a check that overrides a sensor, so it gets the both-directions
analysis first.

The exposure is visible rather than hidden: the Climate tab's **Outside, 24 h** graph plots the value
in use, the terrace sensor and the forecast together, so the morning offset shows up as the
terrace line lifting away from the forecast after sunrise.

### Verified

- **Eleven new cases, written before the change.** Against the live system they failed for the
  right reason: first `sensor 'Climate temp outdoor' not found`, then — with the helper in place
  and the automation unchanged — the substitution guard refused the two automation cases because
  the automation still named the forecast. After the change, 174/174.
- **Four new mutations**, all caught: forecast first again, a 0 °C reading treated as missing,
  availability gated on the terrace alone, and the house reading the forecast directly again.
- `wiring.py`: every entity the templates name resolves.
- **In the house:** the helper read 13.12 °C (terrace) against a forecast of 10.6 °C at 00:40.
  Both are far below the 17 °C heat threshold, so the house stayed in `heat` and nothing actuated.

### Dashboards

Every card that showed the forecast temperature as "Outside" now shows the resolved sensor, and
the Climate status line says which source it is on (`terrace` / `forecast`). The one exception is
the Climate tab's outdoor graph, which deliberately plots all three — in use, terrace, forecast —
in the style of the "All rooms" graph, so the two sources can be compared. The Terrace area got
a generated room page and a Home tile (upper floor), whose label shows the outdoor temperature
and motion through the tiles' `special` hook — the terrace has no lights, AC or presence sensor
for the generic label to report, so the tile opens the page on tap instead of toggling lights.
The raw terrace reading carries `not_on_room_pages`, as every resolved room's inputs do.

## 34. v5.11 (cont.) — a real meter in Kids room 2

*The Matter tier was removed 2026-10-22 (§ "v6.1 — the Matter bridge decommissioned").*

On 2026-09-25 the operator moved the second SwitchBot Meter Pro — the one that had sat unplaced on
the admin page — into Kids room 2. The room's resolved sensors now use the same four-tier chain as
Kids room 1 (§ "A real instrument in Kids room 1"): the meter over BLE, the same meter over Matter
through the hub, the TRV only while live and cold (plus the TRV offset), the AC probe (plus the AC
offset). Humidity follows the same order without the radiator gate.

The templates were derived from Kids room 1's by substituting entity ids, not rewritten, and checked
before deploy against a patched copy of `core.config_entries` (`HA_ENTRIES`): nine new cases, red
first ("substitution never matched" — the helper did not read the meter), 183/183 after. One new
mutation (the meter tier dropped) is caught by two cases.

The automation needed no change: it reads `sensor.climate_temp_<room>` and nothing else. The room
list's `sensor` / `fallback` keys are read by nothing (checked); they are stale for both kids'
rooms and are left for a separate clean-up rather than bumping the automation for dead data.

## v6 — radiators first, morning warm-up (2026-10-11)

Tado now runs the gas boiler per zone instead of the boiler running on a single thermostat, so the
radiators are an efficient, silent heat source. The operator asked to use them, especially at night
("more silent, and the windows aren't fogging due to convection of hot air"). Decided with the
operator: **Home Assistant sets the radiators** from the rooms' existing day/night targets; **by day
the radiator holds and the AC only boosts**; **at night the AC heats a radiator room only for
safety**; Tado is on the **free API tier** (≈100 cloud calls a day for the account).

**What changed, and the invariant it replaces.** Until v6 the boiler and the Tado valves were never
commanded — the "no fight" property rested on the operator keeping valve setpoints below the AC's
(M6). v6 commands the valves, so the two heat sources are coordinated explicitly instead:

- **AC loop** (`automation.climate_maintain_per_room_targets`), per room with a radiator (`r.rad`),
  heating season only: at night `off` for comfort (the safety branches above it still heat); by day
  it starts only when the room is `input_number.climate_ac_boost_below` (1.5 °C) behind and hands
  back at `target − room_hyst`. Rooms without a radiator (the office) are unchanged. The air-filter
  toggle still runs the unit — an explicit operator toggle wins, and this is recorded rather than
  silently dropped.
- **Radiator automation** (`automation.climate_radiators`, its own list of ZONES — radiators outnumber
  ACs): heating season → the room's target (night = the alarm); away → `climate_away_min` (the boiler
  holds the pet floor more cheaply than the AC); shoulder/cool → off; a disabled room or the comfort
  master off → back to Tado's own schedule (`auto`) — never "off", which is Tado's 5 °C frost
  protection and would leave a disabled bedroom cold; an unknown season → nothing. A zone not in the
  list stays on Tado's schedule and is named in a notification.
- **Quota discipline:** a zone is commanded only when it differs from what it should be, on events
  and a 3-hourly check — about two calls per zone per day.
- **Manual override on a valve** (operator: valves get turned by hand like the AC): each zone stores
  what HA last commanded (`input_number.climate_rad_cmd_<room>`: a temperature, −1 off, −2 schedule,
  0 never). A zone that no longer matches it was changed by someone else → held for
  `climate_manual_hold_hours`, then taken back. After HA's own command a 30-minute settle hold stops
  Tado's slow free-tier polling from reporting the old value and looking like a person.

- **No working valve, no radiator** (operator: "if there is no TRV valve in a given room, heat it
  with air - even at night as a fallback, otherwise we'll freeze"). `has_rad` is dynamic: a room's
  radiator counts only while its zone can heat (`heat` or `auto`). A valve that is offline, out of
  battery or switched off leaves the room to the AC, exactly as if it had none — night included.
  The one exception is a zone shut by Tado's open-window detection: it still counts, so the AC does
  not blow hot air out of an open window (the safety band still covers the room).
- **Tado's own open-window detection** switches a zone off by itself. While a zone's window sensor
  is on, HA neither judges nor commands it; a window closing re-triggers the check (review
  2026-10-11 — without it, HA called the valve's own protection "changed by hand" and fought it).
- **Accepted, from the same review:** a disabled room follows whatever its Tado schedule says (the
  operator's schedule); Tado's own away/geofencing should stay unused — HA's alarm is the one
  presence source; a failed Tado call is retried at the next event or 3-hourly check, never in a
  loop; a dial turned inside the 30-minute settle is caught when the settle ends, not missed.

**Morning warm-up** (operator: "pleasant to enter in the morning a room that has been also warmed by
the AC ... some sort of pre-conditioning"): per room `input_boolean.climate_preheat_<room>`; in the
last `input_number.climate_preheat_minutes` (45) before the night schedule's morning edge, the room
aims at its DAY target and the AC may heat it even with a radiator, without the boost threshold (the
night `quiet` preset still applies). Only while the schedule itself is on — a manual "night" has no
morning edge, a manual day has already ended the night.

**Midnight is not the morning edge (2026-10-31, observed).** The schedule holds a night as one block
per weekday — 21:00–24:00, then 00:00–06:00 — so before midnight its `next_event` is 00:00 local,
although the state stays `on` straight through it. The warm-up took that for the morning edge and from
23:15 heated the living room towards its day target (23 °C against a 19 °C night). A `next_event` at
local 00:00 is now never a warm-up edge; at midnight `next_event` moves to 06:00 and the real window
opens at 05:15. Cost, accepted: a night that genuinely ends at midnight gets no warm-up. The alarm is
unaffected — it moves on state changes, and there is none at midnight. Tests: *warm-up: midnight
inside the night …* (and its 05:15 counterpart); mutation *midnight read as the morning edge*.

**Known, recorded:**
- ~~The bedroom has no room meter~~ — **resolved 2026-10-20**: an IKEA VINDSTYRKA (Zigbee, free air,
  away from the AC discharge and the radiator) is now the bedroom's primary temperature and humidity
  source, uncorrected; the valve (cold radiator, TRV offset) and the AC probe (+ offset) stay as the
  second and third tiers in their old order. It reports **whole degrees**, against the valve's
  0.01 °C, so the bedroom's reading moves in 1 °C steps against a 0.5 °C deadband — watch for coarser
  cycling; if it shows, check Zigbee2MQTT's precision option for the device before demoting it.
  Tests: the *bedroom* sensor cases (each tier distinct, both offsets non-zero so a wrongly applied
  offset shows; a sensor still `unknown` after pairing falls through) and three mutations.
- **Matter bridge re-announcing a meter (2026-10-18, a kid's room).** The SwitchBot hub re-exposed
  a meter under new endpoint ids; the old entities stayed `restored` (unavailable) and the room's
  Matter tier silently read a dead entity while BLE carried the room. Fixed by deleting the dead
  entities and renaming the live ones back to the ids the templates read, so no template changed.
  `wiring.py` only checks that a named entity EXISTS, so it stayed green; a check for templates that
  read a `restored` entity is a gap worth closing.
- The radiators do not pre-condition; they move at the alarm's edges. The AC does the warm-up.
- **Future (operator, 2026-10-11): geofencing** — use "approaching home" as a boost trigger. The
  natural hook is the same one as warm-up: a per-room or house-wide window in which the AC may heat
  past the boost threshold.

Tests: `tests/climate/cases.py` — *radiator room …*, *radiator: …*, *warm-up: …*; `mutate.py` has a
mutation for each rule above. The radiator automation was created DISABLED and is enabled only after
review and a dry run against live state.

## v6.1 — the Matter bridge decommissioned (2026-10-22)

The SwitchBot meters in the living room, office and both kids' rooms used to reach HA twice: over
BLE, and over the SwitchBot hub's Matter bridge. v5.10 kept Matter as the middle tier on the grounds
that it was *the same instrument arriving late over another radio*. On 2026-10-22 that turned out
to be false. The living-room meter went silent (its BLE proxy was down and the meter itself
stopped advertising). BLE correctly went `unavailable`, but the Matter entities kept a value that
had not changed for two hours and kept reporting it. The hub was serving its cache. Because of the
chain, the climate loop ran the living room on that cached number instead of falling to the AC probe.

A tier that hides an instrument's death is worse than no tier. The operator decided to
decommission the bridge rather than paper over it with a freshness gate:

- the eight resolved temperature and humidity templates no longer read the Matter entities. The
  office is two-tier (meter, then corrected AC probe). The living room is meter → Tado wall
  thermostat → corrected AC probe: the thermostat is wired, out of the AC's air and not on the
  radiator, so like the meter it takes no offset (operator, same day); Kids room 1 is meter →
  air-quality sensor → TRV → AC probe; Kids room 2 is meter → TRV → AC probe;
- the dead `sensor` / `fallback` room keys were deleted from the climate automation;
- `cases.py` lost every Matter input and the "falls to Matter" cases. The cases that now prove a
  dead meter lands on the next real tier failed against the old templates (they read the live
  Matter value) before the change. `mutate.py` swapped its two Matter-order mutations for
  meter-order ones;
- the Matter entities were disabled in HA, and they are being un-exposed on the hub.

If a meter's BLE path is lost now, the room drops to its next real instrument, which is the
behaviour v5.10 argued against. The trade is deliberate: a worse but live reading beats a good
but frozen one.

## v6.2 — "Sleeping here" (2026-11-27)

**Observed.** On 24 and 25 November someone was sleeping in the office. At 06:00:00 the alarm left
night mode, the office target moved from its night value (19) to its day value (21), and the AC
started heating. The office has no radiator, so the AC is its only heater. The sleeper woke up with
hot air blowing in their face. The operator asked for a way to stop the AC blowing air, hot or cold,
in a room where someone is sleeping.

**The rule.** Each room has `input_boolean.sleeping_<room>`, shown on its room page as "Sleeping here" and
exposed to Assist. It is deliberately not a climate helper: it says *someone is asleep in this
room*, and lighting is meant to read it too (operator, same day). The operator plans to set it
automatically later, from night-time CO₂ rise or a bed pressure sensor. The same toggle pauses the
room's presence lighting (docs/presence-lighting.md, *Sleeping here*) and sits at the top of each room
page (lint C48). While it is on, the AC does not run for comfort in that room:

- no heating, no cooling, no morning warm-up and no air-filter fan;
- it sits in the mode law directly under the open window, `... {% elif window_open %}off{% elif sleeping %}off ...`,
  so the frost and 18–30 °C safety branches and a person's hold at the remote still outrank it;
- the radiators are not affected, so a radiator room stays warm silently.

**It clears itself from noon, once the room is empty** (`automation.sleeping_toggles_clear_at_noon`).
Between 12:00 and 20:00 a toggle goes off as soon as its room's Magic Areas presence state is off. A
room still occupied at noon keeps its toggle until it empties. Review #71 found that a plain 12:00
clear re-ran the climate loop and could start the AC on a guest still asleep, which is the blast this
toggle exists to stop. Outside that window an empty-looking room never clears it, because someone
lying still can read as empty at night. The kids' rooms have no presence sensor, read empty, and
clear at 12:00. A forgotten toggle can therefore cost a room one morning of heat. During that time the
safety floor of 18 °C holds, **provided `input_boolean.climate_safety_always` is on** (it is; with it
off there is no floor at all, toggle or not). The toggles are also in the loop's trigger list, so
switching one on stops a running unit within seconds rather than at the next 10-minute tick. The off
command is stamped like every other command the loop sends, so it is not mistaken for a person at
the remote.

**Accepted.** The office drifts towards the 18 °C floor while the toggle is on. Turning a running unit
off can itself make a sound; that is the operator's call when switching the toggle.

Tests: `cases.py` *someone sleeping: …* (each comfort case has a twin with nobody sleeping, added after
review #71 found only one did) and *sleeping clear: …*; `mutate.py` *sleeping: …* (ignored, outranks
safety, outranks a person's hold, only heating stops, never read) and *sleeping clear: …*.

## v6.3 — office humidity reads the desk sensor (2026-11-29)

The Home health line flagged the office as dry (27–28 %). The Zigbee sensor on the side of the
office desk read 38 % in the same air. Absolute humidity cannot differ inside one room, so one of
them was wrong. The operator put the meter next to the desk sensor, and an hour later they still
disagreed: meter 21.0 °C / 28 % (5.1 g/m³), desk sensor 19.9 °C / 37.4 % (6.4 g/m³). The rest of
the house read 6.4–7.3 g/m³ and the outdoor air 3.8, so the desk sensor agrees with the house and
the meter's humidity reads about 10 points low. The meter also reads about 1 °C warm next to the
desk sensor, which is consistent with self-heating from its CO2 cell (*inferred*, not measured).

`Climate humidity office` therefore reads the desk sensor first, then the meter, then the AC
probe; none of them takes an offset. **Temperature is unchanged**: the office still reads the
meter's temperature. Whether that should also move is open until a third thermometer settles it.

Tests: `cases.py` *office humidity reads the desk sensor before the meter* and its fallbacks;
`mutate.py` *office humidity: the meter outranks the desk sensor again* and *the desk sensor
tier is dropped*.

## v6.4 — humidity: the Away floor follows the wall, and summer dry mode (2026-12-04)

**Asked (operator).** In winter the air is already dry, and an Away setback should not let the
surfaces cool to the point where water condenses on them: that wets the wall and takes still more
water out of dry air. In summer, keep humidity at a healthy level even when the room is not hot
enough to need cooling.

**Decided the same day.** The Away floor is raised on the radiators and, in rooms without a working
radiator, by the AC. Dry mode turns on at 60 % and off at 55 %, at home and while Away, never in the
heating season, never with a window open or while someone is sleeping in the room.

### The Away floor

Until now Away held every room at `climate_away_min` (16 °C), whatever the walls needed. The frost
night target (docs/mould-and-frost-setback.md) already computes, per room, the room temperature that
keeps the coldest wall under 80 % RH at the coldest hour of the next 12. Away ignored it. On the
evening this was written (forecast −2.2 °C), the bedroom at 44 % RH needed 18 °C and the office
17.5 °C: an empty house would have condensed on their walls.

`sensor.climate_away_floor_<room>` is the frost night target with the pet floor read in place of
the operator's night:

```
away floor = max(away_min, min(day target, ceil½(required)))
```

Same wall factor, same 0.75 hold, the same day-target cap (an empty house is never heated past its
day target), and the same fallbacks: a missing room reading gives the pet floor, a missing pet floor
gives `None`, and each consumer falls back to `climate_away_min`. The vapour pressure in the formula
is the room's water content, which does not change as an empty room cools, so the requirement holds
steady through the Away.

- **Radiators** (`Climate — radiators`): Away heats each zone to its room's away floor.
- **AC loop**: while Away, a room in the heating season with no working radiator (`has_rad` is false)
  is heated to its away floor, with the same 0.5 re-entry deadband as comfort heating. No alert: this
  is not the safety band, which still heats below `climate_away_min` and alerts as before. The window
  rule and a disabled room still stand the AC down, and `climate_auto` off still turns everything off.
  The office is the room this is for. Every other room has a radiator.

Copies: the five away floors are the five night targets plus a sixth template line each. `wiring.py`
fails if an away floor differs from its night target anywhere but the pet-floor read. Because the night
target is already pinned to its Mould Indicator, that also covers the factor. The same check fails if
an AC room or radiator zone reads another room's floor or humidity.

### Dry mode

`dry_needed` (AC loop, per room) is true when:

- the house is in the cooling or shoulder season (never heat: heating already dries winter air);
- the room's humidity (`sensor.climate_humidity_<room>`) is at `input_number.climate_dry_above` (60)
  or more, or, while the unit is already in dry, above `input_number.climate_dry_until` (55);
- the room is no more than 1.5 °C under its target to start, or 2 °C while running. Dry cools as it
  dries, and this guard stops it from chilling a room. The 0.5 °C gap stops it flapping at the limit.

Where it sits in the mode law: a hot room is cooled (cooling dries too); otherwise dry; otherwise the
air-filter toggle (cool in summer, fan in shoulder). While Away, dry runs the same way; the Away
branch sits below the window rule, so an open window still wins. Under "Sleeping here" there is no dry:
dry has no wind-free and is louder than cooling at night. Away outranks "Sleeping here", for dry and for the Away floor alike (review #102 F1): Away means the house is empty, and the toggle is often still on from the night (it clears only after noon), so honouring it would cancel the wall protection on exactly the mornings the house is left. Dry takes no setpoint and leaves the unit's
preset alone (presets are sent only in cool and heat: `set_preset_mode` on an off unit turns it on).

The two sliders' ranges cannot overlap (`dry above` 58–80, `dry until` 40–57), so an inverted band,
which would flap every 10 minutes, cannot be set. The ranges do the job a config-health check would
otherwise do. They sit on the Climate settings view under *Dry mode*.

The loop re-reads humidity on its 10-minute tick, not on every humidity change: drying is slow,
and five humidity triggers would run the whole loop several times a minute.

**Not covered by cases.** The dry command reaching the unit (`climate.set_hvac_mode: dry` is the
same call the loop already sends for every mode; all five ACs list `dry` in `hvac_modes`, read live 2026-12-05), the Tado round trip for a
raised away floor, and how much a room really dries per hour. The decision expressions are covered:
`cases.py` *away:*, *radiator: away …*, *away floor …*, *dry:* and *mode: … dry …*; `mutate.py`
*away floor: …* and *dry: …*.

**Review #102, decided (2026-12-05).** F1: Away outranks "Sleeping here" for both legs (above).
F2, clamping `away_t` to the pet floor in the two consumers, is not done: the floor template
already takes `max` against the live `climate_away_min` and re-renders when that slider moves.
A statistics restore feeds the template's inputs, not its output, so no stored value can reach
a consumer below the pet floor. An `unavailable` floor falls back to the pet floor itself. F3, the
silent pet-floor fallback while a fresh statistics helper warms up, is accepted: it lasts until
the room's next humidity reading, and the pet floor is the pre-v6.4 behaviour. The slider ranges
(58–80 / 40–57) were read back live.

**To watch.** The first frosty Away: the office should heat to its floor and the radiator setpoints
should follow it. The first humid summer week: how long dry runs, and whether 1.5/2 °C is the right
chill guard. Dry reads the raw room reading, not the 30-minute mean: the 5 % and 0.5 °C bands absorb the
0.1 °C meters, but the bedroom's whole-degree probe can flip the chill guard between ticks. If its dry
runs start and stop tick to tick, move the guard to the 30-minute mean (review #102 round 2).

### 30-minute inputs for the wall requirement (2026-12-05)

The first evening live, `sensor.climate_away_floor_bedroom` flipped every ~10 s (18.0↔18.5,
17.0↔18.5). The bedroom's primary sensor reports whole degrees and whole percent and sat on a step
boundary: its humidity changed 181 times in 2.5 h, its temperature 20↔21. One whole-percent step
moves the requirement about 0.5 °C and one whole-degree step about 1.5 °C, both past the 0.75 hold,
which was sized for 0.1 °C meters (review #55 F1). While Away, each flip would have cost a Tado call.
The frost night target had the same latent flaw; in the bedroom the operator's 21 °C night hid it.

Both families now read `sensor.climate_temp_30min_<room>` and `sensor.climate_humidity_30min_<room>`:
**statistics** helpers, `average_step` (time-weighted, so a value held for 25 minutes counts for 25),
30 minutes, last sample kept. Integer dither averages to a steady value and the hold works as
designed; a real change shows within about half an hour, which is fast enough for walls. The 30-minute
helpers have no area, so Magic Areas does not average them into the rooms.

Known: a new statistics helper reads `unavailable` until its source reports a fresh value. The kids'
rooms' humidity means were still unavailable on the first Away, so those floors fell back to the pet floor
(the documented fallback) until the next reading.

Tests: the night-target and away-floor cases substitute the 30-minute reads (a raw read is an
unmatched substitution: the suite errors); `mutate.py` *night target: back on the raw (dithering) room
temperature*, *away floor: back on the raw (dithering) room humidity*.

### The leak meter and the raised floor

The leak meter treats a room that cooled to the Away floor as heated from then on ("kept warm, not
measured", review #49 F5). It compared against `climate_away_min` + 0.5. A room held at a raised away
floor would have read airtight. It now compares against the larger of `climate_away_min` and the room's
own away floor, + 0.5; the corridor has no floor sensor and keeps the pet floor. Cases *leak meter: a
room held at its raised away floor …*; mutations *leak: a room held at its raised away floor reads
airtight*, *leak: a low away floor lowers the hold below the pet floor*.

## v6.5 — "AC at night", a per-room opt-in (2026-12-06)

**Observed.** On the night of 5–6 December the bedroom air (VINDSTYRKA, whole degrees) read **20 °C
from 23:00 to 06:00** against a **21 °C** night target, with about −1 °C outside. The valve regulates
on its own sensor beside the radiator, which read about 21 °C, so it held only 26–45 % open and never
closed the last degree. The AC was off from 20:56 to 06:00 by the v6 rule (a radiator room gets no AC
heat at night for comfort). A child sleeping in the bedroom, under a thinner blanket, woke up cold.
The operator asked for a way to use the AC at night anyway, as an opt-in, toggled like the air filter.

**The rule.** Each room has `input_boolean.climate_ac_night_<room>` ("AC at night", default off; room
key `ac_night` in the loop's room map, and in its trigger list so a toggle acts within seconds). While
it is on, the v6 night rule is lifted for that room: at night a radiator room is heated by its AC to
its **night target** with the no-radiator law (start at `target − room_hyst`, stop at the target), in
the `quiet` preset like all night heating. Not the day boost band, which starts 1.5 °C behind and would
have left last night's room alone. The radiator keeps running alongside it.

```
{% elif has_rad and night and not preheat and not ac_night %}off
{% elif has_rad and not preheat and not (night and ac_night) %}<day boost rule>
{% elif temp < target - (0 if now_mode == 'heat' else room_hyst) %}heat
```

**What it does not change.** Everything above the heating branch still outranks it: frost and the
18–30 °C safety band, a person's hold at the remote, Away, an open window, and **Sleeping here**. The
opt-in lifts the radiator rule only; a room where someone asked for no air in their face gets none.
By day nothing changes.

**Night cooling and dry are opt-in too** (operator, same day: *"night operation of the AC should be
opt-in"*). Comfort cooling and dry, in the cooling and shoulder seasons, need the toggle at night:

```
cool:     temp > target + hyst and (ac_night or not night)  -> cool
          dry_needed and (ac_night or not night)            -> dry
shoulder: dry_needed and (ac_night or not night)            -> dry
ac_night := is_state(r.ac_night, 'on')
```

**Heating in a room without a radiator is opt-out; cooling and dry are always opt-in** (operator, same
day, after two drafts: *"opt out only for heating. cooling and drying is always opt in"*). So:

| At night | Room without a radiator (the office) | Radiator room |
|---|---|---|
| Heating | runs, as in v6 ("heat it with air, even at night"); Sleeping here or the room's Auto switch stops it | opt-in (toggle), while its valve can heat; an offline valve keeps the v6 fallback |
| Cooling, dry | opt-in (toggle) | opt-in (toggle) |

The rule reads only the toggle, `ac_night := is_state(r.ac_night, 'on')`, and every toggle starts off.
In the office the toggle therefore governs cooling and dry only. When a valve is fitted to a room and
added to the room map (`rad`), its night heating becomes opt-in through the same toggle. A radiator
room whose valve is offline in winter keeps the v6 fallback, which needs no toggle. Two drafts the same
day were withdrawn: forcing the office on from the room map (`or r.rad == ''`), and an opt-out
toggle defaulting on, which would also have cooled the office at night.

**Not gated:** the air-filter and morning warm-up toggles (each an opt-in of its own), Away (dry and
the Away floor: the house is empty), and the frost and 18–30 °C safety band. On a hot night a room
without the opt-in can climb to the 30 °C ceiling before the AC cools it; that is the cost of the opt-in.

**Where.** The room pages show it as "AC at night", directly under "Air filter mode" (the generated
room page shows every `on_room_page` input_boolean in the area). Climate › Advanced shows it as the
"Night AC" badge after "Filter" in each room's title.

**Accepted.** The AC on a quiet fan is audible, and the warm air can fog a cold window: that is the
trade the operator opts into per room. The night target itself is unchanged; a room that is warm
enough by its sensor stays off either way.

Tests: `cases.py` *AC at night: …*, *night cooling: …*, *night dry: …*, *night: …* (entry and stop edges
straddled, each guard that still outranks it, the day rule unchanged, the no-radiator room needing it to cool,
the toggle read); `mutate.py` *AC at night: …* and *night: …* (ignored, falls into the boost band,
lifts Sleeping here, lifts the day boost, never read, cooling or dry ungated, filter gated).

## v6.6 — the living-room thermostat's window flag is not a window (2026-12-06)

The living room's `win` was its wall thermostat's own window flag. On 02.12 10:16 and 03.12 12:21 it
flagged an open window for 15 minutes each, with no window open (operator), and each time the loop
switched the living-room AC off for the duration. The operator ruled it untrusted: the living room's
`win` is now empty, so `window_open` is false there and the window rule never stops its AC. The loop's
window trigger no longer lists the flag. `rad_window` still reads it, on purpose: the thermostat acts on
its own flag by shutting its valve, and the v6 radiator logic must keep treating that as a radiator
switched off by a window, not a person and not a missing radiator. The CO2 airing detector stopped
reading the flag the same day (`docs/heating-energy-rating.md`).

On a false flag the thermostat still shuts its own valve for its 15 minutes; HA cannot stop that. Before
this change the window rule also stopped the AC, so the room had no heat at all for that time; now the
AC follows its normal rule (by day it boosts only below `climate_ac_boost_below`), so the gap can only
shrink. Accepted until the room has a Tado valve.

`run.py` substitutes `r.win` with a literal and cannot see the room table, so `tests/climate/wiring.py`
holds the line: no room's `win` may be a flag in `DISTRUSTED_WINDOW_FLAGS`, and the window trigger must
list exactly the rooms' windows (a stale entry would re-run the loop on a flag nobody reads). Both
checks have a self-test.

Temporary by design: the operator is fitting Tado valves to every radiator (week of 2026-12-07). When the
living room has one, its valve's window flag becomes the room's `win` and the trigger gains it, as for
the bedroom and kid 2 room.

## v6.7 — four more valves: kitchen, office, shower, living room (2026-12-11)

The operator fitted four Tado valves on the ground floor. The Tado integration only discovers devices
at setup, so it needed a reload before HA saw them. Tado grouped them like this:

| valve | Tado zone | HA zone entity |
|---|---|---|
| VA02, child lock on | the existing living-room zone, led by the wall thermostat (RU02) | `climate.livingroom_thermostat_livingroom_thermostat` (unchanged) |
| VA02 | Kitchen (new) | `climate.kitchen_kitchen` |
| VA01 | Office (new) | `climate.office_office` |
| VA02 | Shower (new) | `climate.shower_shower` |

**Decisions (operator):**

- **The kitchen follows the living room.** They are one open space with a half-height wall and the
  boiler thermostat between them. The kitchen zone reads the living room's switch, day target, frost
  night target and Away floor. Only its last-command and hold helpers are its own
  (`climate_rad_cmd_kitchen`, `climate_rad_hold_kitchen`), because those record what *this* zone
  was told. It has no AC and is not in the AC loop.
- **The office is a radiator room now.** Its AC-loop row gets `rad`, `rad_window` and `trv_watch` =
  the office zone, as the bedrooms have. Two behaviours change. By day the AC boosts only when the
  room is `climate_ac_boost_below` behind. At night the AC heats only with
  `climate_ac_night_office` on: the v6 "room without a radiator heats at night" fallback no longer
  applies while the valve can heat (`has_rad` stays dynamic, so an offline valve still hands back
  to the AC).
- **The shower has its own targets.** `climate_room_shower` (on),
  `climate_target_day_shower` (23 °C) and `climate_target_night_shower` (20 °C), step 0.5,
  because no AC limits it to whole degrees. There is no frost-raised night sensor: the wall-RH
  setback is meaningless in a room that is wet by design. **While Away it holds the house pet floor,
  `climate_away_min`.** `wiring.py`'s away-floor parity check now accepts this pairing for a zone
  whose night target is a plain helper. The exception covers radiator zones only: an AC room must still read its own frost-raised away floor.

**New wiring check (`radiator_zones`, with a self-test).** It was written first and failed on the three
unlisted zones. It requires:

- every Tado climate entity to be a radiator zone;
- every zone to have state, setpoint and window-closed triggers, and triggers on its switch,
  targets and Away floor;
- an AC room with a zone of the same name to read that zone as its `rad` / `rad_window`.

The last rule is what would have caught an office valve the AC loop did not know about: the AC
would have kept heating at night beside a working radiator.

**Not changed:** the living room's `win` stays empty. The window flag is per *zone*, and the zone is
still led by the wall thermostat the operator ruled untrusted (v6.6), so the new valve does not give
the room a trustworthy window flag. Revisit if Tado moves zone leadership to the valve.

**Tado API budget:** the diagnostics now report a limit of 20,000 calls a day, not the ~100 assumed in
v6. Command-on-difference stays, because it is still correct behaviour, but it is no longer a
budget constraint.

## v6.8 — the valves under the windows are the windows (2026-12-11)

The operator: the kitchen, living-room and office valves sit right under the window, so their Tado
open-window flags should count in our own window detection. The 2026-12-06 distrust of the
living-room flag stands corrected: that flag came from the wall boiler controller, before the zone
had a valve; the valve under the window is now in the zone.

| Room | AC loop `win` | Airing tally (`sensor.airing_<room>_last_7_days`) | Empty-room decay `win` |
|---|---|---|---|
| Living room | `binary_sensor.climate_window_living_room` (group: living-room zone flag OR kitchen zone flag, one open space) | `binary_sensor.climate_airing_living_room` (group: CO2 rule OR the window group) | CO2 rule, window group |
| Office | `binary_sensor.office_office_window` (like the kid 2 room) | `binary_sensor.climate_airing_office` (group: CO2 rule OR the valve flag) | CO2 rule, valve flag |

- **An open window now pauses the AC's heating** in the living room and the office, as it already
  did in the bedrooms. The loop reads a window as open only on `on` (`is_state(r.win, 'on')`): an
  unknown or unavailable flag reads closed and the heat stays on. A group is `on` while any member is.
  A flag stuck on would hold the AC's comfort heat off; Tado clears its open-window state after its own
  timeout, which this repo does not enforce. Frost and pet-floor safety still outrank a window.
- **The CO2 rule is still provisional and still not in `win`.** The groups keep it out of the AC loop
  and keep the flags out of the CO2 template (`co2_window_no_flag` still holds).
- **The airing tallies restarted on 2026-12-11.** `history_stats` cannot change its source, so both were
  recreated under the same ids; the new groups have no history, so the weekly hours read low until
  18.12.
- **New check, `wiring.py` `valve_windows`:** every valve flag a room owns (its AC row's `rad_window`,
  plus the kitchen flag for the living room) must reach the room's `win`, its airing tally and its
  decay window list, through groups, templates and history_stats sources. It was red on the live
  config before the change (9 problems) and green after; its self-test covers an empty `win`, the
  kitchen flag missing, a CO2-only tally and a decay that ignores the flag.
- `DISTRUSTED_WINDOW_FLAGS` is empty; the check that reads it stays, for the next flag that misleads.

## v6.9 — the valves regulate on their own sensor, so the offsets live on the valves (2026-12-12)

Kids room 1 fell from 20.4 °C at 21:00 to **18.0 °C at 03:45** against a 20 °C night target. Nothing
failed. At night a radiator room gets no AC comfort heat unless Night AC is on (v6.5), so the valve
alone holds the room, and **the valve regulates on its own thermometer**, which sits on the
radiator. All night it reported `heating` while holding its own reading at 19.8–20.1, so it only
cracked open. The AC loop saw the real 18 °C, but it only sets the valve's *target*; it cannot
correct what the valve measures.

The operator's rule: **correct the valve, do not turn on Night AC.** The correction is Tado's
per-device temperature offset (`tado.set_climate_temperature_offset`), set on the valve itself.

### The night gaps

Hourly means of the valve's reading minus the room's resolved temperature, 00:00–05:00. They were
measured before any offset was set.

| Zone | Room reference | 07.12 | 08.12 | 09.12 | 10.12 | 11.12 | 12.12 | Offset set |
|---|---|---|---|---|---|---|---|---|
| Kids room 1 | `climate_temp_kid1` (meter) | +0.1 | +0.4 | +1.2 | +2.2 | +1.4 | +1.6 (1.9 while heating) | **−2.0** |
| Bedroom | `climate_temp_bedroom` (air-quality sensor) | +0.6 | +1.0 | +1.0 | +1.1 | 0.0 | +0.3 | **−1.0** |
| Living room (wall thermostat) | `climate_temp_living_room` (meter) | +0.3 | +0.5 | +0.5 | +0.6 | +0.5 | +0.6 | **−0.5** |
| Kids room 2 | `climate_temp_kid2` (meter) | −0.2 | +0.1 | +0.1 | +0.1 | 0.0 | −0.1 | none |
| Office | `climate_temp_office` (meter) | | | | | | −0.8 | not yet |
| Kitchen | living-room meter (no kitchen meter) | | | | | | −1.3 | not yet |
| Shower | `sensor.shower_climate_temperature` | | | | | | +1.0 | not yet |

- **The gap depends on whether the radiator is working,** which is why it varies night to night.
  The bedroom's 0.0 / +0.3 on the last two nights are nights the AC heated the air and the valve
  sat idle. The offset is sized from the nights the valve did the work.
- **Kids room 2 needs none:** its valve tracks the room within 0.2 °C at night. It drifted to
  18.7 °C last night because its night target is 19, which is a setting, not a fault.
- **Office, kitchen and shower are not set yet.** Their valves arrived on 2026-12-11, so there is
  one night of data. The kitchen has no thermometer of its own, and the office and kitchen valves
  read *cold*: they sit under a window, which is the opposite bias. Re-measure after a week.
- The offsets live in Tado's cloud, not in HA config. HA keeps a **record** of each one (next
  section), and that record is what the drift check compares against.

### The TRV fallback undoes Tado's offset

Tado reports the **corrected** temperature: Kids room 1's valve went from 22.36 to 20.47 within
one poll of setting −2. The resolved bedroom sensors (bedroom, kids room 1, kids room 2) use the
valve as a fallback tier, but only while the radiator is **cold**, where the valve's bias is ~0
(see "The TRV offset is 0.0"). Read as reported, that tier would now be up to 2 °C low, and the
loop would heat for a room that is warm enough.

So the TRV tier reads the raw value back:
`p = states(<trv temperature>) | float(-999) - state_attr(<trv climate>, 'offset_celsius') | float(0)`.
`climate_trv_sensor_offset` still applies on top, as before. A missing attribute counts as no offset.

Tests (written first and red before the change): four `sensor_case`s, "a cold TRV reading has Tado's
own offset undone" for the bedroom and both kids' rooms, plus "no Tado offset attribute means no
correction". Every other case of those three sensors pins the attribute at 0 so none reads the live
valve. Mutations: the offset not undone (kid 1, bedroom) and applied twice (kid 2).

**Re-check:** the first nights after 2026-12-12. Kids room 1 should hold about 20 °C on its meter
overnight. If the bedroom or kids room 1 now overshoots by day (the gap is smaller when the radiator
is barely working), the fix is a smaller offset, not Night AC.

### The drift check

The review of this change (finding 5) pointed out that three production templates now read
`offset_celsius`, and nothing in HA would notice if that value changed: someone editing it in the
Tado app, a valve reset or replaced, a device re-paired. The valve would then regulate on a
different reading than the one measured for it, and the room would drift by that much with no signal.

- **The record:** `input_number.climate_valve_offset_<zone>` for all seven Tado zones (bedroom, both
  kids' rooms, living room, kitchen, office, shower), range −5…5, step 0.1. They were seeded to the
  values set on the valves and read back (a new input_number starts at its minimum, −5).
- **The check:** template sensor `sensor.climate_valve_offset_drift`. It reads `ok`, or names every
  valve whose live offset differs from its record by 0.05 °C or more, e.g.
  `Bedroom: valve 0.0, set -1.0`. A valve that reports no offset (offline, integration reloading)
  and a record that is not a number are **not** drift, so a restart does not cry wolf.
- **The alert:** `automation.climate_valve_offset_drift` (id 1797000000001). When the sensor holds a
  new state for 15 minutes, it creates a persistent notification with a fixed id and pushes to the
  operator's phone. Back to `ok` dismisses the notification. It never writes to Tado: whether the
  valve or the record is wrong is the operator's call. Known limit (accepted): a value that keeps
  changing more often than every 15 minutes never holds long enough to alert. Tado offsets are set
  values, not measurements, so they do not jitter.
- **Changing an offset deliberately:** set it on the valve (`tado.set_climate_temperature_offset`)
  and update the matching helper. Doing only one of the two is reported as drift, by design.
- **Tests:** nine `drift_case`s in `tests/climate/cases.py`, written first and red before the sensor
  existed; four mutations (0.1 °C tolerated, a missing offset read as drift, a non-numeric record
  read as 0, only the first drifted valve named). `wiring.py` `valve_offset_drift`: every Tado
  climate entity is watched, each against its own helper; its self-test covers an unwatched zone,
  a shared helper and a stray valve. Any new valve must be added to the sensor and given a helper.


## v6.10 — the AC is not a window (2026-12-12)

The operator: the kid 1 room read **2.9 h of airing in a week with its window shut**. Every episode
traced back to the room's own AC.

- **The valve flag.** The kids' room ACs blow straight at the Tado valve. When an AC stops, the valve
  reading falls about 0.5 °C per 5 min. Tado reads that as an open window, raises its flag for
  15 min and shuts the radiator. On 11.12 that happened eight times, every ~50 min, each starting
  ~5 min after the AC went off. The detector trusts the flag, so it stood the AC down, and the AC
  came back the moment the flag cleared. The 12.12 09:25 episode was the v6.9 −2.0 offset landing as
  a one-step drop. **Operator: Tado's open-window detection is OFF in both kids' rooms** (Tado app),
  so those flags no longer fire. The flag branch stays in the template for the bedroom.
- **The air reading.** On 08.12 the AC held the room by cycling its compressor (HA still showed
  `heat`). The room swung 1.5 °C, which kept it 0.5 °C under its 30-min max, while the VOC index
  drifted at 34–39 for hours. That made six false episodes. The one real airing that day took the
  VOC from 36 to 25 in minutes.

**Rule.** While the room's AC is *near* (in any state but `off`, or switched off less than 30 min
ago), the air must be clearly fresh: **VOC < 30** instead of < 40. The 30 min matches the 30-min
maximum, which keeps the AC's peak that long. An AC that is unreachable (`unavailable`, `unknown`
or missing) counts as near, which fails toward no push. The valve flag is not gated.

**Residual risk (kid 1 and bedroom):** while the AC runs, or within 30 min of it stopping, an
airing whose VOC bottoms out at 30–39 is not detected. The one real airing on record reached 25.

Backtest, kid 1 room, 02.–11.12, minute by minute against the recorder:

| Variant | False airing | The 08.12 17:06 airing |
|---|---|---|
| as deployed (v6.9) | 0.97 h, 6 episodes | caught |
| hold-off 20 / 30 min after the AC goes `off` | 0.65 / 0.58 h | caught |
| hold-off while the AC drew power in the last 30 min | n/a | **suppressed**: the AC ran all afternoon |
| **VOC < 30 while the AC is near** | **0** | caught, 7 min later |
| moisture + drop without any VOC | 23 h, 72 episodes | — |

The last row is why the **kid 2 room gets no detector**: it has no VOC sensor, and without one the
rule cannot tell the AC's sawtooth from a window. **Accepted risk (operator, 2026-12-12):** the kid 2
room has no window detection at all: an open window there is never reported or counted, and its AC
does not stand down for it. The bedroom's IKEA
monitor moves there once the younger child sleeps in that room, and kid 2 then gets this same
detector. Do not propose a VOC-less detector for kid 2.

## v6.11 — HA's own settle no longer blocks its next command (2026-12-12)

At 21:00 the configuration check warned: *kid 1: the radiator valve is set above the room's current
target (TRV 21.0 °C vs night target 20.0 °C)*. The chain:

1. 20:23:57: the room's *Automatic climate* switch went off and on within 2 s (a double tap). Off handed
   the zone to Tado's schedule.
2. 20:54: the radiator automation took the zone back to the day target (21 °C) and, as after every one
   of its own commands, wrote a 30-minute *settle* into the room's hold helper.
3. 21:00: night began. Every other zone got its night target; kid 1 was skipped, because the same
   helper also holds a person's change, and `rad_send` refuses anything while it is live.

The settle exists because Tado is polled slowly on the free API tier: for a few minutes after a command
the zone still reports its old value, which would otherwise read as a hand on the valve. It was never
meant to stop HA sending a *new* target.

**Rule (v6.11):** the hold helper holds a person's change only. Settle is its own flag, derived from when
HA last wrote the zone's command helper (`cmd_age` < 30 min), and not from a write restored at boot
(`cmd_boot` > 60 s after `input_datetime.climate_ha_started`). While settling, HA does not judge the zone
(`touched` is false), but `rad_send` sends a target that differs from HA's own last command even before
Tado reports that command. The same target is never resent while Tado catches up, so the quota is
unchanged.

**Accepted risk (overwrite during settle):** HA cannot tell a person's change from Tado's stale report
for 30 min after its own command, so a person who turns the valve in that window is not noticed; if
the room's target also changes in that window (the night edge), HA sends it over the person's change.
The change is noticed once the settle ends only if the zone still differs from HA's command. If the
start stamp is stale, the first 30 min after a restart count as a settle too; the configuration check
reports a stale stamp. The stamp is written by an automation on Home Assistant's start event, after
restored helpers have been written, so a restored write always lies before it.

Each distinct target is sent at most once while settling (`wc != lc`), so the cloud quota is unchanged.

**Known, unchanged:** a command Tado silently drops leaves the zone differing from HA's last command
once the settle ends, and reads as a hand on the valve (a 2 h hold). This behaved the same before v6.11.

Tests: `radiator: settle …` in `tests/climate/cases.py`; the mutations in `mutate.py`; `wiring.py`
fails if HA's own command writes the hold helper again.

## v6.12 — trim the valve's target from the room, not its offset (2026-12-12, deployed 2026-12-13)

**Status: approved by the operator 2026-12-12, deployed 2026-12-13. The as-built notes are at the end of this section.**

### Why the offsets cannot work

On 12.12 at 22:00 the bedroom read 22.1 °C (CO₂ meter; the air monitor and the AC agreed) while its
valve, with the v6.9 offset of −1.0, read 20.3 °C and was heating towards its 20 °C night target.
Between 21:00 and 22:00 the room rose 1 °C with the AC off and the radiator idle (humidity
39.6 → 43.5 %, people in the room), while the valve, which sits under the window, cooled by 1.5 °C.
The bedroom offset was set to 0 the same evening (operator), and `input_number.climate_valve_offset_bedroom` with it.

The valve's error against the room is not a constant. It depends on which heat source is working:

| Zone | Valve minus room, radiator working | Valve minus room, radiator idle | v6.9 offset |
|---|---|---|---|
| Bedroom | +1.0 (v6.9 nights) | −0.8 (12.12, 22:00) | −1.0 → 0 |
| Kids room 1 | +1.6 to +2.8 (AC blowing at it adds more) | about +0.8 | −2.0 |
| Office | about 0 by day | −0.6 to −0.8 at night | none |

A fixed offset is right for one of the two states and wrong by 1.5–2.5 °C in the other, so a room
either overshoots (bedroom tonight) or falls short (kid 1 on 10.12, 18 °C).

### The rule

Keep the valves regulating on their own sensor, and let HA move the valve's target until the
**room** sensor sits at the room's target. HA already decides the target (`rad_target`); this adds a
per-zone trim on top of it:

- `want = rad_target + trim`, rounded to Tado's 0.5 °C step and clamped to `rad_target ± 3` and to
  the valve's own 5–25 °C range.
- Only while the room is out of its ±0.5 °C band: below → +0.5, above → −0.5, inside → no step. At
  most one step per 30 minutes per zone, timed from the trim helper's own last change. The valve's own
  regulation stays the fast inner loop; this is the slow outer one. A trim at its ±3 clamp does not
  keep counting (no windup): the helper's range is the clamp.
- **Separate day and night trims** (`input_number.climate_rad_trim_day_<room>` and `…_night_<room>`,
  −3…3, step 0.5, seeded to 0 and read back: a new input_number starts at its minimum). The valve's
  error differs by state (table above), so each half of the day keeps what it learned; a single trim
  reset at every edge would spend 1–3 h re-learning kid 1's error each morning and night. Which trim
  applies follows the radiator automation's own `night` (the alarm's night mode, see House night mode),
  the same signal that picks the day or night target. Away uses no trim (the pet floor is a floor,
  not a comfort target).
- It applies only to zones whose room thermometer reads to 0.1 °C: both kids' rooms, the office, the
  living room, and the bedroom **once its reference is the CO₂ meter** (the air monitor reports whole
  degrees, so a ±0.5 band around 20 would have one in-band value and the trim would step to its
  clamp). The kitchen and the shower have no room sensor and keep trim 0.
- A person's hold, an open window, a valve that is offline or not heating, and a room reading that
  is unavailable **or older than 60 minutes** freeze the trim (no steps, no command).
- Once the trim is live, every valve offset goes back to 0, and the v6.9 TRV fallback tier keeps
  undoing whatever offset the valve reports.

### Interaction with manual-change detection and the settle (v6.11)

- **A trimmed command is HA's own.** It goes out through the existing `rad_send` path, which writes
  the command helper (`climate_rad_cmd_<room>`) with the value actually sent, `rad_target + trim`.
  When Tado reports it back, the zone equals the last command, so `touched` stays false. Comparing the
  zone with `rad_target` instead of the last command would call every trim a person; a test locks this.
- **The settle never blocks a trim step.** Since v6.11 a target that differs from HA's last command is
  sent while settling, and a trim step is such a target. The settle and the trim's spacing are
  separate clocks: the settle (from the command helper) only stops HA judging the zone; the trim's
  30 minutes (from the trim helper) stop it stepping. Neither re-arms the other.
- **The configuration check** that warns when a valve is set above the room's target must compare the
  valve with `rad_target + trim`, or every positive trim re-raises the valve-above-target warning that led to this proposal.

### Quota

12.12 used about 17 radiator commands in total. A trim step costs one command, at most one per zone
per 30 min and only while the room is out of band, so one zone can step at most 48 times a day. The
account has Auto-Assist (operator, 2026-12-12), so the cloud quota is not the limit. The daily ceiling
is kept as a **hunting alarm**, not a quota guard, and it is **per zone**
(`input_number.climate_rad_trim_max_per_day`, 12): a zone that steps more than 12 times in a day is
not converging. It stops stepping for the rest of the day, its trim is held where it is, and the
configuration warning names it; `rad_target` changes are still sent. Per zone, so one zone that hunts
cannot stop the others learning. The count and the freeze clear at local midnight; until then the warning
(the existing configuration-check notification) is what shows a frozen zone.

### Failure directions (both, per the repo rule)

- **Trim wrong upward** (the room sensor reads low, or is a bedside microclimate): the room is heated
  past its target. Bounded by +3 °C and by the safety ceiling. A room sensor that is unavailable
  freezes the trim.
- **Trim wrong downward** (the room sensor reads high, e.g. sun on it or people beside it): the room
  is let cool. Bounded by −3 °C, and the safety floor (frost/pet floor) is checked on the *room*
  sensor by the AC loop as today, so a room cannot be trimmed below it.
- **Loop hunting:** the valve's reading jumps when it opens. The 30-minute step and the ±0.5 band
  are slower than the valve's own cycle (5–20 min in the logs), so the outer loop sees the averaged
  room, not the inner cycle.

### Decisions (operator, 2026-12-12)

1. The account has Auto-Assist. The ceiling is per zone and is a hunting alarm (see Quota).
2. Separate day and night trims: agreed.
3. The bedroom's reference moves to the CO₂ meter (0.1 °C): agreed.
4. ±3 °C: agreed.
5. Not answered; the safer default is taken. The trim also has its own floor: it never steps down
   while the room reads below the room's night target − 2 °C, so a failed or disabled AC loop does not
   leave −3 °C as the only bound. It costs nothing when the AC loop works, because that floor is never
   reached then.
   This assumes each zone's day target is at least its night target − 2.5 °C; below that, a day
   downward step in an overheating room could be blocked. The configuration check validates it.
   Away is unaffected: no trim steps while away, so the floor never binds there.

Tests (when approved, written first): trim steps up below the band and down above it, holds inside
it, straddling ±0.5; one step per 30 min (29/31 min); clamp at ±3 with no windup; the day trim is not
used at night and away uses none; frozen by a hold, a window, an offline valve, an unavailable room
reading and one older than 60 min; zones without a 0.1 °C room sensor stay at 0; a trim send echoed
back by Tado is not a person; a trim step is sent while settling; the configuration check reads
`rad_target + trim`; a zone's ceiling stops its steps but not target changes; a frozen trim resumes stepping once the
hold, window or stale reading clears; a 13th step in a day is refused for that zone only;
no downward step while the room reads below night target − 2 °C (straddled).

### As built (2026-12-13)

**Zones.** Five zones are trimmed, each from its own 0.1 °C thermometer read directly (`r.room`), never
from the resolved room sensor, whose lower tiers fall back to the valve itself (a trim chasing its own
valve would be circular) or to the AC (whole degrees): living room and office (Meter Pro CO₂), bedroom
(its new Meter CO₂), both kids' rooms (their outdoor-rated meters). The office is a managed radiator zone
too, so it is trimmed like the others. Kitchen, shower and the three new zones have no room thermometer
and are not trimmed. `wiring.py` (RADIATOR TRIM) requires every zone with an AC room of the same name to
be trimmed, every trim input to exist and be its own, and the configuration check to read the same trims.

**Radiator automation (1790300000001).** Per zone, read from state: `room_t`, `room_age` (from the
sensor's `last_reported`, so a steady reading is not stale), `z_online` (the valve's connectivity),
`trim_now` and `trim_age` (the day or night trim, by the automation's own `night`), and `trim_n` (today's
steps, from `input_text.climate_rad_trim_steps_<room>` written as `YYYY-MM-DD n`: a date in the value, so
the count is right after a restart and clears at midnight with no midnight trigger). Decided from those:
`trimmable` (a room sensor, a trim, not Away, a numeric target), `trim_dir` (+0.5, −0.5 or 0), `trim_new`
(clamped to ±3) and `want` = `rad_target + trim_new`, clamped to 5–25 °C. A step is written after the
command, so a command that fails is retried with the same step. A 10-minute tick was added; the
automation commands nothing when the zone already matches, so the tick costs no cloud calls.

Two rules were added in implementation, both freezing a step:

- **The last command must have landed** (`z_code == last_cmd`). A step on a value Tado has not taken
  yet would stack on it; the next tick after Tado reports steps instead.
- **No 0.5 °C rounding of the sum.** `rad_target` already goes out at 0.1 °C and the trim is a multiple
  of 0.5, so the sum stays representable; rounding would have changed the untrimmed commands too.

A trim helper's `last_changed` is reset by a restart, so the first step after a restart waits 30 minutes.

**Configuration check (1789725511503).** `trv_above` compares each valve with the target plus that
room's current trim, and the message names the trim. `trim_order_bad` reports a day target more than
2.5 °C below the night target; `trim_stuck` reports a zone at its daily ceiling. Each is a list, so the
cases test it directly. The Climate view's own copy of the valve-above-target check adds the trim too.

**2026-12-20: the check judges only a valve HA did not set.** At 21:00 the alarm went `armed_night`
and the check ran 16 ms later. It compared the night target with the four valves while they still held
HA's day command, and posted a warning for every valve room. The radiator automation had all four at
night by 21:00:20. Since this change `trv_above` skips a valve that holds HA's last command
(`input_number.climate_rad_cmd_<room>`, the room key `rad_cmd`). It also skips any valve while that
command is less than 30 minutes old, because Tado reports a new setpoint only after it polls. A valve set by
hand, or held by Tado's schedule, is still reported once the command is older. So is a valve with no
command on record: a missing helper reads as epoch 0, which never counts as still landing. A restart
re-stamps the helper, so the check is quiet for 30 minutes after a restart. The Climate view's copy is
a live card, so the same 20 s lag only shows there briefly. It is left as it is.

The match with HA's command has no age limit, on purpose. The check guards against a valve a person
set; what HA sends is the radiator automation's job and is tested there. Requiring HA's command to sit
within target + trim would warn again whenever HA deliberately sends more, such as the Away floor
above a frost night target. The residual blind spot is a radiator automation that stops
re-commanding, so a valve stays at an old command above a lowered target. That belongs to a "radiator
automation not running" watchdog, not this check. Exact equality holds because the helper records
the value sent, in the valves' 0.5 °C steps.

**Bedroom reference.** `sensor.climate_temp_bedroom` now prefers the Meter CO₂ (0.1 °C), then the
VINDSTYRKA (whole degrees), the cold valve and the AC as before. The AC loop and the trim read the same
room.

**New zones (2026-12-13).** Corridor, bathroom (upstairs) and closet joined the radiator list with their
own enable, day, night, command and hold helpers and the Away floor `climate_away_min`, **disabled**:
they stay on Tado's schedule until the operator sets their targets and turns them on, and while Away
they hold the pet floor like every zone. Their offsets are watched by the drift sensor (records at 0).
Their valve readings are kept off the room pages and out of the bathroom's Magic Areas average, which
already has a room sensor.

**Readings for the valve-only rooms (2026-12-13).** Ten rooms measure temperature and humidity;
the mould view showed eight. The closet and kitchen, whose only probe is their Tado valve, got
resolved `Climate temp/humidity <room>` sensors (valve, else nothing) and Mould Indicator helpers;
the shower got a mould template like the bathroom's (same Magic Areas reason), from its air sensor.
The valve readings are measured at the valve, so those two mould figures are indicative. **The
corridor valve was rejected as a fallback for the corridor purifier:** it read 23.2 °C against the
purifier's 19.6 °C, and a warm reading lowers the mould figure, so the fallback would fail toward
"safe"; a blank reading is dropped by the aggregates instead. All tested in `cases.py`.

**Dashboards.** One name for the per-room switch everywhere: **HA control** (on: HA sets the valve,
and the AC where there is one, from the room's targets; off: the valve runs its Tado schedule).
"Auto" said nothing about what it switched. Home's Comfort lists every managed room: AC rooms as
target + Filter/Night AC rows (HA control in that slot when a room is handed back), radiator-only
rooms two to a line, where a room on its Tado schedule says so in its name and the icon switches it.
Climate — advanced lists holds for every zone and any non-zero trim, has the daily ceiling, and
day/night targets for the shower and the three new zones. The Climate view's mould grid has all ten
rooms, and the graphs use the same short room names as Home.

**Offsets.** With the trim live, the remaining valve offsets (kid 1 −2.0, living room −0.5) went back
to 0 with their records, as the design says. An offset of −x makes the valve regulate as if its target
were x higher, so both of that zone's trims were seeded at +x (kid 1 +2.0, living room +0.5): nothing
changed for the valve at the switch-over, and the trim refines from there instead of re-learning 2 °C
from 0 over three hours.

**Companion review (2026-12-13), nothing blocking; four fixed.** (1) The step log is now written
*before* the trim: the two writes are separate actions, and trim-first under-counts the daily ceiling
on a partial run (log-first refuses one step instead); `wiring.py` `trim_log_before_step` pins the
order. (2) `radiator_trim`'s untrimmed-zone check sees only the AC rooms in the config check's
`rooms`: a new AC room goes there too (stated in the docstring). (3) The drift sensor still exists;
the export's curated title list never named it, so a re-export had dropped it from
`resolved-sensors.json`. It is listed now, with the new closet, kitchen and shower sensors. (4) The
5 °C clamp on the sent value and the mirrored "one step short of −3" now have cases, and the clamp a
mutation.


## v6.13 — no trim step the valve cannot act on (2026-12-13)

**What happened.** On the first day of v6.12 the living room and the office both hit the daily
ceiling by noon, and the notification said "something in the room is fighting it: a window, another
heater, or the room sensor in the sun". It rained all day and the windows stayed shut. The history
shows a controller problem, not a disturbance (living room; the office matches):

| Time | Room | Valve heating | Trim |
|---|---|---|---|
| 00:30–04:10 | 20.4 → 19.8 (night target 19) | 0 % throughout | 7 steps down, 0 → −3 |
| 06:00–06:30 | 20.6 → 21.3 (day target 22) | 90–100 % | 2 steps up, to +1.5 |
| 10:57–11:57 | 22.6 → 22.8 | 96–100 % | 3 steps down, to 0 |

At night the valve was already shut and the room was coasting down from the evening's 22 °C. A
lower target cannot cool a room faster than it loses heat, so every step was wasted: classic
integrator windup. In the morning the second step came with the valve already wide open, added
nothing, and then kept the valve at 100 % until noon while the room overshot to 23.2; the three
late-morning steps down were real corrections, but of an overshoot the trim had caused. Twelve steps,
none of them caused by a window, a heater or the sun. The bedroom (9 steps, night trim at −3) and kid 1
(+3 day and night) show the same pattern.

**Change.** Each trimmed zone names its valve's heating demand (`demand`, Tado's `*_heating` %),
read as `z_demand`. A step is not taken in the direction the valve is already saturated:

- no step **down** while the demand is **0 %** (the valve is shut, there is nothing to close);
- no step **up** while the demand is **100 %** (the valve is wide open, there is nothing to add).

A shut valve still lets the trim step up, and a wide-open valve still lets it step down: those are
the steps that act. An **unknown** demand (no sensor, `unavailable`) blocks neither way, which is
exactly v6.12: such a zone can still wind up, the daily ceiling still caps it at twelve steps, and
it can still raise the same misleading alert.

Replaying 13.12 in the living room (demand at each step): the seven night steps down (00:58–04:10)
all had 0 % and are blocked; 06:00:06 up had 0 % (the valve reported 90 % twelve seconds later) and
is taken; 06:30 up had 100 % and is blocked; 10:57, 11:27 and 11:57 down had 96–100 % and are taken.
Four steps instead of twelve. Without the 06:30 step the trim would have stayed at +1.0, so the
later steps would have differed too; the four are what the gate decides on the recorded data.

What the ceiling means now: it no longer fills up with steps taken against a saturated valve. It can
still be reached by a valve that never reports exactly 0 or 100 %, by an unknown demand, or by a real
disturbance, so its notification ("something in the room is fighting it") is likelier to be right
than on 13.12, but not certain.

**Failure directions.**
- *Demand wrongly reads 0* (a stale value while the valve is open): the trim does not step down,
  the room stays warm for one Tado poll (5 min) longer. Bounded, and corrected on the next reading.
- *Demand wrongly reads 100* (stale while shut): the trim does not step up; the room sits cooler
  for a poll. Same bound.
- *A valve that never reaches 0 or 100* (keeps a small residual opening): the rule never fires and
  the zone behaves as in v6.12.
- *A demand reading stuck at 0 or 100* (the integration stops updating while connectivity still
  reads on): unbounded in time, so not "one poll". But the gate only ever *removes* a step, in one
  direction, never adds or reverses one, so the worst case is the trim held where it is: the same
  state as every existing freeze (hold, window, stale room, ceiling), with the valve still
  regulating on its own sensor. An offline valve is already frozen by `z_online`. No demand-age
  guard is added: a shut valve legitimately reports an unchanged 0 % all night.

**Operational.** The living room, office and bedroom night trims were reset by hand on 13.12 (living
room +0.5, the seed; office and bedroom 0), because the windup had left them at −3, which would have
sent the valves 16 °C from 21:00 with the zones frozen at their ceiling until midnight.

Tests: 11 cases (straddling 0/1 % and 99/100 %, both pass-through directions, unknown demand both
ways, the `z_demand` read), 6 mutations, and `wiring.py` `radiator_trim` now requires every trimmed
zone to name its own `demand` sensor.

## v6.14 — a hand reset of a trim restarts the day's step count (2026-12-13)

**Finding.** The living room and office reached the daily ceiling (12 steps) at 11:57 and 12:48 on
13.12, before v6.13 went live. Their wound-up night trims were reset by hand at 12:55, but the
day's step log still read `2026-12-13 12`. Both zones stayed frozen for the rest of the day, and the
configuration check repeated "the valve trim stepped 12 times today without settling" all afternoon.
The cause had already been fixed, so the alert was false. Midnight would have cleared it, because
the log carries its date.

**Change.** Automation `1797100000001` ("a person's trim change restarts the day's step count")
triggers on all ten trim helpers (day and night, five zones). When a **person** changes one, it
writes `<today> 0` to that zone's `input_text.climate_rad_trim_steps_<room>`. The step count, the
freeze and the configuration-check alert all clear together.

- *A person* means `trigger.to_state.context.user_id` is set. The radiator automation's own steps
  run in an automation context with no user, so they never clear their own count. If they did, the
  ceiling would be disabled. That direction is the one the tests guard hardest.
- *A change* means both states are numbers and they differ. A restore after a restart (from
  `unknown`/`unavailable`) and a re-save of the same value do not count.
- The log is derived from the helper's id
  (`input_number.climate_rad_trim_{day,night}_<room>` → `input_text.climate_rad_trim_steps_<room>`).
  `wiring.py` `trim_reset_covers` requires every trimmed zone's two trims to be triggers and to
  follow that naming, and the trigger list to name no other helper.

A separate automation, rather than a reset rule inside `trim_n`: both consumers (the radiator
automation's `trim_n` and the configuration check's `trim_stuck`) read the same log, so clearing
the log keeps them in step with no second copy of the rule.

**Failure directions.**
- *A person's change is missed* (for example, a write path that carries no user): the count stays
  and the zone stays frozen until midnight, the same as before v6.14. Nothing gets worse.
- *An automation's change counts as a person's*: the count restarts, so the ceiling can be passed
  that day. Only the radiator automation writes these helpers, and its context has no user (checked
  live: the 21:00 steps show a parent context and no user). The remaining risk is another
  automation writing a trim under a user's context; no automation other than 1790300000001 writes
  these helpers.
- *A hand reset racing a step* (the two automations run independently): if the reset lands
  between the radiator automation's log write and its trim write, the step it was taking is not
  counted. Each step writes its log once, so one interleaving loses at most that one step. Accepted.
- *Restart*: the trigger excludes `unknown`/`unavailable` on both sides (`wiring.py` checks it), and
  the expression's numeric test is the second guard.

**Operational.** The two step logs were set to `2026-12-13 0` by hand at about 21:55.

Tests: 8 cases (person, own step, restore, same value, day and night log names, the cleared value,
and the configuration check on a restarted count), 5 mutations, all behavioural catches, and the
`trim_reset_covers` wiring check with its self-test. The end-to-end path (a dashboard slider change
reaching the automation with a user) is not covered by a test. It is verified on the first hand trim change after
2026-12-13 (on the re-validation list).

## v6.15 — the setpoint goes with the start and stays behind at the stop (2026-12-21)

**Observed.** With Air filter switched on in four rooms, Office heated from 18:34:50 to 18:38:59
and Kids room 1 from 18:16 to 18:19, both at 25 °C, against a room target of 22. Neither was ever
sent the target. The 25 had been in both units since an earlier run on 2026-12-20. The operator
felt hot air and asked why the units did not follow the room.

**Why.** F8 still holds: these units ignore `climate.set_temperature` while OFF. So the
automation sent the mode, and left the setpoint to a later pass that found the unit already in
that mode (`will_set_temp`, gated on `mode_ok`). A later pass comes on the 10-minute tick or a
room-sensor change, and not before the settle window ends. A run shorter than that ran entirely
at whatever setpoint the unit had kept. The design accepted this once as "defers the setpoint by
one tick rather than losing it" (*Stale unit setpoints*, above). It did not consider runs shorter
than one tick, and those are exactly what Air filter produces in a room already near its target.

This is not the Air filter ruling (*Air filter*, above). Filter mode still runs the season's
mode at the room's target and leaves the unit's own thermostat to decide when to heat. What was
wrong is that the "room's target" never arrived.

**The rule.**

- **With the start** (`temp_with_start = may_act and needs_temp and not target_ok`). The
  command that turns a unit on, or moves it into heat or cool, waits for the unit to report the
  mode and then sends the room's setpoint in the same run. This is the preset ride-along of
  2026-09-23, with the same wait (up to 10 s) and the same `is_state` gate. The preset goes first,
  so the quiet start keeps the timing measured then; the setpoint follows it. The standalone
  `will_set_temp` step stays for a target that changes while the unit is already running.
- **Before the stop** (`temp_before_leave = may_act and mode not in [heat, cool] and now_mode in
  [heat, cool] and the unit's setpoint != rest_target`). Before the command that switches a unit
  off, or into dry or fan_only, the room's target is sent while the unit still accepts it. Then
  the mode is sent, after the setpoint has been reported or after 10 s. So the unit holds the
  room's target while it is off, and the next start begins there, including a start HA does not
  command (the remote, the app), which HA would only stand down from.
- **`rest_target`** is the comfort target (day or night, whichever is current), rounded and
  clamped to the unit's range like every setpoint. It is never the Away target: the next start
  nobody commanded is a person at home.
- `target` here is the day or night comfort target only (`night_t` or `day_t`); the Away floor
  is a separate variable (`away_t`). So `rest_target` cannot carry the Away value (review
  2026-12-21, finding 1, checked against the live config).
- The breaker is unchanged: it counts passes on which a unit still mismatches after the settle
  window, not commands sent, and a tripped unit's starts are already limited to one an hour by
  `may_act`. A setpoint riding along with an allowed start adds nothing to the count.
- Run length: the automation is `mode: single` with `max_exceeded: silent`, so triggers that
  arrive while it runs are dropped. The pre-stop wait adds at most 10 s per room, and only on the
  pass that switches a unit off with a mismatched setpoint. In practice the setpoint is reported
  within 1–2 s. A dropped trigger is picked up by the next 10-minute tick.
- Both setpoint actions carry `continue_on_error`. A refused setpoint must not block switching a
  unit off, or abort the run for the rooms after it in the loop.

**Failure directions (both, per the repo rule).**

- *Setpoint not sent when it should be*: the wait times out (the unit is slow to report the mode),
  so the ride-along declines. The standalone step corrects it only after the settle window, so a
  run shorter than that window still runs at the stale setpoint, as before this change. That is an
  accepted residual, not a corrected one. It is narrower than before, because the pre-stop
  setpoint of the previous run has usually left the right value in the unit already.
- *Setpoint sent when it should not be*: to an OFF unit (ignored, F8; the cases pin that neither
  expression fires for one), or while a person holds the room. `may_act` is false under a manual
  hold or a stand-down, so neither expression fires then (cases pin both). The pre-stop setpoint
  briefly changes a unit's setpoint while it is still in heat or cool: up to 10 s before the
  stop, a unit could heat toward the room target instead of its old setpoint. That is harmless.

**Not covered by the suite, said plainly.** `run.py` checks the three expressions: 14 cases,
written first, red against the live config until the change. `mutate.py` checks that removing
or loosening any clause turns them red: 11 mutations. It cannot see the ordering of the actions,
the waits, or whether the unit accepts the command (*What this CANNOT catch*,
`tests/climate/README.md`). Those are verified in the house: the next start and stop of each unit
shows its setpoint in the history next to its mode change.


**Traces (2026-12-21, #184).** The automation keeps 30 traces (`trace: stored_traces: 30`) instead of
HA's default 5. It runs on the 10-minute tick and on every room-sensor change, so five traces covered a
few minutes: the short-run setpoint bug (v6.15) could not be traced and was reconstructed from history.

## v6.16 — the radiators get the first hour after night (2026-12-26)

**Observed.** Night ended at 06:00:00. The bedroom's target went from 21 to 22, the room was at 20.8
(its own meter; the AC's whole-degree probe said 22), so it was 1.2 °C behind against a boost
threshold of 1.0. The AC started at 06:00:03, with the room's morning warm-up OFF. The radiator had
been told its day target in the same seconds and had had no chance to act on it. Operator: "give the
radiators a chance to warm the air up before judging if AC help is needed".

**The rule.** `radiator_first = not night and the room's warm-up is off and night was last seen less
than 60 min ago`. While it is true, the day boost of a room with a working radiator does not START. A
unit already heating carries on to its usual hand-back: a room with Night AC is handed over warm, not
cut off. After the hour the boost threshold applies as before.

**The toggle now says one thing.** Warm-up on: the AC warms the room before 06:00 without waiting for
the boost threshold (0.5 °C behind starts it, and it runs to the day target), and may boost straight
after. Warm-up off: the radiator goes first. The warm-up is heating only; pre-cooling a room (the
office, in summer) is an operator idea for later, not built.

**Why a stamp and not the alarm's `last_changed`.** That also moves on a restart, on coming home from
Away (a cold house, where the boost is wanted) and on home → disarmed. So the loop writes
`input_datetime.climate_night_seen` on every run at night. It is written before the edge, so the run
AT the edge already sees it; a stamp made at the edge would race that run.

**Failure directions.**
- *Waits when it should not*: a room far behind at 06:00 stays cool for up to an hour. The safety
  floor, the air-filter toggle and a room whose valve cannot heat are not held back.
- *Does not wait when it should*: a missing, unreadable or future stamp means no wait, which is the
  behaviour before this change.
- The stamp is as old as the last run at night, normally up to 10 min, so the wait is 50–60 min.
- A manual night by day (a nap) also ends with the hour's wait. Its target jumps the same way.
- An Away night leaves no stamp (the alarm is not `armed_night`), so coming home is not held back.
- A room with Night AC whose unit is OFF at the edge waits like any other: the rule follows the
  warm-up toggle only. Turn that room's warm-up on if the hour proves too long for its radiator.

Tests: `cases.py` *first hour: …*; `mutate.py` *first hour: …*; `wiring.py` `night_seen_stamp` checks
the stamp is written at night only, before the rooms, and cannot stop the loop. Not covered by a test:
the live edge itself, to be read from the next morning's history.

## v6.17 — Sleeping here with Night AC, and a stop that stops at once (2026-12-26)

**Asked.** Sleeping here should prepare the room for sleep, with the AC off "unless night ac is enabled and its
required to run by automation logic". Guests have only the room page: if the AC blows in their face, switching
Night AC off must stop it immediately.

**Sleeping here.** It used to outrank Night AC. Now, with Night AC on, the night law runs under it: heat, cool or
dry, only when that law asks. Still off under Sleeping here, Night AC or not: everything by day, the morning
warm-up, and the air filter (`filter_on` reads false). Those are the 06:00 blast of v6.2, 45 minutes of it early.

`{% elif sleeping and (preheat or not (night and ac_night)) %}off`

**Stop at once.** The loop was always triggered by the toggle, but could decline to act: inside
`climate_command_settle` (240 s) of its last command, that is just after the AC started; under a person's hold
(2 h); with the breaker tripped (1 h). `automation.climate_stop_the_ac_at_once` sends OFF directly when
Night AC goes off at night, or Sleeping here goes on where Night AC does not cover it. It re-sends up to twice, 20 s
apart, while the unit runs and the toggle still says stop; that also covers a loop run already under way. It
stamps the loop's command clock, so its OFF is not read as a person at the remote.

**Only where HA controls the climate** (operator): Automatic climate and the room's HA control both on. Otherwise
neither toggle sends anything or ends a hold.

**Not stopped:** a safety run (heating below `climate_away_min`, 16 °C today, or cooling above `climate_away_max`, 30 °C). An AC
cooling a room already below the floor is stopped. **Can start again after Night AC off:** a room whose
radiator valve is offline (the v6 fallback), and a room with its air filter on. Sleeping here stops both.

Either stop also ends a person's hold on the AC (reason `external` only: ending a stand-down could
start a unit that had switched itself off). Turning the AC on at the remote afterwards is a new hold and wins.

Tests: `cases.py` *sleeping with Night AC: …*, *sleeping without Night AC: …*, *stop now: …*; `mutate.py` *sleeping: …*,
*stop now: …*. Actuation and the re-send are not covered by the suite.
Live check, 23:22 that night with the AC off: toggle to decision in 8 ms, nothing sent. Not yet seen with an AC running.
