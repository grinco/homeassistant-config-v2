#!/usr/bin/env python3
"""Reintroduce each bug the lint exists for, and confirm the lint turns red.

`tests/climate/mutate.py` does this for the climate oracle, for the reason
AGENTS.md states plainly: a case that cannot fail is worse than no case. The
dashboard lint earned its own copy the hard way - its first version compared
both dashboards' cards against ONE dashboard's template library, so it passed
while three views were failing to render.

Each mutation below is a bug that actually shipped, or the mirror of one. The
harness copies the live `.storage` files to a temp directory, applies one
mutation, and runs `lint.py` unmodified against it via HA_STORAGE - so what is
proven is the real script, not a re-implementation of its logic.

    python3 tests/dashboards/mutate.py
"""

import io
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LINT = os.path.join(HERE, "lint.py")
LIVE = os.environ.get("HA_STORAGE", "/usr/share/hassio/homeassistant/.storage")
FILES = ("lovelace.lovelace", "lovelace.admin_panel", "core.entity_registry",
         "core.device_registry", "core.area_registry", "core.floor_registry", "lovelace_resources",
         "core.config_entries")

LOV, ADM = "lovelace.lovelace", "lovelace.admin_panel"


def _cfg(d, f):
    with io.open(os.path.join(d, f), encoding="utf-8") as fh:
        return json.load(fh)


def _save(d, f, doc):
    with io.open(os.path.join(d, f), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)


def _first_button(cfg, template=None, positioned=False):
    """The first button-card. `positioned`: one the section grid places (a direct child of
    a section), which is what C3/C7 size. Since 2026-11-13 every main-tab section folds into
    an expander, so on the main dashboard only nested button-cards are left - the sizing
    mutants therefore aim at the admin dashboard."""
    for v in cfg["data"]["config"].get("views", []):
        for sec in v.get("sections", []) or []:
            pool = (sec.get("cards", []) or []) if positioned else list(_walk(sec.get("cards", []) or []))
            for c in pool:
                if (isinstance(c, dict) and c.get("type") == "custom:button-card"
                        and template in (None, c.get("template"))):
                    return c
    raise SystemExit("no button-card found to mutate")


# -- mutations -------------------------------------------------------------
# Each returns the check id it must provoke.

def m_templates_elsewhere(d):
    """The real 2026-09-23 bug: templates defined on the OTHER dashboard."""
    doc = _cfg(d, ADM)
    doc["data"]["config"].pop("button_card_templates", None)
    _save(d, ADM, doc)
    return "C1"


def m_foreign_option(d):
    doc = _cfg(d, LOV)
    _first_button(doc)["state_content"] = ["state"]
    _save(d, LOV, doc)
    return "C2"


def m_aspect_ratio(d):
    """Height follows width again - the 'giant radiation card'."""
    doc = _cfg(d, LOV)
    doc["data"]["config"]["button_card_templates"]["vg_stat"]["aspect_ratio"] = "1/1"
    _save(d, LOV, doc)
    return "C3"


def m_drop_rows(d):
    doc = _cfg(d, ADM)
    _first_button(doc, positioned=True).pop("grid_options", None)
    _save(d, ADM, doc)
    return "C3"


def m_dead_entity(d):
    doc = _cfg(d, LOV)
    _first_button(doc)["entity"] = "sensor.does_not_exist_at_all"
    _save(d, LOV, doc)
    return "C4"


def m_dead_entity_in_js(d):
    """The one a structural walk would miss: an id only inside a JS template."""
    doc = _cfg(d, LOV)
    _first_button(doc)["label"] = "[[[ return states['sensor.ghost_entity_xyz'].state; ]]]"
    _save(d, LOV, doc)
    return "C4"


def m_unregistered_card(d):
    doc = _cfg(d, "lovelace_resources")
    doc["data"]["items"] = [r for r in doc["data"]["items"] if "button-card" not in r["url"]]
    _save(d, "lovelace_resources", doc)
    return "C5"


def m_scratch_key(d):
    doc = _cfg(d, LOV)
    doc["data"]["config"]["views"][0]["_leftover"] = 1
    _save(d, LOV, doc)
    return "C6"


def m_tall_cards(d):
    """rows:2 under two lines of content - the dead space the operator saw.

    Picks a vg_stat by name: since 2026-10-25 Home opens with Quick actions,
    whose vg_action buttons are not two-line cards, and rows:2 on one is fine."""
    doc = _cfg(d, ADM)
    _first_button(doc, "vg_stat", positioned=True).setdefault("grid_options", {})["rows"] = 2
    _save(d, ADM, doc)
    return "C7"


def m_off_ladder_columns(d):
    """columns:4 gives 6-up on a laptop and ragged rows beside columns:6."""
    doc = _cfg(d, ADM)
    _first_button(doc, positioned=True).setdefault("grid_options", {})["columns"] = 5
    _save(d, ADM, doc)
    return "C7"


def m_dead_column(d):
    """max_columns not a multiple of column_span - a column empty on every row."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        secs = v.get("sections") or []
        if secs and {s.get("column_span", 1) for s in secs} == {2}:
            v["max_columns"] = 3
            break
    _save(d, LOV, doc)
    return "C7"


def m_clobbered_label(d):
    """A label written for a different card: every variables.x undefined, so the
    card renders its fallback instead of a value. Six Home tiles and one Energy
    tile shipped like this."""
    doc = _cfg(d, LOV)
    card = _first_button(doc)
    card.pop("variables", None)
    card["label"] = "[[[ return variables.grp ? states[variables.grp].state : '-'; ]]]"
    _save(d, LOV, doc)
    return "C8"


def _head(sec):
    """A section's heading, also when the section opens with an expander-card (2026-11-13)."""
    first = (sec.get("cards") or [{}])[0]
    if first.get("type") == "custom:expander-card":
        return (first.get("title-card") or {}).get("heading")
    # 2026-12-21: a section may open with its total's tile instead of a heading (Energy's
    # Sockets: the tile already names it); the tile's name then stands for the heading.
    if first.get("type") == "tile" and not first.get("heading"):
        return first.get("name")
    return first.get("heading")


def _body(sec):
    """The list a section's content lives in: the expander's cards when it folds."""
    first = (sec.get("cards") or [{}])[0]
    return first["cards"] if first.get("type") == "custom:expander-card" else sec["cards"]


def _flat_body(sec):
    out = []
    for c in _body(sec):
        out.extend(c.get("cards") or [] if c.get("type") in ("horizontal-stack", "grid") else [c])
    return out


def _walk(node):
    """Every card dict under a view or section, nested ones too (expanders, rows)."""
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _tabs(cfg):
    """(Home section, house-tabs card) holding the floors."""
    for v in cfg["data"]["config"]["views"]:
        if v.get("path") == "home":
            for sec in v["sections"]:
                for c in sec["cards"]:
                    if c.get("type") == "custom:house-tabs":
                        return sec, c
    raise SystemExit("no floor switch found to mutate")


def _room_gen(cfg, floor="upper_floor"):
    """The auto-entities that generates one floor's Home tiles."""
    for v in cfg["data"]["config"]["views"]:
        if v.get("path") != "home":
            continue
        for sec in (v.get("sections") or []):
            lists = [sec.get("cards") or []]
            lists += [c.get("cards") or [] for c in lists[0]
                      if c.get("type") in ("custom:expander-card", "custom:house-tabs")]
            for cs in lists:
                for c in cs:
                    if c.get("type") == "custom:auto-entities" and c.get("floor") == floor and "rooms" in c:
                        return c, cs
    raise SystemExit("no %s room generator found to mutate" % floor)


def _room_view(cfg, path="hallway"):
    for v in cfg["data"]["config"]["views"]:
        if v.get("path") == path:
            return v
    raise SystemExit("no %s view found to mutate" % path)


def m_tile_pins_entity(d):
    """The bug that started this: a tile naming its room's light group instead
    of its room. Correct on the day it was written, a dash ever after. In the
    generated form it can only come back through the room map."""
    doc = _cfg(d, LOV)
    gen, _ = _room_gen(doc)
    gen["rooms"]["hallway"]["grp"] = "light.magic_areas_light_groups_hallway_all_lights"
    _save(d, LOV, doc)
    return "C10"


def m_tile_loses_area(d):
    doc = _cfg(d, LOV)
    gen, _ = _room_gen(doc)
    gen["rooms"]["no_such_room"] = {"name": "Nowhere", "page": "closet"}
    _save(d, LOV, doc)
    return "C10"


