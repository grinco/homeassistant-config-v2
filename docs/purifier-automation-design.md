# Corridor air purifier — design

Status: **implemented and live** (2026-09-20). Version 6 (2026-10-02), after round 1 of
review and **three live incidents** — the third is §7.4. The PM2.5 sensor is trusted again
(see below; §2.1 is the history).
Instance: HA 2026.9.3 Supervised, Home.

A Xiaomi zhimi mb3 air purifier and a MINI-C self-cleaning litter box share the corridor,
with the purifier directly behind the box. This document covers the automation that runs
the purifier after a cat visit, the corridor's resolved sensors, and — the part that drove
most of the design — what to do with a PM2.5 reading the operator does not trust.

It is a sibling of `climate-control-design.md` and inherits its rules deliberately; where
a decision here exists because of a bug there, the section says so.

---


## The PM2.5 sensor is trusted again (2026-09-21, evening)

`input_boolean.purifier_pm25_trusted` is **on**. The "assumed broken" verdict is withdrawn.

It was set after the sensor failed to move across 46 minutes of full airflow following a cat
visit (incident 7.2). That observation was real, but the conclusion drawn from it was too
strong. History for the same afternoon shows the reading cycling **1 → 2 → 3 → 4 → 6 → 4 → 2
→ 1** repeatedly between 14:03 and 14:33. It responds; it simply spends most of its life at
the floor because the corridor air is clean.

**Why flipping the toggle is a small change, not a risky one.** The early stop was never
gated on the toggle alone:

```jinja
pm_usable: {{ is_state('input_boolean.purifier_pm25_trusted','on') and pm_after_settle >= 2 }}
```

The second clause is a **per-run** responsiveness proof: the reading must actually have risen
above the floor after the settle delay before it is allowed any vote in *that run*. So a run
where the sensor sits at 1 throughout still goes the full 30 minutes, exactly as it does
today. Trusting the sensor restores the originally requested behaviour — *"half an hour or
until the PM reading drops back to 1"* — without removing the guard that made distrusting it
survivable.

**The dashboard banner is gone** along with the `(not trusted)` label on the PM2.5 tile. The
toggle itself stays on the Climate — advanced view, because it is a control rather than
prose, and one switch is still the whole cost of reversing this.

**What the earlier verdict got right, and should be kept:** the assumption lived in a
*toggle*, not in the automation's shape. Withdrawing it cost one service call and two
dashboard edits, and no logic changed. That is the property worth preserving next time a
piece of hardware looks dead.

## 1. The operator's request, and why it could not be implemented literally

> "start the purifier for half an hour or until the pm reading drops back to 1 after the
> cats use the toilet. the purifier is right behind the toilet"

and, separately:

> "i am not sure i can trust the pm2.5 reading from the purifier. its almost always at one"

The second sentence explains the first. **The mb3 only draws air across its laser sensor
while the fan is turning.** With the unit idle it reports a floor value — observed at 1,
with motor speed 0. So:

- "almost always at one" is very likely *not* a broken sensor. It is a sensor that is not
  sampling, because the purifier is off most of the time.
- **"Run until PM drops back to 1" is self-defeating as written.** At the moment the
  automation starts the unit, PM2.5 already reads 1. A stop condition tested then is true
  immediately, and the purifier would switch off before moving any air.

This is the whole reason the automation has the shape it has. The literal implementation
would have appeared to work — it would have turned on and off, and the log would look
right — while never clearing anything.

## 2. Trust: what a distrusted sensor is allowed to do

Three decisions, in increasing order of how much they matter.

**It is displayed.** The climate view has an "Air quality — indoors" group: the fan, PM2.5,
filter life, and the corridor temperature and humidity the purifier also reports.

### 2.1 The sensor is assumed broken, and that assumption is a toggle

During incident 7.2 the fan ran **46 minutes at motor speed ~1560**, immediately after a cat
visit, and PM2.5 never left 1. An idle sensor explains a still reading when the fan is off; it
does not explain a still reading through three quarters of an hour of full airflow. **The
inference in §1 is not supported and the operator's original suspicion is.** Their call, on the
evidence: *"for now lets just assume it broken."*

That assumption lives in `input_boolean.purifier_pm25_trusted`, which is **off**. It is a
toggle rather than a rewrite for three reasons:

