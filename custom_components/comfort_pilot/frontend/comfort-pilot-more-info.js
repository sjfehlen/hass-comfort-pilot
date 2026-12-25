/*
 * Comfort Pilot: the view in climate.comfort_pilot's more-info dialog.
 *
 * The climate entity carries the attribute custom_ui_more_info, which makes
 * Home Assistant's more-info dialog render this element. It shows Home
 * Assistant's own thermostat controls (a <more-info-content> fed a copy of the
 * state without that attribute), so the dialog looks like any thermostat's,
 * then adds Too cold / Just right / Too hot, a hold line and a link to the
 * panel's settings. Everything takes its look from the active theme. The
 * dialog's history and attributes below are left as they are.
 */

const D = "comfort_pilot";
const VIEW_TAG = "comfort-pilot-more-info";
const VERSION = "0.1.10";
const PANEL = "/comfort-pilot";

const FEEDBACK = [
  ["too_cold", "Too cold", "mdi:snowflake", "var(--state-climate-cool-color, var(--blue-color, #2b9af9))"],
  ["just_right", "Just right", "mdi:emoticon-happy-outline", "var(--success-color, #43a047)"],
  ["too_hot", "Too hot", "mdi:fire", "var(--state-climate-heat-color, var(--deep-orange-color, #ff8100))"],
];

class ComfortPilotMoreInfo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._busy = null;
    this._note = "";
    this._built = false;
  }

  set hass(hass) {
    this._hass = hass;
    const id = this._stateObj?.entity_id;
    if (id && hass.states[id]) this._stateObj = hass.states[id];
    this._update();
  }

  get hass() {
    return this._hass;
  }

  set stateObj(stateObj) {
    this._stateObj = stateObj;
    this._update();
  }

  get stateObj() {
    return this._stateObj;
  }

  connectedCallback() {
    this._update();
  }

  disconnectedCallback() {
    clearTimeout(this._noteTimer);
  }

  // HA's own controls, fed a state without custom_ui_more_info (else they'd load this view again).
  _nativeState() {
    const s = this._stateObj;
    const { custom_ui_more_info: _ignored, ...attributes } = s.attributes;
    return { ...s, attributes };
  }

  _build() {
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; font-family: inherit; color: var(--primary-text-color); }
        .extra { margin: 16px 0 4px; }
        .feel { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
        button { font: inherit; color: inherit; cursor: pointer; background: none; border: none; }
        button:disabled { cursor: default; }
        .fb { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 56px; padding: 8px;
          border-radius: var(--ha-border-radius-lg, var(--ha-card-border-radius, 12px));
          background: var(--ha-color-fill-neutral-quiet-resting, color-mix(in srgb, var(--primary-text-color) 6%, transparent));
          --mdc-icon-size: 22px; transition: background .15s; }
        .fb:not(:disabled):hover { background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); }
        .fb ha-icon { color: var(--c); flex: none; }
        .fb.busy { background: color-mix(in srgb, var(--c) 22%, transparent); }
        .line { display: flex; justify-content: center; align-items: baseline; gap: 6px; flex-wrap: wrap;
          margin-top: 12px; font-size: var(--ha-font-size-s, .875rem); color: var(--secondary-text-color); text-align: center; }
        .line:empty { display: none; }
        .link { padding: 0; color: var(--primary-color); font-size: inherit; }
        @media (max-width: 420px) { .fb { flex-direction: column; gap: 4px; } }
      </style>
      <more-info-content id="native"></more-info-content>
      <div class="extra">
        <div class="feel" id="feel"></div>
        <div class="line" id="line"></div>
        <div class="line"><button class="link" id="settings">Comfort Pilot settings</button></div>
      </div>`;
    this.shadowRoot.getElementById("settings").addEventListener("click", () => this._openPanel("settings"));
    this._built = true;
  }

  _update() {
    if (!this._hass || !this._stateObj || !this.isConnected) return;
    if (!this._built) this._build();
    const root = this.shadowRoot;
    const native = root.getElementById("native");
    native.hass = this._hass;
    native.stateObj = this._nativeState();

    root.getElementById("feel").innerHTML = FEEDBACK.map(
      ([k, label, icon, color]) => `
      <button class="fb ${this._busy === k ? "busy" : ""}" data-fb="${k}" style="--c:${color}" ${this._busy ? "disabled" : ""}>
        <ha-icon icon="${icon}"></ha-icon><span>${label}</span>
      </button>`
    ).join("");
    root.querySelectorAll("[data-fb]").forEach((b) =>
      b.addEventListener("click", () => this._feedback(b.dataset.fb))
    );

    const a = this._stateObj.attributes;
    const line = root.getElementById("line");
    if (this._note) {
      line.textContent = this._note;
    } else if (a.hold_until) {
      line.innerHTML = `<span>Held until ${this._time(a.hold_until)} ·</span><button class="link" id="resume">Resume schedule</button>`;
      line.querySelector("#resume").addEventListener("click", () => this._resume());
    } else {
      line.innerHTML = "";
    }
  }

  async _call(key, msg, note) {
    if (this._busy) return;
    this._busy = key;
    this._update();
    try {
      await this._hass.callWS(msg);
      if (note) this._flash(note);
    } catch (err) {
      this._flash(err.message || String(err));
    } finally {
      this._busy = null;
      this._update();
    }
  }

  _feedback(kind) {
    this._call(kind, { type: `${D}/feedback`, kind }, kind === "just_right" ? "Thanks, noted." : null);
  }

  _resume() {
    this._call("resume", { type: `${D}/hold/clear` }, "Back on the schedule.");
  }

  _flash(text) {
    this._note = text;
    clearTimeout(this._noteTimer);
    this._noteTimer = setTimeout(() => {
      this._note = "";
      this._update();
    }, 5000);
  }

  _time(iso) {
    const lang = this._hass?.locale?.language || navigator.language;
    return new Date(iso).toLocaleTimeString(lang, { hour: "numeric", minute: "2-digit" });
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
}

if (!customElements.get(VIEW_TAG)) customElements.define(VIEW_TAG, ComfortPilotMoreInfo);

console.info(`%c COMFORT-PILOT %c ${VERSION} `, "color:#fff;background:#e65100", "color:#e65100");
