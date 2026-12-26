"""Render a CANDIDATE dashboard against the live house, without writing anything to it.

usage: preview.py <storage dir> <out prefix> <path>[@width[xheight]][+dark] ...
       a wall screen (a dashboard with a wallpanel: key) is drawn at the Echo Show 5's page
       size unless told otherwise, and fails the run if it is taller than its screen

The browser logs in as the guest user (as render.py does) and talks to the live Home
Assistant, but these answers are swapped on their way to the page: the dashboard config
(from the <storage dir>/lovelace.* the path names), the theme in lovelace-dashboards/house-theme.yaml
and the resource
list, so the cards in lovelace-dashboards/house-cards.js load the way Home Assistant loads them. Live states, draft design.

Camera pictures are never photographed: they are covered in the shot, and the script prints
whether each one loaded instead. The house's cameras look at people.
"""
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import yaml
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, os.pardir, os.pardir, "lovelace-dashboards")
HA = os.environ.get("HA_URL", "http://localhost:8123")
TOKEN = os.environ.get("HA_TOKEN") or open(os.path.expanduser("~/guest.key")).read().strip()
SETTLE = float(os.environ.get("PREVIEW_SETTLE", "10"))

# Commands that change something. Refused here, so "writes nothing" does not rest on the cards.
WRITES = re.compile(r"^(call_service|fire_event|execute_script)$|/(save|create|update|delete|remove|set\w*|reorder|import)$|^assist_pipeline/run$")

PROBE = """
() => {
  const out = {errors: [], cameras: [], clipped: [], height: 0};
  const walk = (root, host) => {
    for (const el of root.querySelectorAll('*')) {
      const t = el.tagName.toLowerCase();
      if (t === 'hui-error-card' || t === 'hui-warning') out.errors.push((el.shadowRoot || el).textContent.trim().slice(0, 160));
      if (t === 'hui-image') {
        const img = (el.shadowRoot || el).querySelector('img');
        out.cameras.push((el.cameraImage || el.entity || 'image') + ' ' + (img && img.naturalWidth ? img.naturalWidth + 'px' : 'EMPTY'));
        if (el.cameraImage || /camera|image\\./.test(el.entity || '')) el.style.filter = 'brightness(0) opacity(.35)';
      }
      if (/^(name|status|state|label|reading)$/.test(el.id) && el.scrollWidth > el.clientWidth + 1 && el.textContent.trim())
        out.clipped.push(el.textContent.trim().slice(0, 60));
      if (el.shadowRoot) walk(el.shadowRoot, el);
    }
  };
  walk(document);
  out.height = document.documentElement.scrollHeight;
  return out;
}
"""