def m_floor_generator_dropped(d):
    """A floor whose generator is gone: its rooms vanish from Home, silently."""
    doc = _cfg(d, LOV)
    gen, cs = _room_gen(doc)
    cs.remove(gen)
    _save(d, LOV, doc)
    return "C9"


def m_generators_diverge(d):
    """One floor's template edited and the other forgotten."""
    doc = _cfg(d, LOV)
    gen, _ = _room_gen(doc)
    gen["filter"]["template"] = gen["filter"]["template"].replace("area_name(a)", "a")
    _save(d, LOV, doc)
    return "C10"


def _section(cfg, vpath, heading):
    for v in cfg["data"]["config"]["views"]:
        if v.get("path") == vpath:
            for sec in (v.get("sections") or []):
                if (sec.get("cards") or []) and _head(sec) == heading:
                    return _body(sec)
    raise SystemExit("no %s/%s section found to mutate" % (vpath, heading))


def m_socket_hand_listed(d):
    """The pre-2026-09-25 shape: a plug gets its own card, one edit per device."""
    doc = _cfg(d, LOV)
    _section(doc, "energy", "Sockets").append(
        {"type": "custom:button-card", "entity": "sensor.mini_rack_power",
         "template": "vg_meter", "grid_options": {"columns": 6, "rows": 1}})
    _save(d, LOV, doc)
    return "C13"


def m_devices_view_gone(d):
    doc = _cfg(d, ADM)
    views = doc["data"]["config"]["views"]
    doc["data"]["config"]["views"] = [v for v in views if v.get("path") != "devices"]
    _save(d, ADM, doc)
    return "C13"


def m_rooms_section_renamed(d):
    """C9 and C10 hang off finding the floor generators. If that lookup comes back
    empty they would pass by saying nothing, so the empty case is itself a failure.
    (Since 2026-11-13 they are found by shape - `floor` and `rooms` - not a heading.)"""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        for sec in (v.get("sections") or []):
            stack = list(sec.get("cards") or [])
            for _ in range(10000):
                if not stack:
                    break
                c = stack.pop()
                stack.extend(c.get("cards") or [])
                if c.get("type") == "custom:auto-entities" and "floor" in c:
                    c["level"] = c.pop("floor")
    _save(d, LOV, doc)
    return "C10"


def m_floors_stacked(d):
    """2026-12-22: the floors leave the switch and stack in the section, two screens long."""
    doc = _cfg(d, LOV)
    sec, tabs = _tabs(doc)
    sec["cards"] = tabs["cards"]
    _save(d, LOV, doc)
    return "C44"


def m_room_loses_lights(d):
    """A room page built by hand again: the generative rule for its lights is
    gone, so a bulb added to that area would appear nowhere."""
    doc = _cfg(d, LOV)
    view = _room_view(doc)
    for sec in view["sections"]:
        sec["cards"] = [c for c in sec["cards"]
                        if not (c.get("type") == "custom:auto-entities"
                                and any(r.get("domain") == "light"
                                        for r in c["filter"]["include"]))]
    _save(d, LOV, doc)
    return "C9"


def m_room_loses_page(d):
    """A room on the Home tiles with no page in the room map - its tile falls
    back to Home Assistant's own area page, which is how Tea Room first shipped."""
    doc = _cfg(d, LOV)
    stack = [doc["data"]["config"]]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if isinstance(o.get("rooms"), dict):
                o["rooms"].pop("closet", None)
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    _save(d, LOV, doc)
    return "C9"


def m_ma_device_unplaced(d):
    """A new room's Magic Areas device left where the config flow puts it: in no
    area. Its page's Occupancy block then generates nothing."""
    doc = _cfg(d, "core.device_registry")
    for dv in doc["data"]["devices"]:
        if ["magic_areas", "magic_area_device_closet"] in (dv.get("identifiers") or []):
            dv["area_id"] = None
    _save(d, "core.device_registry", doc)
    return "C27"


def m_room_without_ma(d):
    """A room on the Home tiles that nobody created a Magic Area for."""
    doc = _cfg(d, "core.config_entries")
    doc["data"]["entries"] = [e for e in doc["data"]["entries"]
                              if not (e.get("domain") == "magic_areas"
                                      and e["data"].get("id") == "closet")]
    _save(d, "core.config_entries", doc)
    return "C27"


def m_silent_unsaid(d):
    """Needs attention forgets the silent-sensor branch: a dead smoke alarm says nothing."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        for sec in v.get("sections") or []:
            if _head(sec) != "Needs attention":
                continue
            for c in sec.get("visibility") or []:
                if c.get("condition") == "or":
                    c["conditions"] = [b for b in c["conditions"]
                                       if b.get("entity") != "sensor.any_safety_sensor_silent"]
    _save(d, LOV, doc)
    return "C28"


def m_rule_names_wrong_area(d):
    """Copy-paste between two room pages - the rule is present and well-formed,
    it just populates from the wrong room. Nothing renders an error."""
    doc = _cfg(d, LOV)
    view = _room_view(doc)
    for sec in view["sections"]:
        for c in sec["cards"]:
            if c.get("type") != "custom:auto-entities":
                continue
            for r in c["filter"]["include"]:
                if r.get("area") == "hallway":
                    r["area"] = "closet"
    _save(d, LOV, doc)
    return "C9"


def m_rollback_restyled(d):
    """What the room-tile transform did before it was scoped by path: the
    classic view's Rooms section rewritten because it shares the heading."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        if v.get("path") != "home-classic":
            continue
        v["sections"][0]["cards"].append(
            {"type": "custom:button-card", "template": "vg_stat",
             "entity": "sun.sun", "grid_options": {"columns": 6, "rows": 1}})
    _save(d, LOV, doc)
    return "C11"


def m_socket_back_on_room(d):
    """The outlet exclusion dropped from a room's Controls block - every metered
    plug returns as a toggle, including the one feeding the network gear."""
    doc = _cfg(d, LOV)
    view = _room_view(doc, "living-room")
    for sec in view["sections"]:
        for c in sec["cards"]:
            if c.get("type") != "custom:auto-entities":
                continue
            inc = (c.get("filter") or {}).get("include") or []
            if any(r.get("domain") == "switch" for r in inc):
                c["filter"]["exclude"] = [
                    e for e in c["filter"]["exclude"]
                    if (e.get("attributes") or {}).get("device_class") != "outlet"]
    _save(d, LOV, doc)
    return "C12"


def m_room_page_hand_edited(d):
    """One room page gets a card the others do not: it has left the skeleton."""
    doc = _cfg(d, LOV)
    _room_view(doc, "kitchen")["sections"][-1]["cards"].append(
        {"type": "tile", "entity": "light.gallery"})
    _save(d, LOV, doc)
    return "C14"


def m_room_page_unfocused(d):
    """The pre-2026-09-25 kitchen: every sensor in the area, labelled or not."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        if v.get("subview") and v.get("back_path") == "/lovelace/home" and v.get("path") != "home-classic":
            for c in _flat(v):
                if c.get("type") == "custom:auto-entities":
                    for r in (c.get("filter") or {}).get("include") or []:
                        if r.get("label") == "on_room_page":
                            r.pop("label")
    _save(d, LOV, doc)
    return "C15"


def m_list_matcher(d):
    """A rule whose domain is a list: auto-entities matches nothing, silently."""
    doc = _cfg(d, LOV)
    for c in _flat(_room_view(doc, "kitchen")):
        for r in (c.get("filter") or {}).get("include") or []:
            if r.get("domain") == "light":
                r["domain"] = ["light"]
                _save(d, LOV, doc)
                return "C16"
    raise SystemExit("no light rule to mutate")


def _rooms(cfg):
    return [v for v in cfg["data"]["config"]["views"]
            if v.get("subview") and v.get("back_path") == "/lovelace/home" and v.get("path") != "home-classic"]


def _flat(view):
    """Every card of a view, whichever section holds it."""
    return [c for sec in view["sections"] for c in sec["cards"]]


def _env(view):
    """The Environment tiles: the grid generator with a 'Temperature' rule (untitled since
    2026-12-02, when its title became a heading carrying the humidity line)."""
    return [c for c in _flat(view) if (c.get("card") or {}).get("type") == "grid" and any(
        (r.get("options") or {}).get("name") == "Temperature" for r in (c.get("filter") or {}).get("include") or [])]


def m_camera_hand_listed(d):
    """2026-10-07: cameras are generated; a hand-listed one is an edit per camera."""
    doc = _cfg(d, LOV)
    _section(doc, "security", "Cameras").append(
        {"type": "picture-entity", "entity": "camera.bebecam_fluent", "camera_view": "auto"})
    _save(d, LOV, doc)
    return "C13"


def m_room_card_any_group(d):
    """The room card takes whichever Magic Areas light it meets last."""
    doc = _cfg(d, LOV)
    v = doc["data"]["config"]["button_card_templates"]["vg_room_card"]["variables"]
    v["info"] = v["info"].replace("if (!r.grp || id.slice(-11) === '_all_lights') r.grp = id;", "r.grp = id;")
    _save(d, LOV, doc)
    return "C17"


def m_env_block_dropped(d):
    """Every room page loses its Environment block - the pre-2026-10-07 page."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        envs = _env(v)
        for sec in v["sections"]:
            sec["cards"] = [x for x in sec["cards"] if x not in envs]
    _save(d, LOV, doc)
    return "C18"


