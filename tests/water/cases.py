"""Cases for the `qundis_total` macro (custom_templates/water_meter.jinja).

The water meter is a Qundis radio meter heard by rtl_433 (protocol 104, wM-Bus C1).
rtl_433 checks the CRC and publishes the frame as hex, but does not understand
Qundis' manufacturer-specific layout, so the macro pulls the meter's own counter
(8 BCD digits, litres) out of the two frame types the meter alternates between:

  short, CI 0x72: `3c44 ...` with the counter after DIF/VIF `0c13`
  long,  CI 0x78: `5344 ...` with the counter after `c113ffff`

docs/utilities-tracking-design.md asks for two checks before a reading reaches the
recorder: a counter going backwards is rejected, and an implausible jump is not
recorded. A rejected frame keeps the previous state.

The frames are real captures with the meter id and the counter replaced (the id
here is 12345678), so the layout is the meter's but no real serial is published.
Each case gives the frame (`data`) and the sensor's previous state (`prev`).
"review 2026-11-30 #n" names a finding of the first companion architectural review of
PR #81; the as-built section of docs/utilities-tracking-design.md records each one.
"""

ID = "78563412"  # 12345678, little-endian as on air


def short(bcd, mid=ID):
    """CI 0x72 frame; `bcd` is the counter as on air (little-endian BCD)."""
    return ("3c449344" + mid + "3537724304112393443507df0000200c13" + bcd
            + "4c1344494200426c3f3ccc081376805100c2086c5f3a326cffff046d290f5e3b")


def long(bcd):
    """CI 0x78 frame."""
    return ("53449344" + ID + "353778077943041123934435070dff5f350082df0000610107c113ffff"
            + bcd + "3f3c444942005f3a768051009a07b80713069704a404f604ee04a6035700de00000354032f046d2b0f5e3b")


CASES = [
    dict(name="short frame decodes", data=short("25505200"), prev="524.9", expect="525.025",
         finding="baseline: 0c13 25505200 is 00525025 litres"),
    dict(name="long frame decodes", data=long("25505200"), prev="524.9", expect="525.025",
         finding="baseline: the meter alternates frame types; both carry the counter"),
    dict(name="digit order is little-endian", data=short("01020304"), prev="unknown",
         expect="4030.201", finding="BCD bytes arrive least significant first"),
    dict(name="counter read at its offset, not the first 0c13", data=short("25505200", "0c139999"),
         prev="unknown", expect="525.025",
         finding="an id or field holding 0c13 must not be read as the counter"),
    dict(name="first reading is accepted", data=short("25505200"), prev="unknown",
         expect="525.025", finding="a new sensor starts as 'unknown'"),
    dict(name="unavailable previous is accepted", data=long("25505200"), prev="unavailable",
         expect="525.025", finding="after expire or restart the state is not a number"),
    dict(name="same reading is kept", data=short("25505200"), prev="525.025",
         expect="525.025", finding="no flow: the counter repeats"),
    dict(name="a backwards counter is rejected", data=short("24505200"), prev="525.025",
         expect="525.025", finding="design: a decrease is rejected, not recorded"),
    dict(name="one litre back is rejected", data=short("24505200"), prev="525.025",
         expect="525.025", finding="design: straddles the >= check (525.024 < 525.025)"),
    dict(name="one litre forward is accepted", data=short("26505200"), prev="525.025",
         expect="525.026", finding="the >= check must not swallow small flow"),
    dict(name="a jump under 10 m3 is accepted", data=short("25505200"), prev="515.1",
         expect="525.025", finding="design: limit straddle, 9.925 m3 since the last state"),
    dict(name="a jump over 10 m3 is rejected", data=short("25505200"), prev="515.0",
         expect="515.000", finding="design: limit straddle, 10.025 m3 since the last state"),
    dict(name="a jump of exactly 10 m3 is accepted", data=short("25505200"), prev="515.025",
         expect="525.025", finding="review 2026-11-30 #3: the inclusive boundary itself"),
    dict(name="a zero counter is not a first reading", data=short("00000000"), prev="unknown",
         expect="unknown", finding="review 2026-11-30 #2: no state means no bound; 0 is garbage"),
    dict(name="uppercase hex decodes", data=short("25505200").upper(), prev="524.9",
         expect="525.025", finding="review 2026-11-30 #4b: rtl_433 casing must not freeze the sensor"),
    dict(name="non-BCD counter is rejected", data=short("2550f200"), prev="525.0",
         expect="525.000", finding="a hex digit is not a reading"),
    dict(name="truncated frame is rejected", data=short("25505200")[:50], prev="525.0",
         expect="525.000", finding="partial frame"),
    dict(name="other frame type is rejected", data="2f446850" + "00" * 44, prev="525.0",
         expect="525.000", finding="a frame without the counter keeps the state"),
    dict(name="nothing decodable and no state", data="", prev="unknown", expect="unknown",
         finding="the sensor must not invent a 0 for the recorder"),
]