def shoot(job):
    storage, prefix, spec = job
    dark = spec.endswith("+dark")
    spec = spec[:-5] if dark else spec
    path, _, w = spec.partition("@")
    w, _, h = w.partition("x")
    board = path.strip("/").split("/")[0]
    cfg = json.load(open(os.path.join(storage, "lovelace." + board.replace("-", "_")), encoding="utf-8"))["data"]["config"]
    wall = bool(cfg.get("wallpanel"))
    width, height = int(w or (788 if wall else 390)), int(h or (394 if wall else 844))
    if wall:
        cfg["wallpanel"]["fullscreen"] = False   # a fullscreen window cannot be resized for the shot
    theme = yaml.safe_load(open(os.path.join(SRC, "house-theme.yaml"), encoding="utf-8"))
    asked, blocked = {}, []

    def route(ws):
        server = ws.connect_to_server()

        def up(msg):
            try:
                data = json.loads(msg)
            except ValueError:
                return server.send(msg)
            for m in data if isinstance(data, list) else [data]:
                if WRITES.search(m.get("type", "")):       # a draft card must not touch the house
                    ws.send(json.dumps({"id": m["id"], "type": "result", "success": False,
                                        "error": {"code": "preview", "message": "preview writes nothing"}}))
                    blocked.append(m["type"])
                    continue
                if m.get("type") == "lovelace/config" and (m.get("url_path") or "lovelace") == board:
                    asked[m["id"]] = "config"
                elif m.get("type") == "frontend/get_themes":
                    asked[m["id"]] = "themes"
                elif m.get("type") == "lovelace/resources":
                    asked[m["id"]] = "resources"
                server.send(json.dumps(m))

        def down(msg):
            try:
                data = json.loads(msg)
            except ValueError:
                return ws.send(msg)
            for m in data if isinstance(data, list) else [data]:
                kind = asked.get(m.get("id"))
                if kind == "config" and m.get("type") == "result":
                    m.update(success=True, result=cfg)
                    m.pop("error", None)
                elif kind == "resources" and m.get("result") is not None:
                    m["result"] = [x for x in m["result"] if "/house-cards.js" not in x["url"]] + [
                        {"id": "preview", "type": "module", "url": "/local/house/house-cards.js?preview"}]
                elif kind == "themes" and m.get("result"):
                    m["result"]["themes"].update(theme)
                elif kind == "themes" and m.get("type") == "event":
                    ((m.get("event") or {}).get("themes") or {}).update(theme)
            ws.send(json.dumps(data))
        ws.on_message(up)
        server.on_message(down)

    name = "%s%s-%d%s.png" % (prefix, path.strip("/").replace("/", "-"), width, "-dark" if dark else "")
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=1,
                            color_scheme="dark" if dark else "light")
        ctx.add_init_script("""
            localStorage.setItem('hassTokens', JSON.stringify({access_token: %s, token_type: 'Bearer',
              expires_in: 1e9, refresh_token: '', hassUrl: '%s', clientId: '%s/', expires: Date.now() + 1e12}));
            localStorage.setItem('dockedSidebar', JSON.stringify('always_hidden'));""" % (repr(TOKEN), HA, HA))
        page = ctx.new_page()
        for f in ("figtree", "figtree-ext"):   # not installed yet: serve the repo's copy
            page.route("**/local/house/%s.woff2" % f, lambda r: r.fulfill(
                path=os.path.join(SRC, "fonts", os.path.basename(r.request.url)), content_type="font/woff2"))
        page.route("**/local/house/house-cards.js*", lambda r: r.fulfill(
            path=os.path.join(SRC, "house-cards.js"), content_type="text/javascript"))
        page.route_web_socket("**/api/websocket", route)
        logs = []
        page.on("console", lambda m: logs.append(m.text[:200]) if m.type == "error" else None)
        page.on("pageerror", lambda e: logs.append("throw " + str(e)[:200]))
        page.goto(HA + path, wait_until="domcontentloaded")
        page.wait_for_timeout((SETTLE + 4) * 1000)   # not time.sleep: it would stall the socket handlers
        probe = page.evaluate(PROBE)
        if wall and probe["height"] > height:       # a wall screen must not scroll
            probe["errors"].append("page is %d px tall on a %d px screen" % (probe["height"], height))
        page.set_viewport_size({"width": width, "height": max(height, probe["height"])})   # the backdrop is fixed to the screen
        page.wait_for_timeout(1500)
        page.evaluate(PROBE)
        page.screenshot(path=name, full_page=True, animations="disabled", timeout=60000)
        b.close()
    return name, probe, logs + ["blocked: " + t for t in blocked]


def main():
    storage, prefix, specs = sys.argv[1], sys.argv[2], sys.argv[3:]
    bad = 0
    with ThreadPoolExecutor(3) as pool:
        for name, probe, logs in pool.map(shoot, [(storage, prefix, s) for s in specs]):
            print(name, probe["height"], "px")
            for k in ("errors", "clipped"):
                for x in probe[k]:
                    print("  %s: %s" % (k, x))
            if "security" in name:
                print("  pictures:", "; ".join(probe["cameras"]))
            for x in logs[:6]:
                print("  console:", x)
            bad += len(probe["errors"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