def _env_head(v):
    return [c for c in _flat(v) if (c.get("card") or {}).get("heading") == "Environment"]


def m_humidity_line_dropped(d):
    """The room pages lose the humidity line badge (operator 2026-12-02: it lives there)."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for h in _env_head(v):
            h["filter"]["include"] = [r for r in h["filter"]["include"] if "climate_humidity_line" not in str(r.get("entity_id"))]
    _save(d, LOV, doc)
    return "C51"


def m_humidity_heading_orphaned(d):
    """The Environment heading stops carrying the tile rules: an empty room shows a bare heading."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for h in _env_head(v):
            h["filter"]["include"] = h["filter"]["include"][:1]
    _save(d, LOV, doc)
    return "C51"


def m_environment_title_back(d):
    """The tiles get their 'Environment' title back: two Environment labels on one page."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _flat(v):
            if (c.get("card") or {}).get("type") == "grid" and any(
                    (r.get("options") or {}).get("name") == "Temperature" for r in (c.get("filter") or {}).get("include") or []):
                c["card"]["title"] = "Environment"
    _save(d, LOV, doc)
    return "C51"


def m_env_names_with_device(d):
    """Environment tiles name themselves reading + device again: cut off on a phone."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _env(v):
            for r in c["filter"]["include"]:
                o = r.get("options") or {}
                if isinstance(o.get("name"), list):
                    o["name"] = [{"type": "entity"}, {"type": "device"}]
    _save(d, LOV, doc)
    return "C38"


def m_env_names_collide(d):
    """Two readings in one room share a name: the resolved Temperature and a probe's."""
    ents = _cfg(d, "core.entity_registry")
    for e in ents["data"]["entities"]:
        if e["entity_id"] == "sensor.livingroom_thermostat_livingroom_thermostat_temperature":
            e["name"] = None
    _save(d, "core.entity_registry", ents)
    return "C38"


def m_env_needs_label(d):
    """Readings only with the opt-in label again: PM2.5 and light level vanish."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _env(v):
            for r in c["filter"]["include"]:
                r["label"] = "on_room_page"
    _save(d, LOV, doc)
    return "C18"


def m_env_rule_broadened(d):
    """The environment rule grows a non-environmental class (power)."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _env(v):
            for r in c["filter"]["include"]:
                dc = (r.get("attributes") or {}).get("device_class", "")
                if dc.startswith("/^("):
                    r["attributes"]["device_class"] = dc.replace("/^(", "/^(power|", 1)
    _save(d, LOV, doc)
    return "C15"


def m_all_lights_doubled(d):
    """Magic Areas' per-category groups reach the 'All lights' rule again."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _flat(v):
            exc = (c.get("filter") or {}).get("exclude") or []
            exc[:] = [x for x in exc if not (x.get("integration") == "magic_areas" and x.get("entity_id"))]
    _save(d, LOV, doc)
    return "C19"


def m_second_sensor_in_aggregated_room(d):
    """A second thermometer lands in the shower: its aggregate becomes a mean of two."""
    path = os.path.join(d, "core.entity_registry")
    with io.open(path, encoding="utf-8") as fh:
        reg = json.load(fh)
    reg["data"]["entities"].append({
        "entity_id": "sensor.mutant_shower_probe_temperature", "platform": "mqtt",
        "area_id": "shower", "device_id": None, "original_device_class": "temperature",
        "device_class": None, "labels": [], "unique_id": "mutant", "disabled_by": None,
        "hidden_by": None, "entity_category": None})
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(reg, fh)
    return "C20"


def m_diagnostic_sensor_counted(d):
    """A chip thermometer lands in the shower, and the shower's Magic Area does NOT
    ignore diagnostics: it is averaged in. C20 skips diagnostic sensors only where
    Magic Areas does (2026-10-28, an Aqara leak sensor's device temperature)."""
    path = os.path.join(d, "core.entity_registry")
    with io.open(path, encoding="utf-8") as fh:
        reg = json.load(fh)
    reg["data"]["entities"].append({
        "entity_id": "sensor.mutant_shower_leak_device_temperature", "platform": "mqtt",
        "area_id": "shower", "device_id": None, "original_device_class": "temperature",
        "device_class": None, "labels": [], "unique_id": "mutant-chip", "disabled_by": None,
        "hidden_by": None, "entity_category": "diagnostic"})
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(reg, fh)
    ce = _cfg(d, "core.config_entries")
    for e in ce["data"]["entries"]:
        if e.get("domain") == "magic_areas" and e["data"].get("id") == "shower":
            e["options"]["ignore_diagnostic_entities"] = False
    _save(d, "core.config_entries", ce)
    return "C20"


def _relabel(d, pick, change):
    """Apply `change` to every registry entity `pick` accepts; there must be one."""
    path = os.path.join(d, "core.entity_registry")
    with io.open(path, encoding="utf-8") as fh:
        reg = json.load(fh)
    hit = [e for e in reg["data"]["entities"] if pick(e)]
    assert hit, "mutation found nothing to change"
    for e in hit:
        change(e)
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(reg, fh)


def m_primary_probe_shown(d):
    """2026-10-22: a room meter back on its page beside the resolved reading it feeds."""
    _relabel(d, lambda e: e["entity_id"].startswith("sensor.indoor_outdoor_meter_")
             and "not_on_room_pages" in (e.get("labels") or []),
             lambda e: e["labels"].remove("not_on_room_pages"))
    return "C33"


def m_unique_probe_hidden(d):
    """2026-10-22: an air-quality meter's temperature hidden as if it were a duplicate."""
    _relabel(d, lambda e: e["entity_id"].endswith("_air_quality_temperature")
             and "not_on_room_pages" not in (e.get("labels") or []),
             lambda e: e.setdefault("labels", []).append("not_on_room_pages"))
    return "C33"


def m_presence_probe_hidden(d):
    """Review 2026-10-22 F1: a presence sensor with a switch is not an appliance; its humidity is the room's."""
    _relabel(d, lambda e: e["entity_id"] == "sensor.hallway_presence_humidity",
             lambda e: e.setdefault("labels", []).append("not_on_room_pages"))
    return "C33"


def m_chip_temperature_shown(d):
    """A motion sensor's chip temperature loses its diagnostic category."""
    _relabel(d, lambda e: e["entity_id"].endswith("_device_temperature"),
             lambda e: e.update(entity_category=None))
    return "C33"


def _needs_attention(cfg):
    home = [v for v in cfg["data"]["config"]["views"] if v.get("path") == "home"][0]
    return [x for x in home["sections"] if _head(x) == "Needs attention"][0]


def m_safety_hand_listed(d):
    """The pre-2026-10-09 shape: one leak sensor named in Needs attention."""
    doc = _cfg(d, LOV)
    _needs_attention(doc)["cards"].append(
        {"type": "custom:button-card", "template": "vg_stat",
         "entity": "binary_sensor.co_smoke_alarm_smoke", "grid_options": {"columns": 12, "rows": 1}})
    _save(d, LOV, doc)
    return "C21"


def m_safety_gate_dropped(d):
    """Needs attention no longer appears for a smoke or CO alarm."""
    doc = _cfg(d, LOV)
    for cond in _needs_attention(doc)["visibility"][0]["conditions"][:]:
        if cond.get("entity") == "binary_sensor.any_safety_alarm":
            _needs_attention(doc)["visibility"][0]["conditions"].remove(cond)
    _save(d, LOV, doc)
    return "C21"


def m_heating_hand_listed(d):
    """A heating zone gets its own hand-made card."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Heating & hot water").append(
        {"type": "tile", "entity": "water_heater.hot_water_hot_water"})
    _save(d, LOV, doc)
    return "C13"


def m_safety_gate_and(d):
    """Needs attention shows only when ALL its conditions hold - a lone fire stays hidden."""
    doc = _cfg(d, LOV)
    _needs_attention(doc)["visibility"][0]["condition"] = "and"
    _save(d, LOV, doc)
    return "C21"


def m_safety_gate_wrong_state(d):
    """The roll-up is named in the gate, but for the wrong state."""
    doc = _cfg(d, LOV)
    for cond in _needs_attention(doc)["visibility"][0]["conditions"]:
        if cond.get("entity") == "binary_sensor.any_safety_alarm":
            cond["state"] = "off"
    _save(d, LOV, doc)
    return "C21"


def m_room_temperature_hand_listed(d):
    """A room's temperature tile is hand-added again - the next new room is missing."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Downstairs").append(
        {"type": "custom:mini-graph-card", "entities": [{"entity": "sensor.climate_temp_office"}]})
    _save(d, LOV, doc)
    return "C13"


