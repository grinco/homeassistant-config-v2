#!/usr/bin/env python3
"""Does Security -> Sensors read cleanly? Renders the LIVE generator and checks its names.

lint.py works offline from `.storage` and cannot evaluate Jinja, so the generator's
naming is checked here by rendering its own template through Home Assistant (the
transport tests/climate uses). The logic is not copied: the template is read out of
the dashboard at run time.

2026-10-31: the flat list carried three tiles all named "Corridor zone open" (the
Paradox zones Entrance Door, Entrance PIR and Tamper) and names like "Kitchen kitchen
work ..." that ran off a phone screen. The section is now grouped by room, so:

  S1 the section is grouped: a heading per room, then that room's sensors;
  S2 within a room every sensor name is unique;
  S3 no sensor name repeats its room's name (the heading already says it);
  S4 no name is empty.

    python3 tests/dashboards/security_names.py
"""
import ast
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "climate"))
import harness  # noqa: E402

STORAGE = os.environ.get("HA_STORAGE", "/usr/share/hassio/homeassistant/.storage")


def home_renames():
    """Area name -> the name Home's room cards give it, for areas Home renames."""
    with io.open(os.path.join(STORAGE, "lovelace.lovelace"), encoding="utf-8") as fh:
        cfg = json.load(fh)["data"]["config"]
    home = [v for v in cfg["views"] if v.get("path") == "home"][0]
    over = {}

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("rooms"), dict) and o.get("floor"):
                for a, r in o["rooms"].items():
                    if r.get("name"):
                        over[a] = r["name"]
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(home)
    out = {}
    for a, n in over.items():
        got = harness.evaluate(harness.SENTINEL + "{{ area_name('%s') }}" % a + harness.SENTINEL)
        name = got.split(harness.SENTINEL)[1].strip()
        if name and name.lower() != n.lower():
            out[name] = n
    return out


def generator():
    with io.open(os.path.join(STORAGE, "lovelace.lovelace"), encoding="utf-8") as fh:
        cfg = json.load(fh)["data"]["config"]
    view = [v for v in cfg["views"] if v.get("path") == "security"][0]
    for sec in view["sections"]:
        cs = sec["cards"]
        # Since 2026-11-13 the section folds: its heading is an expander-card's title card.
        if cs and cs[0].get("type") == "custom:expander-card":
            head, body = (cs[0].get("title-card") or {}), cs[0].get("cards") or []
        else:
            head, body = (cs[0] if cs else {}), cs[1:]
        if head.get("heading") == "Sensors":
            # Only the cards under the Sensors heading: Presence shares the section.
            mine = []
            for c in body:
                if c.get("type") == "heading":
                    break
                mine.append(c)
            gens = [c for c in mine if c.get("type") == "custom:auto-entities"]
            if len(gens) != 1:
                raise SystemExit("Security -> Sensors: expected one generator, found %d" % len(gens))
            return gens[0]
    raise SystemExit("Security -> Sensors: section not found")


def main():
    gen = generator()
    tpl = gen["filter"]["template"]
    # show_all: name every room's sensors, not only rooms with something active - an all-clear
    # room otherwise collapses into the summary line and its names would go untested.
    conf = dict({k: v for k, v in gen.items() if k != "filter"}, show_all=True)
    pre = "{%% set config = %s %%}" % json.dumps(conf)
    out = harness.evaluate(harness.SENTINEL + pre + tpl + harness.SENTINEL)
    body = out.split(harness.SENTINEL)[1].strip()
    cards = ast.literal_eval(body)

    bad = []
    groups, room = [], None
    for c in cards:
        if c.get("type") == "heading":
            room = c.get("heading") or ""
            groups.append((room, []))
        elif c.get("type") == "grid":
            if not groups:
                bad.append("S1 a sensor grid comes before any room heading")
                continue
            groups[-1][1].extend(x.get("name", "") for x in c.get("cards", []))
        elif c.get("type") == "markdown" and "All clear" in c.get("content", ""):
            continue
        else:
            bad.append("S1 ungrouped card %s (%s)" % (c.get("entity"), c.get("name")))
    if not groups:
        bad.append("S1 no room headings at all - the list is flat")
    for room, names in groups:
        seen = set()
        for n in names:
            if not n.strip():
                bad.append("S4 %s: a sensor with no name" % room)
            if n.lower() in seen:
                bad.append("S2 %s: '%s' appears twice" % (room, n))
            seen.add(n.lower())
            if room and room.lower() in n.lower():
                bad.append("S3 %s: '%s' repeats the room" % (room, n))

    # S5 (2026-12-07, operator): a room is called what Home's room cards call it. Home renames
    # some areas (until 2026-12-11 the office's area was named "Guest Room"); Security said the
    # area name.
    renamed = home_renames()
    for room, _names in groups:
        if room in renamed:
            bad.append("S5 heading '%s' - Home calls this room '%s'" % (room, renamed[room]))

    for b in bad:
        print("  FAIL  " + b)
    print("%d room(s), %d sensor(s), %d problem(s)" % (
        len(groups), sum(len(n) for _r, n in groups), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
