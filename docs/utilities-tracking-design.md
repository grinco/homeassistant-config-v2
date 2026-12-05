# Gas and water tracking: design

*2026-11-08. Decisions from the operator are recorded. Water capture and wiring: 2026-11-30 (see "As built").*

## Goal

Track gas and water consumption in Home Assistant over time, so the Energy dashboard shows
them beside electricity and so a sudden change in use is visible (a leak, a stuck tap, a
boiler that runs too often). Two sources with different characters:

- **Water:** a Qundis smart meter that emits readings over radio (868 MHz). Automatic and
  frequent. Received with an RTL-SDR dongle (planned, not yet bought).
- **Gas:** read by hand from the meter once a week. The reading is only as good as the person
  who types it in, and that person sometimes forgets, so missing readings are expected.

Both end in the same shape: a cumulative total that only goes up, plus a per-day, weekly or
monthly consumption derived from it. The Energy dashboard and the statistics recorder need
exactly that shape.

## Principles

- **A total, not a rate.** Store the meter's cumulative reading (m³ for gas and water). Derive
  consumption with `utility_meter` or the statistics recorder. Never store a consumption number
  as if it were a reading, because a missed reading then silently loses volume.
- **Prefer native helpers.** `utility_meter` for daily, weekly and monthly consumption; the
  Energy dashboard for gas and water once they carry the right `device_class` and
  `state_class`. Template sensors only where a native option cannot express the case.
- **Check, don't trust.** A manual gas reading is checked against the previous one and against
  the expected range before it is accepted. An RF reading is checked for a frozen value and for
  a counter going backwards.
- **Keep the raw reading.** Whatever decodes the radio packets keeps the meter's own counter.
  Any later correction (a changed decoder, a meter swap) is applied to the derivation, never to
  the stored total.

## Water (Qundis radio meter)

### Capture

The meter is a Qundis unit transmitting on 868 MHz. Qundis products use the wireless M-Bus
(wM-Bus, EN 13757-4) radio standard, which is the usual target for `wmbusmeters` on an RTL-SDR.
That is the working assumption; it is confirmed by the first capture, not assumed in the
configuration. Plan:

1. Listen on 868 MHz with the RTL-SDR and log raw frames for a day, to confirm the protocol,
   the meter's ID and the reporting interval.
2. Decode with `wmbusmeters` (or `rtl_wmbus` for raw frames). If the frames do not decode as
   wM-Bus, fall back to a manual decode against the vendor's documentation.
3. Compare one decoded total with the meter's own display at the same time. This confirms the
   unit (m³ or litres) before anything is wired into Home Assistant.
4. Only then wire it into Home Assistant (below).

### As built (2026-11-30)

The capture plan above ran on 2026-11-30 with the house's old E4000 RTL-SDR on the HA box.

- **Protocol confirmed:** wM-Bus at 868.95 MHz, mode C1, **unencrypted**. The meter sends about
  every two minutes and alternates two frames, CI 0x72 (61 bytes) and CI 0x78 (84 bytes), both
  carrying its counter as 8 BCD digits in litres. Six neighbouring meters (Qundis and Techem) are
  heard too; only the house's meter id is wired in.
- **Decoder:** the **rtl_433 app** (pbkhrv/rtl_433-hass-addons), not wmbusmeters. The operator
  chose rtl_433 so the same radio also serves the Bresser weather station and later 868 MHz
  devices. wmbusmeters was tried first and decoded nothing in ten minutes on the same dongle.
  Config: `rtl_433/sdr868.conf.template` (the app reads it from `/config/rtl_433/` and fills the
  MQTT credentials itself). Protocol 104 only, 1.2 Msps, dongle pinned by serial.
