// Echo Show wall screens (/echo-* dashboards only). Three jobs:
// 1. Toolbar space: WallPanel hides the toolbar, but HA 2026.12's own #view rule
//    (padding-top: var(--kiosk-header-height, header height) !important) outranks WallPanel's
//    padding reset. Set that variable to 10px on /echo-* paths: at 0 the
//    row of pills was cut off by the top of the screen.
// 2. Voice ring: a border ring around the screen while the Echo's assist satellite is
//    listening (pulsing), processing (sweeping) or responding (steady), as stock Alexa does.
//    While the ring shows, WallPanel's screensaver is stopped and its idle timer held, for at
//    most HOLD_MS per episode, so a satellite stuck in one state cannot keep the screen lit.
//    WallPanel internals used (read against v4.69.1): wallpanel-view's idleSince,
//    screensaverRunning(), stopScreensaver(fadeSeconds). Missing ones log one console warning.
//    Muted: the same ring in red, still, while the Echo's microphone is muted (MUTES), so
//    nobody talks to a deaf Echo. A voice state wins over it; it never holds the screensaver.
//    Test hook: ?echo_ring=listening|processing|responding|muted forces a state (render.py).
const ECHO_PREFIX = "/echo-";
const SATELLITES = { "/echo-office": "assist_satellite.vaca_3b916c3cd" };
const MUTES = { "/echo-office": "switch.vaca_3b916c3cd_mute" };
const COLOUR = "#1ec8ff";
const MUTED_COLOUR = "#ff3b30"; // red, as the stock Echo's light bar shows mic-off
const RING_STATES = ["listening", "processing", "responding"];
const HOLD_MS = 30000;

const onEcho = () => location.pathname.startsWith(ECHO_PREFIX);

const applyEchoPadding = () => {
  const root = document.documentElement.style;
  if (onEcho()) root.setProperty("--kiosk-header-height", "10px");
  else root.removeProperty("--kiosk-header-height");
};
applyEchoPadding();
window.addEventListener("location-changed", applyEchoPadding);
window.addEventListener("popstate", applyEchoPadding);