# qundis_raw: the counter with NO checks, compared with the sensor to see rejections.
CASES += [
    dict(name="raw: short frame", expr="qundis_raw(%r)" % short("25505200"), expect="525.025",
         finding="review 2026-11-30 #1: a reject streak must be observable"),
    dict(name="raw: long frame", expr="qundis_raw(%r)" % long("26505200"), expect="525.026",
         finding="review #1"),
    dict(name="raw: a lower counter is still reported", expr="qundis_raw(%r)" % short("01000000"),
         expect="0.001", finding="raw is unfiltered by design"),
    dict(name="raw: no counter gives empty", expr="qundis_raw('2f4468')", expect="",
         finding="nothing to compare"),
]

# qundis_history: the meter's own stored readings in the short frame (4c13 = 31.12,
# cc0813 = last month end), with type G dates. Real frame: 424.944 at 2025-12-31,
# 518.076 at 2026-10-31.
CASES += [
    dict(name="history: year start reading",
         expr="(qundis_history(%r) | from_json).year_start" % short("25505200"), expect="424.944",
         finding="4c13 44494200 is 00424944 litres"),
    dict(name="history: year start date",
         expr="(qundis_history(%r) | from_json).year_start_date" % short("25505200"),
         expect="2025-12-31", finding="type G date 3f3c"),
    dict(name="history: month start reading",
         expr="(qundis_history(%r) | from_json).month_start" % short("25505200"), expect="518.076",
         finding="cc0813 76805100 is 00518076 litres"),
    dict(name="history: month start date",
         expr="(qundis_history(%r) | from_json).month_start_date" % short("25505200"),
         expect="2026-10-31", finding="type G date 5f3a"),
    dict(name="history: long frame has none", expr="qundis_history(%r)" % long("25505200"),
         expect="", finding="only the short frame carries the stored readings"),
    dict(name="history: impossible date gives none",
         expr="qundis_history(%r)" % short("25505200").replace("426c3f3c", "426c3f3f"),
         expect="", finding="month 15 is not a date"),
]

# water_session_kind(litres, shower humidity rise, bath humidity rise). Thresholds
# from 2 days of 5-min humidity maxima: showers rise 10-35 points, the bath ~6.
CASES += [
    dict(name="kind: a shower", expr="water_session_kind(45, 20, 1)", expect="shower",
         finding="baseline"),
    dict(name="kind: shower rise just under 8 is not a shower", expr="water_session_kind(45, 7.9, 0)",
         expect="other", finding="threshold straddle"),
    dict(name="kind: shower rise of 8 is a shower", expr="water_session_kind(45, 8, 0)",
         expect="shower", finding="threshold straddle"),
    dict(name="kind: under 10 L is not a shower", expr="water_session_kind(9, 30, 0)",
         expect="other", finding="hand washing in a steamy room"),
    dict(name="kind: 10 L is a shower", expr="water_session_kind(10, 30, 0)",
         expect="shower", finding="volume straddle"),
    dict(name="kind: a bath", expr="water_session_kind(120, 0, 6)", expect="bath",
         finding="baseline"),
    dict(name="kind: bath rise just under 4 is other", expr="water_session_kind(120, 0, 3.9)",
         expect="other", finding="threshold straddle"),
    dict(name="kind: under 40 L is not a bath", expr="water_session_kind(39, 0, 6)",
         expect="other", finding="volume straddle: a sink in a warm bathroom"),
    dict(name="kind: 40 L is a bath", expr="water_session_kind(40, 0, 6)", expect="bath",
         finding="volume straddle"),
    dict(name="kind: shower wins when both rise", expr="water_session_kind(80, 15, 5)",
         expect="shower", finding="the shower's rise is the stronger signal"),
    dict(name="kind: unknown humidity is other", expr="water_session_kind(80, 'unknown', 'unavailable')",
         expect="other", finding="a dead sensor must not invent a shower"),
]

