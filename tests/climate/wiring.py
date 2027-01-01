#!/usr/bin/env python3
"""Does every entity the templates NAME actually exist? And is every copy of night tested?

The scenario suite cannot answer this. It substitutes each impure read with a
literal before evaluating, which is what makes it a decision oracle -- and also
why a template can name `sensor.does_not_exist` and still pass every case about
the arithmetic it performs on that value.

That gap shipped on 2026-09-21: `Radiation dose rate` read
`sensor.background_radiation_cpm` while the device actually published
`sensor.hallway_geiger_counter_ble_proxy_background_radiation_cpm`. Five cases
passed. The sensor read `unknown` in the house.

This check is the other half: pull every entity id out of the live templates and
ask Home Assistant whether it exists. It proves nothing about values -- only that
the names resolve.
"""

import io
import json
import os
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

import harness  # noqa: E402

CHUNK = 12  # same ceiling as the scenario suite: a larger template fails to render

REF = re.compile(
    r"""(?:states|is_state|state_attr|has_value|is_state_attr)\s*\(\s*['"]([a-z_]+\.[a-z0-9_]+)['"]"""
    r"""|states\s*\[\s*['"]([a-z_]+\.[a-z0-9_]+)['"]\s*\]"""
)


def referenced():
    """Every literal entity id named by a template sensor, and who names it.

    Ids built by concatenation -- `states('sensor.climate_temp_' ~ r)` in the
    health-risk sensor -- are NOT entity ids, they are prefixes. They are skipped
    rather than reported missing, which would be a permanent false alarm.
    """
    out, skipped = {}, set()
    for title, tpl in sorted(harness.load_sensor_templates().items()):
        for match in REF.finditer(tpl):
            eid = match.group(1) or match.group(2)
            if eid.endswith("_"):
                skipped.add(eid)
                continue
            out.setdefault(eid, []).append(title)
    return out, sorted(skipped)


def probe(ids):
    """Ask HA whether each id resolves, in chunks, refusing an unrendered answer."""
    out = []
    for i in range(0, len(ids), CHUNK):
        batch = ids[i:i + CHUNK]
        tpl = "".join(
            "%s{{ 'MISSING' if states[%r] is none else 'ok' }}" % (harness.SENTINEL, eid)
            for eid in batch
        ) + harness.SENTINEL
        results = harness.split_results(harness.evaluate(tpl), len(batch))
        for eid, res in zip(batch, results):
            # A result that is neither token means the template was NOT evaluated
            # -- an error body or the source echoed back. Treating that as a pass
            # is how the first version of this check reported 46/46 clean while
            # one of them was genuinely missing.
            if res not in ("ok", "MISSING"):
                raise harness.ExtractionError(
                    "probing %s returned %r, which is neither 'ok' nor 'MISSING' "
                    "-- the template did not evaluate, so this run proves nothing"
                    % (eid, res[:120]))
            out.append((eid, res))
    return out


def night_copies():
    """Every live definition of night that the truth table in cases.py does not run.

    The definition is copied into each consumer on purpose (harness.NIGHT_CONSUMERS says why),
    so the hazard is a copy nobody tests: edited in one place, it drifts from the rest.
    """
    known = {(where, key) for _who, where, key in harness.NIGHT_CONSUMERS}
    found = set(harness.night_definitions())
    return sorted(found - known), sorted(known - found)


ENERGY = harness.ENTRIES.replace("core.config_entries", "energy")


def digest_meters(prefs_path=ENERGY):
    """The energy digest's meter list against the Energy dashboard's, both ways.

    The digest copies the list because an automation cannot read the Energy preferences. A meter
    added to the dashboard and not to the digest would be missing from every daily total, silently.
    A meter the dashboard counts inside another (`included_in_stat`) is not a separate use,
    except inside the whole-house meter, which holds them all (2026-12-16).
    """
    import io
    import json
    with io.open(prefs_path, encoding="utf-8") as fh:
        prefs = json.load(fh)["data"]
    # 2026-12-16: the house meter is the top device; a device under it is a separate use, the
    # house itself is not (the digest reads it apart, as house_id).
    # A phase meter under it is not one either; a device under a phase is (2026-12-16).
    whole = (HOUSE_METER,) + PHASE_METERS
    want = [d["stat_consumption"] for d in prefs.get("device_consumption") or []
            if d["stat_consumption"] not in whole
            and d.get("included_in_stat") in (None, "") + whole]
    ids = _digest_ids()
    return sorted(set(want) - set(ids)), sorted(set(ids) - set(want))


def _digest_ids():
    import io
    import yaml
    with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
        auto = [a for a in yaml.safe_load(fh) if str(a.get("id")) == DIGEST_ID][0]
    return next(a["variables"]["ids"] for a in auto["actions"]
                if isinstance(a.get("variables"), dict) and "ids" in a["variables"])


def digest_meters_selftest():
    """2026-12-16 (operator): the house meter is the Energy dashboard's top device and every other
    device hangs under it. A device directly under the house is still a separate use; the house
    itself is not one (the digest reads it apart, as house_id); a device under a socket is not."""
    import json
    import os
    import tempfile
    ids = _digest_ids()
    if not isinstance(ids, list):
        return ["the digest's ids are not a literal list"]
    if len(ids) < 2:
        return ["the digest names fewer than two meters"]
    tree = ([{"stat_consumption": HOUSE_METER}]
            + [{"stat_consumption": i, "included_in_stat": HOUSE_METER} for i in ids]
            + [{"stat_consumption": "sensor.selftest_nested", "included_in_stat": ids[0]}])
    flat = [{"stat_consumption": i} for i in ids]
    # 2026-12-16 (operator): the phases sit between the house and the devices, partly mapped.
    pa, pb = PHASE_METERS[0], PHASE_METERS[1]
    phased = ([{"stat_consumption": HOUSE_METER}]
              + [{"stat_consumption": p, "included_in_stat": HOUSE_METER} for p in PHASE_METERS]
              + [{"stat_consumption": ids[0], "included_in_stat": pb},
                 {"stat_consumption": ids[1], "included_in_stat": pa}]
              + [{"stat_consumption": i, "included_in_stat": HOUSE_METER} for i in ids[2:]]
              + [{"stat_consumption": "sensor.selftest_nested", "included_in_stat": ids[0]}])
    wrong = []
    for name, devices, expect in (("phases between the house and the devices", phased, ([], [])),
                                  ("under the house", tree, ([], [])),
                                  ("flat, no house", flat, ([], [])),
                                  ("a device missing under the house", tree[:-2] + tree[-1:],
                                   ([], [ids[-1]]))):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump({"data": {"device_consumption": devices}}, fh)
        try:
            got = digest_meters(path)
        finally:
            os.unlink(path)
        if tuple(got) != expect:
            wrong.append("%s: expected %s, got %s" % (name, expect, got))
    return wrong


def phase_layer(prefs=None):
    """The phase meters are not on the Energy dashboard while the phase map is incomplete
    (operator 2026-12-18). The three phases add up to the house, so an unmapped device beside
    them counts twice and the house's untracked turns negative, on the energy flow and the power
    flow alike. Phase labels stay on the devices (tools/energy_phase_map.py); the layer comes
    back once every device has one. prefs: the device_consumption list. Returns the problems."""
    import io
    import json
    if prefs is None:
        with io.open(ENERGY, encoding="utf-8") as fh:
            prefs = json.load(fh)["data"].get("device_consumption") or []
    out = []
    for d in prefs:
        if d["stat_consumption"] in PHASE_METERS:
            out.append("%s is on the Energy dashboard: the phase layer is off until every device "
                       "has a phase" % d["stat_consumption"])
        if d.get("included_in_stat") in PHASE_METERS:
            out.append("%s hangs under %s" % (d["stat_consumption"], d["included_in_stat"]))
    return out


def phase_layer_selftest():
    pa, pb = PHASE_METERS[0], PHASE_METERS[1]
    flat = [{"stat_consumption": HOUSE_METER},
            {"stat_consumption": "sensor.x", "included_in_stat": HOUSE_METER},
            {"stat_consumption": "sensor.z", "included_in_stat": "sensor.x"}]
    cases = [("devices under the house", flat, 0),
             ("a phase meter under the house", flat + [{"stat_consumption": pa,
                                                        "included_in_stat": HOUSE_METER}], 1),
             ("a device under a phase meter", [{"stat_consumption": HOUSE_METER},
                                               {"stat_consumption": "sensor.x",
                                                "included_in_stat": pb}], 1),
             ("the 2026-12-18 tree", [{"stat_consumption": pb, "included_in_stat": HOUSE_METER},
                                      {"stat_consumption": "sensor.x", "included_in_stat": pb}], 2)]
    return ["%s: expected %d problem(s), got %s" % (n, k, phase_layer(p))
            for n, p, k in cases if len(phase_layer(p)) != k]


def sockets_on_energy(prefs_path=ENERGY):
    """Every metered socket is on the Energy dashboard, and every meter there still exists.

    Adding a plug to the Energy dashboard is the one step Home Assistant does not let a
    dashboard generate (docs/self-maintaining-dashboards.md), so it is the step that gets
    missed: on 2026-10-31 three new plugs were absent and a gone vacuum dock was still summed.
    A metered socket is the Energy tab's own rule: a power sensor not made by Powercalc, on a
    device with a switch and no climate entity. Its meter is that device's energy sensor.
    """
    import io
    import json
    reg = harness.ENTRIES.replace("core.config_entries", "core.entity_registry")
    with io.open(reg, encoding="utf-8") as fh:
        ents = [e for e in json.load(fh)["data"]["entities"] if not e.get("disabled_by")]
    with io.open(prefs_path, encoding="utf-8") as fh:
        prefs = json.load(fh)["data"]
    on = {d["stat_consumption"] for d in prefs.get("device_consumption") or []}
    # A device already on the dashboard as a source (the Solix: solar + battery) is
    # placed; listing it as a consumer too would count it twice.
    sources = {v for s in prefs.get("energy_sources") or [] for k, v in s.items()
               if k.startswith("stat_energy") and v}
    cls = lambda e: e.get("device_class") or e.get("original_device_class")
    by_dev = {}
    for e in ents:
        if e.get("device_id"):
            by_dev.setdefault(e["device_id"], []).append(e)
    missing = []
    for did, dev in by_dev.items():
        ids = [e["entity_id"] for e in dev]
        mine = [e for e in dev if e.get("platform") != "powercalc"]
        if not (any(cls(e) == "power" and e["entity_id"].startswith("sensor.") for e in mine)
                and any(i.startswith("switch.") for i in ids)
                and not any(i.startswith("climate.") for i in ids)):
            continue
        meters = sorted(e["entity_id"] for e in mine
                        if cls(e) == "energy" and e["entity_id"].startswith("sensor."))
        if meters and not (on | sources) & set(meters):
            missing.append(meters[0])
    known = {e["entity_id"] for e in ents}
    return sorted(missing), sorted(on - known)


DIGEST_ID = "1792100000001"
GRID_ID = "metered_grid_import"


HOUSE_METER = "sensor.corridor_distribution_box_energy"
# The Shelly's phase meters: on the Energy dashboard they sit between the house and the devices.
PHASE_METERS = tuple("sensor.shellypro3em_5c013b05ab44_phase_%s_energy" % p for p in "abc")
# The made-up grid's reading at the cutover, 2026-12-16 14:00 (review 2026-12-16 F1): any other
# literal means someone re-based it, which would book a jump on the dashboard.
FROZEN_GRID_KWH = "411.4265"
# The one right call while it counts: its own total and last readings, or every trigger starts from 0.
GRID_STEP = ("metered_step(this.state, this.attributes.get('last'), "
             "trigger.entity_id, trigger.to_state.state)")


HOUSE_DAY = "input_number.energy_yesterday_house"
# The digest's no-reading value (review 2026-12-16 #2 F1). The helper's minimum must be it, or HA
# clamps the -1 to 0 and a missing day reads as a measured zero (round 6 M1); the Energy tab's cards
# split on half of it, so a measured 0 shows the house card (round 6 L2).
HOUSE_NO_READING = -1


# The five AC units (one outdoor unit). Each <room>_ac_energy is the AC integration's own energy
# counter. From 2026-12-18 to 2026-12-21 it was an Integral over the units' power sensors, because
# the counters ran 8-10x the power; a controlled run on the corrected house meter (2026-12-21,
# docs/energy-digest.md) showed the counters match Phase A and the power sensors read ~12x low.
# The kids' rooms come from the local map.
AC_POWER_PUBLIC = ("sensor.living_room_ac_power", "sensor.office_ac_power",
                   "sensor.bedroom_ac_power")
AC_PLATFORM = "localthings"


def ac_power_sensors():
    rooms = harness.load_rooms()
    return AC_POWER_PUBLIC + tuple(rooms[a]["ac_power"] for a in ("kid1", "kid2"))


def ac_energy_from_counter(entities=None, powers=None):
    """Each <room>_ac_energy is the AC integration's own counter: platform AC_PLATFORM, on the same
    device as <room>_ac_power, not hidden. No <room>_ac_energy_counter is left over (the name the
    counters carried while the Integral held the plain id). entities: {entity_id: (platform,
    device_id, hidden_by)}; powers: the AC power sensors. Returns the problems."""
    import io
    import json
    if entities is None:
        reg = harness.ENTRIES.replace("core.config_entries", "core.entity_registry")
        with io.open(reg, encoding="utf-8") as fh:
            entities = {e["entity_id"]: (e.get("platform"), e.get("device_id"), e.get("hidden_by"))
                        for e in json.load(fh)["data"]["entities"]}
    out = []
    for src in ac_power_sensors() if powers is None else powers:
        # The convention: <room>_ac_power and <room>_ac_energy.
        eid = src[:-len("_power")] + "_energy"
        platform, device, hidden = entities.get(eid, (None, None, None))
        if platform != AC_PLATFORM:
            out.append("%s is not the AC's own counter (platform %s)" % (eid, platform))
        elif device is None or device != entities.get(src, (None, None, None))[1]:
            out.append("%s is not on the same device as %s" % (eid, src))
        if hidden:
            out.append("%s is hidden" % eid)
        if eid + "_counter" in entities:
            out.append("%s_counter is left over" % eid)
    return out


def ac_energy_from_counter_selftest():
    rooms = ("ra", "rb", "rc")
    powers = tuple("sensor.%s_ac_power" % r for r in rooms)
    good = {}
    for r in rooms:
        good["sensor.%s_ac_power" % r] = (AC_PLATFORM, "d_" + r, None)
        good["sensor.%s_ac_energy" % r] = (AC_PLATFORM, "d_" + r, None)
    integral = dict(good, **{"sensor.ra_ac_energy": ("integration", "d_ra", None),
                             "sensor.ra_ac_energy_counter": (AC_PLATFORM, "d_ra", "user")})
    integral_only = dict(good, **{"sensor.ra_ac_energy": ("integration", "d_ra", None)})
    other_device = dict(good, **{"sensor.rb_ac_energy": (AC_PLATFORM, "d_rc", None)})
    hidden = dict(good, **{"sensor.ra_ac_energy": (AC_PLATFORM, "d_ra", "user")})
    leftover = dict(good, **{"sensor.rc_ac_energy_counter": (AC_PLATFORM, "d_rc", "user")})
    missing = {k: v for k, v in good.items() if k != "sensor.rc_ac_energy"}
    no_device = dict(good, **{"sensor.ra_ac_energy": (AC_PLATFORM, None, None),
                              "sensor.ra_ac_power": (AC_PLATFORM, None, None)})
    cases = [("every AC's energy is its own counter", good, 0),
             ("the Integral holds the plain id again, the counter still under _counter", integral, 2),
             ("an Integral on the unit's device, no counter anywhere", integral_only, 1),
             ("a counter on another unit's device", other_device, 1),
             ("the counter is hidden", hidden, 1),
             ("a renamed copy is left over", leftover, 1),
             ("one room has no energy sensor", missing, 1),
             ("no device on either: not proven the same unit", no_device, 1)]
    run = lambda e: ac_energy_from_counter(e, powers)
    return ["%s: expected %d problem(s), got %s" % (n, k, run(e))
            for n, e, k in cases if len(run(e)) != k]


def house_day_sentinel(storage=None, lovelace=None):
    """The -1 no-reading value agrees everywhere: the digest writes it, the helper can hold it,
    and the Energy tab's two cards split on -0.5. Returns a list of problems."""
    import io
    import json
    import os
    base = os.path.join(os.path.dirname(harness.AUTOMATIONS), ".storage")
    problems = []
    with io.open(storage or os.path.join(base, "input_number"), encoding="utf-8") as fh:
        items = [i for i in json.load(fh)["data"]["items"] if "input_number." + i["id"] == HOUSE_DAY]
    if len(items) != 1 or float(items[0].get("min", 0)) != HOUSE_NO_READING:
        problems.append("%s must exist with min %s, or HA clamps the digest's no-reading to a value"
                        % (HOUSE_DAY, HOUSE_NO_READING))
    house = harness.load_expressions(DIGEST_ID).get("house") or ""
    if not house.rstrip().endswith("{%% else %%}%s{%% endif %%}" % HOUSE_NO_READING):
        problems.append("the digest's house day must write %s for no reading" % HOUSE_NO_READING)
    with io.open(lovelace or os.path.join(base, "lovelace.lovelace"), encoding="utf-8") as fh:
        text = fh.read()
    conds = [c for c in re.findall(r'\{[^{}]*"entity": "%s"[^{}]*\}' % re.escape(HOUSE_DAY), text)
             if '"condition": "numeric_state"' in c]
    half = HOUSE_NO_READING / 2.0
    split = sorted(("above" if '"above"' in c else "below",
                    float(re.search(r'"(?:above|below)": (-?[0-9.]+)', c).group(1))) for c in conds)
    if not {("above", half), ("below", half)} <= set(split):
        problems.append("the Energy tab's House/Metered yesterday cards must split on %s (above and below), found %s"
                        % (half, split))
    return problems


def grid_meters():
    """The Energy dashboard's grid against the live configuration. Returns a list of problems.

    Two grid sources, and exactly one of them counts at any time:
    - the house meter (Shelly Pro 3EM) works: sensor.metered_grid_import is FROZEN, a literal
      state and no trigger. Still counting, it would add the device meters to a house meter
      that already holds them.
    - the house meter is dead (2026-12-22, docs/energy-digest.md): sensor.metered_grid_import
      COUNTS the device meters again, and no device hangs under the house meter, whose empty
      statistic would leave its children as negative untracked use.
    The digest reads the house meter in both, and writes "no reading" while it is dead.
    """
    import io
    import json
    import os
    import yaml

    class Loader(yaml.SafeLoader):
        pass
    Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
    with io.open(ENERGY, encoding="utf-8") as fh:
        prefs = json.load(fh)["data"]
    cfg = os.path.join(os.path.dirname(harness.AUTOMATIONS), "configuration.yaml")
    with io.open(cfg, encoding="utf-8") as fh:
        conf = yaml.load(fh, Loader=Loader) or {}
    state = harness.evaluate("{{ states(%r) }}" % HOUSE_METER).strip()
    problems = grid_problems(prefs, conf, state)
    house = harness.load_expressions(DIGEST_ID).get("house_id")
    if house is None or house.strip() != HOUSE_METER:
        problems.append("the digest's house_id is %r, not the grid's %s" % (house, HOUSE_METER))
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                        "custom_templates", "metered_total.jinja")
    live = os.path.join(os.path.dirname(cfg), "custom_templates", "metered_total.jinja")
    if not os.path.exists(live):
        problems.append("custom_templates/metered_total.jinja is not deployed")
    elif io.open(repo, encoding="utf-8").read() != io.open(live, encoding="utf-8").read():
        problems.append("custom_templates/metered_total.jinja differs from the deployed copy")
    return problems


