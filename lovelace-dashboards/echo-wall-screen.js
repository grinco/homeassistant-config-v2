// Echo Show wall screens (/echo-* dashboards only). Two jobs:
// 1. Toolbar space: WallPanel hides the toolbar, but HA 2026.12's own #view rule
//    (padding-top: var(--kiosk-header-height, header height) !important) outranks WallPanel's
//    padding reset. Zero that variable on /echo-* paths.
// 2. Voice ring: a border ring around the screen while the Echo's assist satellite is
//    listening (pulsing), processing (sweeping) or responding (steady), as stock Alexa does.
//    While the ring shows, WallPanel's screensaver is stopped and its idle timer held, for at
//    most HOLD_MS per episode, so a satellite stuck in one state cannot keep the screen lit.
//    WallPanel internals used (read against v4.69.1): wallpanel-view's idleSince,
//    screensaverRunning(), stopScreensaver(fadeSeconds). Missing ones log one console warning.
//    Test hook: ?echo_ring=listening|processing|responding forces a state (render.py).
const ECHO_PREFIX = "/echo-";
const SATELLITES = { "/echo-office": "assist_satellite.vaca_3b916c3cd" };
const COLOUR = "#1ec8ff";
const RING_STATES = ["listening", "processing", "responding"];
const HOLD_MS = 30000;

const onEcho = () => location.pathname.startsWith(ECHO_PREFIX);

const applyEchoPadding = () => {
  const root = document.documentElement.style;
  if (onEcho()) root.setProperty("--kiosk-header-height", "0px");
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
    #echo-ring{position:fixed;inset:0;pointer-events:none;z-index:2147483000;opacity:0;transition:opacity .25s ease}
    #echo-ring.on{opacity:1}
    #echo-ring .band,#echo-ring .glow{position:absolute;inset:4px;border-radius:22px;box-sizing:border-box}
    #echo-ring .band{border:5px solid transparent;background:linear-gradient(${COLOUR},${COLOUR}) border-box;
      -webkit-mask:linear-gradient(#000 0 0) padding-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;
      mask:linear-gradient(#000 0 0) padding-box exclude,linear-gradient(#000 0 0)}
    #echo-ring .glow{box-shadow:inset 0 0 18px 2px ${COLOUR}80,0 0 6px ${COLOUR}66}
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

  const satellite = () => {
    const path = location.pathname;
    const key = Object.keys(SATELLITES).find((p) => path === p || path.startsWith(p + "/"));
    return key ? SATELLITES[key] : null;
  };
  const currentState = () => {
    const forced = new URLSearchParams(location.search).get("echo_ring");
    if (RING_STATES.includes(forced)) return forced;
    const ha = document.querySelector("home-assistant");
    const id = satellite();
    const st = ha && ha.hass && id && ha.hass.states[id];
    return st ? st.state : null;
  };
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
    const state = onEcho() ? currentState() : null;
    const active = RING_STATES.includes(state) ? state : null;
    if (active && !shown && now - offSince >= REARM_MS) activeSince = now;
    if (active && now - activeSince < HOLD_MS) holdScreensaver();
    if (active === shown) return;
    if (!active) offSince = now;
    shown = active;
    if (!ring.isConnected) { document.head.appendChild(style); document.body.appendChild(ring); }
    ring.className = active ? `on ${active}` : "";
  };
  setInterval(tick, 150);
}
