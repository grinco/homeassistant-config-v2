"""Drive lovelace-dashboards/house-cards.js in a browser with a fake hass.

These cards actuate: a light, a room's target temperature. What is asserted is the service
call that leaves the card (or that none does), for every way a finger can touch it.
usage: python3 tests/dashboards/housecards.py
"""
import os
import sys

from playwright.sync_api import sync_playwright

JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "lovelace-dashboards", "house-cards.js")
SETUP = """
window.calls = []; window.fail = false;
window.loadCardHelpers = async () => ({createCardElement: (c) => { const e = document.createElement('p'); e.textContent = c.t; return e; }});
window.mk = (tag, config, states) => {
  document.body.innerHTML = ''; window.calls = [];
  const el = document.createElement(tag); el.style.cssText = 'display:block;width:180px';
  el.setConfig(config); document.body.append(el);
  window.hass = {states, callService: (d, s, data, t) => { calls.push([d + '.' + s, data, t && t.entity_id]); return window.fail ? Promise.reject(new Error('no')) : Promise.resolve(); }};
  el.hass = window.hass; window.el = el;
  el.addEventListener('hass-more-info', (e) => calls.push(['more-info', e.detail.entityId]));
};
window.set = (id, s) => { hass = {...hass, states: {...hass.states, [id]: s}}; el.hass = hass; };
window.L = (on, b, modes) => ({entity_id: 'light.a', state: on, attributes: {friendly_name: 'Lamp', brightness: b, supported_color_modes: modes || ['brightness']}});
window.N = (v, u) => ({entity_id: 'x', state: String(v), attributes: {unit_of_measurement: u || '°C', min: 16, max: 25, step: 0.5, friendly_name: 'n'}});
"""
CL = "{entity:'input_number.t', name:'Room', temperature:'sensor.t', humidity:'sensor.h', climate:['climate.z'], toggle:{entity:'input_boolean.f', name:'Filter', icon:'mdi:x'}}"
CS = "{'input_number.t': N(21), 'sensor.t': N(20.44), 'sensor.h': N(41.2, '%%'), 'climate.z': {state:'auto', attributes:{hvac_action:'%s'}}, 'input_boolean.f': {state:'off', attributes:{}}}"
OK = []