def m_night_from_schedule(d):
    """A status card computes night the pre-v5.12 way and says Night after a manual day."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Automatic climate").append(
        {"type": "markdown", "content": "{{ 'Night' if is_state('schedule.climate_night','on') or is_state('alarm_control_panel.home','armed_night') else 'Day' }}"})
    _save(d, LOV, doc)
    return "C22"


def m_night_inline(d):
    """A card carries its own copy of today's definition of night (audit 2026-10-20)."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Automatic climate").append(
        {"type": "markdown", "content": "{% set a = states('alarm_control_panel.home') %}{{ 'Night' if a == 'armed_night' or (a in ['unavailable', 'unknown'] and is_state('schedule.climate_night','on')) else 'Day' }}"})
    _save(d, LOV, doc)
    return "C22"


def m_night_schedule_by_states(d):
    """The pre-v5.12 bug in another spelling: night from the schedule via states() ==."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Automatic climate").append(
        {"type": "markdown", "content": "{{ 'Night' if states('schedule.climate_night') == 'on' else 'Day' }}"})
    _save(d, LOV, doc)
    return "C22"


def m_battery_by_name(d):
    """A card lists batteries by entity id instead of device class."""
    doc = _cfg(d, LOV)
    _needs_attention(doc)["cards"].append(
        {"type": "markdown", "content": "{{ states.sensor | selectattr('entity_id','search','_battery$') | list | count }}"})
    _save(d, LOV, doc)
    return "C29"


def m_attention_gate_misses_card(d):
    """Issue #2: the damp/health card is gated alone but missing from the section's gate."""
    doc = _cfg(d, LOV)
    gate = _needs_attention(doc)["visibility"][0]["conditions"]
    gate[:] = [c for c in gate if c.get("entity") != "binary_sensor.climate_health_risk"]
    _save(d, LOV, doc)
    return "C30"


def m_person_badge_pinned(d):
    """Issue #4: a person badge is green whether or not they are home."""
    doc = _cfg(d, LOV)
    home = [v for v in doc["data"]["config"]["views"] if v.get("path") == "home"][0]
    # Home says who is in with a sentence since 2026-12-22; the rule waits for a badge's return.
    home["badges"].append({"type": "entity", "entity": "person.vadim_grinco", "color": "green"})
    _save(d, LOV, doc)
    return "C31"


def m_room_link_stale(d):
    """Issue #3: a room page's path changes and the health list's link map is not told."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        if v.get("path") == "guest-room":
            v["path"] = "office"
    _save(d, LOV, doc)
    return "C32"


def m_battery_hand_computed(d):
    """The Home note computes its own battery list again - the 15 % volvo-substring copy."""
    doc = _cfg(d, LOV)
    _needs_attention(doc)["cards"].append(
        {"type": "markdown", "content": "{{ states.sensor | selectattr('attributes.device_class','eq','battery') | rejectattr('entity_id','search','volvo') | map(attribute='state') | map('float', 101) | select('lt', 15) | list | count }}"})
    _save(d, LOV, doc)
    return "C29"


def m_co2_by_device_class(d):
    """2026-12-06: Home's banner swept every carbon_dioxide sensor: raw meters and max helpers too."""
    doc = _cfg(d, LOV)
    _needs_attention(doc)["cards"].append(
        {"type": "markdown", "content": "{% for s in states.sensor | selectattr('attributes.device_class','defined') | selectattr('attributes.device_class','eq','carbon_dioxide') %}{{ s.name }}{% endfor %}"})
    _save(d, LOV, doc)
    return "C52"


def m_air_changes_room_dropped(d):
    """2026-12-06: the Energy view showed only the living room's air changes; the office's hid."""
    doc = _cfg(d, LOV)
    energy = [v for v in doc["data"]["config"]["views"] if v.get("path") == "energy"][0]
    energy.update(json.loads(json.dumps(energy).replace(
        "input_number.leak_ach_office", "input_number.leak_ach_living_room")))
    _save(d, LOV, doc)
    return "C53"


def m_air_changes_longer_id(d):
    """C53 must match whole ids: a longer id naming the office must not count as the office."""
    doc = _cfg(d, LOV)
    energy = [v for v in doc["data"]["config"]["views"] if v.get("path") == "energy"][0]
    energy.update(json.loads(json.dumps(energy).replace(
        "input_number.leak_ach_office", "input_number.leak_ach_office_2")))
    _save(d, LOV, doc)
    return "C53"


def m_battery_gate_dropped(d):
    """Needs attention no longer opens for a low battery: the 2026-10-20 leak sensor at 15 %."""
    doc = _cfg(d, LOV)
    gate = _needs_attention(doc)["visibility"][0]["conditions"]
    gate[:] = [c for c in gate if c.get("entity") != "sensor.any_low_battery"]
    _save(d, LOV, doc)
    return "C29"


def m_battery_note_ungated(d):
    """The note renders whenever the section is open, saying 'none' under a smoke alarm."""
    doc = _cfg(d, LOV)
    for c in _flat_body(_needs_attention(doc)):
        if "sensor.any_low_battery" in json.dumps(c):
            c.pop("visibility", None)
    _save(d, LOV, doc)
    return "C29"


def _occ_cards(v):
    return [c for sec in v["sections"] for c in sec["cards"]
            if c.get("type") == "custom:auto-entities"
            and any((r.get("options") or {}).get("name") == "Occupancy"
                    for r in c["filter"]["include"])]


def m_guide_on_show(d):
    """2026-11-13: a Climate heading carries its explanation again."""
    doc = _cfg(d, LOV)
    adv = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate-advanced"][0]
    h = next(c for c in _walk(adv["sections"]) if c.get("type") == "heading"
             and c.get("heading", "").startswith("Circuit breaker"))
    h["heading"] = "Circuit breaker \u2014 isolates a unit that stops responding"
    _save(d, LOV, doc)
    return "C39"


def m_guide_summary_not_info(d):
    """2026-11-13: a guide expands from its own text instead of the (i)."""
    doc = _cfg(d, LOV)
    adv = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate-advanced"][0]
    for c in _walk(adv["sections"]):
        if True:
            if c.get("type") == "markdown" and "<summary>" in c.get("content", ""):
                c["content"] = re.sub(r"<summary>.*?</summary>", "<summary>Read more</summary>", c["content"], flags=re.S)
    _save(d, LOV, doc)
    return "C39"


