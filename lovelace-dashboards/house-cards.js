// Five small cards for the main dashboard (docs/self-maintaining-dashboards.md, "Redesign 2026-12").
// house-tabs   one tab per floor on a phone, all floors side by side when there is width.
//              Which tab is open is remembered by the browser, never shared with other phones.
// house-light  a light as one button: tap toggles, slide sets the brightness, hold opens details.
//              `size: big` is the same thing as a room-sized tile.
// house-climate  a room in one row: its temperature in a ring, its target with - and +, one switch.
// house-bars   who is using power now, largest first.
// house-access  who is signed in and from where (Access Guard); asked for as the person looking,
//              held only while the page is open. No sensor carries it: every account reads sensors.
(() => {
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  class HouseTabs extends HTMLElement {
    setConfig(config) {
      if (!Array.isArray(config.cards) || !config.cards.length) throw new Error('house-tabs needs cards');
      if (!Array.isArray(config.labels) || config.labels.length !== config.cards.length) throw new Error('house-tabs needs one label per card');
      this._config = config;
      this._key = 'house-tabs-' + (config['storage-id'] || 'default');
      let saved = 0;
      try { saved = parseInt(localStorage.getItem(this._key), 10) || 0; } catch (e) { /* private window */ }
      this._active = saved < config.cards.length ? saved : 0;
      this._build();
    }
    async _build() {
      const run = (this._run = (this._run || 0) + 1);
      const helpers = await window.loadCardHelpers();
      if (run !== this._run) return;
      if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block;container-type:inline-size}
        .bar{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:4px;padding:4px;border-radius:14px;background:var(--house-well);margin-bottom:8px}
        button{font:600 15px/1.2 var(--ha-font-family-body);height:44px;border:0;border-radius:11px;background:none;color:var(--secondary-text-color);cursor:pointer}
        button[aria-selected=true]{background:var(--house-sel);color:var(--primary-text-color)}
        button:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:-2px}
        h2{display:none;font:600 20px/1.2 var(--ha-font-family-heading);color:var(--primary-text-color);margin:4px 2px 12px}
        .pane:not(.open){display:none}
        .panes{align-items:start}
        @container (min-width: 600px){.bar{display:none}.panes{display:grid;grid-template-columns:repeat(${this._config.cards.length},minmax(0,1fr));gap:16px}.pane:not(.open){display:block}h2{display:block}}
        </style><div class="bar" role="tablist">${this._config.labels.map((l, i) => `<button role="tab" id="t${i}" aria-controls="p${i}">${esc(l)}</button>`).join('')}</div><div class="panes">${this._config.labels.map((l, i) => `<div class="pane" role="tabpanel" id="p${i}" aria-label="${esc(l)}"><h2>${esc(l)}</h2></div>`).join('')}</div>`;
      const panes = this.shadowRoot.querySelectorAll('.pane');
      this._cards = this._config.cards.map((c, i) => {
        const make = () => { const el = helpers.createCardElement(c); if (this._hass) el.hass = this._hass; return el; };
        const el = make();
        el.addEventListener('ll-rebuild', (ev) => { ev.stopPropagation(); const fresh = make(); this._cards[i].replaceWith(fresh); this._cards[i] = fresh; }, { once: true });
        panes[i].append(el);
        return el;
      });
      this.shadowRoot.querySelectorAll('button').forEach((b, i) => {
        b.addEventListener('click', () => this._show(i));
        b.addEventListener('keydown', (ev) => {
          const step = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
          if (!step) return;
          this._show((i + step + this._cards.length) % this._cards.length);
          this.shadowRoot.getElementById('t' + this._active).focus();
        });
      });
      this._show(this._active, false);
    }
    _show(i, save = true) {
      this._active = i;
      if (save) try { localStorage.setItem(this._key, i); } catch (e) { /* private window */ }
      this.shadowRoot.querySelectorAll('button').forEach((b, n) => { b.setAttribute('aria-selected', n === i); b.tabIndex = n === i ? 0 : -1; });
      this.shadowRoot.querySelectorAll('.pane').forEach((p, n) => p.classList.toggle('open', n === i));
    }
    set hass(hass) { this._hass = hass; (this._cards || []).forEach((c) => { c.hass = hass; }); }
    getCardSize() { return 6; }
    getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  }

  // The dashboard's typeface, served from /config/www/house. Google Fonts would tell Google when we look.
  if (!document.getElementById('house-font')) {
    const f = document.createElement('style');
    f.id = 'house-font';
    f.textContent = "@font-face{font-family:Figtree;font-weight:300 900;font-display:swap;src:url(/local/house/figtree-ext.woff2) format('woff2');unicode-range:U+0100-02BA,U+1E00-1E9F,U+20A0-20AB,U+20AD-20C0}@font-face{font-family:Figtree;font-weight:300 900;font-display:swap;src:url(/local/house/figtree.woff2) format('woff2');unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122}";
    document.head.append(f);
  }

  const num = (s) => { const v = s ? parseFloat(s.state) : NaN; return Number.isFinite(v) ? v : null; };
  const moreInfo = (el, entityId) => el.dispatchEvent(new CustomEvent('hass-more-info', { bubbles: true, composed: true, detail: { entityId } }));

  const SLOP = 8;
  class HouseLight extends HTMLElement {
    setConfig(config) {
      if (!config.entity || !config.entity.startsWith('light.')) throw new Error('house-light needs a light');
      this._config = config;
      if (this.shadowRoot) { this._render(); return; }
      this.attachShadow({ mode: 'open' }).innerHTML = `<style>
        :host{display:block}
        button{position:relative;overflow:hidden;box-sizing:border-box;width:100%;height:56px;display:flex;align-items:center;gap:10px;padding:0 10px 0 8px;border:0;border-radius:var(--ha-card-border-radius,14px);background:var(--ha-card-background);color:var(--primary-text-color);font-family:var(--ha-font-family-body);text-align:left;cursor:pointer;touch-action:pan-y;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent}
        button:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:2px}
        button>*{position:relative;pointer-events:none}
        .fill{position:absolute;inset:0 auto 0 0;width:0;background:var(--house-fill)}
        .icon{flex:none;width:40px;height:40px;border-radius:50%;display:grid;place-items:center;background:var(--house-well);color:var(--secondary-text-color)}
        ha-state-icon,ha-icon{--mdc-icon-size:22px}
        .text{min-width:0;flex:1}
        .n,.s{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .n{font-size:15px;font-weight:600;line-height:1.25}
        .s{font-size:14px;line-height:1.25;color:var(--secondary-text-color)}
        .on{background:var(--house-on);color:var(--house-on-ink)}
        .on .s{color:var(--house-on-mut)}
        .on .icon{background:var(--house-lamp-bg);color:var(--house-lamp)}
        .gone{opacity:.55}
        .big{height:120px;padding:10px 12px 11px;flex-direction:column;align-items:flex-start;justify-content:space-between}
        .big .icon{width:46px;height:46px}.big ha-state-icon,.big ha-icon{--mdc-icon-size:26px}
        .big .text{flex:none;max-width:100%}.big .n{font-size:16px}
        </style><button><span class="fill"></span><span class="icon"></span><span class="text"><div class="n"></div><div class="s"></div></span></button>`;
      this._btn = this.shadowRoot.querySelector('button');
      this._wire();
    }
    get _st() { return this._hass && this._hass.states[this._config.entity]; }
    get _dims() { const m = (this._st && this._st.attributes.supported_color_modes) || []; return m.some((x) => x !== 'onoff' && x !== 'unknown'); }
    get _pct() { const s = this._st; return !s || s.state !== 'on' ? 0 : s.attributes.brightness == null ? 100 : Math.max(1, Math.round(s.attributes.brightness / 2.55)); }
    set hass(hass) {
      const old = this._st;
      this._hass = hass;
      if (this._st !== old && this._want != null && Math.abs(this._pct - this._want) <= 1) this._settle();
      if (this._st !== old || !this._drawn) this._render();
    }
    _settle() { clearTimeout(this._timer); this._want = null; }
    // Show the asked-for value at once; if the light never confirms, fall back to the truth.
    _ask(pct, service, data) {
      this._want = pct;
      clearTimeout(this._timer);
      this._timer = setTimeout(() => { this._want = null; this._render(); }, 4000);
      this._render();
      Promise.resolve(this._hass.callService('light', service, data || {}, { entity_id: this._config.entity })).catch(() => { this._settle(); this._render(); });
    }
    _render() {
      const s = this._st;
      if (!this._hass || !this._btn) return;
      this._drawn = true;
      const gone = !s || s.state === 'unavailable' || s.state === 'unknown';
      const pct = this._drag != null ? this._drag : this._want != null ? this._want : this._pct;
      const on = !gone && pct > 0;
      const q = (c) => this.shadowRoot.querySelector(c);
      const name = this._config.name || (s && (this._hass.formatEntityName ? this._hass.formatEntityName(s, [{ type: 'entity' }]) : '') || (s && s.attributes.friendly_name)) || this._config.entity;
      const word = gone ? 'Not responding' : on ? (this._dims ? pct + '%' : 'On') : 'Off';
      this._btn.className = (on ? 'on' : '') + (gone ? ' gone' : '') + (this._config.size === 'big' ? ' big' : '');
      q('.fill').style.width = on && this._dims ? pct + '%' : 0;
      q('.n').textContent = name;
      q('.s').textContent = word;
      this._btn.setAttribute('aria-pressed', on);
      this._btn.setAttribute('aria-label', name + ', ' + word);
      const ic = q('.icon');
      if (this._config.icon) { if (!ic.firstChild) { ic.append(document.createElement('ha-icon')); } ic.firstChild.icon = this._config.icon; }
      else if (s) { if (!ic.firstChild) ic.append(document.createElement('ha-state-icon')); ic.firstChild.hass = this._hass; ic.firstChild.stateObj = s; }
    }
    _toggle() { const on = (this._want != null ? this._want : this._pct) > 0; this._ask(on ? 0 : 100, on ? 'turn_off' : 'turn_on'); }
    _more() { moreInfo(this, this._config.entity); }
    _wire() {
      const b = this._btn;
      let start = null, held = false, timer = 0;
      const end = () => { clearTimeout(timer); start = null; this._drag = null; };
      b.addEventListener('pointerdown', (ev) => {
        if (ev.button) return;
        held = false;
        start = { x: ev.clientX, y: ev.clientY, pct: this._want != null ? this._want : this._pct };
        timer = setTimeout(() => { if (start && this._drag == null) { held = true; start = null; this._more(); } }, 500);
      });
      b.addEventListener('pointermove', (ev) => {
        if (!start) return;
        const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
        if (this._drag == null) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) < SLOP) return;
          clearTimeout(timer);
          if (Math.abs(dy) >= Math.abs(dx) || !this._dims) { start = null; held = true; return; }  // a scroll, not a slide
          b.setPointerCapture(ev.pointerId);
        }
        // 0 only for a dark light slid to the left: nothing to dim, so it stays dark.
        this._drag = Math.max(start.pct ? 1 : 0, Math.min(100, Math.round(start.pct + (dx / b.clientWidth) * 100)));
        this._render();
      });
      b.addEventListener('pointerup', () => {
        const to = this._drag;
        end();
        if (to != null) { held = true; if (to) this._ask(to, 'turn_on', { brightness_pct: to }); else this._render(); }
      });
      b.addEventListener('pointercancel', () => { end(); this._render(); });
      b.addEventListener('contextmenu', (ev) => ev.preventDefault());
      // A click also comes from the keyboard; after a slide, a hold or a scroll it is not one.
      b.addEventListener('click', () => { if (held) { held = false; return; } if (this._st && this._st.state !== 'unavailable') this._toggle(); });
      b.addEventListener('keydown', (ev) => {
        held = false;
        const step = { ArrowRight: 10, ArrowLeft: -10 }[ev.key];
        if (!step || !this._dims) return;
        ev.preventDefault();
        const to = Math.max(1, Math.min(100, (this._want != null ? this._want : this._pct) + step));
        this._settle();
        this._want = to;
        this._render();
        this._timer = setTimeout(() => this._ask(to, 'turn_on', { brightness_pct: to }), 250);  // a held key repeats
      });
    }
    getCardSize() { return this._config.size === 'big' ? 2 : 1; }
    getGridOptions() { return { columns: 6, rows: this._config.size === 'big' ? 2 : 1 }; }
  }

  class HouseClimate extends HTMLElement {
    setConfig(config) {
      if (!config.name) throw new Error('house-climate needs a name');
      this._config = config;
      if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block}
        .row{box-sizing:border-box;min-height:60px;display:flex;align-items:center;gap:10px;padding:7px 8px;border-radius:var(--ha-card-border-radius,14px);background:var(--ha-card-background);color:var(--primary-text-color);font-family:var(--ha-font-family-body)}
        button{font:inherit;color:inherit;border:0;background:none;padding:0;cursor:pointer;-webkit-tap-highlight-color:transparent}
        button:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:1px}
        .ring{flex:none;box-sizing:border-box;width:46px;height:46px;border-radius:50%;border:2px solid var(--house-well);font-size:14px;font-weight:600}
        .heat{border-color:var(--house-heat)}.cool{border-color:var(--house-blue)}
        .text{flex:1;min-width:0;text-align:left}
        .n,.s{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.25}
        .n{font-size:16px;font-weight:600}.s{font-size:14px;color:var(--secondary-text-color)}
        .step{flex:none;display:flex;align-items:center;height:46px;border-radius:23px;background:var(--house-well)}
        .step button{width:36px;height:46px;display:grid;place-items:center;border-radius:23px}
        .t{min-width:40px;text-align:center;font-size:16px;font-weight:600}
        .tog{flex:none;width:46px;height:46px;border-radius:50%;display:grid;place-items:center;background:var(--house-well);color:var(--secondary-text-color)}
        .tog.on{background:var(--house-blue);color:#fff}
        .off .step{opacity:.55}
        ha-icon{--mdc-icon-size:22px}[hidden]{display:none!important}
        </style><div class="row"><button class="ring"></button><button class="text"><div class="n"></div><div class="s"></div></button>
        <div class="step"><button class="down"><ha-icon icon="mdi:minus"></ha-icon></button><span class="t"></span><button class="up"><ha-icon icon="mdi:plus"></ha-icon></button></div><button class="tog"><ha-icon></ha-icon></button></div>`;
      const q = (c) => this.shadowRoot.querySelector(c);
      q('.n').textContent = config.name;
      q('.up').onclick = () => this._step(1);
      q('.down').onclick = () => this._step(-1);
      q('.up').setAttribute('aria-label', config.name + ', warmer');
      q('.down').setAttribute('aria-label', config.name + ', cooler');
      q('.step').hidden = !config.entity;
      q('.tog').hidden = !config.toggle;
      if (config.toggle) {
        q('.tog ha-icon').setAttribute('icon', config.toggle.icon);
        q('.tog').onclick = () => this._hass.callService('homeassistant', 'toggle', {}, { entity_id: config.toggle.entity });
      }
      q('.ring').onclick = () => config.temperature && moreInfo(this, config.temperature);
      q('.text').onclick = () => {
        if (!config.page) return moreInfo(this, config.temperature || config.entity);
        history.pushState(null, '', config.page);
        window.dispatchEvent(new CustomEvent('location-changed', { detail: { replace: false } }));
      };
    }
    set hass(hass) {
      this._hass = hass;
      const t = num(hass.states[this._config.entity]);
      if (this._want != null && !this._timer && t === this._want) this._want = null;
      this._render();
    }
    _step(dir) {
      const s = this._hass.states[this._config.entity], now = this._want != null ? this._want : num(s);
      if (now == null || !s) return;
      const a = s.attributes, step = a.step || 0.5;
      this._want = Math.min(a.max ?? 30, Math.max(a.min ?? 5, Math.round((now + dir * step) * 100) / 100));
      clearTimeout(this._timer);
      this._timer = setTimeout(() => this._send(), 700);
      this._render();
    }
    _send() {
      clearTimeout(this._timer);
      this._timer = null;
      if (this._want == null) return;
      const drop = () => { if (!this._timer) { this._want = null; this._render(); } };
      setTimeout(drop, 4000);
      Promise.resolve(this._hass.callService('input_number', 'set_value', { value: this._want }, { entity_id: this._config.entity })).catch(drop);
    }
    disconnectedCallback() { if (this._timer) this._send(); }
    _render() {
      const c = this._config, S = this._hass.states, q = (x) => this.shadowRoot.querySelector(x);
      const temp = num(S[c.temperature]), hum = num(S[c.humidity]), target = this._want != null ? this._want : num(S[c.entity]);
      let heat = false, cool = false, dry = false, fan = false;
      for (const id of c.climate || []) {
        const s = S[id];
        if (!s || ['unavailable', 'unknown', 'off'].includes(s.state)) continue;
        const a = s.attributes.hvac_action || { heat: 'heating', cool: 'cooling', dry: 'drying', fan_only: 'fan' }[s.state];
        heat = heat || a === 'heating' || a === 'preheating'; cool = cool || a === 'cooling'; dry = dry || a === 'drying'; fan = fan || a === 'fan';
      }
      q('.ring').textContent = temp == null ? '–' : temp.toFixed(1);
      q('.ring').className = 'ring' + (heat ? ' heat' : cool ? ' cool' : '');
      q('.ring').setAttribute('aria-label', c.name + ', ' + (temp == null ? 'no reading' : temp.toFixed(1) + ' degrees'));
      const word = heat && cool ? 'Heating + cooling' : heat ? 'Heating' : cool ? 'Cooling' : dry ? 'Drying' : fan ? 'Fan' : '';
      q('.s').textContent = [c.note, word, hum == null ? '' : Math.round(hum) + '%'].filter(Boolean).join(', ') || '\u00a0';
      q('.t').textContent = target == null ? '–' : target + '°';
      q('.row').classList.toggle('off', !!c.note);
      if (c.toggle) {
        const on = (S[c.toggle.entity] || {}).state === 'on';
        q('.tog').className = 'tog' + (on ? ' on' : '');
        q('.tog').setAttribute('aria-pressed', on);
        q('.tog').setAttribute('aria-label', c.name + ', ' + c.toggle.name);
        q('.tog').title = c.toggle.name;
      }
    }
    getCardSize() { return 1; }
    getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  }

  class HouseBars extends HTMLElement {
    setConfig(config) {
      if (!Array.isArray(config.entities)) throw new Error('house-bars needs entities');
      this._config = config;
      if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block}
        .box{padding:6px 0;border-radius:var(--ha-card-border-radius,14px);background:var(--ha-card-background)}
        button{box-sizing:border-box;width:100%;min-height:36px;display:grid;grid-template-columns:minmax(0,8.5em) minmax(0,1fr) 5.6em;align-items:center;gap:10px;padding:0 14px;border:0;background:none;color:var(--primary-text-color);font:15px/1.25 var(--ha-font-family-body);text-align:left;cursor:pointer}
        button:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:-2px;border-radius:10px}
        .n{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .v{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
        .none .v{font-weight:400;font-size:13px;color:var(--secondary-text-color)}
        .bar{display:block;height:8px;min-width:4px;border-radius:4px;background:var(--house-blue)}
        </style><div class="box"></div>`;
    }
    set hass(hass) {
      const rows = this._config.entities.map((e) => ({ ...e, v: num(hass.states[e.entity]) })).sort((a, b) => (b.v ?? -1) - (a.v ?? -1));
      const sig = JSON.stringify(rows);
      if (sig === this._sig) return;
      this._sig = sig;
      const max = Math.max(1, ...rows.map((r) => r.v || 0)), box = this.shadowRoot.querySelector('.box');
      while (box.children.length < rows.length) { const b = document.createElement('button'); b.innerHTML = '<span class="n"></span><span><span class="bar"></span></span><span class="v"></span>'; b.onclick = () => moreInfo(this, b.dataset.id); box.append(b); }
      while (box.children.length > rows.length) box.lastChild.remove();
      rows.forEach((r, i) => {
        const b = box.children[i];
        b.dataset.id = r.entity;
        b.className = r.v == null ? 'none' : '';
        b.querySelector('.n').textContent = r.name;
        b.querySelector('.v').textContent = r.v == null ? 'Not reporting' : Math.round(r.v) + ' W';
        const bar = b.querySelector('.bar');
        bar.style.width = ((r.v || 0) / max) * 100 + '%';
        bar.hidden = r.v == null;
        bar.style.display = r.v == null ? 'none' : '';
      });
    }
    getCardSize() { return this._config.entities.length / 2; }
    getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  }

  const ORIGIN = { home: ['mdi:home', 'Home'], 'home via internet': ['mdi:home-export-outline', 'Home, over the internet'], tailscale: ['mdi:vpn', 'Tailscale'], 'add-on': ['mdi:puzzle', 'App on this server'], internet: ['mdi:earth', 'Internet'], 'no address': ['mdi:help-network-outline', 'Address unknown'], 'never used': ['mdi:sleep', ''] };
  const DOING = { light: 'mdi:lightbulb', switch: 'mdi:toggle-switch', climate: 'mdi:thermostat', cover: 'mdi:window-shutter', media_player: 'mdi:play-circle', lock: 'mdi:lock', alarm_control_panel: 'mdi:shield-home', access_guard: 'mdi:logout', script: 'mdi:script-text', automation: 'mdi:robot', scene: 'mdi:palette', fan: 'mdi:fan', vacuum: 'mdi:robot-vacuum' };
  const since = (iso) => {
    const min = Math.round((Date.now() - Date.parse(iso)) / 60000);
    if (!Number.isFinite(min)) return '';
    return min < 1 ? 'just now' : min < 60 ? min + ' min ago' : min < 2880 ? Math.round(min / 60) + ' h ago' : Math.round(min / 1440) + ' days ago';
  };
  class HouseAccess extends HTMLElement {
    setConfig(config) {
      this._config = config;
      this._ask = null; this._error = '';
      if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block;container-type:inline-size;font:15px/1.3 var(--ha-font-family-body);color:var(--primary-text-color)}
        .page{display:grid;gap:22px 16px;grid-template-columns:minmax(0,1fr);align-items:start}
        @container (min-width: 760px){.page{grid-template-columns:repeat(2,minmax(0,1fr))}.wide{grid-column:1/-1}}
        h2{font:600 18px/1.2 var(--ha-font-family-heading);margin:0 2px 8px}
        .box{border-radius:var(--ha-card-border-radius,14px);background:var(--ha-card-background);padding:4px 0}
        .row{display:grid;grid-template-columns:24px minmax(0,1fr) auto;align-items:center;gap:2px 12px;min-height:52px;box-sizing:border-box;padding:6px 8px 6px 14px}
        ha-icon{--mdc-icon-size:22px;color:var(--secondary-text-color)}
        .on ha-icon{color:var(--house-green)} .far ha-icon,.warn ha-icon{color:var(--house-heat)}
        .n{font-weight:600;overflow-wrap:anywhere} .s{display:block;font-size:13px;color:var(--secondary-text-color);overflow-wrap:anywhere}
        .q{grid-column:2/-1;display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:13px;padding-bottom:4px}
        .q span{flex:1 1 100%} .q .no{margin-left:auto}
        button{font:600 14px/1 var(--ha-font-family-body);min-height:44px;padding:0 14px;border:0;border-radius:11px;background:var(--house-well);color:var(--primary-text-color);cursor:pointer}
        button.do{background:var(--error-color,#c62828);color:#fff}
        button:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:-2px}
        .none{padding:14px;color:var(--secondary-text-color)}
        .src{font-size:12px;color:var(--secondary-text-color);margin:8px 2px 0} .src a{color:inherit}
        </style><div class="page"></div>`;
      this.shadowRoot.querySelector('.page').onclick = (ev) => {
        const b = ev.target.closest('button');
        if (!b) return;
        const row = b.closest('.row'), key = row.dataset.login || row.dataset.ban;
        if (b.className === 'do') this._act(row.dataset.login ? ['sign_out', { handle: key }] : ['unban', { ip: key }]);
        else { this._ask = b.className === 'ask' ? key : null; this._render(key); }
      };
    }
    set hass(hass) {
      const first = !this._hass;
      this._hass = hass;
      if (first && this.isConnected) this._start();
    }
    connectedCallback() { if (this._hass) this._start(); }
    // Names and addresses are not kept once the page is left.
    disconnectedCallback() {
      clearInterval(this._timer); this._timer = null; this._run = (this._run || 0) + 1;
      this._data = null; this._ask = null; this._error = '';
      if (this.shadowRoot) this.shadowRoot.querySelector('.page').innerHTML = '';
    }
    _start() {
      clearInterval(this._timer);
      this._timer = setInterval(() => { if (!document.hidden) this._load(); }, 30000);
      this._load();
    }
    _call(service, data) {
      return this._hass.callWS({ type: 'call_service', domain: 'access_guard', service, service_data: data, ...(service === 'get_details' ? { return_response: true } : {}) });
    }
    async _load(keep) {
      const h = this._hass, run = (this._run = (this._run || 0) + 1);
      // Access Guard refuses such an account by itself; this only spares it an error.
      const cannot = !h.user || !h.user.is_admin ? 'Only administrators can see who is signed in.'
        : !(h.services && h.services.access_guard && h.services.access_guard.get_details) ? 'Access Guard 0.4.0 or newer is not running.' : '';
      if (cannot) { this._data = null; this._error = cannot; this._render(); return; }
      let data = null, error = '';
      try { data = (await this._call('get_details', {})).response; } catch (e) { error = 'Could not read the logins: ' + ((e && e.message) || 'no answer') + '.'; }
      if (run !== this._run) return;      // left the page, or a newer read is on its way
      if (data) this._data = data;
      if (!keep || error) this._error = error;
      this._render();
    }
    async _act([service, data]) {
      if (this._busy) return;      // the button stays under the finger until the answer comes
      this._busy = true; this._ask = null;
      let error = '';
      try { await this._call(service, data); } catch (e) { error = (service === 'unban' ? 'Not unbanned: ' : 'Not signed out: ') + ((e && e.message) || 'no answer') + '.'; }
      this._busy = false;
      if (!this.isConnected) return;
      this._error = error;
      await this._load(true);
    }
    _row(r) {
      const asked = r.key && this._ask === r.key;
      return `<div class="row ${r.cls || ''}"${r.key ? ` data-${r.kind}="${esc(r.key)}"` : ''}><ha-icon icon="${r.icon}"></ha-icon><div><span class="n">${esc(r.name)}</span><span class="s">${esc(r.sub.filter(Boolean).join(', '))}</span></div>`
        + (r.key && !asked ? `<button class="ask" aria-label="${esc(r.verb + ': ' + r.name)}">${r.verb}</button>` : '<span></span>')
        + (asked ? `<div class="q"><span>${esc(r.ask)}</span><button class="no">Cancel</button><button class="do">${r.verb}</button></div>` : '') + '</div>';
    }
    _render(focus) {
      const page = this.shadowRoot.querySelector('.page'), d = this._data, S = this._hass.states;
      const none = (t) => `<div class="none">${t}</div>`;
      const box = (title, rows, empty, cls, after) => `<section class="${cls || ''}"><h2>${title}</h2><div class="box">${rows.length ? rows.map((r) => this._row(r)).join('') : none(empty)}</div>${after || ''}</section>`;
      const error = this._error ? `<div class="box wide" role="alert">${none(esc(this._error))}</div>` : '';
      if (!d) { page.innerHTML = error; return; }
      const where = (r) => [(ORIGIN[r.origin] || ['', r.origin])[1], r.country, r.ip];
      const logins = [...(d.sessions || [])].sort((a, b) => String(b.last_used || '').localeCompare(String(a.last_used || ''))).map((r) => ({
        kind: 'login', key: r.handle, verb: 'Sign out', icon: (ORIGIN[r.origin] || ['mdi:account'])[0], cls: r.origin === 'internet' ? 'far' : r.active ? 'on' : '',
        name: r.user + ', ' + r.client, sub: [r.active ? 'Connected now' : r.last_used ? 'Used ' + since(r.last_used) : 'Never used', ...where(r)],
        ask: 'Ends this login only. ' + r.user + ' can sign in again.' }));
      const bans = (d.bans || []).map((b) => ({ kind: 'ban', key: b.ip, verb: 'Unban', icon: 'mdi:shield-lock', cls: b.origin === 'internet' ? 'far' : '', name: b.ip,
        sub: [...where(b).slice(0, 2), 'banned ' + since(b.banned_at)], ask: 'This address can try to sign in again.' }));
      const alerts = (d.alerts || []).map((a) => ({ icon: 'mdi:alert-outline', cls: 'warn', name: a.message, sub: [since(a.at)] }));
      const names = (t) => (t || '').split(', ').map((id) => (S[id] && S[id].attributes.friendly_name) || id).join(', ');
      const did = (d.activity || []).map((a) => { const [dom, act] = String(a.action).split('.'); return { icon: DOING[dom] || 'mdi:gesture-tap', name: a.who + ', ' + (dom + ' ' + act).replace(/_/g, ' '), sub: [names(a.target), since(a.t)] }; });
      const mfa = (d.admins_without_mfa || []).map((u) => ({ icon: 'mdi:shield-alert-outline', cls: 'warn', name: u.user, sub: ['Administrator who signs in with a password alone'] }));
      page.innerHTML = error + (mfa.length ? box('No second factor', mfa, '', 'wide') : '')
        + box('Logins', logins, 'Nobody is signed in.', '', '<p class="src">Countries by <a href="https://db-ip.com" target="_blank" rel="noreferrer">DB-IP</a></p>')
        + `<div style="display:grid;gap:22px">${box('Alerts', alerts, 'No alerts.')}${box('Banned addresses', bans, 'No banned addresses.')}${box('Recent activity', did, 'Nothing yet.')}</div>`;
      if (focus) { const row = [...page.querySelectorAll('.row')].find((r) => (r.dataset.login || r.dataset.ban) === focus), b = row && row.querySelector('.no, .ask'); if (b) b.focus(); }
    }
    getCardSize() { return 12; }
    getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  }

  const def = (n, c) => { if (!customElements.get(n)) customElements.define(n, c); };
  def('house-tabs', HouseTabs);
  def('house-light', HouseLight);
  def('house-climate', HouseClimate);
  def('house-bars', HouseBars);
  def('house-access', HouseAccess);

  // card-mod styles only cards created after it has loaded. On a slow start Home draws first, and
  // the weather card stays without its picture until the next reload. Ask those cards to redraw.
  const restyle = (root) => root.querySelectorAll('*').forEach((e) => {
    const card = e.localName === 'hui-card' && e.config && e.config.card_mod && e.firstElementChild, r = card && card.shadowRoot;
    if (r && r.querySelector('ha-card') && !r.querySelector('card-mod')) card.dispatchEvent(new Event('ll-rebuild'));
    if (e.shadowRoot) restyle(e.shadowRoot);
  });
  customElements.whenDefined('card-mod').then(() => [300, 1500, 4000].forEach((ms) => setTimeout(() => restyle(document), ms)));
})();