- **Cleaning the laser intake later is one switch**, not a code change. These units clog and
  pin at a floor value; the operator intends to try.
- **Nothing in the automation's shape encodes a guess about the hardware** that a future reader
  would have to reverse-engineer. The logic says "is this reading allowed a vote", and a helper
  answers.
- **The behaviour barely changes**, which is the point. An unresponsive-but-trusted sensor
  already produced full-window runs. What the toggle buys is that the right thing now happens
  *because it was decided*, not because the reading happened never to rise.

**The settle and the read are still performed while untrusted.** They serve no control purpose
and that is deliberate: every run logs PM before, after settle and final, so if the sensor
starts moving again the line reads `(untrusted - MOVED, worth rechecking)` and the dashboard
card says the same. Deleting the read would make recovery invisible and leave no evidence on
which to ever flip the toggle back.

**It is shown with the evidence**It is shown with the evidence needed to judge it.** A card renders the value, how long it
has been unchanged, and whether the fan was running, then says which of three things that
means: *not sampling* (fan off), *sampling* (fan on, reading fresh), or **suspect** (fan on
and unchanged for six hours — a working sensor should move). The reading argues for or
against itself instead of the operator having to remember the caveat. This satisfies the
dashboard rule that only live state earns space: every token of it is computed.

**It drives nothing that alarms.** `binary_sensor.climate_health_risk` was built extensible
for air-quality sensors and PM2.5 is deliberately *not* wired into it. An untrusted sensor
must not be able to raise an alarm, and the climate system already has two incidents where
a bad input reached an actuator through a path nobody had traced.

It *is* allowed to end a run early — the weakest possible authority, bounded by a hard
timeout, where being wrong costs a few minutes of fan.

## 3. The automation

`automation.purifier_run_after_the_cat_toilet` (id `1789947000001`), `mode: restart`.

```
trigger: sensor.cat_toilet_excretion_times_day changed      (id: visit)
trigger: homeassistant start                                (id: boot)

boot  -> if the ownership flag is set, turn the purifier off and clear it

visit -> visit_happened?        previous value numeric AND new value strictly greater
         already_running?       fan on while we do NOT own it  -> abandon
         cancel any purifier_stop_reliably still in flight from the run this one restarted
         claim ownership                      <- BEFORE commanding (§7.4)
         fan.turn_on, re-sent every 20 s until the fan has HELD on for 15 s
           (~2 min if it answers; up to ~5 min while it is unreachable)
         we_started?            fan not known to be OFF (unreachable is not off)
           no  -> reliable stop, release, log FAILED TO START
         set preset Favorite
         delay 3 min                          <- let the sensor actually sample
         wait for:  PM2.5 below 2 for 2 min   (cleared, only if pm_usable)
                    fan on -> off for 15 s    (a person took over)
           timeout: 25 min
         we_may_stop?           not stopped by a person AND fan not known to be off
           yes -> script.purifier_stop_reliably
         release ownership

script.purifier_stop_reliably:
         repeat up to 8x: wait (<=2 min) until the fan is reachable,
                          fan.turn_off, wait (<=30 s) for it to REPORT off
```

### 3.1 The settle delay is the point

Three minutes of fan before the stop condition is armed. Without it the automation is a
no-op that looks healthy (§1). The number is a judgement, not a measurement: long enough
for a bedroom-sized unit to move the corridor's air past its own intake, short enough that
a genuinely clear corridor is not held for long. **It is the single most load-bearing
constant in the design and it is unvalidated.**

### 3.2 The clear must hold

`below: 2` for **two minutes**, not a single sample. One reading at 1 from a sensor the
operator distrusts is not evidence the air is clear. `below 2` covers 0 and 1 because the
sensor reports whole µg/m³.

### 3.3 Never turn off what we did not turn on

If the purifier is already running when a cat visits, a person started it, and switching it
off half an hour later would be taking control away from them. `already_running` detects
that and the run ends immediately. The wait also watches for the fan going off, so a manual
switch-off abandons the run rather than being fought.

This is not hypothetical caution. On 2026-09-20 the climate automation stamped a two-hour
hold on a room and pushed the operator a notification blaming them for a change they had
not made. The rule that came out of it — *only ever act on what you can actually establish,
and never take control away from the operator* — is applied here before it could bite.

