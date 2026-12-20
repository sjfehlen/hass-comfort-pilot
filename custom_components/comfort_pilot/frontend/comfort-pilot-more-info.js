/*
 * Comfort Pilot: the view in climate.comfort_pilot's more-info dialog.
 *
 * The climate entity carries the attribute custom_ui_more_info, which makes
 * Home Assistant's more-info dialog render this element in place of the stock
 * thermostat dial. Live data comes from the integration's websocket feed
 * (comfort_pilot/subscribe), the same one the sidebar panel uses. The history
 * and logbook rows the dialog adds below are hidden while this view is shown;
 * the full history is one tap away in the panel.
 */

const D = "comfort_pilot";
const VIEW_TAG = "comfort-pilot-more-info";
const VERSION = "0.1.8";
const PANEL = "/comfort-pilot";

const STATUS = {
  schedule: ["Following the schedule", "mdi:calendar-check"],
  hold: ["Holding", "mdi:pause-circle-outline"],
  away: ["Away setback", "mdi:home-export-outline"],
  window_open: ["Paused: door or window open", "mdi:window-open-variant"],
  paused: ["Not touching the thermostat", "mdi:pause"],
  off: ["Off", "mdi:power"],
  no_sensors: ["No room sensors: using the thermostat", "mdi:alert-outline"],
};
const MODES = [
  ["off", "Off", "mdi:power"],
  ["heat", "Heat", "mdi:fire"],
  ["cool", "Cool", "mdi:snowflake"],
  ["auto", "Auto", "mdi:thermostat-auto"],
];
const FEEDBACK = [
  ["too_cold", "Too cold", "mdi:snowflake", "var(--state-climate-cool-color, #2b9af9)"],
  ["just_right", "Just right", "mdi:emoticon-happy-outline", "var(--success-color, #43a047)"],
  ["too_hot", "Too hot", "mdi:fire", "var(--state-climate-heat-color, #ff8100)"],
];

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const t = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "–" : `${Number(v).toFixed(digits)}°`;