def grid_problems(prefs, conf, house_state):
    """grid_meters() on given preferences, configuration and house meter state."""
    problems = []
    try:
        float(house_state)
        alive = True
    except ValueError:
        alive = False
    grids = sorted(g.get("stat_energy_from") or "" for g in prefs.get("energy_sources") or []
                   if g.get("type") == "grid")
    if grids != sorted([HOUSE_METER, "sensor." + GRID_ID]):
        problems.append("the Energy dashboard's grid must be %s and sensor.%s, found %s"
                        % (HOUSE_METER, GRID_ID, grids))
    blocks = [b for b in conf.get("template") or [] for s in b.get("sensor") or []
              if s.get("unique_id") == GRID_ID]
    if len(blocks) != 1:
        return problems + ["expected one template sensor with unique_id %s, found %d"
                           % (GRID_ID, len(blocks))]
    sensor = next(s for s in blocks[0]["sensor"] if s.get("unique_id") == GRID_ID)
    if (sensor.get("state_class"), sensor.get("unit_of_measurement"),
            sensor.get("device_class")) != ("total_increasing", "kWh", "energy"):
        problems.append("sensor.%s must stay total_increasing kWh energy, or its history "
                        "leaves the dashboard" % GRID_ID)
    triggers = blocks[0].get("triggers") or blocks[0].get("trigger") or []
    devices = prefs.get("device_consumption") or []
    if not triggers:
        if not alive:
            problems.append("%s reads %r and sensor.%s is frozen: nothing counts the grid"
                            % (HOUSE_METER, house_state, GRID_ID))
        if str(sensor.get("state") or "").strip() != "{{ %s }}" % FROZEN_GRID_KWH:
            problems.append("sensor.%s must hold the cutover reading {{ %s }} and read no state"
                            % (GRID_ID, FROZEN_GRID_KWH))
        return problems
    if alive:
        problems.append("%s reads %s and sensor.%s still counts: the devices are in the grid twice"
                        % (HOUSE_METER, house_state, GRID_ID))
    ids = []
    for trig in triggers:
        e = trig.get("entity_id") or []
        ids += [e] if isinstance(e, str) else e
    want = [d["stat_consumption"] for d in devices if d["stat_consumption"] != HOUSE_METER
            and d.get("included_in_stat") in (None, "", HOUSE_METER)]
    for m in sorted(set(want) - set(ids)):
        problems.append("%s is on the Energy dashboard but not in sensor.%s" % (m, GRID_ID))
    for m in sorted(set(ids) - set(want)):
        problems.append("%s is in sensor.%s but not a top device on the Energy dashboard" % (m, GRID_ID))
    if any(HOUSE_METER in (d["stat_consumption"], d.get("included_in_stat")) for d in devices):
        problems.append("%s is still in the Energy dashboard's device tree: it has no statistics, "
                        "so its children turn into negative untracked use" % HOUSE_METER)
    for part, body in (("state", sensor.get("state")),
                       ("last", (sensor.get("attributes") or {}).get("last"))):
        if str(body or "").count(GRID_STEP) != 1:
            problems.append("sensor.%s: %s must be computed by %s" % (GRID_ID, part, GRID_STEP))
    return problems


def grid_problems_selftest():
    """2026-12-24: the Shelly died on 22 December and the check still demanded a frozen grid."""
    grid = "sensor." + GRID_ID
    src = [{"type": "grid", "stat_energy_from": HOUSE_METER}, {"type": "grid", "stat_energy_from": grid}]
    flat = [{"stat_consumption": "sensor.a"}, {"stat_consumption": "sensor.b", "included_in_stat": "sensor.a"}]
    tree = [{"stat_consumption": HOUSE_METER}, dict(flat[0], included_in_stat=HOUSE_METER), flat[1]]
    base = dict(unique_id=GRID_ID, state_class="total_increasing", unit_of_measurement="kWh",
                device_class="energy")
    step = "{{ %s }}" % GRID_STEP
    frozen = {"template": [{"sensor": [dict(base, state="{{ %s }}" % FROZEN_GRID_KWH)]}]}

    def counting(*ids):
        return {"template": [{"triggers": [{"entity_id": list(ids)}],
                              "sensor": [dict(base, state=step, attributes={"last": step})]}]}
    cases = [("frozen beside a working meter", tree, frozen, "12.5", False),
             ("frozen while the meter is dead", tree, frozen, "unavailable", True),
             ("counting while the meter is dead", flat, counting("sensor.a"), "unavailable", False),
             ("counting beside a working meter", flat, counting("sensor.a"), "12.5", True),
             ("a device missing from the count", flat, counting("sensor.x"), "unavailable", True),
             ("a nested device counted twice", flat, counting("sensor.a", "sensor.b"), "unavailable", True),
             ("a step that forgets its total", flat,
              {"template": [{"triggers": [{"entity_id": ["sensor.a"]}], "sensor": [dict(
                  base, state="{{ metered_step(0, {}, trigger.entity_id, trigger.to_state.state) }}",
                  attributes={"last": step})]}]}, "unavailable", True),
             ("devices under the dead meter", tree, counting("sensor.a"), "unavailable", True)]
    wrong = []
    for name, devices, conf, state, should_fail in cases:
        got = grid_problems({"energy_sources": src, "device_consumption": devices}, conf, state)
        if bool(got) != should_fail:
            wrong.append("%s: expected %s, got %s" % (name, "a problem" if should_fail else "none", got or "none"))
    return wrong


# 2026-12-12 (v6.10): each copy names its own AC; the AC-aware VOC limit reads it.
WINDOW_HEADER = re.compile(r"^\{% set room = '[a-z0-9_]+' %\}\{% set voc_e = '[a-z0-9_.]+' %\}\{% set trv_w = '[a-z0-9_.]+' %\}\{% set ac_e = 'climate\.[a-z0-9_]+' %\}")
CO2_WINDOW_HEADER = re.compile(r"^\{% set room = '[a-z0-9_]+' %\}")
NIGHT_HEADER = re.compile(r"^\{% set room = '([a-z0-9_]+)' %\}\{% set f = ([0-9.]+) %\}")

# Formulas copied per room on purpose: run.py substitutes the reads in each sensor's own text and
# cannot reach into an imported macro, so the copies stay, every case runs against each of them, and
# this proves they are the same text after the per-room header (review #53 F2).
ROOM_HEADER = re.compile(r"^\{% set room = '([a-z0-9_]+)' %\}")
MINUTES_HEADER = re.compile(r"^\{% set room = '([a-z0-9_]+)' %\}\{% set vol, area, height = [0-9.]+, [0-9.]+, [0-9.]+ %\}")
# docs/humidity-and-airing.md: six per-room families, the decisions in custom_templates/humidity.jinja.
HUMIDITY_FAMILIES = (
    ("Climate absolute humidity ", ROOM_HEADER, ()),
    ("Climate humidity trend ", ROOM_HEADER, ()),
    ("Climate humidity verdict ", ROOM_HEADER, ()),
    ("Climate airing effect ", ROOM_HEADER, ()),
    ("Climate airing minutes ", MINUTES_HEADER, ()),
    ("Climate humidity line ", ROOM_HEADER, ()),
)
# What each family reads per room, by concatenation ('sensor.climate_temp_' ~ room): REF skips those
# as prefixes, so humidity_room_inputs() composes and probes them here instead.
HUMIDITY_INPUTS = ("sensor.climate_temp_%s", "sensor.climate_humidity_%s", "sensor.climate_mould_%s",
                   "sensor.climate_humidity_rate_%s", "sensor.climate_airing_effect_%s",
                   "sensor.climate_airing_minutes_%s", "sensor.climate_humidity_verdict_%s",
                   "sensor.climate_humidity_line_%s")

COPIED_FAMILIES = HUMIDITY_FAMILIES + (
    ("Climate window ", WINDOW_HEADER, ("Climate window detector blind",)),
    ("Climate night target ", NIGHT_HEADER, ()),
    ("Climate CO2 window ", CO2_WINDOW_HEADER, ()),
)


def family_copies(prefix, header, exclude):
    """Returns (titles, problem); problem is None when every copy matches after its header."""
    tpls = {t: v for t, v in harness.load_sensor_templates().items()
            if t.startswith(prefix) and t not in exclude and "::" not in t}
    if len(tpls) < 2:
        return sorted(tpls), "expected at least two '%s' sensors, found %d" % (prefix, len(tpls))
    bodies = {}
    for title, tpl in tpls.items():
        m = header.match(tpl)
        if not m:
            return sorted(tpls), "%s does not start with its per-room header" % title
        bodies.setdefault(tpl[m.end():], []).append(title)
    if len(bodies) > 1:
        return sorted(tpls), "the copies differ after the header: %s" % " | ".join(
            ", ".join(sorted(v)) for v in bodies.values())
    return sorted(tpls), None


def window_copies():
    return family_copies(*[f for f in COPIED_FAMILIES if f[0] == "Climate window "][0])


CO2_FLAG = re.compile(r"trv_w|binary_sensor\.[a-z0-9_]*window")


def co2_window_no_flag(tpls=None):
    """2026-12-06 operator: the living-room thermostat's window flag opened the CO2 detector twice in
    a week with no window open; it is no longer trusted (docs/heating-energy-rating.md). run.py cannot
    detect a read that is gone (a substitution for it just fails to match), so wiring.py checks for it
    directly. Only window flags are banned; another binary signal may join the rule later."""
    if tpls is None:
        tpls = {t: v for t, v in harness.load_sensor_templates().items()
                if t.startswith("Climate CO2 window ") and "::" not in t}
    if not tpls:
        return ["no 'Climate CO2 window' sensors found"]
    return ["%s reads a window flag" % t for t, v in sorted(tpls.items()) if CO2_FLAG.search(v)]


# A window flag the operator has ruled untrustworthy as a room's window. 2026-12-06: the living-room
# zone flag, then set by the wall boiler controller alone. 2026-12-11: lifted, the zone now has a valve
# right under the window (docs/climate-control-design.md v6.8). Empty, but kept for the next one.
DISTRUSTED_WINDOW_FLAGS = ()


def climate_loop_windows(auto=None, distrusted=None):
    """The climate loop's per-room `win` must name no distrusted flag, and its window trigger must
    list exactly the rooms' windows (a stale trigger would re-run the loop on a flag nobody reads)."""
    if auto is None:
        import yaml
        with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
            auto = [a for a in yaml.safe_load(fh) if str(a.get("id")) == harness.AUTOMATION_ID][0]
    rooms = [r for act in auto.get("actions", []) if isinstance(act, dict)
             for r in (act.get("variables") or {}).get("rooms") or [] if isinstance(r, dict) and "win" in r]
    if not rooms:
        return ["no room table with `win` found in the climate loop"]
    wins = {r["win"] for r in rooms if r["win"]}
    out = ["%s uses the distrusted flag %s as its window" % (r.get("name"), r["win"])
           for r in rooms if r["win"] in (DISTRUSTED_WINDOW_FLAGS if distrusted is None else distrusted)]
    trig = [t for t in auto.get("triggers", auto.get("trigger", []))
            if t.get("to") == ["on", "off"] and any("window" in e for e in _as_list(t.get("entity_id")))]
    if len(trig) != 1:
        return out + ["expected one window trigger in the climate loop, found %d" % len(trig)]
    tw = set(_as_list(trig[0]["entity_id"]))
    out += ["the window trigger lists %s, which no room reads" % e for e in sorted(tw - wins)]
    out += ["%s is a room's window but not in the window trigger" % e for e in sorted(wins - tw)]
    return out


def climate_loop_windows_selftest():
    """The check must catch a distrusted win, a stale trigger and a missing one, and pass a clean loop."""
    F = "binary_sensor.distrusted_window"

    def loop(win, trig):
        return {"actions": [{"variables": {"rooms": [{"name": "R", "win": win}]}}],
                "triggers": [{"trigger": "state", "entity_id": trig, "to": ["on", "off"]}]}
    out = []
    if not climate_loop_windows(loop(F, [F]), distrusted=(F,)):
        out.append("does not catch a distrusted flag as a room's window")
    if not climate_loop_windows(loop("", ["binary_sensor.x_window"])):
        out.append("does not catch a trigger no room reads")
    if not climate_loop_windows(loop("binary_sensor.y_window", ["binary_sensor.x_window"])):
        out.append("does not catch a room window missing from the trigger")
    if climate_loop_windows(loop("binary_sensor.x_window", ["binary_sensor.x_window"])):
        out.append("flags a clean loop")
    two = loop("binary_sensor.x_window", ["binary_sensor.x_window"])
    two["triggers"].append(dict(two["triggers"][0]))
    if not climate_loop_windows(two):
        out.append("does not notice two window triggers")
    none = loop("binary_sensor.x_window", ["binary_sensor.x_window"])
    del none["triggers"][0]["to"]
    if not climate_loop_windows(none):
        out.append("does not notice a missing window trigger")
    return out


# 2026-12-11 operator: the kitchen, living-room and office valves sit right under the window, so
# their open-window flags are the rooms' windows: for the AC loop's `win`, the airing tally and the
# empty-room decay. The kitchen shares one open space with the living room and has no AC row.
EXTRA_ROOM_FLAGS = {"living_room": ("binary_sensor.kitchen_kitchen_window",)}
AIRING = "sensor.airing_%s_last_7_days"


def _window_graph(entries=None, registry=None):
    """entity id -> the entity ids it is built from: a group helper's members, a template helper's
    literal reads, a history_stats helper's source. Anything else has no inputs."""
    import json
    import os
    if entries is None:
        with io.open(harness.ENTRIES, encoding="utf-8") as fh:
            entries = json.load(fh)["data"]["entries"]
    if registry is None:
        with io.open(os.path.join(os.path.dirname(harness.ENTRIES), "core.entity_registry"),
                     encoding="utf-8") as fh:
            registry = json.load(fh)["data"]["entities"]
    by_entry = {}
    for e in registry:
        if e.get("config_entry_id"):
            by_entry.setdefault(e["config_entry_id"], []).append(e["entity_id"])
    graph = {}
    for ce in entries:
        opts = ce.get("options") or {}
        if ce.get("domain") == "group":
            ins = list(opts.get("entities") or [])
        elif ce.get("domain") == "template":
            ins = [m.group(1) or m.group(2) for m in REF.finditer(json.dumps(opts).replace('\\"', '"'))]
            ins += re.findall(r"'(binary_sensor\.[a-z0-9_]+)'", json.dumps(opts))
        elif ce.get("domain") == "history_stats":
            ins = [opts.get("entity_id") or (ce.get("data") or {}).get("entity_id")]
        else:
            continue
        for eid in by_entry.get(ce["entry_id"], []):
            graph[eid] = [i for i in ins if i]
    return graph


def _reaches(graph, start, target, depth=4):
    seen, todo = set(), [(start, 0)]
    while todo:
        eid, d = todo.pop()
        if eid == target:
            return True
        if eid in seen or d >= depth:
            continue
        seen.add(eid)
        todo += [(i, d + 1) for i in graph.get(eid, [])]
    return False


def valve_windows(rooms=None, decay=None, graph=None, extra=EXTRA_ROOM_FLAGS):
    """Every valve window flag a room owns (its AC row's `rad_window`, plus EXTRA_ROOM_FLAGS) must
    reach that room's `win`, its airing tally and its decay window list (when the decay measures it; a
    CO2 room the decay measures must have a tally). A missed flag heats an open window with the AC, or books an airing as a leak."""
    import yaml
    if rooms is None or decay is None:
        with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
            autos = yaml.safe_load(fh)
        if rooms is None:
            loop = [a for a in autos if str(a.get("id")) == harness.AUTOMATION_ID][0]
            rooms = [r for act in loop.get("actions", []) if isinstance(act, dict)
                     for r in (act.get("variables") or {}).get("rooms") or []
                     if isinstance(r, dict) and "win" in r]
        if decay is None:
            d = [a for a in autos if str(a.get("id")) == DECAY_ID][0]
            decay = [s["variables"]["rooms"] for s in d.get("actions") or []
                     if isinstance(s, dict) and isinstance((s.get("variables") or {}).get("rooms"), dict)][0]
    if graph is None:
        graph = _window_graph()
    out = []
    for r in rooms:
        key = (r.get("resolved") or "").replace("sensor.climate_temp_", "")
        flags = ([r["rad_window"]] if r.get("rad_window") else []) + list(extra.get(key, ()))
        for f in flags:
            if not (r.get("win") and _reaches(graph, r["win"], f)):
                out.append("%s: the AC loop's window (%r) does not read the valve flag %s"
                           % (key, r.get("win"), f))
            if AIRING % key not in graph:
                if key in decay:
                    out.append("%s: a CO2 room with no airing tally %s" % (key, AIRING % key))
            elif not _reaches(graph, AIRING % key, f):
                out.append("%s: the airing tally does not count the valve flag %s" % (key, f))
            if key in decay and not any(_reaches(graph, w, f) for w in decay[key].get("win") or []):
                out.append("%s: the empty-room decay does not treat %s as a window" % (key, f))
    return out


def valve_windows_selftest():
    F, K = "binary_sensor.v_window", "binary_sensor.k_window"
    G = {"binary_sensor.grp": [F, K], AIRING % "r": ["binary_sensor.air"],
         "binary_sensor.air": ["binary_sensor.co2", "binary_sensor.grp"]}
    row = {"resolved": "sensor.climate_temp_r", "rad_window": F, "win": "binary_sensor.grp"}
    dec = {"r": {"win": ["binary_sensor.co2", "binary_sensor.grp"]}}
    ex = {"r": (K,)}
    out = []
    if valve_windows([row], dec, G, ex):
        out.append("flags a room whose flags reach all three")
    if not valve_windows([dict(row, win="")], dec, G, ex):
        out.append("does not catch an empty AC window")
    if not valve_windows([dict(row, win=F)], dec, G, ex):
        out.append("does not catch the extra (kitchen) flag missing from the AC window")
    if not valve_windows([row], dec, dict(G, **{AIRING % "r": ["binary_sensor.co2"]}), ex):
        out.append("does not catch an airing tally on CO2 alone")
    if not valve_windows([row], {"r": {"win": ["binary_sensor.co2"]}}, G, ex):
        out.append("does not catch a decay that ignores the flag")
    if not valve_windows([row], dec, {k: v for k, v in G.items() if k != AIRING % "r"}, ex):
        out.append("does not catch a CO2 room whose airing tally is gone")
    if not valve_windows([dict(row, rad_window="", win="binary_sensor.other")], dec, G, {"r": (F,)}):
        out.append("does not catch a room whose only flag is an extra one")
    return out


def _as_list(v):
    return v if isinstance(v, list) else [v] if v else []


CO2_ROOM = re.compile(r"\{% set room = '([a-z0-9_]+)' %\}")
CO2_MAXIMA = {"_max_3min": 3, "_max_20min": 20}


def co2_window_inputs(tpls=None, entries=None, entities=None):
    """Each CO2 window detector's two maxima exist: statistics value_max over its room's resolved CO2,
    3 and 20 minutes. They are config-flow helpers outside the repo, and the detector reads them by a
    concatenated id, so a missing or mis-set one makes it read false for ever, silently (review
    2026-12-06 of the bedroom copy). Returns a list of problems."""
    import os
    if tpls is None:
        tpls = {t: v for t, v in harness.load_sensor_templates().items()
                if t.startswith("Climate CO2 window ") and "::" not in t}
    try:
        if entries is None:
            with io.open(harness.ENTRIES, encoding="utf-8") as fh:
                entries = json.load(fh)["data"]["entries"]
        if entities is None:
            with io.open(os.path.join(os.path.dirname(harness.ENTRIES), "core.entity_registry"),
                         encoding="utf-8") as fh:
                entities = json.load(fh)["data"]["entities"]
    except (OSError, ValueError, KeyError) as exc:
        return ["cannot read the live registries: %s" % exc]
    stats = {e["entry_id"]: e.get("options") or {} for e in entries if e.get("domain") == "statistics"}
    owner = {e["entity_id"]: e.get("config_entry_id") for e in entities if not e.get("disabled_by")}
    out = []
    for title, tpl in sorted(tpls.items()):
        m = CO2_ROOM.search(tpl)
        if not m:
            out.append("%s has no room header" % title)
            continue
        room = m.group(1)
        for suffix, minutes in sorted(CO2_MAXIMA.items()):
            eid = "sensor.climate_co2_%s%s" % (room, suffix)
            opts = stats.get(owner.get(eid))
            if opts is None:
                out.append("%s: %s is missing or not a statistics helper" % (title, eid))
                continue
            age = opts.get("max_age") or {}
            try:
                got = float(age.get("hours", 0)) * 60 + float(age.get("minutes", 0))
            except (TypeError, ValueError):
                got = None
            if (opts.get("entity_id") != "sensor.climate_co2_" + room
                    or opts.get("state_characteristic") != "value_max" or got != minutes):
                out.append("%s: %s is not the %d-minute maximum of sensor.climate_co2_%s"
                           % (title, eid, minutes, room))
    return out


def co2_window_inputs_selftest():
    """The check must catch a missing maximum and a wrong window, and pass a correct pair."""
    tpl = {"Climate CO2 window x": "{% set room = 'x' %}..."}
    good_entries = [{"entry_id": "a", "domain": "statistics", "options": {
                        "entity_id": "sensor.climate_co2_x", "state_characteristic": "value_max",
                        "max_age": {"minutes": 3}}},
                    {"entry_id": "b", "domain": "statistics", "options": {
                        "entity_id": "sensor.climate_co2_x", "state_characteristic": "value_max",
                        "max_age": {"hours": 0, "minutes": 20, "seconds": 0}}}]
    ents = [{"entity_id": "sensor.climate_co2_x_max_3min", "config_entry_id": "a"},
            {"entity_id": "sensor.climate_co2_x_max_20min", "config_entry_id": "b"}]
    out = []
    if co2_window_inputs(tpl, good_entries, ents):
        out.append("flags a correct pair: %s" % co2_window_inputs(tpl, good_entries, ents))
    if not co2_window_inputs(tpl, good_entries, ents[:1]):
        out.append("does not catch a missing 20-minute maximum")
    wrong = [dict(good_entries[0]), dict(good_entries[1], options=dict(good_entries[1]["options"], max_age={"minutes": 10}))]
    if not co2_window_inputs(tpl, wrong, ents):
        out.append("does not catch a 10-minute window where 20 is needed")
    mean = [dict(good_entries[0], options=dict(good_entries[0]["options"], state_characteristic="mean")),
            good_entries[1]]
    if not co2_window_inputs(tpl, mean, ents):
        out.append("does not catch a mean where a maximum is needed")
    return out