### 3.4 The visit counter is not a clean event

`excretion_times_day` resets to **0 at midnight** and returns from `unknown` after a
restart. A bare state trigger fires on both. `visit_happened` requires the previous value to
be numeric *and* the new value strictly greater, rejecting a reset, a restore, and a
repeated identical report from a cloud integration.

### 3.5 Ownership survives a restart; a run does not

`mode: restart` means a second cat restarts the timer, which is wanted. But an HA restart
mid-run loses the run and would leave the purifier on indefinitely, so ownership lives in a
persistent `input_boolean` and the boot trigger clears it. This is the P1 lesson from the
climate work, where `last_changed` resetting at boot was misread as everyone touching
everything at once.

### 3.6 Ordering

The preset is set *after* `fan.turn_on`, never before. On the sibling Samsung units a
preset sent to an off device turns it on in an unexpected mode; the same discipline is
nearly free here. It is `continue_on_error` because the unit running matters more than the
mode it runs in.

### 3.7 Timing

3 (settle) + 25 (wait cap) = **28 minutes**, about the half hour asked for. The 2-minute
hold runs *inside* the 25-minute cap as the `for` on the clear trigger — it is a floor on
how fast the run can end, not an addend. (Round 1 caught the arithmetic double-counting.) The litter box auto-cleans
six minutes after a visit and the rake stirring is a second odour burst, so the window
covers it deliberately.

---

## 4. Corridor sensors and the aggregates

The purifier reports corridor temperature and humidity. Both now feed the household and
downstairs means (upstairs untouched, the corridor being downstairs).

They go in through a **resolved sensor of the corridor's own**, not directly. The invariant
is that aggregates read resolved per-room sensors and never raw device probes: mixing a
probe in would contradict the record and mean a better corridor sensor later has to be
wired in twice. The corridor's version is thinner than a room's — one source, no fallback,
**no offset**, because any bias from the unit's own motor heat is unmeasured and inventing a
correction is what round 12 of the climate review was about.

The corridor is **not** a controlled room. The climate loop's room list is unchanged.

**Known gap.** `binary_sensor.climate_health_risk` iterates an explicit five-room list, so
the corridor joined the *averages* but not the *mould check*. That is the status quo rather
than a decision — the corridor now has the temperature and humidity the check needs, and it
is the room with the litter box in it. Raised, not actioned.

---

## 5. What is tested, and what is not

Guard expressions are covered by `tests/climate/`, extended for this automation:
`visit_happened` across a real visit, the midnight reset, a restart restore, an unchanged
repeat and the boot trigger; `already_running` and `we_may_stop` across ownership. Four
mutations — bare state trigger, missing numeric guard, stopping a person's purifier, taking
over a running one — each turn a case red.

**The sequencing is not tested and cannot be by that harness.** Turn on → settle → wait →
turn off is exactly the class the suite's README names as its blind spot: no step order, no
restart, no triggers. This automation is almost entirely that class.

**It has never run.** Every statement about its behaviour is derived from the live guards
and the device's reported state, not from an observed cycle.

---

## 6. Open questions

1. **3 minutes** (settle) and **below 2** (threshold) are load-bearing and unmeasured — the
   settle by §3.1's own admission, the threshold because the floor value *is* the failure
   mode. **Favorite level 9**, the 2-minute hold and the 25-minute cap are comfort settings
   in a different class. Round 1 was right that lumping them together hid which ones matter.
2. ~~If the sensor is stuck at 1, every run goes to the full cap.~~ **Superseded by v3.** The
   early stop is now armed only when PM2.5 rose above the floor, so a floor-stuck sensor gets
   no vote and the full window runs by design rather than by accident. Round 1 argued this
   case ends runs at ~5 minutes; that reading of `numeric_state` arming semantics is wrong —
   a trigger whose condition already matches at attach is not armed and never fires — but the
   fix was worth making anyway, because the old design's safety depended on winning that
   argument.
3. **Stuck high** → no early stop, full cap. Bounded and visible. Still true, still tolerable.
4. **Multiple cats.** `mode: restart` restarts the window including the settle. Safe for
   cleaning. The *control* half of this was F4 and is fixed: a manual stop now suppresses
   re-starts for 30 minutes.
