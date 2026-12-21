#!/usr/bin/env python3
"""Which phase is each metered device on? Proposes Phase A/B/C labels, in waves.

The names are the Shelly's own (Phase A, B, C): its sub-devices carry the same labels, so a
label's page lists the phase's meter and everything wired to it.

The distribution-box Shelly Pro 3EM measures the three phases (docs/energy-digest.md); the
socket meters, air conditioners and Powercalc lights measure themselves. A device is on the
phase whose power moves with its own. For every device this compares 60-second changes in the
device's power with 60-second changes in each phase's power, over the recorder's history since
the Shelly was installed, and fits phase change = slope x device change.

A device is PROPOSED for a phase only when all of these hold (the rule is fixed here so every
wave uses the same bar):
  - at least MIN_N changes of MIN_STEP W or more;
  - on that phase: slope >= MIN_SLOPE and correlation r >= MIN_R (the phase follows it);
  - on both other phases: |slope| < MAX_OTHER (they do not).
A slope above 1 is fine: other loads on the same circuit switch with the device.

Read-only: it opens the recorder database read-only and reads the registries; it writes
nothing. Apply a proposal with ha-mcp (ha_set_device labels), never by editing .storage.
Run on the Home Assistant host:  python3 -I tools/energy_phase_map.py [--all] [--since WHEN]

It reads from --since (YYYY-MM-DD or YYYY-MM-DDTHH:MM), by default from 2026-12-21 15:48, just after
the clamps were re-installed (CLAMPS_FIXED). Times are the host's local time, which is the house's.
Before 2026-12-18 the Phase A clamp sat on Phase C's conductor. Until 2026-12-21 the clamps were
in the wrong place, so some devices moved no phase. From about 15:40 to 15:47 that day C read
backwards, until its reversal was set (docs/energy-digest.md). Every A or C slope from before
CLAMPS_FIXED is wrong.
"""

import bisect
import datetime
import json
import math
import re
import sqlite3
import sys

HA = "/usr/share/hassio/homeassistant"
INSTALLED = datetime.datetime(2026, 12, 16, 13, 14)  # the Shelly's first reading
# The Phase A clamp moved onto its own wire: A's apparent power mirrors C's until 00:00 and leaves
# it at 00:02 (recorder). 00:05 keeps the one false A step of the move out of the data.
CT_A_FIXED = datetime.datetime(2026, 12, 18, 0, 5)
# The clamps moved to the right wires on 2026-12-21 (C about 14:50, A about 15:40); C read backwards
# until reverse.c was set at 15:47. 15:48 is the first minute every phase is right.
CLAMPS_FIXED = datetime.datetime(2026, 12, 21, 15, 48)
PHASES = {"a": "phase_a", "b": "phase_b", "c": "phase_c"}  # the Shelly's own names, as labels
PHASE_POWER = "sensor.corridor_phase_%s_power"
HOUSE_ENERGY = "sensor.corridor_distribution_box_energy"
# The Energy dashboard's whole-house nodes: the house and its phases. Not devices to place.
WHOLE_HOUSE = (HOUSE_ENERGY,) + tuple("sensor.shellypro3em_5c013b05ab44_phase_%s_energy" % p for p in "abc")
GRID, LAG = 10, 60          # seconds: resampling grid, change window (sockets lag the Shelly)
MIN_STEP, MIN_N = 15, 30
MIN_SLOPE, MIN_R, MAX_OTHER = 0.4, 0.3, 0.15


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["data"]


def owner(eid, ents, helpers, seen=()):
    """The device an Energy-dashboard statistic measures. ents maps entity_id to its device_id (or
    None); helpers maps a UI helper's entity_id to (domain, options). An entity on a device is its
    own; a Riemann integral is its source's; a template is the device of the entities it reads,
    when they are all on one device. Anything else, or a loop, is nobody's."""
    if eid in seen:
        return None
    if ents.get(eid):
        return ents[eid]
    domain, opts = helpers.get(eid, (None, {}))
    if domain == "integration":
        return owner(opts.get("source"), ents, helpers, seen + (eid,))
    if domain == "template":
        found = {owner(r, ents, helpers, seen + (eid,))
                 for r in re.findall(r"states\(\s*'([a-z_]+\.[a-z0-9_]+)'", opts.get("state", ""))}
        found.discard(None)
        return found.pop() if len(found) == 1 else None
    return None


