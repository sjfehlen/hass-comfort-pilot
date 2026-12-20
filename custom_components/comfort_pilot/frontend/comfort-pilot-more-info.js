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
const VERSION = "0.1.7";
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

  _openPanel(tab) {
    // Close the dialog, then navigate inside the HA app.
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: null }, bubbles: true, composed: true }));
    history.pushState(null, "", tab ? `${PANEL}?tab=${tab}` : PANEL);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  _time(iso) {
    if (!iso) return "";
    const lang = this._hass?.locale?.language || navigator.language;
    return new Date(iso).toLocaleTimeString(lang, { hour: "numeric", minute: "2-digit" });
  }

  _targets(s) {
    if (s.pilot_mode === "off") return "";
    const rows = s.pilot_mode === "auto"
      ? [["heat", "Heat to", s.targets.heat], ["cool", "Cool to", s.targets.cool]]
      : [[s.mode, s.mode === "cool" ? "Cool to" : "Heat to", s.target]];
    return rows
      .map(([profile, label, value]) => `
        <div class="target ${profile}">
          <div class="label">${label}</div>
          <div class="stepper">
            <button class="round" data-nudge="${profile}" data-dir="-1" data-value="${value}" title="Lower" aria-label="Lower ${label}"><ha-icon icon="mdi:minus"></ha-icon></button>
            <span class="tval">${t(value)}</span>
            <button class="round" data-nudge="${profile}" data-dir="1" data-value="${value}" title="Raise" aria-label="Raise ${label}"><ha-icon icon="mdi:plus"></ha-icon></button>
          </div>
          <div class="tiny">learned ${t(s.learned?.[profile])}</div>
        </div>`)
      .join("");
  }

  _rooms(s) {
    const rooms = s.rooms || [];
    if (!rooms.length) return "";
    const total = rooms.filter((r) => r.temperature !== null).reduce((a, r) => a + r.weight, 0);
    return rooms
      .map((r) => {
        const share = r.temperature !== null && total > 0 ? Math.round((r.weight / total) * 100) : 0;
        const diff = r.temperature !== null && s.target !== null ? r.temperature - s.target : 0;
        const cls = diff > 1 ? "warm" : diff < -1 ? "cool" : "";
        return `<div class="room">
          <span class="rname">${esc(r.name)}</span>
          <span class="rtemp ${cls}">${r.temperature === null ? "–" : t(r.temperature)}</span>
          <span class="rbar"><span style="width:${share}%"></span></span>
          <span class="rshare">${r.temperature === null ? "no data" : `${share}%`}</span>
        </div>`;
      })
      .join("");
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
    const st = STATUS[s.status] || [s.status, "mdi:information-outline"];
    const stat = s.thermostat || {};
    const action = stat.action === "heating" ? "Heating" : stat.action === "cooling" ? "Cooling" : stat.action ? "Idle" : "";
    const periods = (data.settings?.periods || []).filter((p) => (s.periods || []).includes(p.id)).map((p) => p.name);
    const statName = this._hass.states[stat.entity_id]?.attributes?.friendly_name || "Thermostat";
    const off = s.pilot_mode === "off" || !s.enabled;
    const busy = (k) => (this._busy === k ? "busy" : "");

    this.shadowRoot.innerHTML = `
      ${this._style()}
      <div class="top">
        <div>
          <div class="label">House${periods.length ? ` · ${esc(periods.join(", "))}` : ""}</div>
          <div class="big">${t(s.house_temperature)}</div>
          <div class="sub">
            ${s.outdoor !== null && s.outdoor !== undefined ? `<ha-icon icon="mdi:weather-partly-cloudy"></ha-icon> ${t(s.outdoor, 0)} outside` : ""}
            ${stat.humidity ? ` · ${esc(stat.humidity)}% humidity` : ""}
          </div>
        </div>
        <div class="targets">${off ? `<div class="label offl">${s.enabled ? "Off" : "Not controlling"}</div>` : this._targets(s)}</div>
      </div>

      <div class="feel">
        ${FEEDBACK.map(([k, label, icon, color]) => `
          <button class="fb ${busy(k)}" data-fb="${k}" style="--c:${color}" ${this._busy ? "disabled" : ""}>
            <ha-icon icon="${icon}"></ha-icon><span>${label}</span>
          </button>`).join("")}
      </div>
      <div class="note ${this._note ? "show" : ""}" role="status">${esc(this._note) || "&nbsp;"}</div>

      <div class="status ${esc(s.status)}">
        <ha-icon icon="${st[1]}"></ha-icon>
        <span>${st[0]}${s.hold?.until ? ` until ${this._time(s.hold.until)}` : ""}</span>
        ${s.hold ? `<button class="link" data-resume>Resume schedule</button>` : ""}
      </div>

      <div class="modes">
        ${MODES.map(([id, label, icon]) => `
          <button class="mode ${s.pilot_mode === id ? "on" : ""} ${id}" data-mode="${id}" ${this._busy ? "disabled" : ""}>
            <ha-icon icon="${icon}"></ha-icon><span>${label}</span>
          </button>`).join("")}
      </div>

      <div class="stat">
        <ha-icon icon="mdi:thermostat"></ha-icon>
        <span>${esc(statName)} ${stat.mode && stat.mode !== "off" ? esc(stat.mode) : "off"}
          ${stat.setpoint !== null && stat.setpoint !== undefined ? ` at ${t(stat.setpoint, 0)}` : ""}
          ${stat.temperature !== null && stat.temperature !== undefined ? ` · reads ${t(stat.temperature, 0)}` : ""}</span>
        ${action ? `<span class="act ${action.toLowerCase()}">${action}</span>` : ""}
      </div>

      <div class="section">Rooms</div>
      <div class="rooms">${this._rooms(s) || `<div class="tiny">No rooms yet.</div>`}</div>

      <div class="actions">
        <button class="wide" data-panel="history"><ha-icon icon="mdi:chart-line"></ha-icon><span>History</span></button>
        <button class="wide primary" data-panel="settings"><ha-icon icon="mdi:cog"></ha-icon><span>Settings</span></button>
      </div>
    `;

    const root = this.shadowRoot;
    root.querySelectorAll("[data-fb]").forEach((b) =>
      b.addEventListener("click", () => {
        const kind = b.dataset.fb;
        const msg = kind === "just_right" ? "Thanks, noted for this time of day." : null;
        this._ws(kind, { type: `${D}/feedback`, kind }, msg);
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
    root.querySelectorAll("[data-panel]").forEach((b) =>
      b.addEventListener("click", () => this._openPanel(b.dataset.panel))
    );
  }

  _style() {
    return `<style>
      :host { display: block; color: var(--primary-text-color); font-family: var(--ha-font-family-body, inherit);
        --heat: var(--state-climate-heat-color, #ff8100); --cool: var(--state-climate-cool-color, #2b9af9); }
      .loading { padding: 48px 0; text-align: center; color: var(--secondary-text-color); }
      .top { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
      .label { font-size: .75rem; text-transform: uppercase; letter-spacing: .06em; color: var(--secondary-text-color); }
      .offl { padding-top: 12px; }
      .big { font-size: 3.4rem; line-height: 1.05; font-weight: 400; font-variant-numeric: tabular-nums; }
      .sub { font-size: .9rem; color: var(--secondary-text-color); --mdc-icon-size: 18px; }
      .targets { display: flex; gap: 14px; }
      .target { text-align: center; }
      .stepper { display: flex; align-items: center; gap: 4px; }
      .tval { font-size: 1.6rem; min-width: 3.2ch; font-variant-numeric: tabular-nums; }
      .target.heat .tval { color: var(--heat); }
      .target.cool .tval { color: var(--cool); }
      .tiny { font-size: .72rem; color: var(--secondary-text-color); }
      button { font: inherit; color: inherit; cursor: pointer; background: transparent;
        border: 1px solid var(--divider-color); display: inline-flex; align-items: center; justify-content: center; gap: 6px; }
      button:disabled { cursor: default; opacity: .55; }
      .round { width: 34px; height: 34px; border-radius: 50%; padding: 0; --mdc-icon-size: 20px; }
      .feel { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 18px; }
      .fb { flex-direction: column; padding: 14px 4px 12px; border-radius: var(--ha-card-border-radius, 12px);
        --mdc-icon-size: 30px; font-weight: 500; border-color: color-mix(in srgb, var(--c) 45%, var(--divider-color));
        background: color-mix(in srgb, var(--c) 10%, transparent); }
      .fb ha-icon { color: var(--c); }
      .fb:not(:disabled):hover { background: color-mix(in srgb, var(--c) 18%, transparent); }
      .fb.busy { background: var(--c); color: var(--text-primary-color, #fff); opacity: 1; }
      .fb.busy ha-icon { color: inherit; }
      .note { font-size: .82rem; color: var(--secondary-text-color); text-align: center; min-height: 1.3em; margin: 6px 0 2px;
        opacity: 0; transition: opacity .2s; }
      .note.show { opacity: 1; }
      .status { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 10px;
        background: color-mix(in srgb, var(--info-color, #039be5) 10%, transparent); font-size: .95rem; }
      .status.hold { background: color-mix(in srgb, var(--warning-color, #ffa600) 14%, transparent); }
      .status.window_open, .status.no_sensors { background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent); }
      .status span { flex: 1; }
      .link { border: none; color: var(--primary-color); font-weight: 500; padding: 4px; }
      .modes { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 12px; }
      .mode { border-radius: 20px; padding: 8px 4px; --mdc-icon-size: 18px; font-size: .9rem; }
      .mode.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      .mode.on.heat { background: var(--heat); border-color: var(--heat); }
      .mode.on.cool { background: var(--cool); border-color: var(--cool); }
      .stat { display: flex; align-items: center; gap: 8px; margin-top: 12px; font-size: .88rem; color: var(--secondary-text-color);
        --mdc-icon-size: 18px; flex-wrap: wrap; }
      .stat > span:first-of-type { flex: 1; min-width: 0; }
      .act { font-weight: 500; }
      .act.heating { color: var(--heat); }
      .act.cooling { color: var(--cool); }
      .section { font-size: .75rem; text-transform: uppercase; letter-spacing: .06em; color: var(--secondary-text-color); margin: 16px 0 6px; }
      .rooms { display: grid; gap: 6px; }
      .room { display: grid; grid-template-columns: minmax(0, 1fr) 3.6em 70px 3em; align-items: center; gap: 8px; font-size: .92rem; }
      .rname { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .rtemp { text-align: right; font-variant-numeric: tabular-nums; }
      .rtemp.warm { color: var(--heat); }
      .rtemp.cool { color: var(--cool); }
      .rbar { height: 6px; border-radius: 3px; background: color-mix(in srgb, var(--primary-text-color) 12%, transparent); overflow: hidden; }
      .rbar span { display: block; height: 100%; background: var(--primary-color); border-radius: 3px; }
      .rshare { font-size: .75rem; color: var(--secondary-text-color); text-align: right; }
      .actions { display: flex; gap: 8px; margin-top: 18px; }
      .wide { flex: 1; padding: 11px 14px; border-radius: var(--ha-button-border-radius, 24px); font-weight: 500; --mdc-icon-size: 20px; }
      .wide.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
    </style>`;
  }
}

if (!customElements.get(VIEW_TAG)) customElements.define(VIEW_TAG, ComfortPilotMoreInfo);

console.info(`%c COMFORT-PILOT %c ${VERSION} `, "color:#fff;background:#e65100", "color:#e65100");