5. ~~Nothing reports that the automation ran.~~ **Fixed.** `input_text.purifier_last_run`
   holds one line per run — outcome, duration, PM before/after-settle/final, whether the
   sensor was responsive, corridor temperature before and after. Deliberately temporary.

---

## 7. Two live incidents, and what they cost

### 7.1 The reload (22:07)

A cat used the box at 22:07. **v1 ran.** Writing v2 minutes later reloaded the automation with
that run in flight, and the fan was left on with the ownership flag set.

**A reload is not a restart.** It kills an in-progress run exactly as a restart does, but it
does not raise the `homeassistant` `start` event, so recovery never fired. Recovery now also
triggers on `automation_reloaded`.

Recovery is gated on the **ownership flag alone**. A draft briefly used "flag on OR fan on",
which would have switched off a purifier a person started by hand on every reload and every
restart — the thing this design exists to avoid.

### 7.2 Reading the device too soon (22:23) — the expensive one

A cat visited at 22:23. v2 ran, commanded the fan on, and **declared the start a failure.**
Measured from history:

| time | fan | what happened |
|---|---|---|
| 22:23:05.19 | **on** | our `fan.turn_on`, reported optimistically |
| 22:23:06.38 | **off** | the miio integration polled the device, which had not acted yet |
| 22:23:10 | *(our read)* | saw `off` → **FAILED TO START** → released ownership, stopped |
| 22:23:23.14 | **on** | the device actually started, motor to 1524 |

The run abandoned ownership *while the fan was coming on*. Nothing owned it and nothing would
stop it: **it ran for 46 minutes until the operator noticed.** Worse, `already_running`
(fan on, flag off) would have made every future visit abort — silently, for ever.

**This is the climate `unit_moved` bug in a different device.** That one read a unit's
`last_changed` too soon after commanding it and mistook obedience for a person at the wall.
This one read a fan's state too soon after commanding it and mistook success for failure. v2's
own note said *"never assume the service call worked"* — and then implemented the check as a
single sample at a **guessed 5-second offset**, which is the same error with the opposite sign.

**The fix is to stop sampling at a guess.** The start is confirmed by *waiting* for the fan to
report `on` and hold it 15 seconds, with a 120-second timeout. That is self-timing: it costs
nothing when the device is quick, the 15-second hold ignores the 1.2-second optimistic blip,
and it tolerates a device that takes 18 seconds — or 60 — without any constant needing to be
right. The same hold is now on the human-stop trigger, so the identical flap cannot be misread
as a person switching the fan off mid-run.

**If the start is never confirmed, the fan is commanded off.** Abandoning is what stranded it.

**`already_running` now speaks.** Refusing a fan somebody else started is still right, but a
*silent* refusal is how a stranded fan would have disabled this automation permanently without
a word. It now writes a line saying why it did nothing.

### 7.3 The pattern

Neither incident was found by review. Both were found by the system doing its job while
somebody watched — the reload by editing a file mid-run, the misread by the operator noticing
a fan that would not stop. That is now three times in this project that the worst bug was
found in production and not on paper.

### 7.4 The fan drops off the network, and every guard read that as "off" (v6, 2026-10-02)

Reported by the operator: *the purifier doesn't always start after a visit, and sometimes
doesn't stop after half an hour.* From 2026-09-28 the miio link drops the fan to
`unavailable` for 20–60 s every few minutes. Three episodes from history (local time):

| when | what the automation saw | what happened |
|---|---|---|
| 09-28 21:02 | end of a full window; fan `unavailable` | `we_may_stop` was `is_state(on) and …` → **false**, no off command at all. Fan came back `on`, ran to 21:56 |
| 09-29 08:39 → 08:41 | two visits 101 s apart | the first run was inside the confirm wait, **before** claiming ownership. `mode: restart` killed it; the second run saw "fan on, not ours" and skipped. Ran until 22:16 — 14 hours — and silenced six more visits |
| 10-01 13:46 | fan `on` at 13:46:16, `unavailable` at 13:48:10 | the confirm was `wait_for_trigger to: on`, which needs a *transition* — the fan was already on, so it always ran its full 120 s, then sampled once. The sample landed in a dropout → FAILED TO START → `fan.turn_off` sent to a device that could not hear it. Back `on` at 13:49:07, owned by nobody; the 15:46 visit skipped it |

