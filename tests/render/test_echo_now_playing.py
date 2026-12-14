#!/usr/bin/env python3
"""The Echo screensaver's now-playing card must not hammer a cover that will not load.

`echo-now-playing` (lovelace-dashboards/echo-wall-screen.js) loads the album cover through
Home Assistant's media-player proxy, whose token changes on every state push. Review round 2
of the card found that a cover which keeps failing was refetched on every push, with a fresh
token each time, and logged a warning every time: unbounded on a 24/7 wall screen. It also
kept the old cover when the card was reconfigured to another entity.

This loads the module into a blank page in headless Chromium (no Home Assistant), feeds the
card eight playing states for one unloadable cover, then a new track, then a new entity:

- one cover is loaded at most 3 times and warned about once;
- a new track (a new `entity_picture`) is loaded again;
- changing the entity clears the cover.

    python3 tests/render/test_echo_now_playing.py
"""

import os
import sys

from playwright.sync_api import sync_playwright

MODULE = os.path.join(os.path.dirname(__file__), "..", "..", "lovelace-dashboards", "echo-wall-screen.js")

DRIVE = """
async () => {
  const warns = [];
  const ow = console.warn;
  console.warn = (...a) => { warns.push(a.join(' ')); };
  const c = document.createElement('echo-now-playing');
  c.setConfig({entity: 'media_player.x'});
  document.body.appendChild(c);
  const img = c.shadowRoot.querySelector('.cover');
  // entity_picture is the stable id; entity_picture_local is the proxied URL, re-tokened per push
  const state = (n, id) => ({ locale: {}, states: { 'media_player.x': { state: 'playing', attributes: {
      entity_picture: id, entity_picture_local: '/nope/' + id + '?token=' + n, media_title: 't' } } } });
  const settle = () => new Promise(r => setTimeout(r, 150));
  let loads = 0;
  for (let n = 0; n < 8; n++) {
    const before = img.getAttribute('src');
    c.hass = state(n, 'A');
    if (img.getAttribute('src') !== before) loads++;
    await settle();
  }
  const warned = warns.length;
  c.hass = state(99, 'B');
  const newTrack = img.getAttribute('src');
  await settle();
  c.setConfig({entity: 'media_player.y'});
  const afterSwap = img.getAttribute('src');
  console.warn = ow;
  return { loads, warned, newTrack, afterSwap };
}
"""


def main():
    src = open(MODULE).read()
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        page = b.new_page()
        page.goto("data:text/html,<body></body>")
        page.add_script_tag(content=src)
        r = page.evaluate(DRIVE)
        b.close()
    fails = []
    if r["loads"] != 3:
        fails.append(f"one failing cover was loaded {r['loads']} times, expected 3")
    if r["warned"] != 1:
        fails.append(f"one failing cover logged {r['warned']} warnings, expected 1")
    if not (r["newTrack"] or "").startswith("/nope/B"):
        fails.append(f"a new track was not loaded (src {r['newTrack']!r})")
    if r["afterSwap"] is not None:
        fails.append(f"changing the entity kept the old cover (src {r['afterSwap']!r})")
    for f in fails:
        print("FAIL:", f)
    if fails:
        sys.exit(1)
    print("ok: a failing cover is tried 3 times and warned once; new track reloads; entity change clears")


if __name__ == "__main__":
    main()