def devices():
    """(device_id, name, area, labels, power sensor) for every Energy-dashboard device and every
    Powercalc light. A device's own power sensor is preferred over a Powercalc estimate. A helper
    on the dashboard (the ACs' integrals) counts as the device it measures (owner())."""
    reg = [e for e in load(HA + "/.storage/core.entity_registry")["entities"] if not e.get("disabled_by")]
    devs = {d["id"]: d for d in load(HA + "/.storage/core.device_registry")["devices"]}
    areas = {a["id"]: a["name"] for a in load(HA + "/.storage/core.area_registry")["areas"]}
    prefs = load(HA + "/.storage/energy")
    cls = lambda e: e.get("device_class") or e.get("original_device_class")
    by_id = {e["entity_id"]: e for e in reg}
    power = {}
    for e in reg:
        if cls(e) == "power" and e["entity_id"].startswith("sensor.") and e.get("device_id"):
            power.setdefault(e["device_id"], []).append(e)
    ents = {e["entity_id"]: e.get("device_id") for e in reg}
    helpers = {}
    entries = {c["entry_id"]: c for c in load(HA + "/.storage/core.config_entries")["entries"]}
    for e in reg:
        c = entries.get(e.get("config_entry_id"))
        if c and c["domain"] in ("integration", "template"):
            helpers[e["entity_id"]] = (c["domain"], c.get("options") or {})
    wanted = set()
    for d in prefs.get("device_consumption") or []:
        did = owner(d["stat_consumption"], ents, helpers)
        if d["stat_consumption"] not in WHOLE_HOUSE and did:
            wanted.add(did)
    for e in reg:
        if (e.get("platform") == "powercalc" and cls(e) == "power" and e.get("device_id")
                and any(x["entity_id"].startswith("light.") for x in reg
                        if x.get("device_id") == e["device_id"])):
            wanted.add(e["device_id"])
    out = []
    for did in sorted(wanted):
        cands = sorted(power.get(did, []), key=lambda e: (e.get("platform") == "powercalc", len(e["entity_id"])))
        if not cands:
            continue
        d = devs.get(did, {})
        out.append((did, d.get("name_by_user") or d.get("name") or did, areas.get(d.get("area_id"), "-"),
                    [l for l in d.get("labels") or [] if l in PHASES.values()], cands[0]["entity_id"]))
    return out


def classify(f, n):
    """The label for a device whose fits per phase are f ({'a': (slope, r, n) or None, ...}), or
    None. One phase must follow the device and both others must not."""
    if n < MIN_N:
        return None
    for p, v in f.items():
        others = [f[o] for o in PHASES if o != p]
        if (v and v[2] >= MIN_N and v[0] >= MIN_SLOPE and v[1] >= MIN_R
                and all(o and abs(o[0]) < MAX_OTHER for o in others)):
            return PHASES[p]
    return None


def contradicts(f, label):
    """Enough changes, and the labelled phase does not move with the device (review 2026-12-16
    F5): unlike too little data, this is evidence against the label."""
    p = next(k for k, v in PHASES.items() if v == label)
    v = f.get(p)
    return bool(v) and v[2] >= MIN_N and abs(v[0]) < MAX_OTHER