**One root cause, three faces.** Every decision was a single snapshot of
`is_state(fan, 'on')`, which answers "is it known to be on?" when every guard needed "is it
known to be off?". On a device that is regularly unreachable those disagree for minutes at a
time. Two aggravating factors: §7.2's confirm wait never actually waited *for* anything (the
optimistic `on` arrives inside the `turn_on` call, before the wait attaches), which made a
2-minute window both for the dropout to land in and for a second visit to orphan the fan; and
every off command was fire-and-forget.

**v6:**

- **Ownership is claimed before the fan is commanded.** A restarted run then sees its own fan
  as its own. The opposite direction (flag on, fan off) is the one boot recovery already
  handles, and a run that ends normally clears it — so this is the safe way round.
- **The start is a retry loop, not a sample.** `turn_on` is re-sent every 20 s while the fan
  is not `on`, until it has held `on` for 15 s (a native state condition with `for:`) — six
  tries if the device answers, up to fifteen (~5 min) while it is still unreachable, so the
  verdict is almost never taken on a fan nobody could reach. That keeps §7.2's 15-second hold and also covers a visit that lands during a
  dropout, which v5 could not start at all.
- **`we_started` and `we_may_stop` ask "not off", not "on".** Unreachable carries on with the
  run, or still gets stopped.
- **Every stop goes through `script.purifier_stop_reliably`**: wait until the device is
  reachable, send off, wait for it to *report* off, retry up to eight times (~20 min). Used
  at the end of a run, on an unconfirmed start, and in boot recovery. The run log line now
  says `FAN DID NOT CONFIRM OFF` if even that fails.
- **The person-stop trigger needs `from: on`.** A reconnect that reports `off` is
  `unavailable → off`, not a person; v5 would have counted it and started a 30-minute
  cooldown.

**What is tested.** `we_started` and `we_may_stop` with the fan `unavailable` — both returned
false on v5 (replicated against the live expressions before the change) — plus two mutations
that put `== 'on'` back. **The order of ownership and command, the retry loops and the
`from: on` are sequencing and are not tested** — the harness has no step order (§5). They were
checked by reading the stored config back, and the first real cycles are what will prove them.

**Review round (`review-20261001-39cc.md`).**

| # | Finding | Verdict | Status |
|---|---|---|---|
| F1 | `we_started = not off` turns a dropout longer than the 2-min loop into a run against a fan that never came on | **Confirmed**, but the claimed blast radius is wrong: the flag does not make later visits refuse (`already_running` needs the fan *unowned*), they restart the run and retry the start | **Fixed** — the loop keeps trying for up to ~5 min while the fan is unreachable; past that, carrying on and stopping reliably is still the safe direction |
| F3 | Under `mode: restart` a second visit can land during the blocking stop. If the cancelled run's script keeps going it fights the new start, and the fan going off would read as a *person* (`from: on`, 15 s) and arm the 30-min cooldown | **Confirmed as a risk** — whether HA cancels a blocking script call with its caller was not established, so the fix does not depend on it | **Fixed** — each new run calls `script.turn_off` on the stop script before claiming |
| F2 | `we_may_stop` no longer contains `we_started`; the deleted case was the operator-control assertion at the stop | Correct. The invariant moved: `we_may_stop` is only reachable after `we_started`, ownership is claimed before commanding, and a person's own fan is refused at visit time by `already_running`; a person who switches it off mid-run is `stopped_by_human`. Re-adding `we_started` would be a term that is always true where it is evaluated | **Documented here**, not re-coded |
| F4 | Boot recovery now blocks on a stop that can take ~20 min if the device is slow to connect | Correct | **Accepted** — the log line is written when it finishes, and says so if the fan never confirmed off |
| F5 | A person switching the fan off *during* a dropout gives `unavailable → off`, so `from: on` misses it and the cooldown does not arm | Correct | **Accepted** — the stop is a harmless no-op; the cost is that the next visit can re-run. If "it came back on right after I turned it off" is ever reported, this is why |
| F6 | The reachability wait sends the off anyway on timeout; the alias implied a gate | Correct | Alias renamed |
| minor | Run-log suffix inconsistent across the three stop sites | Correct | All three now append `FAN DID NOT CONFIRM OFF` |