class ComfortPilotMoreInfo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._busy = null;
    this._note = "";
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._subscribe();
      this._render();
    }
  }

  get hass() {
    return this._hass;
  }

  set stateObj(stateObj) {
    this._stateObj = stateObj;
  }

  connectedCallback() {
    this._subscribe();
    this._render();
  }

  disconnectedCallback() {
    this._showDialogRows(true);
    if (this._unsub) {
      this._unsub.then((u) => u()).catch(() => {});
      this._unsub = null;
    }
    clearTimeout(this._noteTimer);
  }

  _subscribe() {
    if (this._unsub || !this._hass || !this.isConnected) return;
    this._unsub = this._hass.connection
      .subscribeMessage((msg) => {
        this._data = msg;
        this._render();
      }, { type: `${D}/subscribe` })
      .catch((err) => {
        this._error = err.message || String(err);
        this._unsub = null;
        this._render();
      });
  }

  // The rows the dialog puts below a climate entity's controls.
  _dialogRows() {
    const content = this.getRootNode()?.host; // <more-info-content>
    const info = content?.getRootNode?.(); // shadow root of <ha-more-info-info>
    if (!content || !info?.querySelectorAll) return [];
    return [...info.querySelectorAll("state-card-content, ha-more-info-history, ha-more-info-logbook, ha-more-info-attributes")];
  }

  _showDialogRows(show) {
    for (const row of this._dialogRows()) row.style.display = show ? "" : "none";
  }

  async _ws(key, msg, note) {
    if (this._busy) return;
    this._busy = key;
    this._render();
    try {
      await this._hass.callWS(msg);
      if (note) this._flash(note);
    } catch (err) {
      this._flash(err.message || String(err));
    } finally {
      this._busy = null;
      this._render();
    }
  }

  _flash(text) {
    this._note = text;
    clearTimeout(this._noteTimer);
    this._noteTimer = setTimeout(() => {
      this._note = "";
      this._render();
    }, 6000);
  }

  _dialog() {
    // Walk up through shadow roots to HA's more-info dialog.
    let node = this;
    while (node) {
      if (node.localName === "ha-more-info-dialog") return node;
      node = node.parentNode || node.host;
    }
    return null;
  }

  _openPanel(tab) {
    const url = tab ? `${PANEL}?tab=${tab}` : PANEL;
    const go = () => {
      history.pushState(null, "", url);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    };
    const dialog = this._dialog();
    if (dialog?.closeDialog) {
      // Closing the dialog may step browser history back; navigate after that settles.
      dialog.closeDialog();
      setTimeout(go, 400);
    } else {
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: null }, bubbles: true, composed: true }));
      go();
    }
  }

  _time(iso) {
    if (!iso) return "";
    const lang = this._hass?.locale?.language || navigator.language;
    return new Date(iso).toLocaleTimeString(lang, { hour: "numeric", minute: "2-digit" });
  }

  _stepper(profile, label, value) {
    return `<div class="target ${profile}">
      <button class="round" data-nudge="${profile}" data-dir="-1" data-value="${value}" aria-label="Lower ${label}"><ha-icon icon="mdi:minus"></ha-icon></button>
      <span class="tval">${label} <b>${t(value, 0)}</b></span>
      <button class="round" data-nudge="${profile}" data-dir="1" data-value="${value}" aria-label="Raise ${label}"><ha-icon icon="mdi:plus"></ha-icon></button>
    </div>`;
  }

  _render() {
    if (!this._hass) return;
    if (this.isConnected) this._showDialogRows(false);
    const data = this._data;
    if (!data) {
      this.shadowRoot.innerHTML = `${this._style()}<div class="loading">${
        this._error ? esc(this._error) : "Loading…"}</div>`;
      return;
    }
    const s = data.snapshot;
    const stat = s.thermostat || {};
    const off = s.pilot_mode === "off" || !s.enabled;

    // One line of state: what it's doing, and why.
    const doing = stat.action === "heating" ? "Heating" : stat.action === "cooling" ? "Cooling" : off ? "Off" : "Idle";
    let why = "";
    if (!s.enabled) why = "not controlling the thermostat";
    else if (s.hold?.until) why = `held until ${this._time(s.hold.until)}`;
    else if (s.status !== "schedule" && STATUS[s.status]) why = STATUS[s.status][0].toLowerCase();
    else if (!off) why = "on schedule";

    let targets = "";
    if (!off) {
      targets = s.pilot_mode === "auto"
        ? this._stepper("heat", "Heat", s.targets.heat) + this._stepper("cool", "Cool", s.targets.cool)
        : this._stepper(s.mode, s.mode === "cool" ? "Cool to" : "Heat to", s.target);
    }

    this.shadowRoot.innerHTML = `
      ${this._style()}
      <div class="hero">
        <div class="big">${t(s.house_temperature)}</div>
        <div class="line">${doing}${why ? ` · ${why}` : ""}${
          s.hold ? ` · <button class="link" data-resume>Resume</button>` : ""}</div>
      </div>

      ${targets ? `<div class="targets">${targets}</div>` : ""}

      <div class="feel">
        ${FEEDBACK.map(([k, label, icon, color]) => `
          <button class="fb ${this._busy === k ? "busy" : ""}" data-fb="${k}" style="--c:${color}" ${this._busy ? "disabled" : ""}>
            <ha-icon icon="${icon}"></ha-icon><span>${label}</span>
          </button>`).join("")}
      </div>
      <div class="note" role="status">${esc(this._note)}</div>

      <div class="modes">
        ${MODES.map(([id, label]) => `
          <button class="mode ${s.pilot_mode === id ? "on" : ""} ${id}" data-mode="${id}" ${this._busy ? "disabled" : ""}>${label}</button>`).join("")}
      </div>

      <button class="link more" data-panel="settings">Comfort Pilot settings</button>
    `;

    const root = this.shadowRoot;
    root.querySelectorAll("[data-fb]").forEach((b) =>
      b.addEventListener("click", () => {
        const kind = b.dataset.fb;
        this._ws(kind, { type: `${D}/feedback`, kind }, kind === "just_right" ? "Thanks, noted." : null);
      })
    );
    root.querySelectorAll("[data-nudge]").forEach((b) =>
      b.addEventListener("click", () => {
        const value = Number(b.dataset.value);
        if (Number.isNaN(value)) return;
        const step = stat.step || 1;
        const next = Math.round((value + Number(b.dataset.dir) * step) / step) * step;
        this._ws("nudge", { type: `${D}/target`, value: next, profile: b.dataset.nudge });
      })
    );
    root.querySelectorAll("[data-mode]").forEach((b) =>
      b.addEventListener("click", () => this._ws("mode", { type: `${D}/mode`, mode: b.dataset.mode }))
    );
    root.querySelector("[data-resume]")?.addEventListener("click", () =>
      this._ws("resume", { type: `${D}/hold/clear` }, "Back on the schedule.")
    );
    root.querySelector("[data-panel]")?.addEventListener("click", () => this._openPanel("settings"));
  }

  _style() {
    // Three text sizes only: the house temperature, body, and small grey.
    return `<style>
      :host { display: block; color: var(--primary-text-color); font-family: var(--ha-font-family-body, inherit);
        font-size: 1rem; --heat: var(--state-climate-heat-color, #ff8100); --cool: var(--state-climate-cool-color, #2b9af9);
        --line: var(--divider-color, rgba(127,127,127,.3)); }
      .loading { padding: 48px 0; text-align: center; color: var(--secondary-text-color); }
      .hero { text-align: center; padding: 16px 0 8px; }
      .big { font-size: 4rem; line-height: 1.1; font-variant-numeric: tabular-nums; }
      .line, .note { font-size: .875rem; color: var(--secondary-text-color); }
      .note { text-align: center; min-height: 1.25em; margin-top: 8px; }
      button { font: inherit; color: inherit; cursor: pointer; background: none; border: 1px solid var(--line); }
      button:disabled { cursor: default; opacity: .55; }
      .link { border: none; padding: 0; color: var(--primary-color); font-size: inherit; }
      .targets { display: flex; justify-content: center; gap: 24px; flex-wrap: wrap; margin: 12px 0 4px; }
      .target { display: flex; align-items: center; gap: 12px; }
      .tval { min-width: 5.5em; text-align: center; }
      .tval b { font-weight: 500; }
      .target.heat b { color: var(--heat); }
      .target.cool b { color: var(--cool); }
      .round { width: 40px; height: 40px; border-radius: 50%; padding: 0; display: inline-flex;
        align-items: center; justify-content: center; --mdc-icon-size: 20px; }
      .feel { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 20px; }
      .fb { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 4px;
        border-radius: var(--ha-card-border-radius, 12px); --mdc-icon-size: 26px; }
      .fb ha-icon { color: var(--c); }
      .fb.busy { background: color-mix(in srgb, var(--c) 18%, transparent); border-color: var(--c); opacity: 1; }
      .modes { display: grid; grid-template-columns: repeat(4, 1fr); border: 1px solid var(--line);
        border-radius: 999px; overflow: hidden; margin-top: 12px; }
      .mode { border: none; border-left: 1px solid var(--line); padding: 10px 0; }
      .mode:first-child { border-left: none; }
      .mode.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
      .mode.on.heat { background: var(--heat); }
      .mode.on.cool { background: var(--cool); }
      .more { display: block; margin: 20px auto 4px; font-size: .875rem; }
    </style>`;
  }
}

if (!customElements.get(VIEW_TAG)) customElements.define(VIEW_TAG, ComfortPilotMoreInfo);

console.info(`%c COMFORT-PILOT %c ${VERSION} `, "color:#fff;background:#e65100", "color:#e65100");