def since(argv):
    """Where the data starts: --since WHEN or --since=WHEN, else CLAMPS_FIXED. ValueError when WHEN
    is missing, not a date, before the Shelly's first reading or in the future, or given twice."""
    given = []
    for i, a in enumerate(argv):
        if a == "--since":
            if i + 1 >= len(argv):
                raise ValueError("--since needs YYYY-MM-DD or YYYY-MM-DDTHH:MM")
            given.append(argv[i + 1])
        elif a.startswith("--since="):
            given.append(a[len("--since="):])
    if not given:
        return CLAMPS_FIXED
    if len(given) > 1:
        raise ValueError("--since given %d times: give it once" % len(given))
    when = given[0]
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M"):
        try:
            t = datetime.datetime.strptime(when, fmt)
            break
        except ValueError:
            pass
    else:
        raise ValueError("--since %r: expected YYYY-MM-DD or YYYY-MM-DDTHH:MM" % when)
    if t < INSTALLED:
        raise ValueError("--since %s is before the Shelly's first reading (%s)" % (t, INSTALLED))
    if t > datetime.datetime.now():
        raise ValueError("--since %s is in the future" % t)
    return t


def selftest():
    """Shapes from the first wave (2026-12-16), each straddling one part of the rule."""
    flat = (0.0, 0.0, 50)
    cases = [
        ("TV socket: B follows 1:1", dict(a=flat, b=(0.93, 0.54, 213), c=flat), 213, "phase_b"),
        ("a busy circuit: slope above 1 is still the phase", dict(a=flat, b=(1.28, 0.52, 36), c=flat), 36, "phase_b"),
        ("too few changes", dict(a=flat, b=(0.93, 0.54, 29), c=flat), 29, None),
        ("a desk where every phase moves", dict(a=(-1.01, -0.17, 75), b=(0.76, 0.28, 75), c=(1.99, 0.17, 75)), 75, None),
        ("an AC the phases ignore: high r, no slope", dict(a=(0.01, 0.51, 25), b=(0.2, 0.31, 25), c=flat), 30, None),
        ("a weak correlation", dict(a=flat, b=(0.9, 0.29, 80), c=flat), 80, None),
        ("another phase moves a little too much", dict(a=(0.15, 0.1, 80), b=(0.9, 0.5, 80), c=flat), 80, None),
        ("just under the slope bar", dict(a=flat, b=(0.39, 0.5, 80), c=flat), 80, None),
        ("C, not B", dict(a=flat, b=flat, c=(1.0, 0.6, 80)), 80, "phase_c"),
        # Exactly on each bar, so a tightened threshold fails too (review 2026-12-16 F2).
        ("slope exactly at the bar", dict(a=flat, b=(0.4, 0.5, 80), c=flat), 80, "phase_b"),
        ("r exactly at the bar", dict(a=flat, b=(0.9, 0.3, 80), c=flat), 80, "phase_b"),
        ("another phase just inside the bar", dict(a=(0.14, 0.1, 80), b=(0.9, 0.5, 80), c=flat), 80, "phase_b"),
        ("exactly enough changes", dict(a=flat, b=(0.9, 0.5, 30), c=flat), 30, "phase_b"),
        # The count is the proposed phase's own (F4): a big count elsewhere does not lend it.
        ("the proposed phase has too few changes", dict(a=(0.0, 0.0, 90), b=(0.9, 0.5, 12), c=flat), 90, None),
    ]
    wrong = ["%s: expected %s, got %s" % (name, want, classify(f, n))
             for name, f, n, want in cases if classify(f, n) != want]
    for name, f, label, want in (
            ("labelled B, B ignores it over many changes", dict(a=flat, b=(0.02, 0.0, 80), c=flat), "phase_b", True),
            ("labelled B, too little data to say", dict(a=flat, b=(0.02, 0.0, 20), c=flat), "phase_b", False),
            ("labelled B, B follows it", dict(a=flat, b=(0.9, 0.5, 80), c=flat), "phase_b", False)):
        if contradicts(f, label) != want:
            wrong.append("%s: contradicts expected %s" % (name, want))
    dt = datetime.datetime
    for name, argv, want in (
            # The clamps were moved to the right wires on 2026-12-21 and C's reversal set at 15:47
            # (docs/energy-digest.md): every A and C reading before 15:48 is wrong.
            ("no --since: from the clamp re-install", [], dt(2026, 12, 21, 15, 48)),
            ("the old CT A fix can still be asked for", ["--since", "2026-12-18T00:05"], dt(2026, 12, 18, 0, 5)),
            ("a day", ["--since", "2026-12-18"], dt(2026, 12, 18)),
            ("a day and a time", ["--since", "2026-12-17T06:30"], dt(2026, 12, 17, 6, 30)),
            ("the = form", ["--all", "--since=2026-12-18"], dt(2026, 12, 18)),
            ("the bad CT A days can still be asked for", ["--since", "2026-12-17"], dt(2026, 12, 17)),
            ("before the Shelly existed", ["--since", "2026-12-16T13:13"], ValueError),
            ("not a date", ["--since", "yesterday"], ValueError),
            ("no value", ["--since"], ValueError),
            ("an empty value", ["--since="], ValueError),
            ("the next option taken for the value", ["--since", "--all"], ValueError),
            ("given twice: neither is guessed", ["--since", "2026-12-17", "--since=2026-12-18"], ValueError),
            ("in the future", ["--since", "2099-01-01"], ValueError)):
        try:
            got = since(argv)
        except ValueError:
            got = ValueError
        if got != want:
            show = lambda v: "an error" if v is ValueError else v
            wrong.append("since %s: expected %s, got %s" % (name, show(want), show(got)))
    # Since #173 an AC's energy is a Riemann helper over a template helper over the unit's own
    # power sensor: none of the three is on a device until the chain is followed (2026-12-20).
    ents = {"sensor.ac_energy": None, "sensor.ac_zero_off": None, "sensor.ac_power": "ac_unit",
            "climate.ac": "ac_unit", "sensor.socket_energy": "socket", "sensor.desk_power": "desk",
            "sensor.two_power": None, "sensor.loop_a": None, "sensor.loop_b": None}
    helpers = {
        "sensor.ac_energy": ("integration", {"source": "sensor.ac_zero_off"}),
        "sensor.ac_zero_off": ("template", {"state": "{% set c = states('climate.ac') %}"
                                            "{% set p = states('sensor.ac_power') %}{{ p }}"}),
        "sensor.two_power": ("template", {"state": "{{ states('sensor.ac_power') | float(0)"
                                          " + states('sensor.desk_power') | float(0) }}"}),
        "sensor.loop_a": ("integration", {"source": "sensor.loop_b"}),
        "sensor.loop_b": ("integration", {"source": "sensor.loop_a"}),
    }
    for name, eid, want in (
            ("a socket is its own device", "sensor.socket_energy", "socket"),
            ("an AC through the integral and the zero-when-off template", "sensor.ac_energy", "ac_unit"),
            ("a template over two devices: neither is guessed", "sensor.two_power", None),
            ("helpers that name each other end, unowned", "sensor.loop_a", None),
            ("an unknown entity", "sensor.nothing", None)):
        got = owner(eid, ents, helpers)
        if got != want:
            wrong.append("owner %s: expected %s, got %s" % (name, want, got))
    for w in wrong:
        print("SELF-TEST " + w)
    return not wrong