# 2026-11-30: a 20:34-21:00 shower (~53 L, shower-room humidity 60 -> 98 %) was not
# recorded. From 19:01 the meter was heard every 7 min 43 s instead of every ~110 s,
# so the 6-minute "still = over" rule closed four sessions (29/9/8/7 L), and the
# humidity baseline was read at the first meter change (96 %, the shower already
# running), giving a rise of 0. The end rule and the rise are now macros.
CASES += [
    dict(name="over: one slow-rhythm gap is not the end", expr="water_session_over(7.8)",
         expect="false", finding="2026-11-30 shower: readings 7m43s apart split one shower in four"),
    dict(name="over: two slow-rhythm gaps (15.4 min) are not the end",
         expr="water_session_over(15.4)", expect="false",
         finding="one reading with no change mid-session (a pause) must not split it"),
    dict(name="over: 16 min still is the end", expr="water_session_over(16)", expect="true",
         finding="threshold straddle"),
    dict(name="over: unknown stillness is not the end", expr="water_session_over('unknown')",
         expect="false", finding="no number must not end a session early"),
    dict(name="rise: peak minus the low before the start",
         expr="water_session_rise([98.54, 76.1], [59.79, 95.94])", expect="38.8",
         finding="2026-11-30 shower: the baseline is the low before the water, not the value at the first reading"),
    dict(name="rise: a fall is no rise", expr="water_session_rise([55], [60])", expect="0",
         finding="humidity falling (window open) is not negative steam"),
    dict(name="rise: empty statistics fall back to the live reading",
         expr="water_session_rise(['unavailable', 47.6], ['unavailable', 41.6])", expect="6.0",
         finding="a statistics helper is empty after a restart until its source changes (bathroom: 2 h)"),
    dict(name="rise: no peak at all gives 0", expr="water_session_rise(['unavailable', 'unknown'], [59.8])",
         expect="0", finding="a dead sensor must not invent a shower"),
    dict(name="rise: no low at all gives 0", expr="water_session_rise([98.5], ['unknown', none])",
         expect="0", finding="a dead sensor must not invent a shower"),
    dict(name="over: long still is the end", expr="water_session_over(30)", expect="true",
         finding="review 2026-11-30 #5: the side above the threshold had no witness"),
    dict(name="rise: live end above the peak helper counts",
         expr="water_session_rise([70, 75.5], [60, 61])", expect="15.5",
         finding="review 2026-11-30 #6: the helper lags its source; the live end reading is the max"),
    dict(name="rise: live start below the low helper counts",
         expr="water_session_rise([80, 79], [62, 58.5])", expect="21.5",
         finding="review 2026-11-30 #6: the live start reading is the min"),
    dict(name="kind: the 2026-11-30 shower as one session is a shower",
         expr="water_session_kind(53, water_session_rise([98.54, 76.1], [59.79, 95.94]), water_session_rise([41.61, 41.61], [40.51, 40.51]))",
         expect="shower", finding="2026-11-30: end-to-end with the evening's real numbers"),
]