def co2_window_no_flag_selftest():
    """The check must fail on the shapes it guards against, and pass a binary signal that is no flag."""
    bad = ["{% set trv_w = 'binary_sensor.x_window' %}{{ states(trv_w) == 'on' }}",
           "{{ is_state('binary_sensor.livingroom_thermostat_livingroom_thermostat_window', 'on') }}"]
    good = "{{ is_state('binary_sensor.living_room_motion', 'on') and states('sensor.co2') | float < 500 }}"
    out = ["does not catch: %s" % b for b in bad if not co2_window_no_flag({"t": b})]
    if co2_window_no_flag({"t": good}):
        out.append("flags a binary signal that is no window flag")
    return out


def humidity_room_inputs():
    """Every humidity family covers the same rooms, and each room's composed inputs exist.

    Also: the repo's custom_templates/humidity.jinja and water_meter.jinja are the deployed ones,
    since the cases in tests/humidity/ and tests/water/ run against the deployed copy.
    """
    problems, rooms = [], {}
    sensors = harness.load_sensor_templates()
    for prefix, header, _ in HUMIDITY_FAMILIES:
        got = set()
        for title, tpl in sensors.items():
            if title.startswith(prefix) and "::" not in title:
                m = header.match(tpl)
                if m:
                    got.add(m.group(1))
        rooms[prefix] = got
    sets = {frozenset(v) for v in rooms.values()}
    if len(sets) != 1:
        problems.append("the humidity families cover different rooms: %s"
                        % {k.strip(): sorted(v) for k, v in rooms.items()})
    allrooms = sorted(set().union(*rooms.values()))
    if not allrooms:
        problems.append("no humidity sensors found")
    ids = [pat % r for r in allrooms for pat in HUMIDITY_INPUTS]
    for eid, res in probe(ids):
        if res == "MISSING":
            problems.append("%s is read by the humidity sensors but does not exist" % eid)
    cfg = os.path.dirname(os.path.dirname(harness.ENTRIES))
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("humidity.jinja", "water_meter.jinja"):
        repo = os.path.join(here, "..", "..", "custom_templates", name)
        live = os.path.join(cfg, "custom_templates", name)
        if not os.path.exists(live) or io.open(repo, encoding="utf-8").read() != io.open(
                live, encoding="utf-8").read():
            problems.append("custom_templates/%s differs from the deployed copy" % name)
    return problems


def mould_factors():
    """Each frost night target's wall factor f must equal its room's Mould Indicator factor.

    Both model the same wall: the indicator shows its surface humidity, the night target keeps it
    below 80 %. Returns a list of problems (empty when they agree).
    """
    import io
    import json
    with io.open(harness.ENTRIES, encoding="utf-8") as fh:
        entries = json.load(fh)["data"]["entries"]
    mould = {}
    for e in entries:
        if e.get("domain") == "mold_indicator":
            o = e.get("options") or {}
            mould[o.get("indoor_temp_sensor")] = float(o.get("calibration_factor", 0))
    out = []
    for title, tpl in sorted(harness.load_sensor_templates().items()):
        if not title.startswith("Climate night target ") or "::" in title:
            continue
        m = NIGHT_HEADER.match(tpl)
        if not m:
            out.append("%s has no room/factor header" % title)
            continue
        room, f = m.group(1), float(m.group(2))
        got = mould.get("sensor.climate_temp_" + room)
        if got is None:
            out.append("%s: no Mould Indicator reads sensor.climate_temp_%s" % (title, room))
        elif abs(got - f) > 1e-9:
            out.append("%s: factor %s, its Mould Indicator %s" % (title, f, got))
    return out


AWAY_N = "{% set n = states('input_number.climate_away_min') %}"
NIGHT_N = "{% set n = states('input_number.climate_target_night_' ~ room) %}"


def away_floor_parity(sensors=None, rooms=None, zones=None):
    """Each room's away floor is its frost night target with the pet floor read in place of the
    operator's night: same room, same wall factor, same hold (operator 2026-12-04, humidity). And the
    AC loop's rooms and the radiator zones read the away floor and the humidity of their own room.

    Returns a list of problems (empty when they agree).
    """
    sensors = harness.load_sensor_templates() if sensors is None else sensors
    out = []
    for title, tpl in sorted(sensors.items()):
        if not title.startswith("Climate night target ") or "::" in title:
            continue
        twin = title.replace("Climate night target ", "Climate away floor ")
        if twin not in sensors:
            out.append("%s has no '%s'" % (title, twin))
        elif tpl.count(NIGHT_N) != 1 or sensors[twin] != tpl.replace(NIGHT_N, AWAY_N):
            out.append("%s is not %s with the pet floor in place of the night" % (twin, title))
    for t in sensors:
        if t.startswith("Climate away floor ") and "::" not in t and \
                t.replace("Climate away floor ", "Climate night target ") not in sensors:
            out.append("%s has no night target twin" % t)
    if rooms is None:
        import yaml
        autos = yaml.safe_load(io.open(harness.AUTOMATIONS, encoding="utf-8"))
        by_id = {str(a.get("id")): a for a in autos}
        rooms = by_id[harness.AUTOMATION_ID]["actions"][0]["variables"]["rooms"]
        zones = by_id[RADIATORS_ID]["actions"][0]["variables"]["zones"]
    for kind, items in (("AC room", rooms), ("radiator zone", zones or [])):
        for r in items:
            # A zone with no frost night target sensor (its night is a plain helper, e.g. the shower)
            # holds the house pet floor while Away (operator 2026-12-11). Radiator zones only: an AC
            # room always has a frost night target sensor and its own away floor.
            nt = r.get("night_t", "")
            want = nt.replace("climate_night_target_", "climate_away_floor_") \
                if "climate_night_target_" in nt or kind == "AC room" else AWAY_MIN
            if r.get("away_floor") != want:
                out.append("%s %s reads away floor %r, its room's is %r" % (kind, r.get("name"), r.get("away_floor"), want))
            if kind == "AC room":
                hum = r.get("resolved", "").replace("climate_temp_", "climate_humidity_")
                if r.get("hum") != hum:
                    out.append("AC room %s reads humidity %r, its room's is %r" % (r.get("name"), r.get("hum"), hum))
    ids = sorted({r.get("away_floor") for r in list(rooms) + list(zones or []) if r.get("away_floor")} |
                 {r.get("hum") for r in rooms if r.get("hum")})
    for eid, res in probe(ids):
        if res == "MISSING":
            out.append("%s is read by a climate automation but does not exist" % eid)
    return out


def away_floor_selftest():
    """The parity check must fail on a drifted copy, a wrong room and a missing twin."""
    night = "{% set room = 'x' %}{% set f = 1.43 %}" + NIGHT_N + "{{ n }}"
    good = {"Climate night target x": night, "Climate away floor x": night.replace(NIGHT_N, AWAY_N)}
    room = [{"name": "X", "night_t": "sensor.climate_night_target_x", "away_floor": "sensor.climate_away_floor_x",
             "resolved": "sensor.climate_temp_x", "hum": "sensor.climate_humidity_x"}]
    bad = []
    if [p for p in away_floor_parity(good, room, []) if "does not exist" not in p]:
        bad.append("a matching pair was refused")
    drift = dict(good); drift["Climate away floor x"] = good["Climate away floor x"].replace("1.43", "1.67")
    if not away_floor_parity(drift, room, []):
        bad.append("a drifted factor passed")
    if not away_floor_parity({"Climate night target x": night}, room, []):
        bad.append("a missing away floor passed")
    plain = [{"name": "Z", "night_t": "input_number.climate_target_night_z", "away_floor": AWAY_MIN}]
    if [p for p in away_floor_parity(good, room, plain) if "does not exist" not in p]:
        bad.append("a zone with a plain night helper on the pet floor was refused")
    if not [p for p in away_floor_parity(good, room, [dict(plain[0], away_floor="input_number.climate_target_night_z")])
            if "does not exist" not in p]:
        bad.append("a zone with a plain night helper holding its night target while Away passed")
    ac_plain = [dict(room[0], night_t="input_number.climate_target_night_x", away_floor=AWAY_MIN)]
    if not [p for p in away_floor_parity(good, ac_plain, []) if "does not exist" not in p]:
        bad.append("an AC room with a plain night helper passed on the pet floor (the exception is for radiator zones)")
    swapped = [dict(room[0], away_floor="sensor.climate_away_floor_y")]
    if not [p for p in away_floor_parity(good, swapped, []) if "does not exist" not in p]:
        bad.append("an AC room reading another room's floor passed")
    return bad


AWAY_MIN = "input_number.climate_away_min"


def radiator_zones(zones=None, rooms=None, tado=None, triggers=None):
    """Every Tado heating zone is in the radiator automation, fully triggered, and an AC room with a
    zone of its own name knows it has a radiator.

    2026-12-11: four valves were added (kitchen, office, shower, and one into the living-room zone).
    A zone missing from the list silently stays on Tado's schedule; a zone listed without its
    triggers is re-judged only on the 3-hour tick; and an AC room whose `rad` is empty keeps
    heating with its AC at night beside a working radiator.
    """
    if zones is None:
        import yaml
        autos = yaml.safe_load(io.open(harness.AUTOMATIONS, encoding="utf-8"))
        by_id = {str(a.get("id")): a for a in autos}
        rad = by_id[RADIATORS_ID]
        zones = rad["actions"][0]["variables"]["zones"]
        triggers = rad.get("triggers", [])
        rooms = by_id[harness.AUTOMATION_ID]["actions"][0]["variables"]["rooms"]
    if tado is None:
        res = harness.evaluate("{{ integration_entities('tado') | select('match', 'climate\\.') | join(',') }}")
        if not res or "{" in res:
            return ["could not list the Tado climate entities (got %r)" % res]
        tado = res.split(",")
    out = ["radiator zone %s: row has no zone entity" % z.get("name") for z in zones if not z.get("zone")]
    zones = [z for z in zones if z.get("zone")]
    listed = [z["zone"] for z in zones]
    out += ["Tado zone %s is not in the radiator list" % e for e in sorted(set(tado) - set(listed))]
    out += ["radiator zone %s is not a Tado zone" % e for e in sorted(set(listed) - set(tado))]
    plain, attr, window = set(), set(), set()
    for t in triggers or []:
        ids = set(_as_list(t.get("entity_id")))
        if t.get("attribute") == "temperature":
            attr |= ids
        elif t.get("to") == "off":
            window |= ids
        elif not t.get("to") and not t.get("for") and not t.get("attribute"):
            plain |= ids
    for z in zones:
        n = z.get("name")
        if z["zone"] not in plain:
            out.append("radiator zone %s: no state trigger on %s" % (n, z["zone"]))
        if z["zone"] not in attr:
            out.append("radiator zone %s: no setpoint trigger on %s" % (n, z["zone"]))
        if z.get("window") and z["window"] not in window:
            out.append("radiator zone %s: its window %s does not re-check on closing" % (n, z["window"]))
        for k in ("enable", "day_t", "night_t", "away_floor"):
            if z.get(k) and z[k] not in plain:
                out.append("radiator zone %s: %s %s is not a trigger" % (n, k, z[k]))
    by_name = {z.get("name"): z for z in zones}
    for r in rooms or []:
        z = by_name.get(r.get("name"))
        if z and (r.get("rad") != z["zone"] or r.get("rad_window") != z.get("window")):
            out.append("AC room %s has a radiator zone (%s) but reads rad %r / rad_window %r"
                       % (r.get("name"), z["zone"], r.get("rad"), r.get("rad_window")))
    return out


def radiator_zones_selftest():
    """Must catch an unlisted zone, a missing trigger and an AC room blind to its radiator."""
    z = {"name": "R", "zone": "climate.r", "window": "binary_sensor.r_window", "enable": "input_boolean.r",
         "day_t": "input_number.d", "night_t": "sensor.n", "away_floor": "sensor.a"}
    trig = [{"trigger": "state", "entity_id": ["climate.r", "input_boolean.r", "input_number.d", "sensor.n", "sensor.a"]},
            {"trigger": "state", "entity_id": ["climate.r"], "attribute": "temperature"},
            {"trigger": "state", "entity_id": ["binary_sensor.r_window"], "to": "off"}]
    room = {"name": "R", "rad": "climate.r", "rad_window": "binary_sensor.r_window"}
    out = []
    if radiator_zones([z], [room], ["climate.r"], trig):
        out.append("flags a clean zone")
    if not radiator_zones([z], [room], ["climate.r", "climate.k"], trig):
        out.append("does not catch a Tado zone missing from the list")
    if not radiator_zones([z], [room], ["climate.r"], trig[1:]):
        out.append("does not catch a zone without its state triggers")
    if not radiator_zones([z], [room], ["climate.r"], trig[:2]):
        out.append("does not catch a window that never re-checks")
    if not radiator_zones([z], [dict(room, rad="")], ["climate.r"], trig):
        out.append("does not catch an AC room blind to its radiator")
    if not radiator_zones([z, {"name": "Broken"}], [room], ["climate.r"], trig):
        out.append("does not report a zone row without a zone entity")
    return out


VALVE_DRIFT = "Climate valve offset drift"
_DRIFT_PAIR = re.compile(r"state_attr\('(climate\.[a-z0-9_]+)','offset_celsius'\),\s*states\('(input_number\.[a-z0-9_]+)'\)")


def valve_offset_drift(tpl=None, tado=None):
    """Every Tado zone is watched by the valve-offset drift sensor, each against its own helper.

    2026-12-12 (v6.9): the valve offsets live only in Tado. A valve added later and left out of
    the drift sensor would have its offset changed or wiped with nothing in HA noticing; two
    valves sharing one helper would make one of them the other's record.
    """
    if tpl is None:
        tpl = harness.load_sensor_templates().get(VALVE_DRIFT)
        if tpl is None:
            return ["template sensor %r not found" % VALVE_DRIFT]
    if tado is None:
        res = harness.evaluate("{{ integration_entities('tado') | select('match', 'climate\\.') | join(',') }}")
        if not res or "{" in res:
            return ["could not list the Tado climate entities (got %r)" % res]
        tado = res.split(",")
    pairs = _DRIFT_PAIR.findall(tpl)
    valves = [v for v, _ in pairs]
    helpers = [h for _, h in pairs]
    out = ["Tado zone %s is not watched for offset drift" % v for v in sorted(set(tado) - set(valves))]
    out += ["drift sensor watches %s, which is not a Tado zone" % v for v in sorted(set(valves) - set(tado))]
    out += ["helper %s is the record of more than one valve" % h for h in sorted({h for h in helpers if helpers.count(h) > 1})]
    out += ["valve %s is listed more than once" % v for v in sorted({v for v in valves if valves.count(v) > 1})]
    out += ["valve %s is compared with %s, not a climate_valve_offset_ record" % (v, h)
            for v, h in pairs if not h.startswith("input_number.climate_valve_offset_")]
    return out


def valve_offset_drift_selftest():
    """Must catch an unwatched zone, a shared helper and a stray valve."""
    good = ("[('A', state_attr('climate.a','offset_celsius'), states('input_number.climate_valve_offset_a')), "
            "('B', state_attr('climate.b','offset_celsius'), states('input_number.climate_valve_offset_b'))]")
    out = []
    if valve_offset_drift(good, ["climate.a", "climate.b"]):
        out.append("flags a clean sensor")
    if not valve_offset_drift(good, ["climate.a", "climate.b", "climate.c"]):
        out.append("does not catch an unwatched Tado zone")
    if not valve_offset_drift(good.replace("offset_b", "offset_a"), ["climate.a", "climate.b"]):
        out.append("does not catch two valves sharing one helper")
    if not valve_offset_drift(good, ["climate.a"]):
        out.append("does not catch a watched valve that is not a Tado zone")
    if not valve_offset_drift(good.replace("climate_valve_offset_b", "climate_target_day_b"), ["climate.a", "climate.b"]):
        out.append("does not catch a valve compared with an unrelated helper")
    return out


MA_REF = re.compile(r"\b(?:binary_sensor|switch|light|sensor|media_player|fan)\.magic_areas_[a-z0-9_]+")


def magic_areas_refs(texts=None, exists=None):
    """Every Magic Areas entity id named in automations.yaml, scripts.yaml, configuration.yaml (the
    emulated_hue allow-list) or a stored dashboard must exist. An id built by concatenation (a prefix
    ending in "_") cannot be checked and is skipped; the sleeping-pause automation builds its ids
    that way from the area registry at run time, so it follows a rename on its own.

    Magic Areas builds its entity ids from the area NAME (slugify(area.name)), not the area id, so
    renaming an area silently replaces every one of them. 2026-12-11: the Guest Room became the
    Office; four automations and the Alexa allow-list named guest_room ids.
    """
    if texts is None:
        cfg = os.path.join(os.path.dirname(harness.AUTOMATIONS), "configuration.yaml")
        texts = {}
        base = os.path.dirname(harness.AUTOMATIONS)
        store = os.path.dirname(harness.ENTRIES)
        paths = [harness.AUTOMATIONS, cfg, os.path.join(base, "scripts.yaml")]
        paths += sorted(os.path.join(store, f) for f in os.listdir(store) if f.startswith("lovelace"))
        for path in paths:
            if os.path.exists(path):
                with io.open(path, encoding="utf-8") as fh:
                    texts[os.path.basename(path)] = fh.read()
    named = {}
    for where, text in texts.items():
        for m in MA_REF.finditer(text):
            if not m.group(0).endswith("_"):  # a prefix built by concatenation, not an id
                named.setdefault(m.group(0), set()).add(where)
    if not named:
        return ["no Magic Areas entity named anywhere -- the extractor is broken"]
    if exists is None:
        exists = {eid for eid, res in probe(sorted(named)) if res == "ok"}
    return ["%s is named in %s but does not exist" % (eid, ", ".join(sorted(named[eid])))
            for eid in sorted(named) if eid not in exists]


def magic_areas_refs_selftest():
    """Must catch a named id that is gone, and pass when all exist."""
    t = {"automations.yaml": "entity_id: switch.magic_areas_light_groups_x_light_control"}
    out = []
    if not magic_areas_refs(t, set()):
        out.append("does not catch a missing Magic Areas entity")
    if magic_areas_refs(t, {"switch.magic_areas_light_groups_x_light_control"}):
        out.append("flags an existing one")
    if not magic_areas_refs({"automations.yaml": "nothing here"}, set()):
        out.append("an extractor that finds nothing passes")
    return out


LEAK_ID = "1792300000020"
RADIATORS_ID = "1790300000001"
PREHEAT = "input_boolean.climate_arrival_preheat"


def _secs(v):
    if isinstance(v, dict):
        return v.get("hours", 0) * 3600 + v.get("minutes", 0) * 60 + v.get("seconds", 0)
    h, m, sec = (int(x) for x in str(v).split(":"))
    return h * 3600 + m * 60 + sec