if (!window.__echoRingLoaded) {
  window.__echoRingLoaded = true;
  try {
    CSS.registerProperty({ name: "--echo-ring-a", syntax: "<angle>", inherits: false, initialValue: "0deg" });
  } catch (e) { /* already registered */ }

  const style = document.createElement("style");
  style.textContent = `
    /* above WallPanel's screensaver (z-index 1000, inside home-assistant's shadow root) */
    #echo-ring{--c:${COLOUR};position:fixed;inset:0;pointer-events:none;z-index:2147483000;opacity:0;transition:opacity .25s ease}
    #echo-ring.muted{--c:${MUTED_COLOUR}}
    #echo-ring.on{opacity:1}
    #echo-ring .band,#echo-ring .glow{position:absolute;inset:4px;border-radius:22px;box-sizing:border-box}
    #echo-ring .band{border:5px solid transparent;background:linear-gradient(var(--c),var(--c)) border-box;
      -webkit-mask:linear-gradient(#000 0 0) padding-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;
      mask:linear-gradient(#000 0 0) padding-box exclude,linear-gradient(#000 0 0)}
    #echo-ring .glow{box-shadow:inset 0 0 18px 2px ${COLOUR}80,0 0 6px ${COLOUR}66}
    /* muted can stay on for hours: still, and a smaller glow than the voice states */
    #echo-ring.muted .glow{box-shadow:inset 0 0 10px 1px ${MUTED_COLOUR}66}
    #echo-ring.listening .band,#echo-ring.listening .glow{animation:echo-breathe 1.2s ease-in-out infinite alternate}
    #echo-ring.processing .band{background:conic-gradient(from var(--echo-ring-a),${COLOUR}33,${COLOUR} 20%,${COLOUR}33 45%,${COLOUR} 70%,${COLOUR}33) border-box;
      animation:echo-spin 1.1s linear infinite}
    #echo-ring.processing .glow{opacity:.55}
    #echo-ring.responding .glow{opacity:.7}
    @keyframes echo-breathe{from{opacity:.55}to{opacity:1}}
    @keyframes echo-spin{to{--echo-ring-a:360deg}}
  `;
  const ring = document.createElement("div");
  ring.id = "echo-ring";
  ring.setAttribute("aria-hidden", "true");
  ring.innerHTML = '<div class="glow"></div><div class="band"></div>';

  const forScreen = (map) => {
    const path = location.pathname;
    const key = Object.keys(map).find((p) => path === p || path.startsWith(p + "/"));
    return key ? map[key] : null;
  };
  const stateOf = (id) => {
    const ha = document.querySelector("home-assistant");
    const st = ha && ha.hass && id && ha.hass.states[id];
    return st ? st.state : null;
  };
  const forced = () => new URLSearchParams(location.search).get("echo_ring");
  const currentState = () => {
    const f = forced();
    if (RING_STATES.includes(f) || f === "muted") return f;
    return stateOf(forScreen(SATELLITES));
  };
  const muted = () => stateOf(forScreen(MUTES)) === "on";
  const wallpanel = () => {
    const ha = document.querySelector("home-assistant");
    const main = ha && ha.shadowRoot && ha.shadowRoot.querySelector("home-assistant-main");
    return main && main.shadowRoot && main.shadowRoot.querySelector("wallpanel-view-container > wallpanel-view");
  };
  let warned = false;
  const holdScreensaver = () => {
    const wp = wallpanel();
    if (!wp || typeof wp.screensaverRunning !== "function" || typeof wp.stopScreensaver !== "function") {
      if (!warned && performance.now() > 10000) { warned = true; // not before WallPanel has loaded
        console.warn("echo-ring: WallPanel's wallpanel-view API not found; screensaver not held"); }
      return;
    }
    wp.idleSince = Date.now();
    if (wp.screensaverRunning()) wp.stopScreensaver(0.3);
  };

  // An episode starts when the ring comes on after at least REARM_MS off, so a satellite
  // flickering between states cannot restart the HOLD_MS window forever.
  const REARM_MS = 1000;
  let shown = null, activeSince = 0, offSince = 0;
  const tick = () => {
    const now = Date.now();
    const echo = onEcho();
    const state = echo ? currentState() : null;
    const active = RING_STATES.includes(state) ? state : null;
    // a voice state wins; otherwise a muted microphone shows, with no screensaver hold
    const show = active || (echo && (state === "muted" || muted()) ? "muted" : null);
    const voiceShown = RING_STATES.includes(shown) ? shown : null;
    if (active && !voiceShown && now - offSince >= REARM_MS) activeSince = now;
    if (active && now - activeSince < HOLD_MS) holdScreensaver();
    if (!active && voiceShown) offSince = now;
    if (show === shown) return;
    shown = show;
    if (!ring.isConnected) { document.head.appendChild(style); document.body.appendChild(ring); }
    ring.className = show ? `on ${show}` : "";
  };
  setInterval(tick, 150);
}