**Not fixed here: why the device drops.** That is Wi-Fi or the miio integration; the
automation now tolerates it, it does not cure it.

---

## 8. Round-1 review

Artifact `review-20260920-2ca2.md`.

| # | Finding | Verdict | Status |
|---|---|---|---|
| **F2** | Shutdown gated on the persistent ownership flag makes the 25-minute backstop conditional on the very state whose failure is the failure mode. Flag off + fan on → timeout skips the turn-off, boot recovery does not fire (it only acts when the flag *is* set), every later visit refuses to touch the fan → **stranded on for ever** | **Confirmed by trace** | **Fixed** — shutdown turns on `we_started`, a run-local fact from re-reading the fan after commanding it |
| **F3/F1** | The early stop lets a sensor the operator distrusts end every run | **Mechanism disputed** (a `numeric_state` trigger already matching at attach is not armed, so a floor-stuck sensor runs to the cap, not ~5 min) — **but the concern is right** | **Fixed structurally** — the early stop is armed only if PM rose first |
| **F4** | A person who switches the fan off *between* visits has it re-ignited by the next cat, with no signal | **Confirmed by trace** | **Fixed** — 30-minute cooldown after a manual stop |
| F5 | Motor heat biases the corridor reading into the household mean during every run | Confirmed; display-only, control loop unaffected | **Instrumented, not corrected** — the run log records corridor temp before and after so the bias gets measured instead of guessed |
| F6 | The `for` clock's reset behaviour is load-bearing and unstated | Correct | **Documented** (§3.2) |
| F7 | The room with the litter box is excluded from the mould check | Correct, and **coupled to F5** | **Deliberately not actioned** — adding it before the bias is measured would feed a run-correlated temperature into a safety sensor, which is the path §2 exists to block |
| F8 | Boot race could start a spurious run | **Guard already holds** — a restore leaves the previous value non-numeric | No change |
| minor | §3.7 double-counts the hold | Correct | Fixed |

The review's most valuable contribution was not a bug I had missed in code — it was noticing
that **§6.2 analysed the system's headline failure mode backwards**, and that the trust
boundary in §2 was asymmetric in a way the document did not admit. Both are now stated.

---

## 9. What to watch

`input_text.purifier_last_run` after the next few visits:

- **Did PM2.5 leave 1 during the settle?** The line shows `pm before>after-settle>final`. If
  the middle number is always 1 and the line says `UNRESPONSIVE`, the sensor is pinned and
  the operator's original suspicion was right after all.
- **How did the run end?** `cleared` / `full window` / `stopped by hand`. A string of
  `full window` with `UNRESPONSIVE` is the sensor failing, not the air being dirty.
- **Did corridor temperature jump?** The `corridor X>Y` pair is the F5 measurement, and it
  decides whether the corridor may ever join the mould check.
- **Did the fan and the flag move together?** Any cycle where they disagree is F2 returning.

---

## 9. Bedroom purifier: clean the air by day (2026-10-31)

`automation.purifier_bedroom_air_quality_by_day` (id `1792300000001`), `mode: single`,
`max_exceeded: silent`. The device is a Philips AC2889/10 (`fan.ac2889_10`, device renamed
*Philips Air Purifier* to match the corridor's *Xiaomi Air Purifier*). It is a sibling of the
corridor automation, not a copy of it. The corridor's runs are *event* driven (a cat visit, then
a timed window). This one is *state* driven: the readings decide, every time they change.

### 9.1 The request

> "make sure it starts automatically during the day when either pm2.5 or the allergen index is
> above 2.5 ... turn it off when pm drops to or below two or allergen to one (make sure you cover
> the cases when allergen is one while pm2 is high)"

The bracket decides the reading. Taken literally, "turn off when PM ≤ 2 **or** allergen ≤ 1"
stops a run started by PM 6 the moment the allergen index reads 1, which it does most of the
time. So the run is **hysteresis on both readings**:

| | PM2.5 (5-min mean) | allergen index (5-min mean) |
|---|---|---|
| **dirty**: starts it | > 2.5 | **or** > 2.5 |
| **clear**: stops it | ≤ 2 | **and** ≤ 1 |

Between the two (PM 2.5, or allergen 1.5–2.5) nothing changes. The mirror of the named case,
PM clean with allergen still high, is held the same way: climate v5.4/v5.5 each fixed one
direction of a two-way hazard and shipped the other.

