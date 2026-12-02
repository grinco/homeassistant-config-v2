#!/usr/bin/env python3
"""Run the Home room card's own JavaScript against made-up rooms.

`lint.py` reads the dashboard as data; it cannot tell what the card will SAY.
The room card's status line is JavaScript inside `vg_room_card` (button-card
`[[[ ]]]` templates), so this harness pulls that exact code out of the LIVE
`.storage/lovelace.lovelace` and executes it in headless Chromium - the same
browser `render.py` uses - with a fake `hass` and `states`. The rule from
`tests/climate` holds here too: the test never carries a copy of the logic,
only inputs and an expected outcome.

    python3 tests/dashboards/roomcard.py

A case names the finding it locks down. `say` must all appear in the status
line, `never` must not, and `info` keys must equal what the card resolved.
`air_say` / `air_never` do the same for the humidity line under it.
"""

import io
import json
import os
import sys

STORAGE = os.environ.get("HA_STORAGE", "/usr/share/hassio/homeassistant/.storage")


def js(text):
    text = text.strip()
    if not (text.startswith("[[[") and text.endswith("]]]")):
        raise SystemExit("not a button-card JS template: %r..." % text[:40])
    return text[3:-3]


def load():
    with io.open(os.path.join(STORAGE, "lovelace.lovelace"), encoding="utf-8") as fh:
        t = json.load(fh)["data"]["config"]["button_card_templates"]["vg_room_card"]
    return js(t["variables"]["info"]), js(t["custom_fields"]["status"]), js(t["custom_fields"]["air"])


def ent(eid, platform="mqtt", area="room", labels=None):
    return eid, {"entity_id": eid, "platform": platform, "area_id": area, "labels": labels or []}


def st(eid, state, **attrs):
    return eid, {"entity_id": eid, "state": state, "attributes": attrs}


def room(entities, states, special=""):
    return {"entities": dict(entities), "states": dict(states), "special": special}


AC = "climate.room_ac"
ZONE = "climate.room_thermostat"
TRV = "climate.room_trv_room_trv"
PRES = "binary_sensor.magic_areas_presence_tracking_room_area_state"
MOTION = "binary_sensor.room_motion_occupancy"