def leak_meter_window():
    """The leak meter must measure only while the radiators are set back and cold.

    2026-11-25, its first live run: the radiators drop to the Away floor 30 min into Away, the
    snapshot was taken at 1 h (radiators still warm), and arrival pre-heat turned the heating back
    on 37 min before Away ended. The three rooms it measured were stored 3-10x too airtight.
    Two rules, read from the LIVE automations: the snapshot waits a full hour after the radiators'
    own Away delay, and pre-heat switching on ends the run. Returns a list of problems.
    """
    import io
    import yaml
    with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
        autos = {str(a.get("id")): a for a in yaml.safe_load(fh)}
    leak, rads = autos.get(LEAK_ID), autos.get(RADIATORS_ID)
    if leak is None or rads is None:
        return ["leak meter %s or radiators %s not found" % (LEAK_ID, RADIATORS_ID)]
    trig = leak.get("triggers") or leak.get("trigger") or []
    out = []
    setback = [_secs(t["for"]) for t in rads.get("triggers") or rads.get("trigger") or []
               if t.get("entity_id") == "alarm_control_panel.home" and t.get("to") == "armed_away" and t.get("for")]
    start = [t for t in trig if t.get("id") == "start"]
    if len(setback) != 1:
        out.append("the radiator automation has %d Away-delay triggers, expected 1" % len(setback))
    elif len(start) != 1 or not start[0].get("for"):
        out.append("the leak meter needs exactly one delayed 'start' trigger")
    elif _secs(start[0]["for"]) < setback[0] + 3600:
        out.append("the snapshot is taken %d min into Away, the radiators set back at %d min: "
                   "it must wait an hour after that" % (_secs(start[0]["for"]) // 60, setback[0] // 60))
    if not any(t.get("id") == "end" and t.get("entity_id") == PREHEAT and t.get("to") == "on" for t in trig):
        out.append("arrival pre-heat switching on does not end the leak meter's run")
    return out


# The leak meter's rooms and the areas their sockets sit in. The two kids' rooms come from the
# gitignored rooms.local.json ("leak_key", "area"), like every other live name in the suite.
LEAK_AREAS = {"office": ["bedroom"], "living_room": ["living_room", "kitchen"],
              "bedroom": ["bedroom_2"], "corridor": ["corridor"]}


def leak_meter_heat():
    """Every metered socket and air conditioner in a measured room is in the leak meter's list.

    2026-11-27 (operator): the office rack and the living-room PoE keep those rooms warm with the
    heating off, so the meter subtracts each room's socket heat (`rooms_heat`, divided by its heat
    loss `ua`). A plug added to a room later and not listed there would read as that room losing
    heat slower than it does, with nothing to say so. A metered socket is the Energy tab's rule
    (sockets_on_energy): a power sensor not made by Powercalc on a device with a switch and no
    climate entity; one of its energy meters must be in the room's `add`. A device with a climate
    entity and an energy meter is the room's air conditioner and must be its `ac`.
    Returns a list of problems.
    """
    import io
    import json
    import yaml
    with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
        leak = {str(a.get("id")): a for a in yaml.safe_load(fh)}.get(LEAK_ID)
    if leak is None:
        return ["leak meter %s not found" % LEAK_ID]
    block = next((a["variables"] for a in _walk(leak.get("actions") or [])
                  if isinstance(a.get("variables"), dict) and "rooms_heat" in a["variables"]), None)
    if block is None or not isinstance(block.get("rooms_heat"), dict) or not isinstance(block.get("ua"), dict):
        return ["the leak meter has no literal rooms_heat / ua"]
    heat, ua = block["rooms_heat"], block["ua"]
    out = []
    if set(heat) != set(ua):
        out.append("rooms_heat and ua name different rooms: %s" % sorted(set(heat) ^ set(ua)))
    areas = dict(LEAK_AREAS)
    rooms = harness.load_rooms()
    for alias in ("kid1", "kid2"):
        areas[rooms[alias]["leak_key"]] = [rooms[alias]["area"]]
    if set(areas) != set(heat):
        out.append("the measured rooms changed: wiring knows %s, the meter %s"
                   % (sorted(areas), sorted(heat)))
    reg = harness.ENTRIES.replace("core.config_entries", "core.entity_registry")
    dreg = harness.ENTRIES.replace("core.config_entries", "core.device_registry")
    with io.open(reg, encoding="utf-8") as fh:
        ents = [e for e in json.load(fh)["data"]["entities"] if not e.get("disabled_by")]
    with io.open(dreg, encoding="utf-8") as fh:
        dev_area = {d["id"]: d.get("area_id") for d in json.load(fh)["data"]["devices"]}
    known = {e["entity_id"] for e in ents}
    # 2026-12-06: the rooms are the keys of ua (temp_base, snap_json). A key whose climate_temp_
    # sensor does not exist would drop that room from every run without a word.
    for room in ua:
        if "sensor.climate_temp_" + room not in known:
            out.append("ua names %s, but sensor.climate_temp_%s does not exist" % (room, room))
    for room, m in heat.items():
        for eid in list(m.get("add") or []) + list(m.get("sub") or []) + ([m["ac"]] if m.get("ac") else []):
            if eid not in known:
                out.append("%s: %s does not exist" % (room, eid))
    cls = lambda e: e.get("device_class") or e.get("original_device_class")
    by_dev = {}
    for e in ents:
        if e.get("device_id"):
            by_dev.setdefault(e["device_id"], []).append(e)
    # room_temps (2026-11-27): a room's air sensors, averaged. Each must be a temperature sensor in
    # that room, and not on an AC unit (a climate device with an energy meter: it reads near the
    # ceiling) or a radiator valve (a climate device named _trv: it reads its radiator).
    by_id = {e["entity_id"]: e for e in ents}
    for room, sensors in (block.get("room_temps") or {}).items():
        if room not in areas:
            out.append("room_temps names %s, not a measured room" % room)
            continue
        for eid in sensors:
            e = by_id.get(eid)
            if e is None:
                out.append("%s: %s does not exist" % (room, eid))
                continue
            area = e.get("area_id") or dev_area.get(e.get("device_id"))
            sib = [x["entity_id"] for x in by_dev.get(e.get("device_id"), [])]
            if cls(e) != "temperature":
                out.append("%s: %s is not a temperature sensor" % (room, eid))
            elif area not in areas[room]:
                out.append("%s: %s is in area %s" % (room, eid, area))
            elif any(i.startswith("climate.") for i in sib) and (
                    any("_trv" in i for i in sib)
                    or any(cls(x) == "energy" for x in by_dev.get(e.get("device_id"), []))):
                # a wall thermostat has a climate entity too, and does read room air
                out.append("%s: %s is on an AC unit or a valve, not room air" % (room, eid))
    for did, dev in by_dev.items():
        area = dev_area.get(did)
        room = next((r for r, a in areas.items() if area in a), None)
        if room is None or room not in heat:
            continue
        ids = [e["entity_id"] for e in dev]
        mine = [e for e in dev if e.get("platform") != "powercalc"]
        meters = {e["entity_id"] for e in mine if cls(e) == "energy" and e["entity_id"].startswith("sensor.")}
        if not meters:
            continue
        if any(i.startswith("climate.") for i in ids):
            # An AC is measured by its own counter, <room>_ac_energy, on its device
            # (ac_energy_from_counter).
            if heat[room].get("ac") not in meters:
                out.append("%s: its air conditioner's meter (%s) is not its ac" % (room, sorted(meters)[0]))
        elif (any(cls(e) == "power" and e["entity_id"].startswith("sensor.") for e in mine)
              and any(i.startswith("switch.") for i in ids)
              and not meters & set((heat[room].get("add") or []) + (heat[room].get("sub") or []))):
            out.append("%s: the metered socket %s is not in its rooms_heat" % (room, sorted(meters)[0]))
    return out


HOT_WATER_ID = "1792300000080"
HOT_UNTIL = "input_datetime.house_hot_water_hot_until"
HOT_HOLD = "input_boolean.house_hot_water_hot_hold"


def _walk(node):
    """Every action dict in an automation's action tree, in order."""
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            if isinstance(v, (list, dict)):
                yield from _walk(v)


def hot_water_shock_hold():
    """After a long pause the tank must be held hot long enough to disinfect.

    Review 2026-11-26 (field guide, legionella): complete loss of culturability takes about 60 min
    at 60 C (Cervero-Arago et al. 2019) and the hold starts from a tank that sat cold for two days,
    so the hour at 65 C was mostly reheating. The weekend cycle already uses a two-hour window; the
    shock after a pause must too. Read from the LIVE automation. Returns a list of problems.
    """
    hw = _load_autos().get(HOT_WATER_ID)
    if hw is None:
        return ["hot water automation %s not found" % HOT_WATER_ID]
    steps = list(_walk(hw.get("actions") or hw.get("action") or []))
    hot = [i for i, a in enumerate(steps) if a.get("action") == "water_heater.set_temperature"
           and float((a.get("data") or {}).get("temperature", 0)) >= 60]
    if len(hot) != 1:
        return ["expected one hot (>= 60 C) set_temperature step, found %d" % len(hot)]
    if any("delay" in a or "wait_template" in a or "wait_for_trigger" in a for a in steps[hot[0] + 1:]):
        return ["the hot hold waits inside the run: a restart during it leaves the tank at 65 C "
                "(2026-11-26); stamp its end in %s instead" % HOT_UNTIL]
    # The release must run at the stamp, at start and on a 15-minute fallback (review round 3, F4):
    # any one missing and a restart or a missed stamp leaves the tank at 65 C again.
    trig = hw.get("triggers") or hw.get("trigger") or []
    if not any(t.get("trigger") == "homeassistant" and t.get("event") == "start" for t in trig):
        return ["no start trigger: a hold that ended while HA was down is not released at start"]
    if not any(t.get("trigger") == "time_pattern" and str(t.get("minutes")) in ("/15", "/5", "/10") for t in trig):
        return ["no 15-minute fallback trigger for the hot-water release"]
    if not any(t.get("trigger") == "time" and HOT_UNTIL in str(t.get("at")) for t in trig):
        return ["no trigger at %s: the hold is released only by the fallback" % HOT_UNTIL]
    flag = [i for i, a in enumerate(steps) if a.get("action") == "input_boolean.turn_on" and HOT_HOLD in str(a.get("target"))]
    if not flag or flag[0] > hot[0]:
        return ["%s must be turned on before the 65 C command, or a failed call leaves no hold to release" % HOT_HOLD]
    stamps = [a for a in steps if a.get("action") == "input_datetime.set_datetime"
              and HOT_UNTIL in str(a.get("target"))]
    if len(stamps) != 1:
        return ["the hot step must stamp the end of its hold in %s" % HOT_UNTIL]
    import re
    m = re.search(r"now\(\)\.timestamp\(\)\s*\+\s*(\d+)", str((stamps[0].get("data") or {}).get("timestamp", "")))
    if not m or int(m.group(1)) < 7200:
        return ["the tank is held hot for %s s after a long pause; disinfection needs 2 h "
                "(reheat plus an hour at >= 60 C)" % (m.group(1) if m else "an unreadable number of")]
    return []


def _load_autos():
    import io
    import yaml
    with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
        return {str(a.get("id")): a for a in yaml.safe_load(fh)}


def _sequences(node):
    """Every action list (an automation's actions, a then/else/sequence/default) in the tree."""
    if isinstance(node, list):
        if any(isinstance(x, dict) and "action" in x for x in node):
            yield node
        for x in node:
            yield from _sequences(x)
    elif isinstance(node, dict):
        for v in node.values():
            if isinstance(v, (list, dict)):
                yield from _sequences(v)


def _is_push(a):
    return isinstance(a, dict) and str(a.get("action", "")).startswith("notify.mobile_app_")


BOTH_PHONES = "notify_both_phones"


def both_phones(scripts=None, autos=None):
    """A message for both phones goes through script.notify_both_phones (2026-12-25).

    Seven automations each held the same push twice, 19 pairs: changing a phone meant 19 edits, and
    one missed is one parent not told the alarm went off. Checked: no action list pushes the same
    data to two phones itself; the script sends its one payload to two different phones, in
    parallel and each with continue_on_error, so one dead phone cannot cost the other its message;
    it runs in parallel mode, at least 10 at once, so automations firing together each get their
    message out. Every call passes a message and only fields the script reads: HA ignores a
    misspelt one silently.
    """
    if scripts is None:
        scripts = harness.live_scripts()
    if autos is None:
        autos = _load_autos()
    script = scripts.get(BOTH_PHONES)
    if not script:
        return ["script.%s does not exist" % BOTH_PHONES]
    out = []
    if script.get("mode") != "parallel":
        out.append("the script's mode is %s: a second message at once is dropped" % script.get("mode"))
    elif int(script.get("max", 10)) < 10:
        out.append("the script runs at most %s at once: more are dropped" % script["max"])
    legs = [s["parallel"] for s in script.get("sequence") or [] if isinstance(s, dict) and "parallel" in s]
    legs = legs[0] if len(legs) == 1 else []
    if len(legs) < 2 or not all(_is_push(p) for p in legs) or len({p["action"] for p in legs}) != len(legs):
        out.append("the script does not push to two or more different phones in parallel")
    for p in legs:
        if p.get("continue_on_error") is not True:
            out.append("%s: an error on this phone is not contained" % p.get("action"))
        if p.get("data") != "{{ payload }}":
            out.append("%s does not get the script's payload" % p.get("action"))
    fields = set(script.get("fields") or {})
    for aid, auto in autos.items():
        name = auto.get("alias") or aid
        for seq in _sequences(auto.get("actions") or auto.get("action") or []):
            sent = {}
            for a in seq:
                if _is_push(a):
                    sent.setdefault(json.dumps(a.get("data"), sort_keys=True, default=str), set()).add(a["action"])
                if isinstance(a, dict) and a.get("action") == "script." + BOTH_PHONES:
                    data = a.get("data") or {}
                    if "message" not in data:
                        out.append("%s: a call to the script has no message" % name)
                    if set(data) - fields:
                        out.append("%s: the script does not read %s" % (name, sorted(set(data) - fields)))
            for phones in sent.values():
                if len(phones) > 1:
                    out.append("%s pushes one message to %d phones itself" % (name, len(phones)))
    return out


def both_phones_selftest():
    def leg(x):
        return {"action": "notify.mobile_app_" + x, "data": "{{ payload }}", "continue_on_error": True}

    def good():
        script = {"mode": "parallel", "fields": {"title": {}, "message": {}, "data": {}},
                  "sequence": [{"variables": {"payload": "x"}}, {"parallel": [leg("a"), leg("b")]}]}
        call = {"action": "script." + BOTH_PHONES, "data": {"title": "T", "message": "M"}}
        return {BOTH_PHONES: script}, {"1": {"alias": "X", "actions": [{"if": [], "then": [call]}]}}

    out = ["flags the intended shape: %s" % w for w in both_phones(*good())]

    def mutant(why, f):
        s, a = good()
        f(s, a)
        if not both_phones(s, a):
            out.append("passes: " + why)

    def legs(s):
        return s[BOTH_PHONES]["sequence"][1]["parallel"]

    def then(a):
        return a["1"]["actions"][0]["then"]
    push = {"action": "notify.mobile_app_a", "data": {"message": "M"}}
    mutant("no script", lambda s, a: s.clear())
    mutant("single mode", lambda s, a: s[BOTH_PHONES].update(mode="single"))
    mutant("a low cap", lambda s, a: s[BOTH_PHONES].update(max=2))
    mutant("one phone", lambda s, a: legs(s).pop())
    mutant("the same phone twice", lambda s, a: legs(s)[1].update(action="notify.mobile_app_a"))
    mutant("one after the other", lambda s, a: s[BOTH_PHONES].update(sequence=[leg("a"), leg("b")]))
    mutant("an error that stops", lambda s, a: legs(s)[1].pop("continue_on_error"))
    mutant("another payload", lambda s, a: legs(s)[1].update(data={"message": "M"}))
    mutant("a call without a message", lambda s, a: then(a)[0]["data"].pop("message"))
    mutant("a misspelt field", lambda s, a: then(a)[0]["data"].update(titel="T"))
    mutant("a pair in an automation", lambda s, a: then(a).extend([push, dict(push, action="notify.mobile_app_b")]))
    mutant("a pair in a parallel step", lambda s, a: then(a).append(
        {"parallel": [push, dict(push, action="notify.mobile_app_b")]}))
    s, a = good()
    then(a).extend([push, {"action": "notify.mobile_app_b", "data": {"message": "another"}}])
    if both_phones(s, a):
        out.append("flags two different messages")
    return out


def hot_water_shock_warns(hw=None):
    """The 65 C hold after a long pause must push a scald warning (PR #155 review, 2026-12-14).

    The house has no thermostatic mixer: every tap delivers tank temperature, and the hold starts
    as the family comes home. The push must sit in the SAME action list as the 65 C command, after
    it (re-review F2: anywhere later in the tree let a push in another branch pass), and must state
    the end time from the hold stamp, not from now() (re-review F4: one source of truth).
    """
    if hw is None:
        hw = _load_autos().get(HOT_WATER_ID)
        if hw is None:
            return ["hot water automation %s not found" % HOT_WATER_ID]
    for seq in _sequences(hw.get("actions") or hw.get("action") or []):
        hot = [i for i, a in enumerate(seq) if isinstance(a, dict)
               and a.get("action") == "water_heater.set_temperature"
               and float((a.get("data") or {}).get("temperature", 0)) >= 60]
        if not hot:
            continue
        pushes = [a for a in seq[hot[0] + 1:] if _is_push(a)]
        if not pushes:
            return ["the 65 C hold after a long pause sends no push in its own branch: "
                    "no mixer, so taps run at 65 C unannounced"]
        if HOT_UNTIL not in json.dumps(pushes[0].get("data") or {}):
            return ["the 65 C hold's push does not read its end time from %s" % HOT_UNTIL]
        return []
    return ["no hot (>= 60 C) step found"]


FLUSH_ID = "hot_water_flush_reminder"
FLUSH_DAYS = {"wed", "sun"}
FLUSH_ARMS = {"18:30:00": "warn", "20:45:00": "flush"}  # scald warning at the start; flush near the end


def flush_reminder(auto=None):
    """Wed + Sun 65 C cycle (18:30-21:00, Tado): a warning at its start and the flush near its end.

    PR #155 review: a push only at 20:45 came after the showers and the 20:20 bath had already
    run on 65 C water. Checked: the two times and their trigger ids, the days, the off-guard, and
    that each id has exactly one choose arm holding exactly one push (re-review F1), with tags that
    differ so the flush push does not replace the scald warning on the phone (re-review M1).
    """
    if auto is None:
        auto = _load_autos().get(FLUSH_ID)
        if auto is None:
            return ["flush reminder %s not found" % FLUSH_ID]
    out = []
    trig = auto.get("triggers") or auto.get("trigger") or []
    got = {str(t.get("at")): t.get("id") for t in trig if t.get("trigger") == "time"}
    if got != FLUSH_ARMS:
        out.append("flush reminder triggers are %s, expected %s" % (got, FLUSH_ARMS))
    days = set()
    for c in _walk(auto.get("conditions") or auto.get("condition") or []):
        if c.get("condition") == "time" and c.get("weekday"):
            days |= set(c["weekday"] if isinstance(c["weekday"], list) else [c["weekday"]])
    if days != FLUSH_DAYS:
        out.append("flush reminder runs on %s, expected %s" % (sorted(days), sorted(FLUSH_DAYS)))
    guard = any(c.get("condition") == "not" and any(
        x.get("condition") == "state" and x.get("entity_id") == "water_heater.hot_water_hot_water"
        and x.get("state") == "off" for x in c.get("conditions") or [])
        for c in auto.get("conditions") or [])
    if not guard:
        out.append("flush reminder is not skipped while the hot water is off")
    arms = {}
    for act in auto.get("actions") or []:
        for arm in act.get("choose") or []:
            ids = [c.get("id") for c in arm.get("conditions") or [] if c.get("condition") == "trigger"]
            pushes = [a for a in arm.get("sequence") or [] if _is_push(a)]
            for i in ids:
                arms.setdefault(i, []).append(pushes)
    tags = []
    for i in FLUSH_ARMS.values():
        if len(arms.get(i, [])) != 1 or len(arms[i][0]) != 1:
            out.append("trigger %s needs exactly one choose arm with exactly one push" % i)
        else:
            tags.append(((arms[i][0][0].get("data") or {}).get("data") or {}).get("tag"))
    if len(tags) == 2 and tags[0] == tags[1]:
        out.append("both pushes share the tag %s: the flush replaces the scald warning" % tags[0])
    return out


def flush_reminder_selftest():
    def push(tag):
        return {"action": "notify.mobile_app_x", "data": {"data": {"tag": tag}}}
    good = {"triggers": [{"trigger": "time", "at": "18:30:00", "id": "warn"},
                         {"trigger": "time", "at": "20:45:00", "id": "flush"}],
            "conditions": [{"condition": "time", "weekday": ["wed", "sun"]},
                           {"condition": "not", "conditions": [{"condition": "state",
                            "entity_id": "water_heater.hot_water_hot_water", "state": "off"}]}],
            "actions": [{"choose": [
                {"conditions": [{"condition": "trigger", "id": "warn"}], "sequence": [push("a")]},
                {"conditions": [{"condition": "trigger", "id": "flush"}], "sequence": [push("b")]}]}]}
    out = []
    if flush_reminder(good):
        out.append("a correct reminder fails: %s" % flush_reminder(good))

    def mutant(why, f):
        bad = json.loads(json.dumps(good))
        f(bad)
        if not flush_reminder(bad):
            out.append("passes: " + why)
    mutant("no 18:30 warning", lambda b: b["triggers"].pop(0))
    mutant("the old Saturday", lambda b: b["conditions"][0].update(weekday=["sat", "sun"]))
    mutant("an arm with no trigger condition", lambda b: b["actions"][0]["choose"][0].pop("conditions"))
    mutant("swapped trigger ids", lambda b: b["triggers"][0].update(id="flush"))
    mutant("two pushes in one arm", lambda b: b["actions"][0]["choose"][1]["sequence"].append(push("c")))
    mutant("one shared tag", lambda b: b["actions"][0]["choose"][1]["sequence"][0]["data"]["data"].update(tag="a"))
    mutant("no off-guard", lambda b: b["conditions"].pop(1))
    mutant("an off-guard on another state", lambda b: b["conditions"][1]["conditions"][0].update(state="heat"))

    hot = {"action": "water_heater.set_temperature", "data": {"temperature": 65}}
    warn = {"action": "notify.mobile_app_x", "data": {"message": "until " + HOT_UNTIL}}
    if not hot_water_shock_warns({"actions": [hot]}):
        out.append("passes: a silent 65 C shock")
    if hot_water_shock_warns({"actions": [hot, warn]}):
        out.append("a shock with its push fails")
    if not hot_water_shock_warns({"actions": [{"if": [], "then": [hot], "else": [warn]}]}):
        out.append("passes: the push in the other branch")
    if not hot_water_shock_warns({"actions": [hot, {"action": "notify.mobile_app_x",
                                                    "data": {"message": "until now()"}}]}):
        out.append("passes: an end time not read from the stamp")
    return out


TRIM_KEYS = ("room", "conn", "demand", "trim_day", "trim_night", "trim_steps")


def radiator_trim(zones=None, rooms=None, exists=None):
    """v6.12: a trimmed zone names all of its trim inputs, each exists, none is shared, and the
    configuration check reads the same trims for the AC room of the same name.

    A zone with a room sensor but no trim helper would render the trim from `unknown` (0) and never
    step; two zones sharing a trim would make one learn the other's error; an AC room reading a
    different trim from its zone would re-raise the valve-above-target warning on every trim.

    The untrimmed-zone check only sees AC rooms listed in the configuration check's `rooms`: a new
    AC room must be added there too, or its zone can go untrimmed unnoticed (review 2026-12-13).
    """
    if zones is None:
        import yaml
        autos = yaml.safe_load(io.open(harness.AUTOMATIONS, encoding="utf-8"))
        by_id = {str(a.get("id")): a for a in autos}
        zones = by_id[RADIATORS_ID]["actions"][0]["variables"]["zones"]
        rooms = by_id[harness.AUTOMATION_ID]["actions"][0]["variables"]["rooms"]
    out = []
    trimmed = [z for z in zones if any(z.get(k) for k in TRIM_KEYS)]
    for z in trimmed:
        for k in TRIM_KEYS:
            if not z.get(k):
                out.append("radiator zone %s: trimmed but has no %s" % (z.get("name"), k))
        if z.get("trim_day") and z.get("trim_day") == z.get("trim_night"):
            out.append("radiator zone %s: day and night share one trim" % z.get("name"))
    for k in ("demand", "trim_day", "trim_night", "trim_steps"):
        vals = [z.get(k) for z in trimmed if z.get(k)]
        out += ["%s %s is used by more than one zone" % (k, v) for v in sorted({v for v in vals if vals.count(v) > 1})]
    ids = sorted({z.get(k) for z in trimmed for k in TRIM_KEYS if z.get(k)})
    if exists is None:
        exists = {eid for eid, res in probe(ids) if res == "ok"}
    out += ["%s does not exist" % e for e in ids if e not in exists]
    zone_names = {z.get("name") for z in zones}
    for r in rooms or []:
        if r.get("name") in zone_names and r.get("name") not in {z.get("name") for z in trimmed}:
            out.append("radiator zone %s has an AC room (a resolved room sensor) but is not trimmed" % r.get("name"))
    by_name = {z.get("name"): z for z in trimmed}
    for r in rooms or []:
        z = by_name.get(r.get("name"))
        for k in ("trim_day", "trim_night", "trim_steps"):
            if (z or {}).get(k) != r.get(k) and (z or r.get(k)):
                out.append("AC room %s reads %s %r but its zone uses %r" % (r.get("name"), k, r.get(k), (z or {}).get(k)))
    return out


def radiator_trim_selftest():
    """Must catch a missing key, a shared trim, a missing entity and an AC room out of step."""
    z = {"name": "R", "room": "sensor.r", "conn": "binary_sensor.c", "demand": "sensor.h", "trim_day": "input_number.d",
         "trim_night": "input_number.n", "trim_steps": "input_text.s"}
    room = {"name": "R", "trim_day": "input_number.d", "trim_night": "input_number.n", "trim_steps": "input_text.s"}
    ok = set(z.values()) - {"R"}
    out = []
    if radiator_trim([z], [room], ok):
        out.append("flags a clean zone")
    if not radiator_trim([dict(z, conn="")], [room], ok):
        out.append("does not catch a trimmed zone without its connectivity")
    if not radiator_trim([dict(z, demand="")], [room], ok):
        out.append("does not catch a trimmed zone without its valve demand (v6.13)")
    if not radiator_trim([z, dict(z, name="Q")], [room], ok):
        out.append("does not catch two zones sharing a trim")
    if not radiator_trim([dict(z, trim_night="input_number.d")], [dict(room, trim_night="input_number.d")], ok):
        out.append("does not catch day and night sharing a trim")
    if not radiator_trim([z], [room], ok - {"sensor.r"}):
        out.append("does not catch a room sensor that does not exist")
    if not radiator_trim([z], [dict(room, trim_day="input_number.x")], ok):
        out.append("does not catch an AC room reading another trim")
    if not radiator_trim([z], [{"name": "R"}], ok):
        out.append("does not catch an AC room that reads no trim for a trimmed zone")
    if not radiator_trim([{"name": "R", "zone": "climate.r"}], [{"name": "R"}], ok):
        out.append("does not catch an AC room's zone left untrimmed")
    return out


def trim_log_before_step(rads=None):
    """v6.12 review (2026-12-13, companion finding 1): the step log is written BEFORE the trim.

    The two writes are separate actions. Log first, a partial run over-counts: one step refused
    later, never an extra one. Trim first, it under-counts the daily ceiling - the very signal the
    ceiling exists to raise. Returns a list of problems.
    """
    if rads is None:
        import yaml
        with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
            rads = {str(a.get("id")): a for a in yaml.safe_load(fh)}.get(RADIATORS_ID)
    if rads is None:
        return ["radiators %s not found" % RADIATORS_ID]
    out, found = [], 0
    for branch in _walk(rads.get("actions") or []):
        seq = branch.get("then")
        if not isinstance(seq, list):
            continue
        kinds = [("log" if "r.trim_steps" in str(a.get("target")) else
                  "trim" if "r.trim_day" in str(a.get("target")) or "r.trim_night" in str(a.get("target")) else None)
                 for a in seq if isinstance(a, dict)]
        if "trim" in kinds or "log" in kinds:
            found += 1
            if "log" not in kinds or "trim" not in kinds:
                out.append("a branch writes the trim or its log but not both")
            elif kinds.index("log") > kinds.index("trim"):
                out.append("the trim is written before its step log: a partial run under-counts the daily ceiling")
    if found != 1:
        out.append("the trim and its log must be written in exactly one branch (found %d)" % found)
    return out


def trim_log_before_step_selftest():
    log = {"action": "input_text.set_value", "target": {"entity_id": "{{ r.trim_steps }}"}}
    trim = {"action": "input_number.set_value", "target": {"entity_id": "{{ r.trim_night if night else r.trim_day }}"}}
    out = []
    if trim_log_before_step({"actions": [{"if": [], "then": [log, trim]}]}):
        out.append("flags the log written first")
    if not trim_log_before_step({"actions": [{"if": [], "then": [trim, log]}]}):
        out.append("does not catch the trim written first")
    if not trim_log_before_step({"actions": [{"if": [], "then": [trim]}]}):
        out.append("does not catch a trim with no log")
    return out


TRIM_RESET_ID = "1797100000001"


def trim_reset_covers(zones=None, auto=None):
    """v6.14: a person's change to ANY trim helper restarts that zone's daily step count.

    Automation 1797100000001 triggers on the trim helpers and derives the step log from the helper's
    id (input_number.climate_rad_trim_{day,night}_<room> -> input_text.climate_rad_trim_steps_<room>).
    A trimmed zone missing from its triggers keeps a stale ceiling after a hand reset (the 13.12 false
    alert); a zone whose log does not follow the naming gets the wrong log cleared. Returns problems.
    """
    if zones is None:
        import yaml
        autos = yaml.safe_load(io.open(harness.AUTOMATIONS, encoding="utf-8"))
        by_id = {str(a.get("id")): a for a in autos}
        zones = by_id[RADIATORS_ID]["actions"][0]["variables"]["zones"]
        auto = by_id.get(TRIM_RESET_ID)
    if auto is None:
        return ["trim reset automation %s not found" % TRIM_RESET_ID]
    trig = set()
    out = []
    for t in auto.get("triggers") or []:
        e = t.get("entity_id")
        trig |= set([e] if isinstance(e, str) else e or [])
        # The restore after a restart must not fire it (review 2026-12-13 C2): the trigger is the
        # first guard, the expression's is_number the second.
        for k in ("not_from", "not_to"):
            if not {"unknown", "unavailable"} <= set(t.get(k) or []):
                out.append("the trim reset trigger's %s does not exclude unknown and unavailable" % k)
    want = set()
    for z in zones:
        if not z.get("trim_steps"):
            continue
        if not z["trim_steps"].startswith("input_text.climate_rad_trim_steps_"):
            out.append("zone %s: step log %r does not follow input_text.climate_rad_trim_steps_<room>"
                       % (z.get("name"), z["trim_steps"]))
            continue
        room = z["trim_steps"][len("input_text.climate_rad_trim_steps_"):]
        for k, pre in (("trim_day", "input_number.climate_rad_trim_day_"), ("trim_night", "input_number.climate_rad_trim_night_")):
            want.add(z.get(k))
            if z.get(k) != pre + room:
                out.append("zone %s: %s %r does not name the same room as its log %r" % (z.get("name"), k, z.get(k), z["trim_steps"]))
    out += ["zone trim %s does not trigger the trim reset" % e for e in sorted(want - trig)]
    out += ["the trim reset triggers on %s, which no trimmed zone uses" % e for e in sorted(trig - want)]
    return out


def trim_reset_covers_selftest():
    z = {"name": "R", "trim_day": "input_number.climate_rad_trim_day_r",
         "trim_night": "input_number.climate_rad_trim_night_r", "trim_steps": "input_text.climate_rad_trim_steps_r"}
    g = {"not_from": ["unknown", "unavailable"], "not_to": ["unknown", "unavailable"]}
    a = {"triggers": [dict(g, entity_id=[z["trim_day"], z["trim_night"]])]}
    out = []
    if trim_reset_covers([z], a):
        out.append("flags a covered zone")
    if not trim_reset_covers([z], {"triggers": [{"entity_id": [z["trim_day"], z["trim_night"]]}]}):
        out.append("does not catch a trigger that fires on a restore")
    if not trim_reset_covers([dict(z, trim_steps="input_text.r")], a):
        out.append("does not catch a log outside the naming")
    if not trim_reset_covers([z], {"triggers": [dict(g, entity_id=[z["trim_day"]])]}):
        out.append("does not catch a night trim missing from the triggers")
    if not trim_reset_covers([dict(z, trim_steps="input_text.climate_rad_trim_steps_q")], a):
        out.append("does not catch a log named after another room")
    if not trim_reset_covers([z], None):
        out.append("does not catch a missing automation")
    return out


def radiator_hold_is_a_persons():
    """Only a hand on the valve writes the radiator hold helper.

    2026-12-12 (operator, "TRV 21.0 C vs night target 20.0 C"): HA's own command also wrote a 30-min
    settle into r.hold, and that hold blocked HA's next command - the 21:00 night edge. Settle is now
    derived from the command helper (`settling`); r.hold is written once, by the `touched` branch.
    Returns a list of problems.
    """
    import io
    import yaml
    with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
        rads = {str(a.get("id")): a for a in yaml.safe_load(fh)}.get(RADIATORS_ID)
    if rads is None:
        return ["radiators %s not found" % RADIATORS_ID]
    out = []
    every = [a for a in _walk(rads.get("actions") or []) if a.get("action") == "input_datetime.set_datetime"
             and "r.hold" in str(a.get("target"))]
    if len(every) != 1:
        out.append("the hold helper must be written in exactly one place, the touched branch (found %d)"
                   % len(every))
    for branch in _walk(rads.get("actions") or []):
        cond = str(branch.get("if"))
        if "then" not in branch or ("{{ touched }}" not in cond and "{{ rad_send }}" not in cond):
            continue
        writes = [a for a in _walk(branch["then"]) if a.get("action") == "input_datetime.set_datetime"
                  and "r.hold" in str(a.get("target"))]
        if "{{ rad_send }}" in cond and writes:
            out.append("HA's own command writes the hold helper: it blocks HA's next command (night edge)")
        if "{{ touched }}" in cond and len(writes) != 1:
            out.append("a hand on the valve must start the hold (found %d writes)" % len(writes))
    return out


DESK_LAMPS_ID = "1796126913697"
MA_CATEGORIES = ("overhead_lights", "task_lights", "accent_lights", "sleep_lights")
# Lights that switch themselves (own motion sensor): HA must not switch them, so they are excluded
# from Magic Areas entirely, or the all-lights group would switch them off on room clear.
SELF_SWITCHED = ("light.h2800",)


def desk_lamps_outside_ma_groups(entries_path=None, automations_path=None):
    """A desk lamp switched by its desk zone must be in no Magic Areas category group.

    2026-12-01: the office desk lamp was put in the office's task group with no states, which looked
    like a no-op. It is not. When an occupied area turns bright, Magic Areas 4.4.2 switches every
    category group off first (state_change_secondary), before it checks the group's states. The
    lamp's own light can make the office read bright, so the lamp would go off under the person at
    the desk. The all-lights group (off on clear) is fine. A self-switched light (SELF_SWITCHED)
    must be in its area's exclude_entities. Read from the LIVE automation and config entries.
    Returns a list of problems.
    """
    import io
    import json
    import yaml
    try:
        with io.open(automations_path or harness.AUTOMATIONS, encoding="utf-8") as fh:
            autos = {str(a.get("id")): a for a in (yaml.safe_load(fh) or [])}
        with io.open(entries_path or harness.ENTRIES, encoding="utf-8") as fh:
            entries = json.load(fh)["data"]["entries"]
    except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
        return ["cannot read the live automations or config entries: %s" % exc]
    desk = autos.get(DESK_LAMPS_ID)
    if desk is None:
        return ["desk lamp automation %s not found" % DESK_LAMPS_ID]
    lamps = set(((desk.get("variables") or {}).get("desks") or {}).values())
    if not lamps:
        return ["the desk lamp automation names no lamps in its desks map"]
    problems = []
    excluded = set()
    for e in entries:
        if e.get("domain") != "magic_areas":
            continue
        opts = e.get("options") or {}
        if "light_groups" in opts:
            problems.append("Magic Areas entry %s keeps light_groups outside 'features': the shape "
                            "this check reads changed, so it would pass without looking" % e.get("entry_id"))
        excluded |= set(opts.get("exclude_entities") or [])
        groups = (opts.get("features") or {}).get("light_groups") or {}
        for light in sorted(set(SELF_SWITCHED) & set(sum((groups.get(c) or [] for c in MA_CATEGORIES), []))):
            problems.append("%s switches itself but is in a Magic Areas light group of entry %s"
                            % (light, e.get("entry_id")))
        for cat in MA_CATEGORIES:
            for lamp in sorted(lamps & set(groups.get(cat) or [])):
                problems.append("%s is in Magic Areas %s of area entry %s: an occupied area "
                                "turning bright would switch it off under the person at the desk"
                                % (lamp, cat, e.get("entry_id")))
    for light in SELF_SWITCHED:
        if light not in excluded:
            problems.append("%s switches itself (own motion sensor) but no Magic Areas area excludes "
                            "it: room clear would switch it off" % light)
    return problems



def hot_water_override_ends(autos=None):
    """A tank set by hand must go back to its schedule by itself (2026-12-30: 55 C held for 31 h).

    cases.py decides WHEN; this checks the decision is reached and acted on: a branch of the hot water
    automation, on its 15-minute tick only (nothing changes state when a hold runs out, and the other
    triggers fire often enough to eat Tado's ~100 calls a day). It must live in THAT automation, whose
    runs queue: a second automation writing the tank could cancel the 65 C hold (review 2027-01-01).
    Reads the LIVE automations unless given them. Returns a list of problems.
    """
    autos = _load_autos() if autos is None else autos
    hw = autos.get(HOT_WATER_ID)
    if hw is None:
        return ["hot water automation %s not found" % HOT_WATER_ID]
    problems = ["%s also commands the tank: one writer only" % a.get("alias", aid)
                for aid, a in sorted(autos.items()) if aid != HOT_WATER_ID
                and any(str(x.get("action", "")).startswith("water_heater.")
                        for x in _walk(a.get("actions") or a.get("action") or []))]
    if hw.get("mode") != "queued":
        problems.append("the hot water automation is not queued: its branches can overlap")
    ids = {t.get("id") for t in _as_list(hw.get("triggers")) if t.get("trigger") == "time_pattern"
           and str(t.get("minutes")) == "/15"}
    squash = lambda v: "".join(str(v).split())
    for step in _as_list(hw.get("actions")):
        for br in _as_list(step.get("choose") or []):
            conds = [c for c in _as_list(br.get("conditions")) if c.get("enabled", True) is True]
            if not any(squash(c.get("value_template")) == "{{override_over}}" for c in conds):
                continue
            if not any(c.get("condition") == "trigger" and c.get("id") is not None
                       and set(_as_list(c["id"])) <= ids for c in conds):
                problems.append("the by-hand branch is not limited to the 15-minute tick")
            if not any(a.get("action") == "water_heater.set_operation_mode"
                       and squash((a.get("data") or {}).get("operation_mode")) == "{{back_to}}"
                       for a in _as_list(br.get("sequence"))):
                problems.append("the by-hand branch does not return the tank to back_to")
            return problems
    return problems + ["no branch ends a tank set by hand"]


def hot_water_override_ends_selftest():
    gate = {"condition": "template", "value_template": "{{ override_over }}"}
    tick = {"condition": "trigger", "id": "tick"}
    cmd = {"action": "water_heater.set_operation_mode", "data": {"operation_mode": "{{ back_to }}"}}

    def run(conds=(gate, tick), seq=(cmd,), mode="queued", tid="tick", extra=None):
        hw = {"mode": mode, "triggers": [{"trigger": "time_pattern", "minutes": "/15", "id": tid}],
              "actions": [{"choose": [{"conditions": list(conds), "sequence": list(seq)}]}]}
        return hot_water_override_ends(dict({HOT_WATER_ID: hw}, **(extra or {})))

    wrong = ["a working automation is reported"] if run() else []
    for name, kw in (("no tick", dict(conds=[gate])), ("no gate", dict(conds=[tick])),
                     ("a disabled gate", dict(conds=[dict(gate, enabled=False), tick])),
                     ("a tick id no trigger has", dict(tid="other")), ("no command", dict(seq=[])),
                     ("a fixed mode", dict(seq=[dict(cmd, data={"operation_mode": "heat"})])),
                     ("overlapping runs", dict(mode="parallel")),
                     ("a second writer", dict(extra={"2": {"alias": "b", "actions": [cmd]}}))):
        if not run(**kw):
            wrong.append("%s passes" % name)
    return wrong


# Automations that switch a light by presence beside Magic Areas, and the room switch each must obey.
LIGHT_CONTROL_GATED = {"1791800129188": "switch.magic_areas_light_groups_kitchen_light_control"}


def presence_autos_obey_light_control(autos=None, expect=None):
    """A presence automation beside Magic Areas does nothing while its room's light control is off.

    2026-12-31: the operator turned Kitchen Light Control off to keep the lights as set. The counter
    automation did not read that switch and switched the workarea off twice. The condition must be
    top-level, so it stops both on and off, and require `on`, so an unavailable switch stops it too.
    Reads the LIVE automations. Returns a list of problems.
    """
    expect = LIGHT_CONTROL_GATED if expect is None else expect
    if autos is None:
        try:
            autos = _load_autos()
        except Exception as exc:
            return ["cannot read the live automations: %s" % exc]
    problems = []
    for aid, switch in sorted(expect.items()):
        auto = autos.get(aid)
        if auto is None:
            problems.append("automation %s not found" % aid)
            continue
        conds = _as_list(auto.get("conditions") or auto.get("condition") or [])
        if not any(isinstance(c, dict) and c.get("condition") == "state" and c.get("enabled", True) is True
                   and _as_list(c.get("entity_id")) == [switch] and _as_list(c.get("state")) == ["on"]
                   and "attribute" not in c for c in conds):
            problems.append("%s ignores %s: it would switch the light while the room's light control "
                            "is off" % (auto.get("alias", aid), switch))
    return problems


def presence_autos_obey_light_control_selftest():
    gate = {"condition": "state", "entity_id": "switch.x", "state": "on"}
    run = lambda conds: presence_autos_obey_light_control(
        {"1": {"alias": "a", "conditions": conds}}, {"1": "switch.x"})
    wrong = []
    if run([gate]):
        wrong.append("a gated automation is reported")
    for name, conds in (("no condition", []), ("the wrong state", [dict(gate, state="off")]),
                        ("another switch", [dict(gate, entity_id="switch.y")]),
                        ("a disabled condition", [dict(gate, enabled=False)])):
        if not run(conds):
            wrong.append("%s passes" % name)
    nested = {"alias": "a", "conditions": [], "actions": [{"choose": [{"conditions": [gate], "sequence": []}]}]}
    if not presence_autos_obey_light_control({"1": nested}, {"1": "switch.x"}):
        wrong.append("a condition inside one branch passes")
    if not presence_autos_obey_light_control({}, {"1": "switch.x"}):
        wrong.append("a missing automation passes")
    return wrong


# Lights presence must switch on, with the Magic Areas states they must light in. Source:
# docs/presence-lighting.md, the area table and "The FP2 replaced; Office Main had stopped switching
# on". Groups with no states are deliberate elsewhere (see that section), so this is a list, not a rule.
PRESENCE_LIT = {"light.office_main": ("occupied", "extended")}


def ma_groups_have_states(entries=None, expect=None):
    """Each light in PRESENCE_LIT sits in a Magic Areas category group that lights in its states.

    2026-12-16: the office's overhead group held Office Main with `overhead_lights_states: []` from
    at least 2026-11-30, against docs/presence-lighting.md (occupied + extended). Magic Areas then only ever switched the
    light off with the area, and nothing reported it. States are pooled per LIGHT across the
    categories it sits in: Magic Areas switches the light on if any of its groups lights in the
    current state. Reads the LIVE config entries on purpose, like every check in this file: the
    live instance is authoritative and automations/magic-areas.json is only its export (AGENTS.md).
    Returns a list of problems.
    """
    import io
    import json
    expect = PRESENCE_LIT if expect is None else expect
    if entries is None:
        try:
            with io.open(harness.ENTRIES, encoding="utf-8") as fh:
                entries = json.load(fh)["data"]["entries"]
        except (OSError, ValueError, KeyError) as exc:
            return ["cannot read the live config entries: %s" % exc]
    found = {}
    for e in entries:
        if e.get("domain") != "magic_areas":
            continue
        groups = ((e.get("options") or {}).get("features") or {}).get("light_groups") or {}
        for cat in MA_CATEGORIES:
            for light in groups.get(cat) or []:
                found.setdefault(light, set()).update(groups.get(cat + "_states") or [])
    problems = []
    for light, states in sorted(expect.items()):
        if light not in found:
            problems.append("%s is in no Magic Areas light group" % light)
        elif not found[light]:
            problems.append("%s is in a Magic Areas group with NO states, so presence never "
                            "switches it on; PRESENCE_LIT says %s" % (light, list(states)))
        elif not set(states) <= found[light]:
            problems.append("%s lights only in %s, PRESENCE_LIT says %s"
                            % (light, sorted(found[light]), list(states)))
    return problems


# Magic Areas runs with local patches (docs/presence-lighting.md, "Magic Areas: local patches and
# upstream status").
MA_DIR = os.environ.get("HA_MAGIC_AREAS", os.path.join(
    os.path.dirname(harness.AUTOMATIONS), "custom_components", "magic_areas"))


def _ma_func(src, name):
    """The source of method `name`, up to the next def at an indent of 4 or less (the next method or
    function), or None."""
    m = re.search(r"^( *)def %s\(.*?(?=^ {0,4}def |\Z)" % re.escape(name), src, re.M | re.S)
    return m.group(0) if m else None


def ma_local_patches(light_src=None, presence_src=None):
    """Both Magic Areas local patches are in the running code.

    #635 (2026-10-14, listener leak): each area-state dispatcher subscription in light.py and
    binary_sensor/presence.py is wrapped in self.async_on_remove(...), or every reload leaves the
    old light groups acting on their old configuration.
    #659 (2026-12-16, Away latch): when light control is off, area_state_changed still calls
    reset_control() on CLEAR before returning, or a manual override set while control was off
    outlives the room emptying. Upstream's light-group rework resets unconditionally
    (_manual_mode_reset before any control check), which also passes.
    Returns a list of problems.
    """
    if light_src is None:
        with io.open(os.path.join(MA_DIR, "light.py"), encoding="utf-8") as fh:
            light_src = fh.read()
    if presence_src is None:
        with io.open(os.path.join(MA_DIR, "binary_sensor", "presence.py"), encoding="utf-8") as fh:
            presence_src = fh.read()
    out = []
    for name, src in (("light.py", light_src), ("binary_sensor/presence.py", presence_src)):
        subs = [prev for prev, sig in re.findall(
                    r"(\S+)\s*async_dispatcher_connect\(\s*[^,]+,\s*([^,]+),", src)
                if "AREA_STATE_CHANGED" in sig]
        if not subs:
            out.append("%s subscribes to no area-state dispatcher: the code changed, re-check #635" % name)
        elif any(prev != "self.async_on_remove(" for prev in subs):
            out.append("%s has a dispatcher subscription outside async_on_remove: the #635 listener "
                       "leak is back" % name)
    fn = _ma_func(light_src, "area_state_changed")
    if fn is None:
        out.append("light.py has no area_state_changed: the code changed, re-check #659")
    elif "_manual_mode_reset()" in fn:
        # the rework: the reset on CLEAR must come before anything that checks light control
        reset = re.search(r"if AreaStates\.CLEAR in new_states:\s*\n\s*self\._manual_mode_reset\(\)", fn)
        control = re.search(r"control_enabled|_should_turn_(off|on)\(", fn)
        if reset is None or (control is not None and control.start() < reset.start()):
            out.append("light.py area_state_changed resets the override only after a light control "
                       "check: the #659 Away latch is back")
    else:
        guard = re.search(r"if not automatic_control:(.*?)return False", fn, re.S)
        if guard is None:
            out.append("light.py area_state_changed has no 'if not automatic_control' guard: the code "
                       "changed, re-check #659")
        elif not re.match(r"(\s*#[^\n]*)*\s*(\w+,\s*\w+\s*=\s*states_tuple\s*)?"
                          r"if AreaStates\.CLEAR in \w+:\s*self\.reset_control\(\)", guard.group(1)):
            out.append("light.py area_state_changed returns without reset_control() while light control "
                       "is off: the #659 Away latch is back")
    return out


def ma_local_patches_selftest():
    """The check fails on the unpatched shapes and passes on the patched ones."""
    leak_ok = ("        self.async_on_remove(\n            async_dispatcher_connect(\n"
               "                self.hass, EVENT_MAGICAREAS_AREA_STATE_CHANGED, self.area_state_changed\n"
               "            )\n        )\n")
    leak_bad = "        async_dispatcher_connect(self.hass, MagicAreasEvents.AREA_STATE_CHANGED, self.cb)\n"
    head = "    def area_state_changed(self, area_id, states_tuple):\n        automatic_control = self.is_control_enabled()\n"
    unpatched = head + ("        if not automatic_control:\n            self.logger.debug('skip')\n"
                        "            return False\n        return True\n")
    patched = head + ("        if not automatic_control:\n            new_states, _lost = states_tuple\n"
                      "            if AreaStates.CLEAR in new_states:\n                self.reset_control()\n"
                      "            return False\n        return True\n")
    rework = ("    def area_state_changed(self, area_id, states_tuple):\n        new_states, lost = states_tuple\n"
              "        if AreaStates.CLEAR in new_states:\n            self._manual_mode_reset()\n")
    out = []
    if ma_local_patches(leak_ok + patched, leak_ok):
        out.append("the patched shape was flagged: %s" % ma_local_patches(leak_ok + patched, leak_ok))
    if ma_local_patches(leak_ok + rework, leak_ok):
        out.append("upstream's rework shape was flagged")
    late = ("    def area_state_changed(self, area_id, states_tuple):\n        new_states, lost = states_tuple\n"
            "        if not self._is_control_enabled():\n            return\n"
            "        if AreaStates.CLEAR in new_states:\n            self._manual_mode_reset()\n")
    if not any("#659" in p for p in ma_local_patches(leak_ok + late, leak_ok)):
        out.append("a rework that resets only after a light control check was not flagged")
    other = "        async_dispatcher_connect(self.hass, SIGNAL_REGISTRY_UPDATED, self.reload)\n"
    if ma_local_patches(leak_ok + other + patched, leak_ok):
        out.append("an unwrapped subscription to another signal was flagged as the #635 leak")
    if not any("#659" in p for p in ma_local_patches(leak_ok + unpatched, leak_ok)):
        out.append("the 4.4.2 manual latch (no reset while light control is off) was not flagged")
    acts_first = head + ("        if not automatic_control:\n            self.state_change_secondary(states_tuple)\n"
                         "            if AreaStates.CLEAR in new_states:\n                self.reset_control()\n"
                         "            return False\n        return True\n")
    if not any("#659" in p for p in ma_local_patches(leak_ok + acts_first, leak_ok)):
        out.append("a guard that acts before its reset was not flagged")
    if not any("#635" in p and "light.py" in p for p in ma_local_patches(leak_bad + patched, leak_ok)):
        out.append("an unwrapped light.py subscription was not flagged")
    if not any("presence.py" in p for p in ma_local_patches(leak_ok + patched, leak_bad)):
        out.append("an unwrapped presence.py subscription was not flagged")
    return out


def ma_groups_have_states_selftest():
    """The check must flag a missing state and a missing light, and pass the designed shape."""
    def entry(states, lights=("light.x",)):
        return [{"domain": "magic_areas", "entry_id": "t", "title": "T",
                 "options": {"features": {"light_groups": {
                     "overhead_lights": list(lights), "overhead_lights_states": states}}}}]
    want = {"light.x": ("occupied", "extended")}
    out = []
    if "NO states" not in " ".join(ma_groups_have_states(entry([]), want)):
        out.append("a presence-lit light in a group with no states was not flagged as such")
    if "lights only in" not in " ".join(ma_groups_have_states(entry(["occupied"]), want)):
        out.append("a missing 'extended' was not flagged as such")
    if "in no Magic Areas light group" not in " ".join(
            ma_groups_have_states(entry(["occupied", "extended"], lights=()), want)):
        out.append("a light in no group was not flagged as such")
    if ma_groups_have_states(entry(["occupied", "extended"]), want):
        out.append("the designed shape was flagged")
    if ma_groups_have_states(entry(["occupied", "extended", "sleep"]), want):
        out.append("a light lighting in MORE states than required was flagged (not a subset test)")
    return out

LIGHTS_RETRY_ID = "1792300000003"


def retry_members_resolve():
    """The OFF retry must look at each LIGHT, not at the room's Magic Areas group.

    2026-12-15: it iterated expand('light.magic_areas_light_groups_<area>_all_lights'), and expand()
    of a Magic Areas group returns the group itself, so a single lamp reversed by its poll was judged
    by the group's last_changed. cases.py substitutes the member list, so only a live render sees
    this. Renders the automation's own member expression for every area that has an all-lights group
    and compares it with the group's entity_id attribute. Returns a list of problems.
    """
    exprs = harness.load_expressions(LIGHTS_RETRY_ID)
    m = re.search(r"\{%\s*for s in (.+?)\s*%\}", exprs.get("stuck", ""))
    if not m:
        return ["the retry's 'stuck' expression has no `for s in ... %}` loop: the shape changed"]
    member_expr = m.group(1)
    tpl = ("{%% for g in states.light | selectattr('entity_id', 'search', "
           "'^light\\.magic_areas_light_groups_.+_all_lights$') %%}"
           "{%% set area = g.entity_id[31:-11] %%}{# 31 = len('light.magic_areas_light_groups_'), 11 = len('_all_lights') #}"
           "{{ g.entity_id }}={{ ((%s) | map(attribute='entity_id') | sort | join(',')) "
           "== ((g.attributes.entity_id or []) | sort | join(',')) }};{%% endfor %%}" % member_expr)
    out = harness.evaluate(tpl).strip()
    rows = [r for r in out.split(";") if r]
    if not rows:
        return ["no Magic Areas all-lights group found to probe: the check would prove nothing"]
    if any("=" not in r for r in rows):
        return ["the member probe did not render: %r" % out[:160]]
    retry_members_resolve.probed = len(rows)
    return ["%s: the retry's member expression does not give the group's lights" % r.split("=")[0]
            for r in rows if r.split("=")[1] != "True"]


def _ma_inputs(opts):
    """Every entity a Magic Areas entry names: included sensors and light-group members."""
    names = set(opts.get("include_entities") or [])
    sec = opts.get("secondary_states") or {}
    names |= {sec[k] for k in ("accent_entity", "sleep_entity", "dark_entity") if sec.get(k)}
    groups = (opts.get("features") or {}).get("light_groups") or {}
    for cat in MA_CATEGORIES:
        names |= set(groups.get(cat) or [])
    return names


def presence_inputs_placed(entries=None, entities=None, devices=None):
    """Magic Areas and the lighting templates read only entities of devices that are in an area.

    2026-12-06: the upstairs hallway's Aqara FP300 was replaced by a SwitchBot and taken down (to go
    to another room), and the closet bulb was moved to the corridor as light.wardrobe_light. The
    Stairs area still included the FP300's occupancy, the hallway's dark template still read its lux,
    and the Closet area still listed light.closet_light, which no longer exists. None of that errors:
    a sensor in another room keeps reporting, so the stairs would light for someone in the kitchen.
    A device with no area is not in use (unplaced-zigbee-devices). Read from the LIVE registries.
    Returns a list of problems.
    """
    import io
    import json
    import os
    store = os.path.dirname(harness.ENTRIES)
    try:
        if entries is None:
            with io.open(harness.ENTRIES, encoding="utf-8") as fh:
                entries = json.load(fh)["data"]["entries"]
        if entities is None:
            with io.open(os.path.join(store, "core.entity_registry"), encoding="utf-8") as fh:
                entities = json.load(fh)["data"]["entities"]
        if devices is None:
            with io.open(os.path.join(store, "core.device_registry"), encoding="utf-8") as fh:
                devices = json.load(fh)["data"]["devices"]
    except (OSError, ValueError, KeyError) as exc:
        return ["cannot read the live registries: %s" % exc]
    dev_area = {d["id"]: d.get("area_id") for d in devices}
    ent = {e["entity_id"]: e for e in entities}
    reads = []
    for e in entries:
        opts = e.get("options") or {}
        if e.get("domain") == "magic_areas":
            reads += [(eid, "Magic Areas %s" % e.get("title")) for eid in sorted(_ma_inputs(opts))]
        elif e.get("domain") == "template" and (e.get("title") or "").startswith("Lighting "):
            for m in REF.finditer(opts.get("state") or ""):
                reads.append((m.group(1) or m.group(2), "template '%s'" % e.get("title")))
    problems = []
    for eid, who in reads:
        row = ent.get(eid)
        if eid.endswith("_"):
            continue  # a prefix built on with ~, not an id (as in referenced()); not checked
        if row is None:
            if eid == "sun.sun" or eid.startswith("zone."):
                continue  # built-ins without a registry row
            problems.append("%s reads %s, which does not exist" % (who, eid))
            continue
        if row.get("device_id") and not row.get("area_id") and not dev_area.get(row["device_id"]):
            problems.append("%s reads %s, whose device is in no area (taken down or moved)" % (who, eid))
    return problems


def presence_inputs_placed_selftest():
    """The check must flag a moved sensor and a gone bulb, and pass a placed one."""
    devs = [{"id": "d1", "area_id": None}, {"id": "d2", "area_id": "hallway"}]
    ents = [{"entity_id": "binary_sensor.old", "device_id": "d1"},
            {"entity_id": "sensor.old_lux", "device_id": "d1"},
            {"entity_id": "binary_sensor.new", "device_id": "d2"},
            {"entity_id": "light.wardrobe", "device_id": "d2"},
            {"entity_id": "sensor.moved_but_placed", "device_id": "d1", "area_id": "hallway"},
            {"entity_id": "input_number.slider"},
            {"entity_id": "binary_sensor.lighting_daylight"}]
    ma = lambda inc, task: {"domain": "magic_areas", "title": "T", "options": {
        "include_entities": inc, "features": {"light_groups": {"task_lights": task}}}}
    tpl = lambda body: {"domain": "template", "title": "Lighting x bright", "options": {"state": body}}
    cases = [
        ("a moved sensor in include_entities", [ma(["binary_sensor.old"], [])], 1),
        ("a gone bulb in a light group", [ma([], ["light.closet_gone"])], 1),
        ("a lighting template reading a moved sensor", [tpl("{{ states('sensor.old_lux') }}")], 1),
        ("a missing media player in include_entities", [ma(["media_player.gone"], [])], 1),
        ("a missing slider in a lighting template", [tpl("{{ states('input_number.gone') }}")], 1),
        ("an entity placed on its own, on an unplaced device", [ma(["sensor.moved_but_placed"], [])], 0),
        ("a helper with no device, a concatenated prefix, and sun.sun",
         [tpl("{{ states('input_number.slider') }}{{ states('sensor.climate_temp_' ~ r) }}"
              "{{ state_attr('sun.sun', 'elevation') }}")], 0),
        ("placed inputs", [ma(["binary_sensor.new"], ["light.wardrobe"]),
                           tpl("{{ is_state('binary_sensor.lighting_daylight','on') }}")], 0),
    ]
    out = []
    for name, entries, want in cases:
        got = len(presence_inputs_placed(entries, ents, devs))
        if got != want:
            out.append("%s: %d problem(s), expected %d" % (name, got, want))
    return out


CORRIDOR_ZONES = {"accent_entity": "binary_sensor.corridor_zone_wardrobe",
                  "sleep_entity": "binary_sensor.corridor_zone_entrance"}
CORRIDOR_GROUPS = {"accent_lights": (["light.wardrobe_light"], ["accented"]),
                   "overhead_lights": (["light.entrance_light"], ["sleep"]),
                   "task_lights": (["light.corridor_light"], ["occupied", "accented", "sleep"])}


CORRIDOR_ZONE_REGIONS = {"binary_sensor.corridor_zone_wardrobe": 1, "binary_sensor.corridor_region_entrance": 2}
FP1_TOPIC = "zigbee2mqtt/Corridor Presence"
FP1_PRESENCE = "binary_sensor.corridor_presence_presence"


def _yaml_any_tag(text):
    """configuration.yaml with !secret / !include read as plain strings (only the structure is used)."""
    import yaml

    class Loader(yaml.SafeLoader):
        pass
    Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
    return yaml.load(text, Loader=Loader)


def corridor_zone_triggers(conf=None):
    """Each corridor zone sensor turns on at its own region's enter/occupied, off at its unoccupied,
    and off when the FP1 sees nobody (review 2026-12-06: the sensors live in configuration.yaml,
    outside the repo, and a swapped region number would light the wrong lamp with every check green).
    Returns a list of problems."""
    import os
    if conf is None:
        path = os.path.join(os.path.dirname(os.path.dirname(harness.ENTRIES)), "configuration.yaml")
        try:
            with io.open(path, encoding="utf-8") as fh:
                conf = _yaml_any_tag(fh.read())
        except (OSError, ValueError) as exc:
            return ["cannot read configuration.yaml: %s" % exc]
    out, found = [], set()
    for block in (conf or {}).get("template") or []:
        if not isinstance(block, dict):
            continue
        trig = block.get("triggers") or block.get("trigger") or []
        for bs in block.get("binary_sensor") or []:
            eid = bs.get("default_entity_id")
            n = CORRIDOR_ZONE_REGIONS.get(eid)
            if n is None:
                continue
            found.add(eid)
            ids = {}
            for t in trig:
                key = t.get("id")
                if t.get("trigger") == "mqtt" and t.get("topic") == FP1_TOPIC:
                    ids.setdefault(key, set()).add(t.get("payload"))
                elif (t.get("trigger") == "state" and t.get("entity_id") == FP1_PRESENCE
                      and t.get("to") == "off"):
                    ids.setdefault(key, set()).add("presence off")
            on = {k for k, v in ids.items() if v == {"region_%d_enter" % n, "region_%d_occupied" % n}}
            off = {k for k, v in ids.items() if v == {"region_%d_unoccupied" % n}}
            clear = {k for k, v in ids.items() if v == {"presence off"}}
            st = str(bs.get("state", ""))
            if not on or not any("trigger.id == '%s'" % k in st for k in on):
                out.append("%s does not turn on at region %d enter/occupied" % (eid, n))
            if not off or not any("'%s'" % k in st for k in off):
                out.append("%s does not turn off at region %d unoccupied" % (eid, n))
            if not clear or not any("'%s'" % k in st for k in clear):
                out.append("%s does not clear when the FP1 sees nobody" % eid)
    for eid in sorted(set(CORRIDOR_ZONE_REGIONS) - found):
        out.append("%s is not a template binary sensor in configuration.yaml" % eid)
    return out


def corridor_zone_triggers_selftest():
    """The check must pass the deployed shape and catch swapped regions and a missing clear."""
    def conf(r1, r2, clear=True):
        trig = []
        for n, k in ((r1, "1"), (r2, "2")):
            trig += [{"trigger": "mqtt", "topic": FP1_TOPIC, "payload": "region_%d_%s" % (n, a),
                      "id": k + ("_off" if a == "unoccupied" else "_on")}
                     for a in ("enter", "occupied", "unoccupied")]
        if clear:
            trig.append({"trigger": "state", "entity_id": FP1_PRESENCE, "to": "off", "id": "clear"})
        bs = [{"default_entity_id": e, "state": "{{ trigger.id == '%s_on' or (trigger.id not in "
               "['%s_off', 'clear'] and this.state == 'on') }}" % (k, k)}
              for e, k in (("binary_sensor.corridor_zone_wardrobe", "1"), ("binary_sensor.corridor_region_entrance", "2"))]
        return {"template": [{"triggers": trig, "binary_sensor": bs}]}
    out = []
    if corridor_zone_triggers(conf(1, 2)):
        out.append("flags the deployed shape: %s" % corridor_zone_triggers(conf(1, 2)))
    if not corridor_zone_triggers(conf(2, 1)):
        out.append("does not catch swapped regions")
    if not corridor_zone_triggers(conf(1, 2, clear=False)):
        out.append("does not catch a missing presence clear")
    return out


ENTRANCE_PIR = "binary_sensor.evo192_zone_entrance_pir_open"
ENTRANCE_HOLD_S = 120


def _seconds(v):
    """A template delay as seconds: 'HH:MM:SS', a number, or {hours/minutes/seconds}."""
    if isinstance(v, dict):
        return 3600 * float(v.get("hours", 0)) + 60 * float(v.get("minutes", 0)) + float(v.get("seconds", 0))
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and v.count(":") == 2:
        h, m, sec = v.split(":")
        return 3600 * float(h) + 60 * float(m) + float(sec)
    return 0.0


ENTRANCE_REGION = "binary_sensor.corridor_region_entrance"


def corridor_entrance_hold(conf=None):
    """2026-12-07, operator: the entrance light went off with people standing in zone 2, because the
    FP1 reports a region unoccupied after 10-60 s without movement. So the zone holds ENTRANCE_HOLD_S.
    2026-12-25: it went off again. The zone was trigger-based and counted the entrance PIR only while
    the FP1 saw someone; otherwise the PIR event evaluated to false, which STARTED the off delay. So
    the zone is state-based: FP1 region 2 or the PIR, each read as it is now. A PIR event can
    then never mean "off", and the PIR clears itself. Returns a list of problems."""
    import os
    if conf is None:
        path = os.path.join(os.path.dirname(os.path.dirname(harness.ENTRIES)), "configuration.yaml")
        try:
            with io.open(path, encoding="utf-8") as fh:
                conf = _yaml_any_tag(fh.read())
        except (OSError, ValueError) as exc:
            return ["cannot read configuration.yaml: %s" % exc]
    eid = "binary_sensor.corridor_zone_entrance"
    for block in (conf or {}).get("template") or []:
        if not isinstance(block, dict):
            continue
        for bs in block.get("binary_sensor") or []:
            if bs.get("default_entity_id") != eid:
                continue
            out = []
            hold = _seconds(bs.get("delay_off"))
            if hold < ENTRANCE_HOLD_S:
                out.append("%s holds %d s after its region empties, expected at least %d s"
                           % (eid, hold, ENTRANCE_HOLD_S))
            if block.get("triggers") or block.get("trigger"):
                out.append("%s is trigger-based: an event that evaluates to false starts the off delay" % eid)
            st = str(bs.get("state", ""))
            for src in (ENTRANCE_REGION, ENTRANCE_PIR):
                if src not in st:
                    out.append("%s does not count %s" % (eid, src))
            if FP1_PRESENCE in st:
                out.append("%s asks the FP1 before it believes the PIR" % eid)
            if "this.state" in st:
                out.append("%s re-reads its own state, which reads 'on' during the hold" % eid)
            return out
    return ["%s is not a template binary sensor in configuration.yaml" % eid]


def corridor_entrance_hold_selftest():
    """The check must pass the intended shape and catch each way it has gone wrong."""
    def conf(delay="00:02:00", trig=False, extra="", srcs=(ENTRANCE_REGION, ENTRANCE_PIR)):
        bs = {"default_entity_id": "binary_sensor.corridor_zone_entrance",
              "state": "{{ %s%s }}" % (" or ".join("is_state('%s', 'on')" % x for x in srcs), extra)}
        if delay is not None:
            bs["delay_off"] = delay
        block = {"binary_sensor": [bs]}
        if trig:
            block["triggers"] = [{"trigger": "state", "entity_id": ENTRANCE_PIR, "to": "on"}]
        return {"template": [block]}
    out = []
    if corridor_entrance_hold(conf()):
        out.append("flags the intended shape: %s" % corridor_entrance_hold(conf()))
    if corridor_entrance_hold(conf(delay={"minutes": 2})):
        out.append("flags a {minutes: 2} hold")
    for what, bad in (("a missing hold", conf(delay=None)),
                      ("a hold under %d s" % ENTRANCE_HOLD_S, conf(delay="00:01:59")),
                      ("a trigger-based zone", conf(trig=True)),
                      ("a missing entrance PIR", conf(srcs=(ENTRANCE_REGION,))),
                      ("a missing FP1 region", conf(srcs=(ENTRANCE_PIR,))),
                      ("a PIR gated by the FP1", conf(extra=" and is_state('%s', 'on')" % FP1_PRESENCE)),
                      ("a state that re-reads itself", conf(extra=" or this.state == 'on'"))):
        if not corridor_entrance_hold(bad):
            out.append("does not catch " + what)
    return out


def corridor_zones(entries=None):
    """The corridor's lights follow the FP1's zones through Magic Areas' secondary states.

    2026-12-06, operator: zone 1 (rows 1-2, the wardrobe end) lights the Wardrobe Light, zone 2
    (rows 3-7, the office/laundry door to the sensor's range) the entrance light, and the Corridor
    Light follows anyone (stairs included). The corridor ignores night, so its `sleep` state is
    zone 2 and its `accented` state is zone 1. The task group must list accented and sleep too:
    sleep is a priority state, and a group without it is skipped while it holds.
    """
    import io
    import json
    try:
        if entries is None:
            with io.open(harness.ENTRIES, encoding="utf-8") as fh:
                entries = json.load(fh)["data"]["entries"]
    except (OSError, ValueError, KeyError) as exc:
        return ["cannot read the live config entries: %s" % exc]
    corr = [e for e in entries if e.get("domain") == "magic_areas" and e.get("title") == "Corridor"]
    if len(corr) != 1:
        return ["expected one Magic Areas Corridor entry, found %d" % len(corr)]
    opts = corr[0].get("options") or {}
    sec = opts.get("secondary_states") or {}
    problems = ["Corridor %s is %r, expected %s" % (k, sec.get(k), v)
                for k, v in sorted(CORRIDOR_ZONES.items()) if sec.get(k) != v]
    al = [e for e in entries if e.get("domain") == "adaptive_lighting" and e.get("title") == "Corridor"]
    want_al = sorted("light.magic_areas_light_groups_corridor_%s" % c for c in CORRIDOR_GROUPS)
    if len(al) != 1:
        problems.append("expected one Adaptive Lighting Corridor entry, found %d" % len(al))
    else:
        alo = al[0].get("options") or {}
        if sorted(alo.get("lights") or []) != want_al:
            problems.append("Adaptive Lighting Corridor adapts %r, expected the three Magic Areas groups "
                            "%r (an extra command on a member makes Magic Areas let go)"
                            % (alo.get("lights"), want_al))
        if alo.get("only_once") is not True or alo.get("intercept") is not True:
            problems.append("Adaptive Lighting Corridor must intercept and adapt only at turn-on "
                            "(only_once): a periodic adaptation makes Magic Areas let go")
    groups = (opts.get("features") or {}).get("light_groups") or {}
    for cat, (lights, states) in sorted(CORRIDOR_GROUPS.items()):
        if sorted(groups.get(cat) or []) != sorted(lights):
            problems.append("Corridor %s is %r, expected %r" % (cat, groups.get(cat), lights))
        if sorted(groups.get(cat + "_states") or []) != sorted(states):
            problems.append("Corridor %s_states is %r, expected %r"
                            % (cat, groups.get(cat + "_states"), states))
    return problems


BED_KEEPS = {"Bedroom": "binary_sensor.withings_vadim_in_bed"}


def bed_keeps_room(entries=None, entities=None):
    """A sleeper in bed keeps the Bedroom occupied (2026-12-06, operator).

    The Bedroom's only presence sources are a PIR and the alarm's bedroom zone; a sleeper lying
    still reads empty, so the room cleared every night. The Withings sleep analyzer's in-bed sensor
    is a Magic Areas KEEP-ONLY source there, like the phones in the living room and office: it holds
    an occupied room, it never occupies an empty one. Keep-only only works on a sensor Magic Areas
    already tracks, so the sensor must also be in the area (its device has none) or included, with
    a presence device class the entry accepts. Read from the LIVE registries. Returns problems.
    """
    import io
    import json
    import os
    store = os.path.dirname(harness.ENTRIES)
    try:
        if entries is None:
            with io.open(harness.ENTRIES, encoding="utf-8") as fh:
                entries = json.load(fh)["data"]["entries"]
        if entities is None:
            with io.open(os.path.join(store, "core.entity_registry"), encoding="utf-8") as fh:
                entities = json.load(fh)["data"]["entities"]
    except (OSError, ValueError, KeyError) as exc:
        return ["cannot read the live registries: %s" % exc]
    ent = {e["entity_id"]: e for e in entities}
    problems = []
    for title, eid in sorted(BED_KEEPS.items()):
        area = [e for e in entries if e.get("domain") == "magic_areas" and e.get("title") == title]
        if len(area) != 1:
            problems.append("expected one Magic Areas %s entry, found %d" % (title, len(area)))
            continue
        opts = area[0].get("options") or {}
        area_id = (area[0].get("data") or {}).get("id")
        row = ent.get(eid)
        if row is None:
            problems.append("%s does not exist" % eid)
            continue
        if eid not in (opts.get("keep_only_entities") or []):
            problems.append("Magic Areas %s does not keep %s as keep-only" % (title, eid))
        placed = bool(area_id) and row.get("area_id") == area_id  # no id must not match no area
        tracked = placed or eid in (opts.get("include_entities") or [])
        if not tracked or eid in (opts.get("exclude_entities") or []):
            problems.append("Magic Areas %s does not track %s: put it in area %s (entity, not device)"
                            % (title, eid, area_id))
        dc = row.get("device_class") or row.get("original_device_class")
        if dc not in (opts.get("presence_sensor_device_class") or []):
            problems.append("%s has device class %r, which Magic Areas %s does not read as presence"
                            % (eid, dc, title))
    return problems


def bed_keeps_room_selftest():
    """Must flag a bed sensor that is only keep-only, only placed, or of a non-presence class."""
    bed = BED_KEEPS["Bedroom"]

    def entry(keep, inc=(), exc=(), area_id="bedroom_2"):
        return [{"domain": "magic_areas", "title": "Bedroom", "data": {"id": area_id},
                 "options": {"keep_only_entities": list(keep), "include_entities": list(inc),
                             "exclude_entities": list(exc),
                             "presence_sensor_device_class": ["motion", "occupancy", "presence"]}}]

    def row(area, dc="occupancy"):
        return [{"entity_id": bed, "area_id": area, "device_class": None, "original_device_class": dc}]

    problems = []
    if bed_keeps_room(entry([bed]), row("bedroom_2")):
        problems.append("a placed keep-only bed sensor was flagged")
    if bed_keeps_room(entry([bed], [bed]), row(None)):
        problems.append("an included keep-only bed sensor was flagged")
    if not bed_keeps_room(entry([]), row("bedroom_2")):
        problems.append("a bed sensor that is not keep-only passed")
    if not bed_keeps_room(entry([bed]), row(None)):
        problems.append("a keep-only bed sensor Magic Areas does not track passed")
    if not bed_keeps_room(entry([bed]), row("bedroom_2", dc=None)):
        problems.append("a bed sensor without a presence device class passed")
    if not bed_keeps_room(entry([bed], exc=[bed]), row("bedroom_2")):
        problems.append("an excluded bed sensor passed")
    if not bed_keeps_room(entry([bed], area_id=None), row(None)):
        problems.append("an entry without an area id matched a sensor without an area")
    return problems


DECAY_ID = "1792500000040"


def decay_rooms(autos=None, entity_ids=None):
    """Every CO2 room is measured by the empty-room decay, through entities that exist (2026-12-07).

    The decay automation names, per room, its Magic Areas presence state and its window flags. A
    renamed area state reads as unknown, never "off", so that room would silently never start; a
    renamed window flag would let an airing be stored as a leak. A CO2 room missing from the list
    is never measured. The rooms must be exactly those with a resolved CO2 sensor and an air-change
    helper. Returns a list of problems.
    """
    import io
    import yaml
    try:
        if autos is None:
            with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
                autos = yaml.safe_load(fh)
        if entity_ids is None:
            import json
            import os
            with io.open(os.path.join(os.path.dirname(harness.ENTRIES), "core.entity_registry"),
                         encoding="utf-8") as fh:
                entity_ids = {e["entity_id"] for e in json.load(fh)["data"]["entities"]}
    except (OSError, ValueError, KeyError) as exc:
        return ["cannot read the live config: %s" % exc]
    match = [a for a in autos if str(a.get("id")) == DECAY_ID]
    if len(match) != 1:
        return ["expected one empty-room decay automation %s, found %d" % (DECAY_ID, len(match))]
    rooms = None
    for step in match[0].get("actions") or []:
        if isinstance(step, dict) and isinstance((step.get("variables") or {}).get("rooms"), dict):
            rooms = step["variables"]["rooms"]
            break
    if rooms is None:
        return ["the decay automation has no literal 'rooms' map"]
    co2 = {e[len("sensor.climate_co2_"):] for e in entity_ids if e.startswith("sensor.climate_co2_")
           and "window" not in e}
    ach = {e[len("input_number.leak_ach_"):] for e in entity_ids if e.startswith("input_number.leak_ach_")}
    want = co2 & ach
    problems = []
    if set(rooms) != want:
        problems.append("the decay measures %s, but the CO2 rooms with an air-change helper are %s"
                        % (sorted(rooms), sorted(want)))
    for r, m in sorted(rooms.items()):
        for eid in [m.get("area")] + list(m.get("win") or []):
            if eid not in entity_ids:
                problems.append("%s: %s does not exist" % (r, eid))
        if not m.get("win"):
            problems.append("%s has no window flag: an airing would be stored as a leak" % r)
    return problems


def decay_rooms_selftest():
    ids = {"sensor.climate_co2_bedroom", "input_number.leak_ach_bedroom", "binary_sensor.a",
           "binary_sensor.w", "sensor.climate_co2_office", "input_number.leak_ach_office"}

    def auto(rooms):
        return [{"id": DECAY_ID, "actions": [{"variables": {"rooms": rooms}}]}]

    ok = {"bedroom": {"area": "binary_sensor.a", "win": ["binary_sensor.w"]},
          "office": {"area": "binary_sensor.a", "win": ["binary_sensor.w"]}}
    problems = []
    if decay_rooms(auto(ok), ids):
        problems.append("a complete, existing room list was flagged")
    if not decay_rooms(auto({"bedroom": ok["bedroom"]}), ids):
        problems.append("a CO2 room left out passed")
    if not decay_rooms(auto(ok | {"office": {"area": "binary_sensor.gone", "win": ["binary_sensor.w"]}}), ids):
        problems.append("a missing area state passed")
    if not decay_rooms(auto(ok | {"office": {"area": "binary_sensor.a", "win": []}}), ids):
        problems.append("a room without a window flag passed")
    return problems


def leak_meter_windows(autos=None):
    """The Away leak meter discards a CO2 room on the same window flags as the empty-room decay.

    Both write input_number.leak_ach_<room>. decay_rooms() checks that the decay's rooms and flags
    are complete and exist, so equality covers the leak meter too (2026-12-25: it had no flags, and
    a door the cats opened was stored as the bedroom's air changes). Returns a list of problems.
    """
    try:
        if autos is None:
            autos = harness.live_automations()
    except OSError as exc:
        return ["cannot read the live config: %s" % exc]
    found = {}
    for aid, key in ((DECAY_ID, "rooms"), (LEAK_ID, "windows")):
        for auto in autos:
            if str(auto.get("id")) != aid:
                continue
            for step in auto.get("actions") or []:
                block = (step.get("variables") or {}).get(key) if isinstance(step, dict) else None
                if isinstance(block, dict) and aid not in found:
                    found[aid] = block
        if aid not in found:
            return ["automation %s has no literal '%s' map" % (aid, key)]
    want = {r: sorted(m.get("win") or []) for r, m in found[DECAY_ID].items()}
    got = {r: sorted(l or []) for r, l in found[LEAK_ID].items()}
    return ["%s: the leak meter reads %s, the empty-room decay %s" % (r, got.get(r), want.get(r))
            for r in sorted(set(want) | set(got)) if want.get(r) != got.get(r)]


def leak_meter_windows_selftest():
    def autos(windows):
        return [{"id": DECAY_ID, "actions": [{"variables": {"rooms": {"bedroom": {"win": ["b.x", "b.y"]}}}}]},
                {"id": LEAK_ID, "actions": [{"variables": {"windows": windows}}]}]

    problems = []
    if leak_meter_windows(autos({"bedroom": ["b.y", "b.x"]})):
        problems.append("the same flags in another order were flagged")
    if not leak_meter_windows(autos({"bedroom": ["b.x"]})):
        problems.append("a missing flag passed")
    if not leak_meter_windows(autos({})):
        problems.append("a missing room passed")
    if not leak_meter_windows(autos(None)):
        problems.append("a leak meter with no window map passed")
    return problems


PUSH_6H = "Climate — mould risk"            # 1792300000051, the 6-hour push
RESCUE_30M = "Climate — wall rescue offer"  # 1792300000090, the 30-minute offer


def mould_line_parity(banner=None, sensor=None, autos=None, summary=None):
    """The mould watch and act lines live in three places; they must agree (review 2026-12-01 F1).

    binary_sensor.climate_health_risk turns the Home banner on at the WATCH line; the banner lists
    each wall at the watch line and says 'mould grows' at the ACT line; the 6-hour push fires at the
    ACT line. Nothing else ties those numbers together, so this does.
    """
    import re
    problems = []
    if sensor is None:
        sensor = harness.load_sensor_templates().get("Climate health risk", "")
    if banner is None:
        path = os.path.join(os.path.dirname(harness.ENTRIES), "lovelace.lovelace")
        with io.open(path, encoding="utf-8") as fh:
            cards = [c for c in _walk(json.load(fh)) if isinstance(c, dict)
                     and "climate_mould_" in str(c.get("content", "")) and "ns.mould" in str(c.get("content", ""))]
        if len(cards) > 1:
            problems.append("%d dashboard cards read the mould figures; the parity check needs the one banner"
                            % len(cards))
            return problems
        banner = cards[0]["content"] if cards else ""
    if autos is None:
        import yaml
        with io.open(harness.AUTOMATIONS, encoding="utf-8") as fh:
            autos = yaml.safe_load(fh)
    # By alias, not id, and exactly one of each: an id lookup that misses reads as no triggers, and
    # 'the bathroom is not in the rescue' then passes with nothing checked (review 2026-12-02 M1).
    found = {}
    for alias in (PUSH_6H, RESCUE_30M):
        hits = [a for a in autos if a.get("alias") == alias]
        if len(hits) != 1:
            problems.append("%d automations are called '%s', not one" % (len(hits), alias))
            return problems
        found[alias] = hits[0]
    # the 6-hour mould push and the 30-minute wall rescue offer act on the same line
    aboves = set(t.get("above") for a in found.values() for t in a.get("triggers", []))
    if len(aboves) != 1:
        problems.append("the mould push and the wall rescue act on different lines %s" % sorted(aboves, key=str))
        return problems
    push_above = aboves.pop()
    s_watch = set(int(x) for x in re.findall(r"float\(-1\) >= (\d+)", sensor))
    b_lines = set(int(x) for x in re.findall(r"\bv >= (\d+)", banner))
    if len(s_watch) != 1:
        problems.append("the health-risk sensor has %d wall watch lines %s, not one" % (len(s_watch), sorted(s_watch)))
        return problems
    watch = s_watch.pop()
    if not banner:
        problems.append("no Home banner reads the mould figures")
    elif b_lines != {watch, push_above}:
        problems.append("the banner's lines %s are not the sensor's watch %s and the push's act %s"
                        % (sorted(b_lines), watch, push_above))
    # The Climate view's one-line summary (2026-12-02 mould validation): it said 'damp wall' from
    # 70 while the banner and the badge watch at 75, and 'Air it briefly' whatever the outdoor air.
    if summary is None:
        path = os.path.join(os.path.dirname(harness.ENTRIES), "lovelace.lovelace")
        with io.open(path, encoding="utf-8") as fh:
            cards = [c for c in _walk(json.load(fh)) if isinstance(c, dict)
                     and "climate_mould_" in str(c.get("content", "")) and "ns.worst" in str(c.get("content", ""))]
        summary = cards[0]["content"] if len(cards) == 1 else None
        if summary is None:
            problems.append("%d Climate view summaries read the mould figures, not one" % len(cards))
            return problems
    # In order: the first branch that matches wins, so the act line must come before the watch line,
    # or a wall at 82 % reads 'damp wall' and never gets the advice (review 2026-12-02 M2).
    s_lines = [int(x) for x in re.findall(r"ns\.worst >= (\d+)", summary)]
    if s_lines != [push_above, watch]:
        problems.append("the Climate summary's lines are %s; they must be the push's act %s, then the "
                        "sensor's watch %s, in that order" % (s_lines, push_above, watch))
    if "airing_push" not in summary:
        problems.append("the Climate summary's advice is not the room's own (airing_push)")
    # A bath keeps the bathroom wall above 80 % for about 2 h (26.11: 85 %), so the 30-minute rescue
    # would push after every bath; the 6-hour push still covers a bathroom that stays wet.
    rescue_ids = set(e for t in found[RESCUE_30M].get("triggers", []) for e in t.get("entity_id", []))
    push_ids = set(e for t in found[PUSH_6H].get("triggers", []) for e in t.get("entity_id", []))
    if "sensor.climate_mould_bathroom" in rescue_ids:
        problems.append("the 30-minute wall rescue watches the bathroom: every bath would push")
    if "sensor.climate_mould_bathroom" not in push_ids:
        problems.append("the 6-hour mould push no longer watches the bathroom")
    return problems



def mould_line_selftest():
    """mould_line_parity on invented inputs: it must pass the right ones and fail each wrong one
    (review 2026-12-02 M1, M2). Returns a list of cases that came out wrong."""
    sensor = "{{ states('sensor.climate_mould_x') | float(-1) >= 75 }}"
    banner = "{% if v >= 80 %}mould grows{% elif v >= 75 %}damp{% endif %} ns.mould"
    good = ("{% from 'humidity.jinja' import airing_push %}{% if ns.worst < 0 %}none"
            "{% elif ns.worst >= 80 %}{{ airing_push(1, 2) }}{% elif ns.worst >= 75 %}damp{% endif %}")
    swapped = good.replace("ns.worst >= 80", "ns.worst >= @").replace("ns.worst >= 75", "ns.worst >= 80") \
        .replace("ns.worst >= @", "ns.worst >= 75")

    def auto(i, alias, ids):
        return {"id": i, "alias": alias, "triggers": [{"trigger": "numeric_state", "entity_id": ids, "above": 80}]}
    bath, bed = "sensor.climate_mould_bathroom", "sensor.climate_mould_bedroom"
    push = auto("1792300000051", "Climate — mould risk", [bath, bed])
    rescue = auto("1792300000090", "Climate — wall rescue offer", [bed])
    cases = [
        ("right inputs pass", [push, rescue], good, False),
        ("M2: the 75 branch before the 80 branch", [push, rescue], swapped, True),
        ("M1: the 30-minute rescue re-created under a new id, watching the bathroom",
         [push, dict(auto("1799999999999", "Climate — wall rescue offer", [bath, bed]))], good, True),
        ("M1: the 30-minute rescue gone", [push], good, True),
    ]
    wrong = []
    for name, autos, summary, should_fail in cases:
        got = mould_line_parity(banner=banner, sensor=sensor, autos=autos, summary=summary)
        if bool(got) != should_fail:
            wrong.append("%s: expected %s, got %s" % (name, "a problem" if should_fail else "none", got or "none"))
    return wrong

NIGHT_SEEN = "input_datetime.climate_night_seen"


def night_seen_stamp(auto=None):
    """The climate loop stamps "night last seen" on every run at night, before any room is decided.

    2026-12-26: `radiator_first` measures the hour after night from this helper. If the stamp is
    not written, or not only at night, the rule is silently dead or never ends, and run.py cannot
    see it: it tests expressions, not actions. The step must also not stop the loop when it fails.
    Returns a list of problems.
    """
    if auto is None:
        auto = _load_autos().get(harness.AUTOMATION_ID)
    acts = (auto or {}).get("actions") or []
    hits = [(i, a) for i, a in enumerate(acts) if "if" in a and NIGHT_SEEN in repr(a.get("then"))]
    if len(hits) != 1:
        return ["%d top-level steps stamp %s, expected 1" % (len(hits), NIGHT_SEEN)]
    at, step = hits[0]
    out = []
    cond = _as_list(step["if"])
    text = [c.get("value_template") if isinstance(c, dict) else c for c in cond]
    if [str(t).replace(" ", "") for t in text] != ["{{night}}"]:
        out.append("the stamp's condition is %r, expected only {{ night }}" % text)
    calls = [c for c in step["then"] if NIGHT_SEEN in repr(c)]
    if len(calls) != 1 or calls[0].get("action") != "input_datetime.set_datetime":
        out.append("the stamp is not a single input_datetime.set_datetime")
    else:
        if "now()" not in repr(calls[0].get("data")):
            out.append("the stamp does not write now()")
        if calls[0].get("continue_on_error") is not True:
            out.append("a failed stamp would stop the whole climate loop")
    if any("repeat" in a for a in acts[:at]):
        out.append("the stamp comes after the room loop")
    return out


def night_seen_helper(items=None):
    """The stamp's helper exists and keeps a time: date-only, it reads midnight and the hour after
    night is never seen (review #200 F5). Returns a list of problems."""
    if items is None:
        path = os.path.join(os.path.dirname(harness.ENTRIES), "input_datetime")
        with io.open(path, encoding="utf-8") as fh:
            items = json.load(fh)["data"]["items"]
    hit = [i for i in items if "input_datetime." + str(i.get("id")) == NIGHT_SEEN]
    if not hit:
        return ["%s does not exist" % NIGHT_SEEN]
    if not (hit[0].get("has_date") and hit[0].get("has_time")):
        return ["%s must hold a date and a time" % NIGHT_SEEN]
    return []


def night_seen_stamp_selftest():
    def auto(cond="{{ night }}", coe=True, value="{{ now().timestamp() }}", first=True):
        step = {"if": [{"condition": "template", "value_template": cond}],
                "then": [{"action": "input_datetime.set_datetime", "continue_on_error": coe,
                          "target": {"entity_id": NIGHT_SEEN}, "data": {"timestamp": value}}]}
        loop = {"repeat": {}}
        return {"actions": [step, loop] if first else [loop, step]}
    bad = []
    if night_seen_stamp(auto()):
        bad.append("a correct stamp is reported")
    for name, a in (("missing", {"actions": []}), ("by day", auto(cond="{{ true }}")),
                    ("stops the loop", auto(coe=False)), ("constant", auto(value="0")),
                    ("after the loop", auto(first=False))):
        if not night_seen_stamp(a):
            bad.append("a broken stamp passes: %s" % name)
    good = {"id": "climate_night_seen", "has_date": True, "has_time": True}
    if night_seen_helper([good]):
        bad.append("a correct helper is reported")
    if not night_seen_helper([]) or not night_seen_helper([dict(good, has_time=False)]):
        bad.append("a missing or date-only helper passes")
    return bad


def raw_door_contact(autos):
    """2026-12-27: the lock's own contact sticks at open. Automations ask binary_sensor.house_front_door
    (wired contact first); only a template that rejects the raw one may name it."""
    raw = "binary_sensor.lock_ultra_max_7b06"
    allowed = "rejectattr('entity_id', 'eq', '%s')" % raw
    return [str(a.get("id")) for a in autos
            if re.search(re.escape(raw) + r"(?![a-z0-9_])", str(a).replace("\'", "'").replace(allowed, ""))]


def away_door_trigger(autos):
    """2026-12-27: the while-away note listens to the wired contact itself. The helper flips to the lock's
    stuck contact whenever the panel drops out, which would be told as the door opening."""
    want = {"trigger": "state", "entity_id": "binary_sensor.evo192_zone_entrance_door_open", "to": "on", "id": "door"}
    return [t for a in autos if str(a.get("id")) == "1792000000001" for t in a.get("triggers") or []
            if t.get("id") == "door"] == [want]


def main():
    ns = ["self-test: " + w for w in night_seen_stamp_selftest()] + night_seen_stamp() + night_seen_helper()
    for p in ns:
        print("  NIGHT STAMP    %s" % p)
    if ns:
        return 1
    print("  the climate loop stamps the night it sees, so the hour after it can be measured")

    for w in digest_meters_selftest():
        print("  SELF-TEST      digest_meters: %s" % w)
        return 1
    missing, extra = digest_meters()
    for m in missing:
        print("  DIGEST MISSES  %s is on the Energy dashboard but not in the digest" % m)
    for m in extra:
        print("  DIGEST EXTRA   %s is in the digest but not on the Energy dashboard" % m)
    if missing or extra:
        print("\nThe energy digest must sum exactly the Energy dashboard's meters.")
        return 1
    print("  the energy digest sums exactly the Energy dashboard's meters")

    problems = (["self-test: " + w for w in grid_problems_selftest()]
                + grid_meters() + house_day_sentinel()
                + ["self-test: " + w for w in phase_layer_selftest()] + phase_layer()
                + ["self-test: " + w for w in ac_energy_from_counter_selftest()]
                + ac_energy_from_counter())
    for p in problems:
        print("  GRID WIRING    %s" % p)
    if problems:
        print("\nExactly one grid source counts: the house meter, or the made-up grid while it is dead.")
        return 1
    print("  exactly one grid source counts: the house meter, or the made-up grid while it is dead")

    unlisted, gone = sockets_on_energy()
    for m in unlisted:
        print("  NOT ON ENERGY   %s meters a socket but is not on the Energy dashboard" % m)
    for m in gone:
        print("  GONE METER      %s is on the Energy dashboard but no longer exists" % m)
    if unlisted or gone:
        print("\nEvery metered socket belongs on the Energy dashboard (Settings > Dashboards > Energy).")
        return 1
    print("  every metered socket is on the Energy dashboard")

    raw = raw_door_contact(harness.live_automations())
    if raw_door_contact([{"id": "x", "entity_id": "binary_sensor.lock_ultra_max_7b06"}]) != ["x"]:
        raw.append("self-test: the check no longer sees a raw read")
    for a in raw:
        print("  RAW CONTACT     %s reads the lock's own contact, not binary_sensor.house_front_door" % a)
    if raw:
        return 1
    print("  no automation reads the lock's own door contact")
    if not away_door_trigger(harness.live_automations()):
        print("  AWAY DOOR       the while-away note does not listen to the wired contact alone")
        return 1

    stray, gone = night_copies()
    for where, key in stray:
        print("  UNTESTED NIGHT  %s / %s defines night but is not in harness.NIGHT_CONSUMERS"
              % (where, key))
    for where, key in gone:
        print("  STALE NIGHT     %s / %s is in harness.NIGHT_CONSUMERS but defines no night"
              % (where, key))
    if stray or gone:
        print("\nEvery copy of the night definition must run the same truth table.")
        return 1
    print("  all %d definitions of night are under the truth table" % len(harness.NIGHT_CONSUMERS))

    for prefix, header, exclude in COPIED_FAMILIES:
        titles, problem = family_copies(prefix, header, exclude)
        if problem:
            print("  COPIES          %s" % problem)
            return 1
        print("  the %d '%s' sensors are one formula" % (len(titles), prefix.strip()))
    flag_problems = (["self-test: " + w for w in co2_window_no_flag_selftest()] or co2_window_no_flag()) \
        + (["self-test: " + w for w in climate_loop_windows_selftest()] or climate_loop_windows())\
        + (["self-test: " + w for w in valve_windows_selftest()] or valve_windows())
    for p in flag_problems:
        print("  WINDOW WIRING   %s" % p)
    if flag_problems:
        return 1
    print("  the CO2 window detectors and the climate loop read no distrusted window flag;"
          " the loop's window trigger lists exactly its rooms' windows; every valve window flag reaches"
          " its room's AC window, airing tally and decay")
    hum_problems = humidity_room_inputs()
    for p in hum_problems:
        print("  HUMIDITY        %s" % p)
    if hum_problems:
        return 1
    print("  every humidity room's inputs exist, and the macros are the deployed ones")
    factor_problems = mould_factors()
    for p in factor_problems:
        print("  MOULD FACTOR    %s" % p)
    if factor_problems:
        return 1
    print("  every frost night target uses its room's Mould Indicator factor")
    away_problems = away_floor_selftest() + away_floor_parity()
    for p in away_problems:
        print("  AWAY FLOOR      %s" % p)
    if away_problems:
        return 1
    print("  every away floor is its room's night target on the pet floor, and the loops read their own room's")

    ma = ["self-test: " + w for w in magic_areas_refs_selftest()] or magic_areas_refs()
    for p in ma:
        print("  MAGIC AREAS     %s" % p)
    if ma:
        return 1
    print("  every Magic Areas entity the automations, scripts, dashboards and the Alexa allow-list name exists")

    rz = ["self-test: " + w for w in radiator_zones_selftest()] or radiator_zones()
    for p in rz:
        print("  RADIATOR ZONE   %s" % p)
    if rz:
        return 1
    print("  every Tado zone is a triggered radiator zone; every AC room knows its radiator")

    vd = ["self-test: " + w for w in valve_offset_drift_selftest()] or valve_offset_drift()
    for p in vd:
        print("  VALVE OFFSET    %s" % p)
    if vd:
        return 1
    print("  every Tado zone's offset is watched for drift, each against its own helper")

    leak_problems = leak_meter_window()
    for p in leak_problems:
        print("  LEAK WINDOW     %s" % p)
    if leak_problems:
        return 1
    print("  the leak meter measures only an unheated flat")

    desk_problems = desk_lamps_outside_ma_groups()
    for p in desk_problems:
        print("  DESK LAMP       %s" % p)
    if desk_problems:
        return 1
    print("  the desk lamps are in no Magic Areas category group; self-switched lights are excluded")

    lc = (["self-test: " + w for w in presence_autos_obey_light_control_selftest()]
          or presence_autos_obey_light_control())
    for p in lc:
        print("  LIGHT CONTROL   %s" % p)
    if lc:
        return 1
    print("  the kitchen counter automation obeys the room's light control")

    mp = ["self-test: " + w for w in ma_local_patches_selftest()] or ma_local_patches()
    for p in mp: print("  MA PATCH       %s" % p)
    if mp:
        print("\nRe-apply the Magic Areas local patches (docs/presence-lighting.md) and restart.")
        return 1
    print("  both Magic Areas local patches are in the running code")
    gs = ["self-test: " + w for w in ma_groups_have_states_selftest()] or ma_groups_have_states()
    for p in gs:
        print("  MA GROUP STATES  %s" % p)
    if gs:
        return 1
    print("  every PRESENCE_LIT light lights in its Magic Areas states")
    placed = ["self-test: " + w for w in presence_inputs_placed_selftest()] or presence_inputs_placed()
    for p in placed:
        print("  UNPLACED INPUT  %s" % p)
    if placed:
        return 1
    print("  Magic Areas and the lighting templates read only placed, existing devices")
    zone_problems = corridor_zones()
    for p in zone_problems:
        print("  CORRIDOR ZONES  %s" % p)
    if zone_problems:
        return 1
    print("  the corridor's lights follow the FP1 zones (accent = wardrobe, sleep = entrance)")

    bed = ["self-test: " + w for w in bed_keeps_room_selftest()] or bed_keeps_room()
    for p in bed:
        print("  BED PRESENCE    %s" % p)
    if bed:
        return 1
    print("  a sleeper in bed keeps the Bedroom occupied (keep-only, tracked, presence class)")

    dr = ["self-test: " + w for w in decay_rooms_selftest()] or decay_rooms()
    for p in dr:
        print("  DECAY ROOMS     %s" % p)
    if dr:
        return 1
    print("  every CO2 room is measured by the empty-room decay, through existing presence and window entities")

    lw = ["self-test: " + w for w in leak_meter_windows_selftest()] or leak_meter_windows()
    for p in lw:
        print("  LEAK WINDOWS    %s" % p)
    if lw:
        return 1
    print("  the leak meter discards a CO2 room on the same window flags as the empty-room decay")

    co2_inputs = ["self-test: " + w for w in co2_window_inputs_selftest()] or co2_window_inputs()
    for p in co2_inputs:
        print("  CO2 WINDOW IN   %s" % p)
    if co2_inputs:
        return 1
    print("  every CO2 window detector has its room's 3- and 20-minute maxima")

    zt = ["self-test: " + w for w in corridor_zone_triggers_selftest()] or corridor_zone_triggers()
    for p in zt:
        print("  CORRIDOR ZONE   %s" % p)
    if zt:
        return 1
    print("  each corridor zone sensor follows its own FP1 region and clears with the FP1")

    eh = ["self-test: " + w for w in corridor_entrance_hold_selftest()] or corridor_entrance_hold()
    for p in eh:
        print("  ENTRANCE HOLD   %s" % p)
    if eh:
        return 1
    print("  the entrance zone holds %d s and counts the entrance PIR, whatever the FP1 sees"
          % ENTRANCE_HOLD_S)

    heat_problems = leak_meter_heat()
    for p in heat_problems:
        print("  LEAK HEAT       %s" % p)
    if heat_problems:
        return 1
    print("  the leak meter counts every metered socket and air conditioner in its rooms, and averages only air sensors")

    line_problems = ["self-test: " + w for w in mould_line_selftest()] or mould_line_parity()
    for p in line_problems:
        print("  MOULD LINES     %s" % p)
    if line_problems:
        return 1
    print("  the banner, the Climate summary, the health-risk sensor and the pushes use one watch line and one act line;"
          " the summary's advice is the room's own; a bath does not trigger the 30-minute rescue")

    rh_problems = radiator_hold_is_a_persons()
    for p in rh_problems:
        print("  RADIATOR HOLD   %s" % p)
    if rh_problems:
        return 1
    print("  only a hand on the valve holds a radiator; HA's own settle never blocks its next command")

    rt = ["self-test: " + w for w in radiator_trim_selftest()] or radiator_trim()
    for p in rt:
        print("  RADIATOR TRIM   %s" % p)
    if rt:
        return 1
    print("  every trimmed zone has its own room sensor, connectivity, valve demand, day and night trims and step log; the config check reads the same")

    tl = ["self-test: " + w for w in trim_log_before_step_selftest()] or trim_log_before_step()
    for p in tl:
        print("  TRIM LOG        %s" % p)
    if tl:
        return 1
    print("  the step log is written before the trim, so a partial run over-counts the ceiling")

    tr = ["self-test: " + w for w in trim_reset_covers_selftest()] or trim_reset_covers()
    for p in tr:
        print("  TRIM RESET      %s" % p)
    if tr:
        return 1
    print("  every trim helper restarts its own zone's step count when a person changes it")

    hw_problems = hot_water_shock_hold()
    for p in hw_problems:
        print("  HOT WATER       %s" % p)
    if hw_problems:
        return 1
    print("  the hot-water shock after a long pause lasts long enough to disinfect")

    hb = ["self-test: " + w for w in hot_water_override_ends_selftest()] or hot_water_override_ends()
    for p in hb:
        print("  HOT WATER       %s" % p)
    if hb:
        return 1
    print("  a hot-water tank set by hand goes back to its schedule after the manual hold")

    bp = ["self-test: " + w for w in both_phones_selftest()] or both_phones()
    for p in bp:
        print("  BOTH PHONES     %s" % p)
    if bp:
        return 1
    print("  every message for both phones goes through script.%s, which contains one phone's failure" % BOTH_PHONES)

    scald = flush_reminder_selftest()
    if scald:
        scald = ["self-test: " + w for w in scald]
    else:
        scald = (["shock: " + w for w in hot_water_shock_warns()]
                 + ["flush reminder: " + w for w in flush_reminder()])
    for p in scald:
        print("  SCALD PUSH      %s" % p)
    if scald:
        return 1
    print("  every 65 C hot-water event is announced (no mixer): the shock, and the Wed/Sun cycle at 18:30 and its flush at 20:45")

    rm = retry_members_resolve()
    for p in rm:
        print("  LIGHTS RETRY    %s" % p)
    if rm:
        return 1
    print("  the OFF retry looks at every light in each room's all-lights group, not at the group (%d rooms)"
          % retry_members_resolve.probed)

    refs, skipped = referenced()
    if not refs:
        print("SUITE ERROR: no entity references found -- the extractor is broken",
              file=sys.stderr)
        return 2

    try:
        results = probe(sorted(refs))
    except harness.ExtractionError as exc:
        print("SUITE ERROR: %s" % exc, file=sys.stderr)
        return 2

    missing = [(eid, refs[eid]) for eid, res in results if res == "MISSING"]
    print("checked %d entity references across %d template sensors"
          % (len(results), len(harness.load_sensor_templates())))
    if skipped:
        print("skipped %d concatenated prefix(es): %s" % (len(skipped), ", ".join(skipped)))
    print("")
    for eid, titles in missing:
        print("  MISSING  %s" % eid)
        for title in titles:
            print("             named by: %s" % title)
    if missing:
        print("\n%d reference(s) name an entity that does not exist. A template "
              "reading a missing entity does not error -- it silently takes its "
              "fallback, so this fails quietly in the house." % len(missing))
        return 1
    print("  all %d references resolve" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