### 9.2 Day is the house's day

Night is the alarm in `armed_night`; `schedule.climate_night` stands in only while the alarm
itself is `unavailable`/`unknown`. This is the same expression as the climate loop, the
radiators, Adaptive Lighting and `binary_sensor.lighting_night`. The automation keeps its own
copy because it triggers on the alarm changing (harness `NIGHT_CONSUMERS` says why), and the copy
is registered there, so the shared night truth table runs against it and `wiring.py` fails if it
drifts out of the list.

- **By day:** dirty air starts the purifier in preset *Auto*.
- **At night:** nothing starts, and the purifier is off whoever started it (operator, 2026-11-07:
  the bedroom is slept in). This replaces the earlier rule that left a person's run alone at night.
  By day a run a person started is never touched.

### 9.3 Ownership, and a person's choice

Same rule as §3.3: never turn off what we did not turn on. `input_boolean.bedroom_purifier_auto_run`
is claimed **before** commanding (the §7.4 lesson) and released only once the fan *reports* off.

- Fan `off` while we own it means a person switched our run off (or the device lost power).
  The automation releases it and stamps `input_datetime.bedroom_purifier_manual_stop`. For 60
  minutes dirty air does not restart it, so a person who wanted quiet is not overruled
  within seconds. The stamp is seeded to the year-2000 sentinel (never).
- A start that ends with the fan known `off` releases **without** the stamp: a failed start is
  not a person.
- `unavailable` is not off: an owned fan that is unreachable is still stopped; an idle fan
  that is unreachable is not started.

**v2 (2026-12-30): the first switch-off did not hold.** Operator: "when i turn off the air purifier
in the bedroom first time it always turns on again, then turns off for the second time". Two faults,
one hiding behind the other, both read from the recorder:

1. *A false release.* 0.05-0.3 s after our start reports `on`, the integration writes a stale `off`
   and corrects it at the next poll, 29.6 s later (seen on 27, 28, 29 and 30 December). The start run
   had already finished, so that `off` read as a person: ownership was dropped and the hour stamped.
   The fan then ran on, owned by nobody, and by day was never stopped on clean air.
2. *A switch-off we did not own set no hold.* With the hour from the morning long expired, the
   evening switch-off (20:09:10) found dirty air, no owner and no cooldown, and the fan was
   restarted in the same second. The second switch-off, now of an owned run, held.

What changed:

- `person_off` is the trigger itself: this fan going `on` -> `off`. `act` releases, and stamps the
  hour, when the fan is off and it was either ours **or** just switched off. A return from
  `unavailable` is not a switch-off. Our own stop does not count: its `off` arrives while the stop
  run is still active, and `mode: single` drops it.
- After a start the run stays active for 45 s (one and a half polls), so the stale `off` and its
  correction are dropped the same way. A person who switches it off inside that window is still
  honoured: ownership stays claimed with the fan off, so the next run releases it and stamps the hour.

Not tested: the 45 s settle, which is step order (see 9.6).

Review `review-20261230-2a3d`, and what was decided:

- *Our own stop's `off` could land after its run ended and stamp an hour.* Disputed: the stop run ends
  only once the fan reads `off`, or after 2 min with ownership kept. The recorder shows ownership
  released 4-9 ms after the `off`, by the same run.
- *Judge the echo by how long the fan was `on`, not by a settle.* Not enough: ignoring that one
  trigger leaves "ours and off" for the next reading, seconds later, which releases it all the same.
  45 s rests on four mornings of one device. If the poll slows down, fault 1 returns, but fault 2 stays fixed.
- *A restart inside the settle orphans the claim.* Disputed: HA start is a trigger, and so is every 10th minute.
- **Accepted:** a night edge inside the settle is acted on at the next run, at most 10 min later (as 9.7,
  row 2.3). A switch-off during a dropout (`on` -> `unavailable` -> `off`) of a run we do not own sets no
  hold. A stale echo after a *person's* start stamps an hour without auto-starts.

### 9.4 Why means, not raw readings