def m_climate_repeats_forecast(d):
    """2026-11-13: the Climate tab grows its own forecast tile again."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Outside").append(
        {"type": "tile", "entity": "weather.home", "features": [{"type": "temperature-forecast"}]})
    _save(d, LOV, doc)
    return "C40"


def m_climate_repeats_reading(d):
    """2026-11-13: a room reading the Temperature generator shows is placed by hand as well."""
    doc = _cfg(d, LOV)
    _section(doc, "climate", "Outside").append(
        {"type": "custom:button-card", "entity": "sensor.climate_temp_corridor", "template": "vg_stat"})
    _save(d, LOV, doc)
    return "C40"


def m_guide_flag_explained(d):
    """2026-11-13 review: a status flag carries its rationale on screen again."""
    doc = _cfg(d, LOV)
    adv = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate-advanced"][0]
    c = next(c for c in _walk(adv["sections"])
             if c.get("type") == "markdown" and "**Isolated:" in c.get("content", ""))
    c["content"] = c["content"].replace("join(', ') }}**", "join(', ') }}** \u2014 comfort commands throttled to hourly retries", 1)
    _save(d, LOV, doc)
    return "C39"


def m_guide_view_without_info(d):
    """2026-11-13 review: a Climate view loses every (i)."""
    doc = _cfg(d, LOV)
    v = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate"][0]
    for c in _walk(v["sections"]):
        if True:
            if c.get("type") == "markdown":
                c["content"] = re.sub(r"<details>.*?</details>", "", c["content"], flags=re.S)
    _save(d, LOV, doc)
    return "C39"


def m_advanced_toggle_feature(d):
    """2026-11-13: a room switch on Climate - advanced grows its toggle bar back."""
    doc = _cfg(d, LOV)
    adv = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate-advanced"][0]
    c = next(c for c in _walk(adv["sections"])
             if str(c.get("entity", "")).startswith("input_boolean."))
    c["features"] = [{"type": "toggle"}]
    _save(d, LOV, doc)
    return "C41"


def m_advanced_third_section(d):
    """2026-11-13: Climate - advanced splits into a third section, leaving a column empty."""
    doc = _cfg(d, LOV)
    adv = [v for v in doc["data"]["config"]["views"] if v.get("path") == "climate-advanced"][0]
    adv["sections"].append({"type": "grid", "cards": [{"type": "heading", "heading": "Extra"}]})
    _save(d, LOV, doc)
    return "C41"


def m_energy_badge_repeat(d):
    """2026-11-13: the Energy tab's badge row repeats the socket load the graph shows."""
    doc = _cfg(d, LOV)
    en = [v for v in doc["data"]["config"]["views"] if v.get("path") == "energy"][0]
    en["badges"] = [{"type": "entity", "entity": "sensor.socket_power_total"}]
    _save(d, LOV, doc)
    return "C42"


def m_energy_history_chart(d):
    """2026-11-13: a 14-day statistics chart comes back to the Energy tab."""
    doc = _cfg(d, LOV)
    _section(doc, "energy", "House").append(
        {"type": "statistics-graph", "entities": ["sensor.all_lights_energy"], "days_to_show": 14})
    _save(d, LOV, doc)
    return "C42"


def m_appliances_setting(d):
    """2026-11-13: a settings toggle comes back to Appliances."""
    doc = _cfg(d, LOV)
    _section(doc, "appliances", "Kitchen").append(
        {"type": "tile", "entity": "switch.oven_child_lock"})
    _save(d, LOV, doc)
    return "C43"


def m_appliances_kitchen_control(d):
    """2026-11-13: a stop button for the dishwasher comes back."""
    doc = _cfg(d, LOV)
    _section(doc, "appliances", "Kitchen").append(
        {"type": "button", "tap_action": {"action": "perform-action", "perform_action": "button.press",
         "target": {"entity_id": "button.home_dishwasher_stop_program"}}})
    _save(d, LOV, doc)
    return "C43"


def m_floor_two_across(d):
    """A floor squeezes three rooms across: names and rings no longer fit a phone."""
    doc = _cfg(d, LOV)
    gen, _ = _room_gen(doc, "upper_floor")
    gen["card"]["columns"] = 3
    _save(d, LOV, doc)
    return "C44"


def m_floor_forgets_fold(d):
    """2026-12-22: the floor switch loses its storage-id, so every visit starts downstairs."""
    doc = _cfg(d, LOV)
    _tabs(doc)[1].pop("storage-id")
    _save(d, LOV, doc)
    return "C44"


def m_floor_tab_missing(d):
    """The upstairs tab is dropped: nothing on Home leads to those rooms."""
    doc = _cfg(d, LOV)
    t = _tabs(doc)[1]
    t["cards"].pop()
    t["labels"].pop()
    _save(d, LOV, doc)
    return "C44"


def m_cameras_folded(d):
    """2026-12-22: the cameras go back into a fold, which a phone keeps closed."""
    doc = _cfg(d, LOV)
    cs = _section(doc, "security", "Cameras")
    cs[:] = [{"type": "custom:expander-card", "storage-id": "x", "title-card": cs[0], "cards": cs[1:]}]
    _save(d, LOV, doc)
    return "C54"


def m_door_picture_conditional(d):
    """The entrance picture shows only while the PIR fires - not when someone looks."""
    doc = _cfg(d, LOV)
    pic = next(c for c in _section(doc, "security", "At the front door") if c.get("type") == "picture-entity")
    pic["visibility"] = [{"condition": "state", "entity": "binary_sensor.home_door_motion", "state": "on"}]
    _save(d, LOV, doc)
    return "C54"


def m_pictures_below_alarm(d):
    """The pictures slide down the page, under the alarm panel."""
    doc = _cfg(d, LOV)
    v = [v for v in doc["data"]["config"]["views"] if v.get("path") == "security"][0]
    v["sections"].append(v["sections"].pop(0))
    _save(d, LOV, doc)
    return "C54"


def m_admin_page_without_theme(d):
    """The admin pages keep the old look after a redesign (operator, 2026-12-22)."""
    doc = _cfg(d, ADM)
    doc["data"]["config"]["views"][0].pop("theme")
    _save(d, ADM, doc)
    return "C55"


def m_page_without_theme(d):
    """A page is added without the theme and shows up in the old look."""
    doc = _cfg(d, LOV)
    [v for v in doc["data"]["config"]["views"] if v.get("path") == "energy"][0].pop("theme")
    _save(d, LOV, doc)
    return "C55"


def m_fold_hides_badge(d):
    """2026-11-13: a section whose heading carries a toggle is folded again."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        for sec in v.get("sections") or []:
            cs = sec.get("cards") or []
            if cs and cs[0].get("type") == "heading" and cs[0].get("badges"):
                sec["cards"] = [{"type": "custom:expander-card", "title-card": cs[0], "cards": cs[1:],
                                 "storage-id": "x"}]
                _save(d, LOV, doc)
                return "C45"
    raise SystemExit("no heading with badges to fold")


def m_attention_remembers_fold(d):
    """2026-11-13: Needs attention keeps a folded state across loads, hiding new alarms."""
    doc = _cfg(d, LOV)
    sec = _needs_attention(doc)
    sec["cards"] = [{"type": "custom:expander-card", "storage-id": "home-needs-attention",
                     "title-card": {"type": "heading", "heading": "Needs attention"}, "cards": sec["cards"][1:]}]
    _save(d, LOV, doc)
    return "C45"


def m_ac_card_always_shown(d):
    """2026-11-13: an air conditioner's card shows at 0 W again."""
    doc = _cfg(d, LOV)
    en = [v for v in doc["data"]["config"]["views"] if v.get("path") == "energy"][0]
    # Since 2026-12-21 the Energy view has no per-unit cards, only the total's tile;
    # the rule stays for the day one comes back, so the mutation brings one back bare.
    en["sections"][0]["cards"].append({"type": "custom:button-card", "template": "vg_meter",
                                       "entity": "sensor.climate_ac_power_office"})
    _save(d, LOV, doc)
    return "C46"


def m_security_lists_clear_rooms(d):
    """2026-11-13: an all-clear room lists every sensor again."""
    doc = _cfg(d, LOV)
    se = [v for v in doc["data"]["config"]["views"] if v.get("path") == "security"][0]
    g = next(c for c in _walk(se["sections"]) if c.get("type") == "custom:auto-entities"
             and "set word" in (c.get("filter") or {}).get("template", ""))
    g["filter"]["template"] = g["filter"]["template"].replace("All clear", "Fine")
    _save(d, LOV, doc)
    return "C46"


def m_comfort_rows_split(d):
    """2026-12-22: Comfort's rows fall back to one tile per target, reading and switch elsewhere."""
    doc = _cfg(d, LOV)
    home = [v for v in doc["data"]["config"]["views"] if v.get("path") == "home"][0]
    g = next(c for c in _walk(home["sections"]) if c.get("type") == "custom:auto-entities"
             and "climate_air_filter_" in (c.get("filter") or {}).get("template", ""))
    g["filter"]["template"] = g["filter"]["template"].replace("custom:house-climate", "tile")
    _save(d, LOV, doc)
    return "C34"


def m_security_health_pill(d):
    """2026-11-13: the panel link is a card again, green whether or not anything is wrong."""
    doc = _cfg(d, LOV)
    _section(doc, "security", "Alarm").append(
        {"type": "custom:button-card", "template": "vg_stat", "entity": "sensor.evo192_pai_status",
         "name": "Panel link", "grid_options": {"columns": 6, "rows": 1}})
    _save(d, LOV, doc)
    return "C47"