# water_session_span(readings): readings = [[unix time, m3], ...] from the trigger's from_state on.
# Leading trickle intervals (< 3 L AND < 0.5 L/min) are dropped; the span runs from the reading
# before the first kept interval to the last reading. minutes = from the END of the first kept
# interval (the first change that is the session's own) to the last change, as before.
# Returns JSON {litres, minutes, started}. Design: docs/humidity-and-airing.md.
# 2026-12-02 20:03-20:39 (seconds from 19:33:59): a 2 L hand-wash opened the session, then two 1 L
# draws, then two showers back to back.
_D2 = "[[0, 525.487], [1745, 525.489], [2181, 525.490], [2617, 525.491], [3054, 525.531], [3491, 525.544], [3928, 525.561]]"
# ... and the whole session, with the sink draws after the showers (20:46, 20:54, 21:01).
_D2_FULL = _D2[:-1] + ", [4365, 525.563], [4803, 525.564], [5240, 525.566]]"
# 2026-11-30 (seconds from 20:03:14): a slow shower whose first reading was 3 L after 23 min.
_N30 = "[[0, 525.076], [1391, 525.079], [2317, 525.108], [2780, 525.117], [3242, 525.125], [4167, 525.132]]"
CASES += [
    dict(name="span: hand-wash draws before a shower are dropped",
         expr="(water_session_span(%s) | from_json).litres" % _D2, expect="70",
         finding="2026-12-02: a 2 L hand-wash opened the session 17 min before the shower"),
    dict(name="span: minutes run from the shower's first reading",
         expr="(water_session_span(%s) | from_json).minutes" % _D2, expect="15",
         finding="2026-12-02: 20:24:53 to 20:39:27, not from 20:03"),
    dict(name="span: started is the shower's first reading",
         expr="(water_session_span(%s) | from_json).started" % _D2, expect="3054",
         finding="2026-12-02"),
    dict(name="span: a 3 L first reading after a long rest is kept",
         expr="(water_session_span(%s) | from_json).litres" % _N30, expect="56",
         finding="2026-11-30: the 3 L rule keeps a slow shower's start (0.13 L/min)"),
    dict(name="span: 2.9 L slowly is a trickle",
         expr="(water_session_span([[0, 1.0], [600, 1.0029], [700, 1.0329]]) | from_json).litres",
         expect="30", finding="the 3 L rule from below (2.9 L at 0.29 L/min dropped)"),
    dict(name="span: 2 L in 4.0 min is flow",
         expr="(water_session_span([[0, 1.0], [240, 1.002], [700, 1.032]]) | from_json).litres",
         expect="32", finding="the 0.5 L/min rule from above: the daytime cadence"),
    dict(name="span: 2 L in 4.1 min is a trickle",
         expr="(water_session_span([[0, 1.0], [246, 1.002], [700, 1.032]]) | from_json).litres",
         expect="30", finding="the 0.5 L/min rule from below"),
    dict(name="span: a daytime first reading of 2 L in 110 s is kept",
         expr="(water_session_span([[0, 1.0], [110, 1.002], [220, 1.012]]) | from_json).litres",
         expect="12", finding="design: 1.1 L/min is flow"),
    dict(name="span: only trickles reports all of it",
         expr="(water_session_span([[0, 1.0], [440, 1.001], [880, 1.002]]) | from_json).litres",
         expect="2", finding="design: nothing disappears"),
    dict(name="span: only trickles starts at the first change",
         expr="(water_session_span([[0, 1.0], [440, 1.001], [880, 1.002]]) | from_json).started",
         expect="440", finding="as before the fix"),
    dict(name="span: a trickle after the flow is dropped too",
         expr="(water_session_span([[0, 1.0], [440, 1.040], [880, 1.041]]) | from_json).litres",
         expect="40", finding="2026-12-02: sink draws after the showers added 5 L and 21 min"),
    dict(name="span: a trickle between flows stays in",
         expr="(water_session_span([[0, 1.0], [440, 1.040], [880, 1.041], [1320, 1.081]]) | from_json).litres",
         expect="81", finding="only the ends are trimmed; a pause inside a session is part of it"),
    dict(name="span: the whole of 2026-12-02 evening is the showers",
         expr="(water_session_span(%s) | from_json).litres" % _D2_FULL, expect="70",
         finding="2026-12-02: the old session read 79 L / 58 min"),
    dict(name="span: the whole evening's minutes are the showers'",
         expr="(water_session_span(%s) | from_json).minutes" % _D2_FULL, expect="15",
         finding="2026-12-02: 20:24:53 to 20:39:27"),
    dict(name="span: a final 3 L reading is flow",
         expr="(water_session_span([[0, 1.0], [440, 1.040], [880, 1.043]]) | from_json).litres",
         expect="43", finding="the 3 L rule at the tail: a shower ending early in an interval"),
    dict(name="span: a single reading is nothing",
         expr="water_session_span([[0, 1.0]])", expect="",
         finding="no interval, no span"),
]

# 2026-12-03 bath (seconds from 18:57:14): a 3 L draw after 36 min of rest opened the session at
# 19:33, then 2, 5 and 8 L draws at most 15 min apart kept it open; the bath ran about 20:10-20:40
# (its humidity rose from 20:14). The rule before 2026-12-03 (trim only trickles at the ends) kept
# all of it: 170 L over 68 min from 19:33.
# 2026-12-03 rule: the core is the flow intervals at 15 % or more of the session's fastest; one flow
# interval either side is kept (it can hold the start or the end); anything further out is dropped.
_B3 = ("[[0, 525.870], [2157, 525.873], [3058, 525.875], [3509, 525.880], [4409, 525.888], "
       "[4859, 525.926], [5308, 525.989], [5757, 526.035], [6207, 526.040]]")