CASES = [
    dict(name="a boiler zone that is heating says Heating, even with the AC off",
         finding="2026-10-09: the AC was preferred, so the boiler heating the room was never shown",
         room=room([ent(AC, "smartthings"), ent(ZONE, "tado")],
                   [st(AC, "off"), st(ZONE, "auto", hvac_action="heating")]),
         say=["Heating"], never=["Auto"]),
    dict(name="a boiler zone on its schedule but idle says nothing",
         finding="2026-10-09: a Tado zone is permanently in mode 'auto' - a mode, not an activity",
         room=room([ent(ZONE, "tado")], [st(ZONE, "auto", hvac_action="idle")]),
         never=["Auto", "Heating"]),
    dict(name="an AC with no hvac_action still reports its mode",
         finding="the Samsung units report a mode only; dropping the mode fallback hides them",
         room=room([ent(AC, "smartthings")], [st(AC, "cool")]),
         say=["Cooling"]),
    dict(name="an AC in heat mode next to an idle zone says Heating",
         finding="either device heating the room is enough",
         room=room([ent(ZONE, "tado"), ent(AC, "smartthings")],
                   [st(ZONE, "auto", hvac_action="idle"), st(AC, "heat")]),
         say=["Heating"]),
    dict(name="a radiator valve opening says Heating",
         finding="the bedrooms' TRVs are climate entities with an hvac_action too",
         room=room([ent(TRV, "tado")], [st(TRV, "auto", hvac_action="heating")]),
         say=["Heating"]),
    dict(name="an unavailable climate says nothing",
         finding="an offline unit is not heating",
         room=room([ent(AC, "smartthings")], [st(AC, "unavailable")]),
         never=["Heating", "Cooling", "unavailable"]),
    dict(name="a zone heating while the AC cools says both, as a conflict",
         finding="review 2026-10-09 F3: by design (M6) boiler and AC never fight - if they do, show it",
         room=room([ent(ZONE, "tado"), ent(AC, "smartthings")],
                   [st(ZONE, "auto", hvac_action="heating"), st(AC, "cool")]),
         say=["Heating + cooling"]),
    dict(name="an AC that reports idle while set to cool says nothing",
         finding="review 2026-10-09 F2: a device that reports its action is believed - idle is idle",
         room=room([ent(AC, "smartthings")], [st(AC, "cool", hvac_action="idle")]),
         never=["Cooling", "Auto"]),
    dict(name="a zone preheating says Heating",
         finding="review 2026-10-09 F2: preheating is the boiler running",
         room=room([ent(ZONE, "tado")], [st(ZONE, "auto", hvac_action="preheating")]),
         say=["Heating"]),
    dict(name="the room's light group is the whole room, whichever Magic Areas group comes first",
         finding="review 2026-10-09 F8: C17 matches text; this executes the choice",
         room=room([ent("light.magic_areas_light_groups_room_overhead_lights", "magic_areas"),
                    ent("light.magic_areas_light_groups_room_all_lights", "magic_areas"),
                    ent("light.magic_areas_light_groups_room_task_lights", "magic_areas")],
                   [st("light.magic_areas_light_groups_room_overhead_lights", "off"),
                    st("light.magic_areas_light_groups_room_all_lights", "off"),
                    st("light.magic_areas_light_groups_room_task_lights", "off")]),
         info={"grp": "light.magic_areas_light_groups_room_all_lights"}),
    dict(name="the status line leaves the lights to the lamp button",
         finding="issue #5, 2026-10-20: on a phone 'N lights on' pushed 'Someone here' off the card;"
                 " the lamp button already shows the lights",
         room=room([ent("light.room_bulb", "hue"), ent("light.room_lamp", "hue")],
                   [st("light.room_bulb", "on"), st("light.room_lamp", "off")]),
         never=["light on", "lights on", "Lights off", "All lights"]),
    dict(name="a CO alarm reaches the room card",
         finding="2026-10-09: the corridor got a smoke and CO alarm",
         room=room([ent("binary_sensor.alarm_co")],
                   [st("binary_sensor.alarm_co", "on", device_class="carbon_monoxide")]),
         say=["Carbon monoxide"]),
    dict(name="a smoke alarm reaches the room card",
         finding="2026-10-09: the corridor got a smoke and CO alarm",
         room=room([ent("binary_sensor.alarm_smoke")],
                   [st("binary_sensor.alarm_smoke", "on", device_class="smoke")]),
         say=["Smoke"]),
    dict(name="a room with a presence sensor says when it is empty",
         finding="2026-11-13: only occupied rooms said anything, so an empty room looked the same"
                 " as one that cannot sense presence",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "off", device_class="occupancy", presence_sensors=[MOTION])]),
         say=["No one here"], never=["Someone here"]),
    dict(name="a room with a presence sensor says when someone is there",
         finding="2026-11-13: the occupied half of the same rule",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "on", device_class="occupancy", presence_sensors=[MOTION])]),
         say=["Someone here"], never=["No one here"]),
    dict(name="a room with no presence sensor says nothing about presence",
         finding="2026-11-13: Magic Areas makes an occupancy entity in every room; with no sensor"
                 " behind it 'No one here' would be a guess",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "off", device_class="occupancy", presence_sensors=[])]),
         never=["No one here", "Someone here"]),
    dict(name="a speaker alone is not a presence sensor",
         finding="2026-11-13: Magic Areas counts a room's Echo; a playing speaker is not a person",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "on", device_class="occupancy", presence_sensors=["media_player.room_echo"])]),
         never=["No one here", "Someone here"]),
    dict(name="an unavailable occupancy entity says nothing about presence",
         finding="review 2026-11-13 F1: Magic Areas reloads and HA restarts leave it unavailable;"
                 " a `!== 'off'` test would then claim the room is empty",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "unavailable", device_class="occupancy", presence_sensors=[MOTION])]),
         never=["No one here", "Someone here"]),
    dict(name="an unknown occupancy entity says nothing about presence",
         finding="review 2026-11-13 F1: the same for unknown",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "unknown", device_class="occupancy", presence_sensors=[MOTION])]),
         never=["No one here", "Someone here"]),
    dict(name="a speaker next to a real sensor does not hide the sensor",
         finding="review 2026-11-13: every other case had a one-entry list; any/all confusion in the"
                 " filter would hide a room that has both",
         room=room([ent(PRES, "magic_areas")],
                   [st(PRES, "off", device_class="occupancy",
                       presence_sensors=["media_player.room_echo", MOTION])]),
         say=["No one here"]),
]