def m_security_pir_twice(d):
    """2026-11-13: the doorbell PIR is a heading badge and a pill again."""
    doc = _cfg(d, LOV)
    _section(doc, "security", "At the front door").append(
        {"type": "custom:button-card", "template": "vg_stat", "entity": "binary_sensor.home_door_motion",
         "name": "Camera PIR", "grid_options": {"columns": 6, "rows": 1}})
    _save(d, LOV, doc)
    return "C47"


def m_occupancy_tile_dropped(d):
    """Every room page goes back to the badge-only occupancy of 2026-10-11."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for sec in v["sections"]:
            sec["cards"] = [c for c in sec["cards"] if c not in _occ_cards(v)]
    _save(d, LOV, doc)
    return "C23"


def m_occupancy_tile_not_tappable(d):
    """The tile is there but tapping it does nothing: 'click for details' is lost."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        for c in _occ_cards(v):
            for r in c["filter"]["include"]:
                (r.get("options") or {}).pop("tap_action", None)
    _save(d, LOV, doc)
    return "C23"


def m_room_page_one_column(d):
    """Every room page back to one section: a 400 px strip on a tablet or laptop."""
    doc = _cfg(d, LOV)
    for v in _rooms(doc):
        v["sections"] = [{"type": "grid", "column_span": 1, "cards": _flat(v)}]
    _save(d, LOV, doc)
    return "C24"


def m_energy_not_dense(d):
    """Energy stops packing densely: the short section's column is empty below it."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        if v.get("path") == "energy":
            v.pop("dense_section_placement", None)
    _save(d, LOV, doc)
    return "C26"


def m_home_four_columns(d):
    """Home back to max_columns 4 with a section that spans two."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        if v.get("path") == "home":
            v["max_columns"] = 4
    _save(d, LOV, doc)
    return "C26"


def _comfort_template(cfg):
    for c in _section(cfg, "home", "Comfort"):
        if c.get("type") == "custom:auto-entities":
            return c["filter"]
    raise SystemExit("no Comfort generator to mutate")


def m_comfort_hand_listed(d):
    """The living room's target gets its own card - every other room is forgotten."""
    doc = _cfg(d, LOV)
    _section(doc, "home", "Comfort").append(
        {"type": "tile", "entity": "input_number.climate_target_day_living_room"})
    _save(d, LOV, doc)
    return "C13"


def m_comfort_names_room(d):
    """The generator iterates a hand-kept room list instead of the automation's switches."""
    doc = _cfg(d, LOV)
    f = _comfort_template(doc)
    f["template"] = f["template"].replace("climate_room_", "climate_rooom_") + \
        "{# input_number.climate_target_day_living_room #}"
    _save(d, LOV, doc)
    return "C34"


def m_comfort_own_night(d):
    """The Comfort section decides night itself from the alarm."""
    doc = _cfg(d, LOV)
    f = _comfort_template(doc)
    f["template"] = f["template"].replace("binary_sensor.lighting_night", "alarm_control_panel.home")
    _save(d, LOV, doc)
    return "C34"


def m_comfort_day_only(d):
    """At night the section still offers the day target, which the automation ignores."""
    doc = _cfg(d, LOV)
    f = _comfort_template(doc)
    f["template"] = f["template"].replace("climate_target_night_", "climate_target_day_")
    _save(d, LOV, doc)
    return "C34"


def _curated(doc, key):
    """The first Energy card carrying a `sockets` / `outlets` curation map."""
    for v in doc["data"]["config"]["views"]:
        for c in _walk(v.get("sections") or []):
            if c.get(key):
                return c
    raise SystemExit("no card carries a %r map to mutate" % key)


def m_socket_curation_stale(d):
    """A socket's curation outlives it: the key names a sensor with no device of its own."""
    doc = _cfg(d, LOV)
    _curated(doc, "sockets")["sockets"]["sensor.ac_power_total"] = {"name": "Gone"}
    _save(d, LOV, doc)
    return "C35"


def m_outlet_curation_is_main(d):
    """The unmetered list's curation names a metered socket's own main switch."""
    doc = _cfg(d, LOV)
    regs = _cfg(d, "core.entity_registry")["data"]["entities"]
    dev = {e["entity_id"]: e.get("device_id") for e in regs}
    sock = sorted(_curated(doc, "sockets")["sockets"])[0]
    main = min((e for e, did in dev.items() if did == dev[sock] and e.startswith("switch.")), key=len)
    _curated(doc, "outlets")["outlets"][main] = {"name": "Main"}
    _save(d, LOV, doc)
    return "C35"


def m_graph_charts_offline(d):
    """A generated Climate graph charts an offline sensor: the card never leaves its spinner."""
    doc = _cfg(d, LOV)
    for v in doc["data"]["config"]["views"]:
        for c in _walk(v.get("sections") or []):
            if True:
                if (isinstance(c, dict) and c.get("type") == "custom:auto-entities"
                        and (c.get("card") or {}).get("type") == "custom:mini-graph-card"
                        and "is_number(states(e))" in c["filter"].get("template", "")):
                    c["filter"]["template"] = c["filter"]["template"].replace(
                        "is_number(states(e))", "true")
                    _save(d, LOV, doc)
                    return "C36"
    raise SystemExit("no generated graph to mutate")


def _first(card):
    e = (card.get("entities") or [None])[0]
    return e.get("entity") if isinstance(e, dict) else e


def _graph_of(doc, entity):
    for v in doc["data"]["config"]["views"]:
        for c in _walk(v.get("sections") or []):
            if True:
                if (isinstance(c, dict) and c.get("type") == "custom:mini-graph-card"
                        and _first(c) == entity):
                    return c
    raise SystemExit("no graph of %s to mutate" % entity)


def m_graph_unlabelled(d):
    """The by-phase graph draws three lines with its legend off: which line is A?
    (Until 2026-12-21 this drew the socket total into the AC graph; both totals are
    single-line tiles since then.)"""
    doc = _cfg(d, LOV)
    g = _graph_of(doc, "sensor.corridor_phase_a_power")
    g["show"]["legend"] = False
    _save(d, LOV, doc)
    return "C37"


def _tile_of(doc, entity):
    for v in doc["data"]["config"]["views"]:
        for c in _walk(v.get("sections") or []):
            if isinstance(c, dict) and c.get("type") == "tile" and c.get("entity") == entity:
                return c
    raise SystemExit("no tile of %s to mutate" % entity)


def m_total_graph_hand_lists(d):
    """The socket total tile charts one plug by name instead: a hand-listed device."""
    doc = _cfg(d, LOV)
    _tile_of(doc, "sensor.socket_power_total")["entity"] = "sensor.living_room_tv_socket_power"
    _save(d, LOV, doc)
    return "C13"



def _room(doc, path):
    return [v for v in doc["data"]["config"]["views"] if v.get("path") == path][0]


def m_sleeping_below_occupancy(d):
    """2026-11-27: "Sleeping here" slides down under Occupancy."""
    doc = _cfg(d, LOV)
    cs = _room(doc, "guest-room")["sections"][0]["cards"]
    i = [k for k, c in enumerate(cs) if "sleeping_" in json.dumps((c.get("filter") or {}).get("include"))][0]
    cs[i], cs[i + 1] = cs[i + 1], cs[i]
    _save(d, LOV, doc)
    return "C48"


def _status(doc, path):
    return _room(doc, path)["sections"][0]["cards"][0]


def m_status_missing(d):
    """2026-12-26: a room page loses its Status line."""
    doc = _cfg(d, LOV)
    del _room(doc, "bedroom")["sections"][0]["cards"][0]
    _save(d, LOV, doc)
    return "C56"


def m_status_no_windows(d):
    """2026-12-26: Status forgets the windows."""
    doc = _cfg(d, LOV)
    f = _status(doc, "bedroom")["filter"]
    f["include"] = [r for r in f["include"] if r["attributes"]["device_class"] != "window"]
    _save(d, LOV, doc)
    return "C56"


def m_status_problems(d):
    """2026-12-26: Status takes appliance problem flags too (the printer's lid)."""
    doc = _cfg(d, LOV)
    f = _status(doc, "bedroom")["filter"]
    f["include"].append({"domain": "binary_sensor", "area": f["include"][0]["area"],
                         "attributes": {"device_class": "problem"}, "options": {"type": "entity", "color": "state"}})
    _save(d, LOV, doc)
    return "C56"


def m_status_colourless(d):
    """2026-12-26: an open window looks like a shut one."""
    doc = _cfg(d, LOV)
    del _status(doc, "bedroom")["filter"]["include"][0]["options"]["color"]
    _save(d, LOV, doc)
    return "C56"