CASES += [
    dict(name="span: the 2026-12-03 bath's draws before it are dropped",
         expr="(water_session_span(%s) | from_json).litres" % _B3, expect="160",
         finding="2026-12-03: 3, 2 and 5 L draws before the bath were counted (170 L)"),
    dict(name="span: the 2026-12-03 bath's minutes are the fill's",
         expr="(water_session_span(%s) | from_json).minutes" % _B3, expect="30",
         finding="2026-12-03: 68 min from 19:33, not 20:10-20:40"),
    dict(name="span: the 2026-12-03 bath started at 20:10",
         expr="(water_session_span(%s) | from_json).started" % _B3, expect="4409",
         finding="2026-12-03: the 8 L interval before the fill is the one kept"),
    dict(name="span: a lead-in below 15 % of the peak, one away from it, is dropped",
         expr="(water_session_span([[0, 1.0], [300, 1.007], [600, 1.014], [900, 1.064]]) | from_json).litres",
         expect="57", finding="2026-12-03 rule from below: 1.4 L/min against a 10 L/min peak (line 1.5)"),
    dict(name="span: a lead-in at 16 % of the peak is the session's",
         expr="(water_session_span([[0, 1.0], [300, 1.008], [600, 1.016], [900, 1.066]]) | from_json).started",
         expect="300", finding="2026-12-03 rule from above: 1.6 L/min against 10 L/min"),
    # Review of PR #95 (2026-12-03): shapes it asked about, pinned. They pass on the rule as merged;
    # each is a guard, and mutate.py shows which mutations turn them red.
    dict(name="span: a daytime shower then a bath fill is all one session's water",
         expr="(water_session_span([[0, 1.0], [110, 1.004], [220, 1.008], [330, 1.012], [440, 1.016], "
              "[550, 1.035], [660, 1.054], [770, 1.073]]) | from_json).litres",
         expect="73", finding="PR #95 review F2: 2.2 L/min of shower is 21 % of the 10.4 L/min fill"),
    dict(name="span: an evening shower then a bath fill is all one session's water",
         expr="(water_session_span([[0, 1.0], [462, 1.030], [924, 1.060], [1386, 1.135], [1848, 1.210]]) | from_json).litres",
         expect="210", finding="PR #95 review F2 at the evening cadence: 3.9 against 9.7 L/min, 40 %, far above the line"),
    dict(name="span: an evening shower at 20 % of the fill's pace is still the session's",
         expr="(water_session_span([[0, 1.0], [462, 1.015], [924, 1.030], [1386, 1.105], [1848, 1.180]]) | from_json).litres",
         expect="180", finding="PR #96 review H1: 1.95 against 9.74 L/min is 20 %, so the line drifting past 20 % (the 25 % mutation) turns it red; the 15 % line itself is straddled by the 1.4 / 1.6 L/min cases"),
    dict(name="span: a short spike does not drop the water after it",
         expr="(water_session_span([[0, 1.000], [10, 1.006], [600, 1.016]]) | from_json).litres",
         expect="16", finding="PR #95 review F1: 6 L in 10 s sets the peak; the 10 L after it is the kept side"),
    dict(name="span: a duplicate timestamp keeps its litres",
         expr="(water_session_span([[0, 1.0], [100, 1.010], [100, 1.015], [200, 1.025]]) | from_json).litres",
         expect="25", finding="PR #95 review F3: a zero-length interval is rate 0, not a division error"),
    dict(name="span: a reading that steps back is inside the session",
         expr="(water_session_span([[0, 1.0], [462, 1.040], [924, 1.039], [1386, 1.079]]) | from_json).litres",
         expect="79", finding="PR #95 review F3: a 1 L step back between flows is neither flow nor an end"),
]