- **The decode is in Home Assistant, not in the decoder.** rtl_433 checks the CRC and publishes
  the frame as hex, but does not understand Qundis' layout. `custom_templates/water_meter.jinja`
  (`qundis_total`) takes the counter from either frame and applies the checks: a lower reading
  or a jump of more than 10 m³ over the last state keeps the last state. This moves the
  "decrease is rejected before the publish" check from the decoder to the sensor's
  `value_template`; the effect on the recorder is the same. Cases: `tests/water/`.
  A rejected jump is kept out, not flagged; if the meter is ever swapped, the sensor stays frozen
  at the old value until the state is reset by hand.
- **Entities:** `sensor.water_meter_total` (MQTT, `water` / `total_increasing`, m³),
  `sensor.water_meter_signal` (RSSI, expires after 6 h), `binary_sensor.water_meter_silent`
  (problem: no frame for 6 h), `utility_meter` helpers `sensor.water_daily` and
  `sensor.water_monthly`. The total is the Energy dashboard's water source.
- **Rejected readings are visible** (review 2026-11-30 #1): `sensor.water_meter_raw` is the
  counter with no checks; `binary_sensor.water_meter_rejecting` turns on when it differs from the
  total for 30 min, so a frozen total (layout drift, a swapped meter) no longer hides behind
  healthy radio. A first reading of 0 is not accepted (#2).
- **The meter's own memory** (short frame only): the counter at the year's due date (31.12) and
  at the last month end, with their M-Bus type G dates (`qundis_history`). `sensor.water_this_year`
  and `sensor.water_this_month` are the total minus those, so a Home Assistant outage loses
  nothing. They replace the monthly `utility_meter` (removed the day it was made); the daily one
  stays for "today".
- **Flow history (2026-12-03, operator: "log the history of the water debit"):** `sensor.water_flow`,
  L/min, `volume_flow_rate` / `measurement`, so the recorder keeps its 5-minute and hourly
  statistics for good. One value per radio frame: the average flow over the interval since the
  last frame, `water_flow_step` in `custom_templates/water_meter.jinja` (cases and mutations in
  `tests/water/`). The signal changes with every frame and the total only when water ran, so
  the trigger is `sensor.water_meter_signal`; the sensor keeps the last good total and time in
  its attributes. It lags the water by up to one interval (110 s by day, 7.4 to 7.7 min in the
  evening). A missed frame, or one whose RSSI repeats the last exactly (no state change, so no
  trigger), lengthens the interval instead of inventing a burst. When the signal expires (no
  frame for 6 h, `expire_after: 21600`) it goes unavailable, which `not_to` ignores; the next
  frame measures the whole gap, so the litres are kept, averaged over it. A restart keeps the
  baseline when the attributes are restored with the state; only when they are not is the first
  frame unknown, and it starts the next interval. An unreadable total, two frames at the same
  time and a total that steps back also give unknown, never 0; an unreadable total with no
  baseline starts none. Shown on the Energy view as "Water flow, last 24 h", the spot price
  chart's format, but at 10-minute maxima: a 5-minute bucket is shorter than the evening
  interval and would leave gaps. The flat's tap pressure is low (top floor): the
  2026-12-03 bath filled at 5-8.4 L/min. The YAML lives in the live `configuration.yaml`
  (`template:`, after Last bath), which is not in this repository:

  ```yaml
  - triggers:
      - trigger: state
        entity_id: sensor.water_meter_signal
        not_to: [unavailable, unknown]
    sensor:
      - name: Water flow
        unique_id: water_flow_per_frame
        default_entity_id: sensor.water_flow
        unit_of_measurement: L/min
        device_class: volume_flow_rate
        state_class: measurement
        icon: mdi:water-pump
        state: "{{ step.flow }}"             # step = water_flow_step(this.attributes.last_total,
        attributes:                          #   this.attributes.last_t, states('sensor.water_meter_total'),
          last_total: "{{ step.total }}"     #   as_timestamp(trigger.to_state.last_changed)) | from_json
          last_t: "{{ step.t }}"             # written out in full in each template
  ```

  No `availability` template: an unknown flow renders as state unknown while the attributes
  still move, so the first frame sets the baseline.
- **Price:** 141.32 CZK/m³ (operator, last year's bill), a fixed price on the Energy water source.
- **Leak, continuous flow:** `binary_sensor.water_used_last_hour` (counter moved within the hour);
  on for 24 h = water never rested -> `automation.water_running_for_24_hours`, Vadim only.
  A restart resets the 24 h, which delays detection rather than inventing one.
- **Water while Away:** `automation.water_used_while_away` - the counter rises after 30 min armed
  Away (grace for the last flush and the cistern refill), not while the dishwasher runs. One note,
  then an hour of quiet. Vadim only.
- **Litres per shower and bath:** `automation.water_measure_a_shower_or_bath` treats one run of
  water as "the counter moves after >= 5 min of rest, until `water_session_over`: still for 16
  min". The humidity rise per wet room is `water_session_rise`: the highest of the 30-min peak
  (`sensor.<room>_humidity_peak_30min`) and the live reading at the end, minus the lowest of the
  20-min low (`sensor.<room>_humidity_low_20min`, read at the start) and the live reading at the
  start. `water_session_kind` classifies: shower >= 8 points and >= 10 L, bath >= 4 points and
  >= 40 L, shower first. The thresholds come from two days of 5-min humidity maxima: showers rise
  10-35 points, the bath about 6. Event `water_session` feeds `sensor.water_last_shower` and
  `sensor.water_last_bath` (litres; minutes and start as attributes). `minutes` runs from the
  first kept meter change to the last kept change, without the 16-min tail.
  - **Trickles at both ends dropped (2026-12-02).** The run records every reading; `water_session_span`
    drops leading and trailing intervals under 3 L and under 0.5 L/min, so a hand-wash before a
    shower and the sink after it no longer add their litres and minutes (that evening: 79 L / 58 min
    recorded, 70 L / 15 min of showers). Two showers back to back stay one
    session: the meter and the saturated humidity sensor cannot separate them. Design and evidence:
    `docs/humidity-and-airing.md`.
  - **Draws before a bath dropped (2026-12-03).** Small draws under 16 min apart kept a bath's run
    open from 19:33 (170 L / 68 min). The span is now the core of flow at 15 % or more of the
    session's fastest interval, plus one flow interval either side: 160 L / 30 min from 20:10.
  - **Why 16 minutes and a pre-start low (2026-11-30).** By day the meter is heard every ~110 s,
    but from 19:01 that evening only every 7 min 43 s. The old rule ("over after 6 min still")
    closed a session before the next reading. A 20:34-21:00 shower (~53 L, humidity 60 -> 98 %)
    became four sessions of 29/9/8/7 L. Its baseline was the humidity at the first meter change,
    at 20:41, with the room already at 96 %, so the rise read 0. 16 minutes is just over two slow
    gaps (15.4), so one unchanged reading mid-shower does not split it. Whether the slow rhythm
    is the meter's evening schedule or the receiver missing the short frames is not yet known.
  - The statistics helpers keep their last sample, but are empty after a restart until their
    source changes (the bathroom can go 2 h unchanged); the live readings in the rise cover that.
  - **The start gate and the end gate assume different rhythms.** "Moves after >= 5 min of rest"
    filters the fast daytime rhythm; at 7 min 43 s every change passes it. That is harmless only
    because the 16-min end keeps one shower in one session. Change one, check the other.
  Known limits (review 2026-11-30):
  - Water used within 16 min of a session's last change joins it. A bath run less than 16 min
    after a shower is one session with both rooms' rises, classified as a shower (the shower is
    checked first). Start triggers during that tail are dropped on purpose (`mode: single`):
    their water is counted in the running session, not lost.
  - The 30-min peak can still hold the end of an earlier shower if this session ends within 30
    min of it. Its pre-start low is then high too, which shrinks the rise, but a short tap run
    in a still-steamy shower room can read as a shower if it reaches 10 L.
  - A pause of 16 min or more splits a session, and a session is recorded only 16 min after the
    water stops; a session whose total goes unknown mid-run (restart) reads as 0 L, "other".
- **Where it shows:** Admin -> Water & Outdoors (everything); Home -> Energy, a Water section
  (today, this month, this year, last shower and bath); Home -> Needs attention, only while on:
  `binary_sensor.water_never_rested` (24 h of flow, problem class, deliberately not moisture so
  it is not listed as a room's leak sensor), meter silent, readings rejected. The two phone alerts
  go through `notify.mobile_app_*`, so the push mirror keeps them in the bell.
- **One condition, two surfaces, by design:** the 24 h phone alert (its trigger's `for: 24 h`) and
  `binary_sensor.water_never_rested` (`delay_on: 24 h`) watch the same thing. The phone is for
  Vadim; the Home entry is for whoever looks. A restart resets both 24 h timers together, so they
  cannot disagree; both report a leak that spans a restart a day late (accepted). The sensor is
  defined in the live `configuration.yaml` (template, device_class problem) next to the other
  water template sensors; the Needs attention section gate is one OR (lint C30 checks it).
- **Gas on the Energy dashboard:** `sensor.gas_total` is its gas source (m³). It moves only when a
  reading is entered, so a week's gas lands on the entry day; accepted, no smoothing. No price yet.
- **Decided (review round 2):** the Away alert's dishwasher guard lets an `unknown` dishwasher
  through, so the alert fires. For a leak alert a false alarm is the safe direction. The meter id
  is checked by the MQTT topic, not the macro (comment in `water_meter.jinja`).
- **Display check (step 3):** the radio runs a constant ~0.135 m³ ahead of the dial. Two
  readings on 2026-11-30: 525.025 vs 524.89, then 525.059 vs 524.92; both moved ~0.03 m³, so
  the decode is right and the gap is an offset in the radio module's counter. **Decided: kept
  as is** (operator, 2026-11-30). Every derived figure (day, month, year, leak, shower/bath) is
  a difference, so the offset cancels; the total matches what the radio reports for billing.

### Into Home Assistant (original plan)

- Run the decoder as a small service on a host near the SDR, publishing each decoded reading to
  the existing Mosquitto broker over MQTT. Home Assistant already has the MQTT integration.
- One sensor for the total in m³: `device_class: water`, `state_class: total_increasing`,
  unit `m³`. `total_increasing` lets the recorder compute consumption across gaps, provided the
  value never decreases. If the meter can reset, that is handled in the decoder, not here.
- `utility_meter` for daily and monthly water consumption from that total. *(As built: daily
  only; the month and year come from the meter's own memory.)*
- Freshness: a binary sensor flags when no reading has arrived for 6 hours. A stalled SDR must
  not look like a dry house.

### Checks

- Reading must be >= the previous reading. A decrease is logged and rejected, not recorded.
  The check runs in the decoder before the MQTT publish, so a rejected packet never reaches the
  sensor. The decoder keeps the last accepted value and drops anything below it.
- A flow-rate sanity limit: a reading jump above the largest plausible burst in one interval
  (set after the capture, from the real numbers) is flagged rather than recorded.

## Gas (manual weekly reading)

### Meter

The gas counter shows **m³ with 5 digits before the decimal point and 3 after**: the range is
0.000 to 99999.999 m³. It wraps to 00000.000 at 100000 m³, so the rollover value is **100000 m³**.
The resolution is 0.001 m³, which is more precise than the input the operator types.

### Entry

A helper for the reading, entered from the phone:

- `input_number` for the reading in m³, step 0.001, min 0, max 99999.999. A new helper starts at
  its min, so the first entry must be seeded deliberately, not read as zero.
- `input_datetime` for when the reading was taken, defaulting to now. The operator enters the
  reading and the time it was read, not the time it was typed.

**Rollover.** When the counter wraps (99999.999 to 00000.xxx), the operator enters the wrapped
value as read. A second helper, `input_number.gas_rollover_offset` (m³, step 100000), holds the
total volume the counter has wrapped so far. The total sensor is the entered reading plus that
offset. When the entered reading is lower than the last accepted one by more than half the
counter's range (50000 m³), validation treats it as a wrap: it adds 100000 m³ to the offset and
records the entry. The operator confirms a wrap before the offset moves.

### Reminder

- **Twice a day once the reading is 4 days old** (operator 2026-12-05, "remind me more frequently"; was weekly on Monday plus
  daily after 9 days): once the last accepted reading is 4 days old, a notification to Vadim only
  (the phone target, not the household) at 09:00 and again at 19:00, until a reading is entered.
  The shared tag replaces the previous ask. A reading every 3–4 days closes the degree-day
  intervals the energy class waits for (`docs/heating-energy-rating.md`), and a missing reading
  stamp counts as overdue. Cases: `tests/climate/cases.py` *gas reminder: …*.

### Derivation

- A sensor that takes the entered reading plus offset as its total: `device_class: gas`,
  `state_class: total_increasing`, unit `m³`.
- `utility_meter` for weekly and monthly consumption from it.
- The gas volume to energy conversion requires the calorific value (kWh per m³) from the gas
  supplier's bill. That value is configured in the Energy dashboard, not hardcoded in a template.

### Checks

- Reading must be >= the previous accepted reading (after the rollover offset is applied), and
  no more than a configured maximum daily increase multiplied by the days since the last entry.
- Validation is an automation on the `input_number` change. If the entry fails, the automation
  sets the helper back to the last accepted value, so the helper never keeps a rejected reading,
  and sends a notification asking the operator to check the digits. The sensor is updated only
  on the accepted path.
- A missing reading is not an error. The derived consumption simply spans the gap, and the
  dashboard shows it as one period.

## Notifications

All reminders and alerts from this design go to Vadim's phone only. The household is not
notified about meter readings or missed entries.

## The hot-water link

The boiler feeds both gas and the hot-water tank, so gas use in winter includes the hot water.
The Tado hot cycle (`docs/hot-water.md`) runs a fixed weekly heating schedule. Once gas is
tracked, it becomes possible to measure what the weekly cycle costs. Not in scope for the first
pass.

**Stale record.** `docs/hot-water.md` records the hot cycle as Saturday and Sunday 15:00–17:00.
The operator's current Tado schedule is Saturday 17:00–20:00 and Sunday 18:00–21:00 at 65 °C.
The record is out of date and should be updated when the operator next confirms the timetable.

The flush reminder exists already: two automations (`hot_water_flush_pipes_reminder_saturday`
at 20:00 and `hot_water_flush_pipes_reminder_sunday` at 21:00, both on the end of the Tado
window), each guarded so it does not fire while the hot water is off. They were created on
2026-11-08 and have not been fired by hand.

## Open

1. **Month-start rollover:** check after 2026-12-01 that the meter's stored month-end reading
   (`sensor.water_meter_month_start`) moved to 2026-11-30 and "this month" restarted.
2. **Bresser weather station (868.3 MHz):** a second dongle with its own template, or hopping
   this one between 868.95 and 868.3 MHz (losing some meter frames). Decide when it is mounted.
3. **The calorific value** from the gas bill, if kWh is wanted on the Energy dashboard.
4. **Gas maximum daily increase:** the limit used by the plausibility check, to be set from the
   first few real readings.

## Not in scope yet

- Per-room or per-fixture water use. The single meter gives the house total only.
- Automatic leak shut-off. Alerting first; shut-off needs a real valve and an agreed rule.
- Using gas use to infer occupancy or boiler faults. Revisit after a season of data.