def m_raw_door_badge(d):
    """2026-12-27: Security's Door badge reads the lock's own contact again."""
    doc = _cfg(d, LOV)
    for s in _room(doc, "security")["sections"]:
        for c in s["cards"]:
            for b in c.get("badges") or []:
                if b.get("entity") == "binary_sensor.house_front_door":
                    b["entity"] = "binary_sensor.lock_ultra_max_7b06"
    _save(d, LOV, doc)
    return "C57"


def m_raw_door_listed(d):
    """2026-12-27: Security's sensor list shows the lock's own contact again."""
    doc = _cfg(d, LOV)
    for s in _room(doc, "security")["sections"]:
        for x in s["cards"]:
            for c in x.get("cards") or []:
                if "binary_sensor.lock_ultra_max_7b06" in (c.get("exclude") or []):
                    c["exclude"].remove("binary_sensor.lock_ultra_max_7b06")
    _save(d, LOV, doc)
    return "C57"


def _room_badges(doc):
    home = _room(doc, "home")
    return [b for b in home.get("badges") or [] if (b.get("entity") or "").startswith("input_text.room_")]


def m_room_badge_dead_page(d):
    """2026-11-28: a room shortcut opens a page that does not exist."""
    doc = _cfg(d, LOV)
    _room_badges(doc)[0]["tap_action"]["navigation_path"] = "/lovelace/office"
    _save(d, LOV, doc)
    return "C49"


def m_room_badge_everyone(d):
    """2026-11-28: a person's room shortcut shows to every user."""
    doc = _cfg(d, LOV)
    b = _room_badges(doc)[0]
    b["visibility"] = [c for c in b["visibility"] if c.get("condition") != "user"]
    _save(d, LOV, doc)
    return "C49"


def m_room_badge_wrong_area(d):
    """2026-11-28: a room shortcut keyed to a name that is no area (the Magic Areas slug)."""
    doc = _cfg(d, LOV)
    b = _room_badges(doc)[0]
    [st] = [c for c in b["visibility"] if c.get("condition") == "state"]
    st["state"] = "guest_room"
    _save(d, LOV, doc)
    return "C49"


def m_sleeping_back_in_climate(d):
    """2026-11-27: the Climate grid shows the sleeping toggle a second time."""
    doc = _cfg(d, LOV)
    for c in _walk(_room(doc, "bedroom")["sections"]):
        f = c.get("filter") or {}
        if any(r.get("domain") == "input_boolean" and not r.get("entity_id") for r in f.get("include") or []):
            f["exclude"] = [x for x in f.get("exclude", []) if "sleeping_" not in str(x.get("entity_id"))]
    _save(d, LOV, doc)
    return "C48"

def _now_playing(doc):
    [c] = [c for c in _walk(_room(doc, "home")["sections"])
           if "Now playing" in str((c.get("filter") or {}).get("template"))]
    return c["filter"]


def m_media_twin_unhidden(d):
    """2026-11-30: a child of the universal TV is visible again - two TV cards for one box."""
    # Without configuration.yaml C50 cannot see the children, so this mutant would pass
    # for no reason; report it as skipped instead (FileNotFoundError is the skip path).
    if not os.path.exists(os.path.join(d, "configuration.yaml")):
        raise FileNotFoundError("configuration.yaml")
    doc = _cfg(d, "core.entity_registry")
    found_ = [e for e in doc["data"]["entities"] if e["entity_id"] == "media_player.living_room_living_room_tv"]
    if len(found_) != 1:
        raise FileNotFoundError("media_player.living_room_living_room_tv")
    e = found_[0]
    e["hidden_by"] = None
    e["labels"] = [l for l in e.get("labels") or [] if l != "not_on_room_pages"]
    _save(d, "core.entity_registry", doc)
    return "C50"


def m_echo_twin_unhidden(d):
    """2026-11-30: a rooted Echo shows as two players (its ESPHome player and its Music Assistant
    player). Found by the device model, not by name: the room is a child's."""
    reg = _cfg(d, "core.entity_registry")
    devs = {x["id"]: x for x in _cfg(d, "core.device_registry")["data"]["devices"]}
    hit = 0
    for e in reg["data"]["entities"]:
        model = (devs.get(e.get("device_id")) or {}).get("model") or ""
        if e["entity_id"].startswith("media_player.") and "biscuit" in model and e.get("hidden_by"):
            e["hidden_by"] = None
            hit += 1
    if not hit:
        raise FileNotFoundError("no hidden rooted-Echo player")
    _save(d, "core.entity_registry", reg)
    return "C50"


def m_now_playing_phantom(d):
    """2026-11-30: Now playing stops requiring a title - the office Echo's phantom 'playing' is back."""
    doc = _cfg(d, LOV)
    f = _now_playing(doc)
    f["template"] = f["template"].replace("s.attributes.get('media_title') and ", "")
    _save(d, LOV, doc)
    return "C50"


def m_now_playing_no_area(d):
    """2026-11-30: Now playing stops requiring an area - room-less phones and laptops come back."""
    doc = _cfg(d, LOV)
    f = _now_playing(doc)
    f["template"] = f["template"].replace("area_id(s.entity_id) and ", "")
    _save(d, LOV, doc)
    return "C50"


def m_now_playing_paused(d):
    """2026-11-30: Now playing lists paused players again (HEOS paused for hours)."""
    doc = _cfg(d, LOV)
    f = _now_playing(doc)
    f["template"] = f["template"].replace("selectattr('state','eq','playing')",
                                          "selectattr('state','in',['playing','paused'])")
    _save(d, LOV, doc)
    return "C50"

def m_agg_exclusion_dropped(d):
    """2026-11-30: a room's Magic Areas exclusion is removed, so its humidity reading averages
    the water-session min/max helpers too."""
    doc = _cfg(d, "core.config_entries")
    hit = 0
    for e in doc["data"]["entries"]:
        o = e.get("options") or {}
        if e.get("domain") == "magic_areas" and any("humidity_low_20min" in x for x in o.get("exclude_entities") or []):
            o["exclude_entities"] = []
            hit += 1
    if not hit:
        raise FileNotFoundError("no area excludes the water-session helpers")
    _save(d, "core.config_entries", doc)
    return "C20"