def case(name, got, want):
    OK.append(got == want)
    print("  %s  %s%s" % ("PASS" if got == want else "FAIL", name, "" if got == want else "\n        got %r\n        want %r" % (got, want)))


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 400, "height": 400})
        pg.set_content("<body></body>")
        pg.evaluate(SETUP)
        pg.add_script_tag(path=JS)
        calls = lambda: pg.evaluate("calls")
        text = lambda sel: pg.evaluate("s => el.shadowRoot.querySelector(s).textContent", sel)

        def light(state, x0=60, x1=None, y1=28, hold=0):
            pg.evaluate("s => mk('house-light', {entity:'light.a'}, {'light.a': eval(s)})", state)
            box = pg.locator("house-light").bounding_box()
            pg.mouse.move(box["x"] + x0, box["y"] + 28)
            pg.mouse.down()
            if x1 is not None:
                pg.mouse.move(box["x"] + x1, box["y"] + y1, steps=6)
            pg.wait_for_timeout(hold)
            pg.mouse.up()
            pg.wait_for_timeout(30)

        light("L('off')")
        case("a tap turns a dark light on", calls(), [["light.turn_on", {}, "light.a"]])
        light("L('on', 128)")
        case("a tap turns a lit light off", calls(), [["light.turn_off", {}, "light.a"]])
        light("L('on', 128)", 60, 105)
        case("a slide sets brightness once, on release, and does not also toggle", calls(),
             [["light.turn_on", {"brightness_pct": 75}, "light.a"]])
        light("L('off')", 120, 40)
        case("a slide to the left on a dark light does not turn it on", calls(), [])
        light("L('off')", 60, 105)
        case("... a slide to the right does, at that brightness", calls(), [["light.turn_on", {"brightness_pct": 25}, "light.a"]])
        pg.evaluate("mk('house-light', {entity:'light.a'}, {'light.a': L('on', 51)}); el.shadowRoot.querySelector('button').focus()")
        for _ in range(6):
            pg.keyboard.down("ArrowRight")     # held: the keyboard repeats
        pg.keyboard.up("ArrowRight")
        pg.wait_for_timeout(500)
        case("a held arrow key sends one final brightness, not one per repeat", calls(), [["light.turn_on", {"brightness_pct": 80}, "light.a"]])
        light("L('on', 128)", 100, 104, 90)
        case("a vertical move is a scroll: nothing is switched", calls(), [])
        light("L('on', 255, ['onoff'])", 60, 120)
        case("a light that cannot dim ignores a slide", calls(), [])
        light("L('on', 128)", hold=620)
        case("a hold opens the light's details and switches nothing", calls(), [["more-info", "light.a"]])
        light("L('unavailable')")
        case("a light that is not responding is not switched", calls(), [])
        case("... and says so", text(".s"), "Not responding")
        pg.evaluate("mk('house-light', {entity:'light.a'}, {'light.a': L('off')}); window.fail = true; el.shadowRoot.querySelector('button').click()")
        pg.wait_for_timeout(50)
        case("a refused command falls back to the real state", text(".s"), "Off")
        pg.evaluate("window.fail = false")

        pg.evaluate("mk('house-light', {entity:'light.a', size:'big'}, {'light.a': L('on', 128)})")
        case("a big light is a tile, its name under its icon", pg.evaluate("""() => {
          const r = (s) => el.shadowRoot.querySelector(s).getBoundingClientRect();
          return [r('button').height, r('.n').top >= r('.icon').bottom, r('.fill').width]; }"""), [120, True, 90])
        pg.evaluate("mk('house-climate', %s, %s)" % (CL, CS % "heating"))
        case("a heating room says so, with its humidity", text(".s"), "Heating, 41%")
        case("the ring shows the room, not the target", text(".ring"), "20.4")
        pg.evaluate("for (let i = 0; i < 3; i++) el.shadowRoot.querySelector('.up').click()")
        case("the target moves at once under the finger", text(".t"), "22.5°")
        case("... but nothing is sent while still tapping", calls(), [])
        pg.wait_for_timeout(900)
        case("three taps send one final value", calls(), [["input_number.set_value", {"value": 22.5}, "input_number.t"]])
        pg.evaluate("mk('house-climate', %s, %s); for (let i = 0; i < 20; i++) el.shadowRoot.querySelector('.up').click()" % (CL, CS % "idle"))
        pg.wait_for_timeout(900)
        case("the target stops at the helper's own maximum", calls(), [["input_number.set_value", {"value": 25}, "input_number.t"]])
        pg.evaluate("mk('house-climate', %s, %s); set('input_number.t', N('unavailable')); el.shadowRoot.querySelector('.up').click()" % (CL, CS % "idle"))
        pg.wait_for_timeout(900)
        case("an unavailable target sends nothing", calls(), [])
        thrown = []
        pg.on("pageerror", lambda e: thrown.append(str(e)))
        pg.evaluate("mk('house-climate', %s, %s); el.shadowRoot.querySelector('.up').click(); set('input_number.t', undefined); el.shadowRoot.querySelector('.up').click()" % (CL, CS % "idle"))
        pg.wait_for_timeout(900)
        case("a target removed between two taps does not break the row", thrown, [])
        pg.evaluate("mk('house-climate', %s, %s); el.shadowRoot.querySelector('.up').click(); el.remove()" % (CL, CS % "idle"))
        pg.wait_for_timeout(900)
        case("leaving the page right after a tap still sends it", calls(), [["input_number.set_value", {"value": 21.5}, "input_number.t"]])
        pg.evaluate("mk('house-climate', %s, %s); el.shadowRoot.querySelector('.tog').click()" % (CL, CS % "idle"))
        case("the round button toggles its own switch", calls(), [["homeassistant.toggle", {}, "input_boolean.f"]])

        pg.evaluate("mk('house-bars', {entities:[{entity:'sensor.a',name:'A'},{entity:'sensor.b',name:'B'},{entity:'sensor.c',name:'C'}]}, {'sensor.a': N(5,'W'), 'sensor.b': N(50,'W'), 'sensor.c': N('unavailable','W')})")
        case("the largest consumer comes first and a dead meter is not a zero", pg.evaluate("[...el.shadowRoot.querySelectorAll('button')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())"),
             ["B 50 W", "A 5 W", "C Not reporting"])

        pg.evaluate("localStorageOK = true; mk('house-tabs', {labels:['Down','Up'], cards:[{t:'one'},{t:'two'}]}, {})")
        pg.wait_for_timeout(50)
        shown = "[...el.shadowRoot.querySelectorAll('.pane')].map(p => getComputedStyle(p).display !== 'none')"
        case("on a phone one floor shows at a time", pg.evaluate(shown), [True, False])
        pg.evaluate("el.shadowRoot.querySelectorAll('button')[1].click()")
        case("a tap shows the other", pg.evaluate(shown), [False, True])
        pg.evaluate("el.style.width = '900px'")
        pg.wait_for_timeout(50)
        case("with width both floors show", pg.evaluate(shown), [True, True])

        # Who is signed in (2026-12-28, Access Guard 0.4.0): read from the action as the person looking,
        # never from a sensor, which every account can read.
        ACCESS = """(answer, opts = {}) => {
          document.body.innerHTML = ''; window.ws = []; window.answer = answer; window.refuse = opts.refuse;
          window.el = document.createElement('house-access'); el.style.cssText = 'display:block;width:' + (opts.width || 360) + 'px';
          el.setConfig({}); document.body.append(el);
          el.hass = {user: {is_admin: opts.admin !== false}, states: {'light.a': {attributes: {friendly_name: 'Lamp'}}},
            services: opts.old ? {access_guard: {}} : {access_guard: {get_details: {}}},
            callWS: (m) => { ws.push(m); return m.service === window.refuse ? Promise.reject({message: 'Pat is not an administrator'}) : Promise.resolve({response: window.answer}); }};
        }"""
        now = pg.evaluate("Date.now()")
        ago = lambda m: pg.evaluate("t => new Date(t).toISOString()", now - m * 60000)
        login = lambda h, active, **k: dict({"handle": h, "user": "Pat", "client": "iOS app", "origin": "home", "ip": "192.0.2.7",
                                             "country": None, "created": ago(9000), "last_used": ago(5 if active else 3000), "active": active}, **k)
        full = {"sessions": [login("aaaaaaaaaaaa", False, client="browser: old"), login("bbbbbbbbbbbb", True, origin="internet", country="CZ")],
                "bans": [{"ip": "203.0.113.9", "banned_at": ago(120), "origin": "internet", "country": "NL"}],
                "activity": [{"t": ago(3), "who": "Pat", "action": "light.turn_on", "target": "light.a"}],
                "alerts": [{"at": ago(60), "message": "Pat used <b>iOS</b>", "kind": "new_country"}], "admins_without_mfa": [{"user": "Sam", "user_id": "u"}]}
        empty = {"sessions": [], "bans": [], "activity": [], "alerts": [], "admins_without_mfa": []}

        def access(answer, **opts):
            pg.evaluate("([f, a, o]) => eval('(' + f + ')')(a, o)", [ACCESS, answer, opts])
            pg.wait_for_timeout(60)

        sent = lambda: [[m["service"], m.get("service_data")] for m in pg.evaluate("ws") if m["service"] != "get_details"]
        body = lambda: " ".join(pg.evaluate("el.shadowRoot.querySelector('.page').innerText").split())
        press = lambda sel: (pg.evaluate("s => el.shadowRoot.querySelector(s).click()", sel), pg.wait_for_timeout(60))
        access(full)
        case("the page asks Access Guard once, as the person looking", pg.evaluate("ws"),
             [{"type": "call_service", "domain": "access_guard", "service": "get_details", "service_data": {}, "return_response": True}])
        case("connected logins come first", pg.evaluate("[...el.shadowRoot.querySelectorAll('[data-login]')].map(e => e.dataset.login)"), ["bbbbbbbbbbbb", "aaaaaaaaaaaa"])
        case("a login says where it is from", "Internet, CZ, 192.0.2.7" in body(), True)
        case("an action names the thing, not its id", "Lamp" in body() and "light.a" not in body(), True)
        case("an administrator without a second factor is named", "Sam" in body(), True)
        case("text from a login is never markup", pg.evaluate("el.shadowRoot.querySelector('.page b')"), None)
        press("[data-login=aaaaaaaaaaaa] .ask")
        case("the first tap on Sign out only asks", sent(), [])
        pg.evaluate("el._load()"); pg.wait_for_timeout(60)
        case("a refresh does not take the question away", pg.evaluate("!!el.shadowRoot.querySelector('[data-login=aaaaaaaaaaaa] .do')"), True)
        press("[data-login=aaaaaaaaaaaa] .do")
        case("the second ends that login and no other", sent(), [["sign_out", {"handle": "aaaaaaaaaaaa"}]])
        case("... and the list is read again", pg.evaluate("ws[ws.length - 1].service"), "get_details")
        access(full)
        press("[data-ban] .ask"); press("[data-ban] .no")
        case("Cancel lifts no ban and takes the question away", [sent(), pg.evaluate("!el.shadowRoot.querySelector('.do')")], [[], True])
        press("[data-ban] .ask"); press("[data-ban] .do")
        case("a ban is lifted after the question", sent(), [["unban", {"ip": "203.0.113.9"}]])
        access(full)
        press("[data-ban] .ask")
        pg.evaluate("(() => { const b = el.shadowRoot.querySelector('[data-ban] .do'); b.click(); b.click(); })()"); pg.wait_for_timeout(60)
        case("a double tap sends one action", sent(), [["unban", {"ip": "203.0.113.9"}]])
        case("a card never set up can be removed", pg.evaluate("(() => { try { document.createElement('house-access').disconnectedCallback(); return ''; } catch (e) { return String(e); } })()"), "")
        access(dict(full, bans=[{"ip": "203.0.113.9", "banned_at": None, "origin": "internet", "country": None}]))
        case("a missing time is left out, not invented", "NaN" in body() or "null" in body(), False)
        access(full, refuse="sign_out")
        press("[data-login=aaaaaaaaaaaa] .ask"); press("[data-login=aaaaaaaaaaaa] .do")
        case("a refused sign-out says why", "Pat is not an administrator" in body(), True)
        access(full, admin=False)
        case("an account that is not an administrator is not even asked for", [pg.evaluate("ws.length"), body()], [0, "Only administrators can see who is signed in."])
        access(full, old=True)
        case("without the action the page says what is missing", [pg.evaluate("ws.length"), body()], [0, "Access Guard 0.4.0 or newer is not running."])
        access(full, refuse="get_details")
        case("a failed read shows the reason, not an empty house", "Pat is not an administrator" in body() and "Nobody" not in body(), True)
        access(empty)
        case("an empty answer says so", all(t in body() for t in ("Nobody is signed in.", "No banned addresses.", "No alerts.")), True)
        access(full)
        pg.evaluate("window.answer = {...answer, sessions: []}; el._load(); el.remove()"); pg.wait_for_timeout(60)
        case("leaving the page forgets what it showed", pg.evaluate("[el._data, el._timer, el.shadowRoot.querySelector('.page').innerText]"), [None, None, ""])
        access(full, width=360)
        case("nothing sticks out on a phone", pg.evaluate("el.shadowRoot.querySelector('.page').scrollWidth <= 360"), True)

        # Three cards drawn before card-mod loaded: one wants styling, one never did, and one
        # already has it. Home's weather card stayed bare on 3 of 5 loads (2026-12-22).
        pg.evaluate("""() => {
          document.body.innerHTML = ''; window.rebuilt = [];
          customElements.define('hui-card', class extends HTMLElement {});
          for (const [n, config, styled] of [['late', {card_mod: {style: 'x'}}, 0], ['plain', {}, 0], ['done', {card_mod: {style: 'x'}}, 1]]) {
            const h = document.createElement('hui-card'), c = document.createElement('div');
            h.config = config; h.append(c); c.attachShadow({mode: 'open'}).innerHTML = '<ha-card></ha-card>' + (styled ? '<card-mod></card-mod>' : '');
            c.addEventListener('ll-rebuild', () => { rebuilt.push(n); c.shadowRoot.append(document.createElement('card-mod')); });
            const wrap = document.createElement('div'); wrap.attachShadow({mode: 'open'}).append(h); document.body.append(wrap);
          }
          customElements.define('card-mod', class extends HTMLElement {});
        }""")
        pg.wait_for_timeout(2500)
        case("a styled card drawn before card-mod is redrawn, once, and no other", pg.evaluate("rebuilt"), ["late"])
        b.close()
    print("\n%d/%d passed" % (sum(OK), len(OK)))
    return 0 if all(OK) else 1


if __name__ == "__main__":
    sys.exit(main())