def main():
    if not selftest():
        sys.exit(1)
    if "--selftest" in sys.argv:
        print("self-test passed")
        return
    try:
        first = since(sys.argv[1:])
    except ValueError as e:
        sys.exit(str(e))
    if first < CT_A_FIXED:
        print("WARNING: before %s Phase A measured Phase C's conductor: A and C slopes are wrong\n"
              % CT_A_FIXED, file=sys.stderr)
    elif first < CLAMPS_FIXED:
        print("WARNING: before %s the clamps were in the wrong place: A and C slopes are wrong;"
              " leave out --since or start at %s or later\n" % (CLAMPS_FIXED, CLAMPS_FIXED.isoformat()[:16]), file=sys.stderr)
    db = sqlite3.connect("file:%s/home-assistant_v2.db?mode=ro" % HA, uri=True, timeout=30)
    start = first.timestamp()

    def series(eid):
        rows = db.execute("select s.last_updated_ts, s.state from states s join states_meta m "
                          "on s.metadata_id = m.metadata_id where m.entity_id = ? and "
                          "s.last_updated_ts >= ? order by s.last_updated_ts", (eid, start))
        out = []
        for t, v in rows:
            try:
                out.append((t, float(v)))
            except (TypeError, ValueError):
                pass
        return out

    phase = {k: series(PHASE_POWER % k) for k in PHASES}
    for k, v in phase.items():
        if not v:
            sys.exit("no readings for %s since %s: too recent, renamed, or the recorder excludes it"
                     % (PHASE_POWER % k, first))
    end = max(t for t, _ in phase["a"])
    if end - start < 2 * LAG:
        sys.exit("only %.0f s of readings since %s: nothing to compare" % (end - start, first))
    grid = [start + i * GRID for i in range(int((end - start) / GRID))]
    k = LAG // GRID

    def changes(s):
        ts = [t for t, _ in s]
        v = []
        for t in grid:
            i = bisect.bisect_right(ts, t) - 1
            v.append(s[i][1] if i >= 0 else None)
        return [(v[i] - v[i - k]) if v[i] is not None and v[i - k] is not None else None
                for i in range(k, len(v))]

    dphase = {p: changes(s) for p, s in phase.items()}

    def fit(x, y):
        pts = [(a, b) for a, b in zip(x, y) if a is not None and b is not None and abs(a) >= MIN_STEP]
        if len(pts) < 3:
            return None
        slope = sum(a * b for a, b in pts) / sum(a * a for a, _ in pts)
        ax = sum(a for a, _ in pts) / len(pts)
        ay = sum(b for _, b in pts) / len(pts)
        vx = sum((a - ax) ** 2 for a, _ in pts)
        vy = sum((b - ay) ** 2 for _, b in pts)
        r = sum((a - ax) * (b - ay) for a, b in pts) / math.sqrt(vx * vy) if vx and vy else 0.0
        return slope, r, len(pts)

    print("data: %s to %s (%.1f h)\n" % (first, datetime.datetime.fromtimestamp(end),
                                        (end - start) / 3600))
    rows = []
    for did, name, area, labels, power in devices():
        d = changes(series(power))
        f = {p: fit(d, dphase[p]) for p in PHASES}
        n = max((v[2] for v in f.values() if v), default=0)
        verdict = classify(f, n)
        rows.append((area, name, did, labels, verdict, n, f))
    for area, name, did, labels, verdict, n, f in sorted(rows):
        have = labels[0] if labels else None
        if verdict and have == verdict:
            state = "labelled"
        elif verdict and have:
            state = "CONFLICT (labelled %s)" % have
        elif verdict:
            state = "PROPOSE"
        elif have and contradicts(f, have):
            state = "CONTRADICTED (labelled %s)" % have
        elif have:
            state = "labelled, not re-confirmed"
        else:
            state = "unknown"
        if verdict or have or "--all" in sys.argv:
            ev = "  ".join("%s:%s" % (p.upper(), "-" if not v else "%+.2f/%.2f" % v[:2])
                           for p, v in f.items())
            print("%-22s %-34s %-9s %-26s n=%-5d %s  [%s]" % (area[:22], name[:34], verdict or "-",
                                                            state, n, ev, did))
    print("\nby area (labelled or proposed):")
    seen = {}
    for area, name, did, labels, verdict, n, f in rows:
        ph = verdict or (labels[0] if labels else None)
        if ph:
            seen.setdefault(area, set()).add(ph)
    for area in sorted(seen):
        print("  %-22s %s" % (area, ", ".join(sorted(seen[area]))))


if __name__ == "__main__":
    main()