MUTATIONS = [
    ("CO2 counted by device class", m_co2_by_device_class),
    ("a room's air changes hidden on Energy", m_air_changes_room_dropped),
    ("a longer id stands in for a room's air changes", m_air_changes_longer_id),
    ("a media twin is visible again", m_media_twin_unhidden),
    ("a rooted Echo shows as two players", m_echo_twin_unhidden),
    ("an aggregate exclusion is dropped", m_agg_exclusion_dropped),
    ("Now playing shows title-less phantoms", m_now_playing_phantom),
    ("Now playing lists paused players", m_now_playing_paused),
    ("Now playing takes room-less players", m_now_playing_no_area),
    ("a room page without its Status line", m_status_missing),
    ("Status forgets the windows", m_status_no_windows),
    ("Status lists appliance problems", m_status_problems),
    ("Status badges without a state colour", m_status_colourless),
    ("Security's Door badge reads the lock", m_raw_door_badge),
    ("Security lists the lock's own contact", m_raw_door_listed),
    ("sleeping toggle below occupancy", m_sleeping_below_occupancy),
    ("sleeping toggle back in the Climate grid", m_sleeping_back_in_climate),
    ("room shortcut opens no page", m_room_badge_dead_page),
    ("room shortcut shown to everyone", m_room_badge_everyone),
    ("room shortcut keyed to no area", m_room_badge_wrong_area),
    ("Environment tiles named reading + device again", m_env_names_with_device),
    ("two readings in a room share a tile name", m_env_names_collide),
    ("the AC graph also draws the sockets", m_graph_unlabelled),
    ("the socket total graph names a plug", m_total_graph_hand_lists),
    ("a generated graph charts an offline sensor", m_graph_charts_offline),
    ("a socket's curation outlives the socket", m_socket_curation_stale),
    ("outlet curation names a metered socket's switch", m_outlet_curation_is_main),
    ("Comfort hand-lists a room's target", m_comfort_hand_listed),
    ("Comfort walks its own room list", m_comfort_names_room),
    ("Comfort computes night itself", m_comfort_own_night),
    ("Comfort offers only the day target", m_comfort_day_only),
    ("a room temperature tile is hand-listed", m_room_temperature_hand_listed),
    ("a card computes night from the schedule", m_night_from_schedule),
    ("a card carries its own copy of night", m_night_inline),
    ("night from the schedule in another spelling", m_night_schedule_by_states),
    ("a card lists batteries by entity id", m_battery_by_name),
    ("Needs attention's gate misses a card", m_attention_gate_misses_card),
    ("a person badge pins its colour", m_person_badge_pinned),
    ("a room page is renamed under its link", m_room_link_stale),
    ("the battery note computes its own list", m_battery_hand_computed),
    ("Needs attention ignores a low battery", m_battery_gate_dropped),
    ("the battery note is shown without a battery", m_battery_note_ungated),
    ("Needs attention gate becomes AND", m_safety_gate_and),
    ("Needs attention gates on the roll-up being off", m_safety_gate_wrong_state),
    ("a safety sensor is hand-listed in Needs attention", m_safety_hand_listed),
    ("Needs attention ignores the safety roll-up", m_safety_gate_dropped),
    ("a heating zone gets a hand-made card", m_heating_hand_listed),
    ("a second sensor joins an aggregated room", m_second_sensor_in_aggregated_room),
    ("a chip thermometer joins a room that counts diagnostics", m_diagnostic_sensor_counted),
    ("a room meter shown beside the reading it feeds", m_primary_probe_shown),
    ("a probe measuring elsewhere in the room hidden", m_unique_probe_hidden),
    ("a chip temperature reaches a room page", m_chip_temperature_shown),
    ("a presence sensor's room humidity hidden as an appliance's", m_presence_probe_hidden),
    ("a camera gets a hand-listed card", m_camera_hand_listed),
    ("the room card takes any Magic Areas group", m_room_card_any_group),
    ("room pages lose the occupancy tile", m_occupancy_tile_dropped),
    ("room pages are one narrow column", m_room_page_one_column),
    ("Energy stops packing densely", m_energy_not_dense),
    ("Home goes back to four columns", m_home_four_columns),
    ("the occupancy tile no longer opens details", m_occupancy_tile_not_tappable),
    ("room pages lose the Environment block", m_env_block_dropped),
    ("room pages lose the humidity line badge", m_humidity_line_dropped),
    ("the Environment heading orphaned in empty rooms", m_humidity_heading_orphaned),
    ("the Environment title doubled", m_environment_title_back),
    ("environment readings need the label again", m_env_needs_label),
    ("the environment rule takes in power", m_env_rule_broadened),
    ("'All lights' given to a category group too", m_all_lights_doubled),
    ("a socket returns to a room page", m_socket_back_on_room),
    ("a room page is edited by hand", m_room_page_hand_edited),
    ("an auto-entities matcher becomes a list", m_list_matcher),
    ("a room page lists every sensor again", m_room_page_unfocused),
    ("the rollback view gets restyled", m_rollback_restyled),
    ("a room map pins its light group", m_tile_pins_entity),
    ("a room map names an area that does not exist", m_tile_loses_area),
    ("a floor loses its tile generator", m_floor_generator_dropped),
    ("the floor generators diverge", m_generators_diverge),
    ("a socket gets a hand-listed card again", m_socket_hand_listed),
    ("the admin Devices view is deleted", m_devices_view_gone),
    ("the Rooms section is renamed away", m_rooms_section_renamed),
    ("a room page loses its lights rule", m_room_loses_lights),
    ("a room rule names the wrong area", m_rule_names_wrong_area),
    ("a tiled room loses its styled page", m_room_loses_page),
    ("a room's Magic Areas device has no area", m_ma_device_unplaced),
    ("a tiled room has no Magic Area", m_room_without_ma),
    ("Needs attention ignores a silent safety sensor", m_silent_unsaid),
    ("a label using variables nothing defines", m_clobbered_label),
    ("a card taller than its content", m_tall_cards),
    ("a card off the column ladder", m_off_ladder_columns),
    ("max_columns leaves a dead column", m_dead_column),
    ("templates defined on the other dashboard", m_templates_elsewhere),
    ("tile option copied onto a button-card", m_foreign_option),
    ("aspect_ratio back on the stat template", m_aspect_ratio),
    ("a card loses grid_options.rows", m_drop_rows),
    ("a card names a dead entity", m_dead_entity),
    ("a dead entity only inside a JS template", m_dead_entity_in_js),
    ("button-card's resource unregistered", m_unregistered_card),
    ("a transform leaves a scratch key", m_scratch_key),
    ("a Climate heading explains itself again", m_guide_on_show),
    ("a Climate guide expands from text, not the (i)", m_guide_summary_not_info),
    ("a Climate status flag explains itself again", m_guide_flag_explained),
    ("a Climate view loses every (i)", m_guide_view_without_info),
    ("a room switch on Advanced grows its toggle bar", m_advanced_toggle_feature),
    ("Climate - advanced splits into a third section", m_advanced_third_section),
    ("the Energy badge row repeats a graph", m_energy_badge_repeat),
    ("a statistics chart comes back to Energy", m_energy_history_chart),
    ("a settings toggle comes back to Appliances", m_appliances_setting),
    ("a kitchen appliance gets a control again", m_appliances_kitchen_control),
    ("the floors leave the switch and stack", m_floors_stacked),
    ("an alarm health pill shows while normal", m_security_health_pill),
    ("the doorbell PIR shows twice", m_security_pir_twice),
    ("Comfort's target and filter leave their shared row", m_comfort_rows_split),
    ("an AC card shows at 0 W again", m_ac_card_always_shown),
    ("an all-clear room lists every sensor again", m_security_lists_clear_rooms),
    ("a section with a heading toggle folds again", m_fold_hides_badge),
    ("Needs attention remembers being folded", m_attention_remembers_fold),
    ("a floor lays rooms three across", m_floor_two_across),
    ("the floor switch forgets its floor", m_floor_forgets_fold),
    ("a floor has no tab", m_floor_tab_missing),
    ("the cameras are folded away", m_cameras_folded),
    ("the entrance picture is conditional", m_door_picture_conditional),
    ("the pictures slide below the alarm", m_pictures_below_alarm),
    ("a page loses the theme", m_page_without_theme),
    ("an admin page loses the theme", m_admin_page_without_theme),
    ("the Climate tab grows a forecast again", m_climate_repeats_forecast),
    ("the Climate tab hand-places a generated reading", m_climate_repeats_reading),
]


def run_lint(storage):
    env = dict(os.environ, HA_STORAGE=storage)
    p = subprocess.run([sys.executable, LINT], env=env, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main():
    code, out = run_lint(LIVE)
    if code != 0:
        print("REFUSING TO RUN: the lint is already failing on the live config.\n"
              "Mutation testing only means something from a green baseline.\n")
        print(out)
        return 2
    print("baseline green\n")

    bad = skipped = 0
    present = [f for f in FILES if os.path.exists(os.path.join(LIVE, f))]
    # The committed fixtures carry no admin panel by design (CI); every other store must exist.
    absent = sorted(set(FILES) - set(present))
    if absent and absent != [ADM]:
        print("missing store(s): %s" % ", ".join(absent))
        return 2
    # "--part 2/4" runs every fourth mutation from the second, so parts can run side by side.
    part, of = (int(x) for x in sys.argv[2].split("/")) if sys.argv[1:2] == ["--part"] else (1, 1)
    mine = MUTATIONS[part - 1::of]
    for name, fn in mine:
        d = tempfile.mkdtemp(prefix="dashlint-")
        try:
            for f in present:
                shutil.copy(os.path.join(LIVE, f), os.path.join(d, f))
            # C50 reads the universal player's children out of configuration.yaml.
            conf = os.path.join(LIVE, os.pardir, "configuration.yaml")
            if os.path.exists(conf):
                shutil.copy(conf, os.path.join(d, "configuration.yaml"))
            try:
                want = fn(d)
            except FileNotFoundError:
                print("  skipped   %-44s (its dashboard is not in these stores)" % name)
                skipped += 1
                continue
            code, out = run_lint(d)
            if code == 0:
                print("  SURVIVED  %-44s (expected %s)" % (name, want))
                bad += 1
            elif want not in out:
                print("  WRONG     %-44s failed, but not on %s" % (name, want))
                bad += 1
            else:
                print("  caught    %-44s -> %s" % (name, want))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    print("")
    if bad:
        print("%d mutation(s) not caught - the lint has a blind spot" % bad)
        return 1
    print("all %d mutations caught%s" % (len(mine) - skipped,
                                         (", %d skipped" % skipped) if skipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