The raw readings move 1 → 5 → 1 within 30 s while the unit cleans (history, 2026-10-31 17:41-17:46).
A threshold on them would start and stop the unit on noise. Two native **statistics** helpers,
`sensor.bedroom_purifier_pm2_5_mean` and `sensor.bedroom_purifier_allergen_mean`, take the mean
over 5 minutes with `keep_last_sample` (so a reading that stops changing keeps its value rather
than going unknown). They are attached to the purifier's device and labelled `not_on_room_pages`, so they never
appear as duplicate tiles. A missing reading maps to −1 and is neither dirty nor clear: no
reading never starts a run and never ends one (night still does).

### 9.5 Dashboards

- **Bedroom page:** generated, as every room page is. The fan already appears under *Air*, and its PM2.5
  under *Environment*, the same way as the corridor's purifier. The allergen index has no device class.
  Like the Zigbee VOC index, it is matched by its id suffix: the rule is now
  `/_(voc|allergen)_index$/` in every room (lint C14 one skeleton, C18 with the widened `ENV_ID_RE`).
- **Climate → Air quality, indoors:** next to the corridor purifier: the unit, PM2.5 and allergen
  meters, pre-filter cleaning due and HEPA hours left.

### 9.6 What is tested, and what is not

`tests/climate/cases.py`, *bedroom purifier*: `dirty` and `clear` straddle both thresholds,
including the named case and its mirror; `act` covers start, night, person's run, our run,
unreachable, released, and cooldown; plus the shared night truth table. `mutate.py` has seven
mutations (OR at the stop, PM-only start, unknown counted as clear, starting at night, stopping
a person's run, an unreachable run left on, no cooldown); all are caught. v2 adds three (only our own
run's switch-off holds, a dropout counts as one, any entity's on to off counts).

**Not tested:** the sequencing (claim → command → confirm → release), the waits, and the
statistics helpers' windowing. As with §5, the harness has no step order.

**Resolved 2026-10-31: the AC2889 samples while off.** The operator confirmed it reports in
standby, and history agrees: PM2.5 kept changing after a manual off at 19:10. Kept below for the
record, since the corridor's mb3 behaves the other way.

~~Open: does the AC2889 sample while off?~~ The corridor's mb3 does not (§1). If this unit's
sensor also stops while it is off, the readings freeze at their last value after a stop and
dirty air in an idle bedroom is never seen, so no start ever fires. The unit had been on
continuously since it was added, so this was not observable on day one. Check the PM2.5 history
after the first automatic stop. If the readings are flat while the fan is off, the fix is a
periodic sampling run, not a threshold change.

### 9.7 Review (`review-20261031-50bf.md`)

| # | Finding | Verdict | Status |
|---|---|---|---|
| 2.3 / 4 | `mode: single` drops a fan-state, alarm or reading trigger that lands during our own 2-min start/stop wait. A person's toggle or the night edge in that window is not acted on at once | Correct | **Accepted.** Every run re-reads the whole state, as in the climate loop (`automations/README.md`, run modes). The next mean change or the 10-min tick decides the same thing, so the delay is bounded at 10 minutes |
| 2.1 | A person toggles our fan off and back on inside the wait: we keep the claim and stop it later when the air is clear | Correct, narrow | **Accepted.** From the outside that sequence is indistinguishable from "left it on". A person who wants it on regardless switches it off and on again after the run ends, and it is theirs |
| 3 | `owned` + `off` that is not a person (power loss, `unavailable → off` on reconnect) stamps the 60-min cooldown | Correct | **Accepted** (same class as corridor F5). The cost is one hour without auto-start. If "it did not start this afternoon" is reported, check for a dropout first |
| 3 | Philips *Auto* switching itself off would read as a person | **Disputed** | Auto varies fan speed; it does not switch the unit off |
| 5 | Stale statistics means after the source goes unavailable could start or stop on old data | **Disputed** | The source and the fan are one device. While it is offline the fan reads `unavailable`, and a start needs it known `off`. An owned run being stopped then is the safe direction. After a restart the means read unknown → −1 → no action until a reading arrives |
| 6 | Sampling while off is a ship blocker | **Resolved** | The AC2889 reports in standby (operator, 2026-10-31; PM2.5 history after a manual off agrees), so dirty air in an idle bedroom is seen |
| matrix | Sequencing, wait concurrency, statistics windowing untested | Correct | The harness has no step order (§5); stated in §9.6 rather than implied |