# The run's two checks, once each (PR #93 review #3: the automation repeated them in its wait, its
# append and its until, so editing one left two stale).
CASES += [
    dict(name="rose: a higher reading is a move", expr="water_meter_rose('525.566', 525.564)",
         expect="true", finding="the append and the wait share it"),
    dict(name="rose: the same reading is not", expr="water_meter_rose('525.564', 525.564)",
         expect="false", finding="threshold straddle: heard but unchanged does not extend the run"),
    dict(name="rose: a lower reading is not", expr="water_meter_rose('525.563', 525.564)",
         expect="false", finding="a cumulative meter does not go back"),
    dict(name="rose: no number is no move", expr="water_meter_rose('unavailable', 525.564)",
         expect="false", finding="never a move from a missing reading"),
    dict(name="rose: no last reading is no move", expr="water_meter_rose('525.566', none)",
         expect="false", finding="an error in the wait would leave the run stuck until its timeout"),
    dict(name="ended: 15.9 min still is not the end", expr="water_run_ended(true, 15.9, 100)",
         expect="false", finding="the end rule from below"),
    dict(name="ended: 16 min still is the end", expr="water_run_ended(true, 16, 100)",
         expect="true", finding="the end rule from above"),
    dict(name="ended: a meter that is gone ends it", expr="water_run_ended(false, 'unknown', 10)",
         expect="true", finding="the entity removed must not hold the run for 3 h"),
    dict(name="ended: 3 h exactly is not the end", expr="water_run_ended(true, 1, 10800)",
         expect="false", finding="the 3-hour cap from below"),
    dict(name="ended: past 3 h is the end", expr="water_run_ended(true, 1, 10801)",
         expect="true", finding="the 3-hour cap from above"),
    dict(name="ended: unknown stillness is not the end", expr="water_run_ended(true, 'unknown', 10)",
         expect="false", finding="no number must not end a run early"),
]


# water_flow_step(last_total, last_t, total, t): the average flow over one interval between radio
# frames, in L/min, for sensor.water_flow (2026-12-03, operator: "log the history of the water
# debit"). Totals in m3, times in unix seconds. Returns JSON {flow, total, t}: flow is none when it
# cannot be known, and total / t are what the next frame measures from. The frame's own reading
# is the end of the interval, so flow lags the water by up to one interval (110 s by day, 7.4 to
# 7.7 min in the evening).
def _flow(lt, ltt, tot, t, key="flow"):
    return "(water_flow_step(%s, %s, %s, %s) | from_json).%s" % (lt, ltt, tot, t, key)


CASES += [
    dict(name="flow: the 2026-12-03 bath at its fastest reading", expr=_flow(525.926, 1000, 525.989, 1449),
         expect="8.42", finding="2026-12-03: 63 L in 449 s, the fill's peak"),
    dict(name="flow: a frame with no water is 0", expr=_flow(526.040, 1000, 526.040, 1462),
         expect="0.0", finding="the meter frames while nothing runs: a real zero, not unknown"),
    dict(name="flow: 1 L in a daytime frame", expr=_flow(1.0, 0, 1.001, 110),
         expect="0.55", finding="the meter's resolution at 110 s"),
    dict(name="flow: an hour without frames is averaged over the hour", expr=_flow(1.0, 0, 1.060, 3600),
         expect="1.0", finding="missed frames lengthen the interval, they do not invent a burst"),
    dict(name="flow: the first frame has no interval", expr="(water_flow_step(none, none, 1.0, 100) | from_json).flow is none",
         expect="True", finding="after a restart or a new sensor: unknown, not 0"),
    dict(name="flow: the first frame starts the next interval", expr=_flow("none", "none", 1.0, 100, "t"),
         expect="100.0", finding="the next frame measures from here"),
    dict(name="flow: an unreadable total is unknown", expr="(water_flow_step(1.0, 0, 'unavailable', 110) | from_json).flow is none",
         expect="True", finding="a dropped total must not read as no water"),
    dict(name="flow: an unreadable total keeps the last good reading", expr=_flow(1.0, 0, "'unavailable'", 110, "t"),
         expect="0", finding="the next good frame measures the whole interval since the last good one"),
    dict(name="flow: an unreadable total with no baseline stays without one",
         expr="(water_flow_step(none, none, 'unavailable', 110) | from_json).t is none",
         expect="True", finding="PR #99 review: a restart into a dropped total must not invent a start time"),
    dict(name="flow: a frame at the same time is unknown", expr="(water_flow_step(1.0, 100, 1.002, 100) | from_json).flow is none",
         expect="True", finding="no division by zero"),
    dict(name="flow: a total that steps back is unknown", expr="(water_flow_step(1.010, 0, 1.008, 110) | from_json).flow is none",
         expect="True", finding="a correction is not negative flow"),
    dict(name="flow: a total that steps back becomes the new baseline", expr=_flow(1.010, 0, 1.008, 110, "total"),
         expect="1.008", finding="the next interval measures from the corrected reading"),
    dict(name="flow: states() strings are read", expr=_flow("'525.926'", "'1000'", "'525.989'", "'1449'"),
         expect="8.42", finding="attributes and states arrive as strings"),
]