// 3. Now playing (screensaver card): the cover, the time, then title, artist and album in
//    fading greys. Used by WallPanel on /echo-* screens while the screen's player is playing:
//    { type: custom:echo-now-playing, entity: media_player.… }. Shows only the time otherwise.
//    A new cover fades in once it has loaded. Failure handling: see docs/self-maintaining-dashboards.md.
//    Test hook: ?echo_np shows the playing layout with whatever track the player last had.
if (!customElements.get("echo-now-playing")) {
  class EchoNowPlaying extends HTMLElement {
    setConfig(config) {
      if (!config.entity) throw new Error("echo-now-playing needs an entity");
      const changed = this._entity !== undefined && this._entity !== config.entity;
      this._entity = config.entity;
      this._preview = new URLSearchParams(location.search).has("echo_np");
      if (this.shadowRoot) {
        if (changed) {
          this._pic = this._failed = this._loading = "";
          this._tries = 0;
          this._img.classList.remove("shown");
          this._img.removeAttribute("src");
        }
        return;
      }
      const root = this.attachShadow({ mode: "open" });
      root.innerHTML = `<style>
        :host{display:block}
        .np{display:flex;align-items:center;gap:32px;padding:8px}
        .cover{width:208px;height:208px;flex:none;border-radius:12px;object-fit:cover;opacity:0;
          transition:opacity .8s ease}
        .cover.shown{opacity:1}
        .np.bare .cover,.np.nopic .cover{display:none}
        .text{min-width:0;max-width:440px}
        .time .ampm{font-size:.38em;font-weight:400;letter-spacing:0;margin-left:.25em;color:var(--secondary-text-color,#8a8a8a)}
        .time{font-size:72px;font-weight:300;line-height:1;letter-spacing:-1px;
          color:var(--primary-text-color,#d0d0d0);font-variant-numeric:tabular-nums}
        .title{font-size:26px;font-weight:500;margin-top:18px;color:var(--primary-text-color,#d0d0d0)}
        .artist{font-size:18px;margin-top:6px;color:var(--secondary-text-color,#8a8a8a)}
        .album{font-size:15px;margin-top:2px;color:#5c5c5c}
        .title,.artist,.album{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .np.bare .title,.np.bare .artist,.np.bare .album{display:none}
        @media (prefers-reduced-motion: reduce){.cover{transition:none}}
      </style><div class="np bare"><img class="cover" alt=""><div class="text">
        <div class="time"></div><div class="title"></div><div class="artist"></div><div class="album"></div>
      </div></div>`;
      this._img = root.querySelector(".cover");
      // no _tries reset here: the picId !== this._pic guard in set hass blocks a refetch while the id is unchanged
      this._img.addEventListener("load", () => this._img.classList.add("shown"));
      this._img.addEventListener("error", () => {
        this._img.classList.remove("shown");
        // at most MAX_TRIES loads per cover (keyed on the stable id, not the re-tokened URL), one warning
        const MAX_TRIES = 3;
        this._tries = (this._triesFor === this._pic ? this._tries : 0) + 1;
        this._triesFor = this._pic;
        if (this._tries === 1) console.warn("echo-now-playing: cover failed to load", this._entity, this._loading);
        this._failed = this._loading; // the attribute value we assigned (img.src would be the absolute form)
        if (this._tries < MAX_TRIES) this._pic = ""; // the next state push retries with a fresh token
      });
    }
    connectedCallback() { this._timer = setInterval(() => this._time(), 1000); this._time(); }
    disconnectedCallback() { clearInterval(this._timer); }
    getCardSize() { return 4; }
    _time() {
      const el = this.shadowRoot && this.shadowRoot.querySelector(".time");
      if (!el) return;
      const loc = (this._hass && this._hass.locale) || {};
      const key = `${loc.language}|${loc.time_format}`;
      if (key !== this._fmtKey) {
        const hour12 = loc.time_format === "12" ? true : loc.time_format === "24" ? false : undefined;
        try { this._fmt = new Intl.DateTimeFormat(loc.language || undefined, { hour: "numeric", minute: "2-digit", hour12 }); }
        catch (e) { this._fmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", hour12 }); }
        this._fmtKey = key;
      }
      const parts = this._fmt.formatToParts(new Date());
      const ampm = parts.filter((x) => x.type === "dayPeriod").map((x) => x.value).join("");
      const time = parts.filter((x) => x.type !== "dayPeriod").map((x) => x.value).join("").trim();
      if (time + ampm === this._shownTime) return;
      this._shownTime = time + ampm;
      el.textContent = time;
      if (ampm) { const span = document.createElement("span"); span.className = "ampm"; span.textContent = ampm; el.appendChild(span); }
    }
    set hass(hass) {
      this._hass = hass;
      if (!this.shadowRoot) return;
      const st = hass.states[this._entity];
      const a = (st && st.attributes) || {};
      // load through HA's proxy (its token rotates), but key changes on the stable picture id;
      // media_content_id is the fallback key: stable per track under Music Assistant (library://track/N)
      const pic = a.entity_picture_local || a.entity_picture || "";
      const picId = a.entity_picture || a.media_content_id || pic;
      // ?echo_np previews the playing layout with the last track (render.py)
      const playing = (st && st.state === "playing") || this._preview;
      const root = this.shadowRoot;
      root.querySelector(".np").classList.toggle("bare", !playing);
      root.querySelector(".np").classList.toggle("nopic", !pic);
      root.querySelector(".title").textContent = a.media_title || "";
      root.querySelector(".artist").textContent = a.media_artist || "";
      root.querySelector(".album").textContent = a.media_album_name || "";
      if (playing && pic && picId !== this._pic && pic !== this._failed) {
        this._pic = picId;
        this._img.classList.remove("shown");
        this._loading = pic; // read by the error handler as _failed
        this._img.src = pic;
      }
      if (!pic) { this._pic = ""; this._img.classList.remove("shown"); this._img.removeAttribute("src"); }
      this._time();
    }
  }
  customElements.define("echo-now-playing", EchoNowPlaying);
}
