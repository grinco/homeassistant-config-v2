#!/usr/bin/env python3
"""The Echo voice ring must show when the Echo's microphone is muted, without hiding a voice state.

The `/echo-*` module (lovelace-dashboards/echo-wall-screen.js) draws a ring round the screen
while the Echo's assist satellite listens, processes or responds. On 2026-12-15 the mic was
muted for six hours with nothing on screen to say so, and the operator talked to a deaf
Echo. Muted now shows the same ring in red, still and steady.

This serves a page at /echo-office/office in headless Chromium (no Home Assistant), stands in
a <home-assistant> element whose `hass.states` the test sets, loads the module, and checks
the ring's class and colour:

- mute on, satellite idle: the ring shows "muted", in red;
- mute on, satellite listening: the voice state wins;
- mute off, satellite idle: no ring;
- muted does not hold WallPanel's screensaver, while listening does (a stand-in wallpanel-view
  records the checks and the stops separately, the stops with the screensaver reported running);
- transitions: listening then idle with mute on falls back to muted; muted then listening shows
  the voice state; listening then idle with mute off clears the ring;
- ?echo_ring=muted forces the muted ring (render.py hook).

    python3 tests/render/test_echo_ring.py
"""

import os
import sys

from playwright.sync_api import sync_playwright

MODULE = os.path.join(os.path.dirname(__file__), "..", "..", "lovelace-dashboards", "echo-wall-screen.js")
SAT = "assist_satellite.vaca_3b916c3cd"
MUTE = "switch.vaca_3b916c3cd_mute"

PAGE = """<!doctype html><body><home-assistant></home-assistant><script>
  // stand-in for Home Assistant: a hass object, and a WallPanel view that records holds
  const ha = document.querySelector('home-assistant');
  ha.hass = { states: {} };
  const root = ha.attachShadow({ mode: 'open' });
  const main = document.createElement('home-assistant-main');
  root.appendChild(main);
  const mroot = main.attachShadow({ mode: 'open' });
  const cont = document.createElement('wallpanel-view-container');
  const wp = document.createElement('wallpanel-view');
  cont.appendChild(wp); mroot.appendChild(cont);
  window.holds = 0; window.stops = 0;
  // reports the screensaver as running, so a hold also calls stopScreensaver
  wp.screensaverRunning = () => { window.holds++; return true; };
  wp.stopScreensaver = () => { window.stops++; };
</script></body>"""

SET = """([sat, mute]) => {
  document.querySelector('home-assistant').hass = { states: {
    '%s': { state: sat, attributes: {} }, '%s': { state: mute, attributes: {} } } };
  window.holds = 0; window.stops = 0;
}""" % (SAT, MUTE)

READ = """() => {
  const r = document.getElementById('echo-ring');
  if (!r) return { cls: null, colour: null };
  return { cls: r.className, colour: getComputedStyle(r.querySelector('.band')).backgroundImage };
}"""


def main():
    src = open(MODULE).read()
    fails = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        page = b.new_page()
        page.route("http://echo.test/**", lambda route: route.fulfill(status=200, content_type="text/html", body=PAGE))

        def case(sat, mute):
            page.evaluate(SET, [sat, mute])
            page.wait_for_timeout(400)
            r = page.evaluate(READ)
            r["holds"] = page.evaluate("window.holds")
            r["stops"] = page.evaluate("window.stops")
            return r

        def cls(r):
            return (r["cls"] or "").split()

        page.goto("http://echo.test/echo-office/office")
        page.add_script_tag(content=src)

        r = case("idle", "on")
        if "muted" not in (r["cls"] or "").split() or "on" not in (r["cls"] or "").split():
            fails.append(f"mute on, satellite idle: ring class {r['cls']!r}, expected 'on muted'")
        elif "255, 59, 48" not in (r["colour"] or ""):
            fails.append(f"muted ring is not red: band background {r['colour']!r}")
        if r["holds"] or r["stops"]:
            fails.append(f"muted held the screensaver ({r['holds']} checks, {r['stops']} stops); it must not")

        # muted -> listening: the voice state wins, and it does hold (so the check above can fail)
        r = case("listening", "on")
        if "listening" not in cls(r):
            fails.append(f"mute on, satellite listening: ring class {r['cls']!r}, expected the voice state")
        if not r["stops"]:
            fails.append("listening did not hold the screensaver; the muted no-hold check proves nothing")

        # listening -> idle with mute on: back to muted, and the hold stops
        r = case("idle", "on")
        if "muted" not in cls(r) or "listening" in cls(r):
            fails.append(f"listening then idle, mute on: ring class {r['cls']!r}, expected 'on muted'")
        if r["holds"] or r["stops"]:
            fails.append(f"after listening, muted still held the screensaver ({r['stops']} stops)")

        # processing with mute on: one state token only, so the red never mixes into the spinner
        r = case("processing", "on")
        if cls(r) != ["on", "processing"]:
            fails.append(f"mute on, satellite processing: ring class {r['cls']!r}, expected exactly 'on processing'")

        # mute off while listening: the voice state stays, with no muted token
        r = case("listening", "off")
        if cls(r) != ["on", "listening"]:
            fails.append(f"mute off, satellite listening: ring class {r['cls']!r}, expected exactly 'on listening'")

        # listening -> idle with mute off: no ring
        r = case("idle", "off")
        if "on" in cls(r):
            fails.append(f"listening then idle, mute off: ring class {r['cls']!r}, expected no ring")

        page.goto("http://echo.test/echo-office/office?echo_ring=muted")
        page.add_script_tag(content=src)
        r = case("idle", "off")
        if "muted" not in (r["cls"] or "").split():
            fails.append(f"?echo_ring=muted: ring class {r['cls']!r}, expected 'on muted'")
        b.close()

    for f in fails:
        print("FAIL:", f)
    if fails:
        sys.exit(1)
    print("ok: muted shows a red ring, voice states win, no screensaver hold, ?echo_ring=muted forces it")


if __name__ == "__main__":
    main()
