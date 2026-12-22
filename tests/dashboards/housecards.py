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