HUM = "sensor.climate_humidity_room"
LINE = "sensor.climate_humidity_line_room"
CASES += [
    dict(name="a dry room's humidity line is on the card",
         finding="operator 2026-12-02: the compact humidity line on the room cards",
         room=room([ent(HUM, "template", labels=["on_room_page"])],
                   [st(HUM, "31", device_class="humidity"), st(LINE, "Dry · keep shut")]),
         air_say=["Dry · keep shut"], never=["Dry"]),
    dict(name="a damp room's line is on the card",
         finding="operator 2026-12-02",
         room=room([ent(HUM, "template", labels=["on_room_page"])],
                   [st(HUM, "65", device_class="humidity"), st(LINE, "Damp · air 3 min · worsening")]),
         air_say=["Damp · air 3 min · worsening"]),
    dict(name="a fine room has no line",
         finding="no prose on dashboards: an empty helper shows nothing",
         room=room([ent(HUM, "template", labels=["on_room_page"])],
                   [st(HUM, "45", device_class="humidity"), st(LINE, "")]),
         air_never=["unknown", "Dry", "Damp", "undefined"]),
    dict(name="an unavailable line shows nothing",
         finding="never a raw state on the card",
         room=room([ent(HUM, "template", labels=["on_room_page"])],
                   [st(HUM, "45", device_class="humidity"), st(LINE, "unavailable")]),
         air_never=["unavailable", "unknown"]),
    dict(name="a room without a line helper shows nothing",
         finding="corridor, bathroom and every room not in docs/humidity-and-airing.md",
         room=room([ent("sensor.hallway_humidity", "zha", labels=["on_room_page"])],
                   [st("sensor.hallway_humidity", "45", device_class="humidity")]),
         air_never=["undefined", "unknown", "null"]),
]

RUNNER = """
([info, status, air, cases]) => cases.map(c => {
  const hass = {entities: c.room.entities, devices: {}, states: c.room.states};
  const variables = {area: 'room', special: c.room.special};
  const mk = body => new Function('states', 'entity', 'user', 'hass', 'variables', 'html', body);
  try {
    variables.info = mk(info)(c.room.states, null, null, hass, variables, null);
    return {out: mk(status)(c.room.states, null, null, hass, variables, null), info: variables.info,
            air: mk(air)(c.room.states, null, null, hass, variables, null)};
  } catch (e) { return {error: String(e)}; }
})
"""


def main():
    info, status, air = load()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        results = page.evaluate(RUNNER, [info, status, air, CASES])
        b.close()
    bad = 0
    for c, r in zip(CASES, results):
        out = r.get("out", "")
        why = []
        if "error" in r:
            why.append("threw " + r["error"])
        why += ["missing %r" % w for w in c.get("say", []) if w not in out]
        got = r.get("info") or {}
        why += ["info.%s is %r, not %r" % (k, got.get(k), v) for k, v in c.get("info", {}).items() if got.get(k) != v]
        why += ["has %r" % w for w in c.get("never", []) if w in out]
        line = r.get("air", "") or ""
        why += ["humidity line lacks %r" % w for w in c.get("air_say", []) if w not in line]
        why += ["humidity line has %r" % w for w in c.get("air_never", []) if w in line]
        if why:
            bad += 1
            print("  FAIL  %-62s %s\n        status: %r\n        finding: %s" % (c["name"], "; ".join(why), out, c["finding"]))
        else:
            print("  PASS  %s" % c["name"])
    print("\n%d/%d passed" % (len(CASES) - bad, len(CASES)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
