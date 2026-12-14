// Echo Show wall screens (/echo-* dashboards only). Two jobs:
// 1. Toolbar space: WallPanel hides the toolbar, but HA 2026.12's own #view rule
//    (padding-top: var(--kiosk-header-height, header height) !important) outranks WallPanel's
//    padding reset. Zero that variable on /echo-* paths.
// 2. Voice ring: a border ring around the screen while the Echo's assist satellite is
//    listening (pulsing), processing (sweeping) or responding (steady), as stock Alexa does.
//    While the ring shows, WallPanel's screensaver is stopped and its idle timer held.
//    Test hook: ?echo_ring=listening|processing|responding forces a state (render.py).
const ECHO_PREFIX = "/echo-";
const SATELLITES = { "/echo-office": "assist_satellite.vaca_3b916c3cd" };
const COLOUR = "#1ec8ff";
const RING_STATES = ["listening", "processing", "responding"];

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
    #echo-ring{position:fixed;inset:0;pointer-events:none;z-index:2147483000;opacity:0;transition:opacity .25s ease}
    #echo-ring.on{opacity:1}
    #echo-ring .band{position:absolute;inset:0;padding:9px;box-sizing:border-box;background:${COLOUR};
      -webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;
      mask:linear-gradient(#000 0 0) content-box exclude,linear-gradient(#000 0 0)}
    #echo-ring .glow{position:absolute;inset:0;box-shadow:inset 0 0 28px 10px ${COLOUR}99}
    #echo-ring.listening .band,#echo-ring.listening .glow{animation:echo-breathe 1.2s ease-in-out infinite alternate}
    #echo-ring.processing .band{background:conic-gradient(from var(--echo-ring-a),${COLOUR}33,${COLOUR} 20%,${COLOUR}33 45%,${COLOUR} 70%,${COLOUR}33);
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
    const key = Object.keys(SATELLITES).find((p) => location.pathname.startsWith(p));
    return key ? SATELLITES[key] : null;
  };
  const currentState = () => {
    const forced = new URLSearchParams(location.search).get("echo_ring");
    if (forced) return forced;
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
  const holdScreensaver = () => {
    const wp = wallpanel();
    if (!wp) return;
    wp.idleSince = Date.now();
    if (typeof wp.screensaverRunning === "function" && wp.screensaverRunning()) wp.stopScreensaver(0.3);
  };

  let shown = null;
  const tick = () => {
    const state = onEcho() ? currentState() : null;
    const active = RING_STATES.includes(state) ? state : null;
    if (active) holdScreensaver();
    if (active === shown) return;
    shown = active;
    if (!ring.isConnected) { document.head.appendChild(style); document.body.appendChild(ring); }
    ring.className = active ? `on ${active}` : "";
  };
  setInterval(tick, 150);
}
