// Comfort Pilot sidebar panel.
// Live data comes from the integration's websocket feed (comfort_pilot/subscribe);
// history from the recorder. Uses Home Assistant theme variables only.
import {
  LitElement,
  html,
  css,
  svg,
  nothing,
} from "https://unpkg.com/lit@2.0.0/index.js?module";

const D = "comfort_pilot";
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const STATUS = {
  schedule: ["Following the schedule", "mdi:calendar-check"],
  hold: ["Holding", "mdi:pause-circle-outline"],
  away: ["Away setback", "mdi:home-export-outline"],
  window_open: ["Paused: door or window open", "mdi:window-open-variant"],
  paused: ["Paused: not touching the thermostat", "mdi:pause"],
  off: ["Off", "mdi:power"],
  no_sensors: ["No room sensors: using the thermostat", "mdi:alert-outline"],
};
const MODES = [
  ["off", "Off", "mdi:power"],
  ["heat", "Heat", "mdi:fire"],
  ["cool", "Cool", "mdi:snowflake"],
  ["auto", "Auto", "mdi:thermostat-auto"],
];
const SOURCES = {
  thermostat: "Thermostat changed",
  target: "Target set",
  too_hot: "Too hot",
  too_cold: "Too cold",
  just_right: "Just right",
};
const EVENT_FILTERS = [
  ["all", "All"],
  ["adjust", "Comfort"],
  ["mode", "Mode"],
  ["write", "Thermostat"],
  ["other", "Other"],
];
const RANGES = [
  ["24h", "24 h", 24, "history"],
  ["3d", "3 days", 72, "history"],
  ["7d", "7 days", 168, "statistics"],
  ["30d", "30 days", 720, "statistics"],
];

const TABS = ["overview", "schedule", "history", "settings"];
const HOME = "overview";
const IDLE_MS = 5 * 60 * 1000;
const STORE_KEY = "comfort_pilot.panel"; // last view and when it was last used
const HISTORY_KEY = "comfortPilot"; // our part of history.state
const ACTIVITY = ["pointerdown", "pointermove", "keydown", "input", "wheel", "touchstart", "touchmove", "scroll"];

// Home Assistant builds a new panel element after navigating away or hiding the
// tab: unsaved settings wait here so that doesn't lose them.
let stash = null;

const readStore = () => {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY)) || {};
  } catch (err) {
    return {};
  }
};

const clone = (o) => JSON.parse(JSON.stringify(o));
const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));

class ComfortPilotPanel extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      narrow: { type: Boolean, reflect: true },
      panel: { attribute: false },
      _data: { state: true },
      _tab: { state: true },
      _profile: { state: true },
      _edit: { state: true },
      _draft: { state: true },
      _dirty: { state: true },
      _error: { state: true },
      _saved: { state: true },
      _range: { state: true },
      _history: { state: true },
      _loadingHistory: { state: true },
      _hover: { state: true },
      _show: { state: true },
      _log: { state: true },
      _logFilter: { state: true },
      _width: { state: true },
      _mobile: { state: true },
    };
  }

  constructor() {
    super();
    this._tab = HOME;
    this._edit = null;
    this._lastActive = 0;
    this._profile = null;
    this._range = "24h";
    this._show = { house: true, target: true, stat: true, setpoint: true, outdoor: false };
    this._logFilter = "all";
    this._width = 800;
    this._mq = window.matchMedia("(max-width: 700px)");
    this._mobile = this._mq.matches;
    this._onMq = (e) => (this._mobile = e.matches);
    this._onPopState = () => this._popState();
    this._onLocation = () => this._locationChanged();
    this._onActivity = () => this._activity();
    this._onVisibility = () => {
      if (document.visibilityState === "visible") this._checkIdle();
      else this._remember();
    };
  }

  connectedCallback() {
    super.connectedCallback();
    this._mq.addEventListener("change", this._onMq);
    this._mobile = this._mq.matches;
    this._restore();
    window.addEventListener("popstate", this._onPopState);
    window.addEventListener("location-changed", this._onLocation);
    ACTIVITY.forEach((e) => window.addEventListener(e, this._onActivity, { capture: true, passive: true }));
    document.addEventListener("visibilitychange", this._onVisibility);
    this._idleTimer = setInterval(() => this._checkIdle(), 15000);
    this._subscribe();
    this._ro = new ResizeObserver((entries) => {
      const w = Math.round(entries[0].contentRect.width);
      if (w && Math.abs(w - this._width) > 4) this._width = w;
    });
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._mq.removeEventListener("change", this._onMq);
    window.removeEventListener("popstate", this._onPopState);
    window.removeEventListener("location-changed", this._onLocation);
    ACTIVITY.forEach((e) => window.removeEventListener(e, this._onActivity, { capture: true }));
    document.removeEventListener("visibilitychange", this._onVisibility);
    clearInterval(this._idleTimer);
    this._remember();
    stash = this._unsaved ? { draft: this._draft, dirty: this._dirty, edit: this._edit, profile: this._profile } : null;
    if (this._unsub) {
      this._unsub.then((u) => u()).catch(() => {});
      this._unsub = null;
    }
    this._ro?.disconnect();
    this._observed = null;
  }

  updated() {
    const box = this.renderRoot.querySelector(".chart-box");
    if (box && box !== this._observed) {
      this._ro.disconnect();
      this._ro.observe(box);
      this._observed = box;
    }
  }

  _subscribe() {
    if (this._unsub || !this.hass) return;
    this._unsub = this.hass.connection
      .subscribeMessage((msg) => this._onData(msg), { type: `${D}/subscribe` })
      .catch((err) => {
        this._error = err.message || String(err);
        this._unsub = null;
      });
  }

  set hass(value) {
    const first = !this._hass;
    this._hass = value;
    if (first) this._subscribe();
    this.requestUpdate("hass");
  }

  get hass() {
    return this._hass;
  }

  _onData(data) {
    const first = !this._data;
    this._data = data;
    if (first) this._loadFor(this._tab);
    if (!this._dirty) this._draft = clone(data.settings);
    if (!this._profile) {
      const m = data.snapshot.mode;
      this._profile = m === "cool" ? "cool" : "heat";
    }
  }

  async _ws(msg) {
    try {
      this._error = null;
      return await this.hass.callWS(msg);
    } catch (err) {
      this._error = err.message || String(err);
      throw err;
    }
  }

  // ------------------------------------------------------------ formatting

  get _unit() {
    return this._data?.snapshot?.unit || "°";
  }

  _t(v, digits = 1) {
    if (v === null || v === undefined || Number.isNaN(v)) return "–";
    return `${Number(v).toFixed(digits)}°`;
  }

  _time(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  _dateTime(iso) {
    const d = new Date(iso);
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    return sameDay
      ? this._time(iso)
      : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${this._time(iso)}`;
  }

  get _step() {
    return this._data?.snapshot?.thermostat?.step || 1;
  }

  // ---------------------------------------------------------------- render

  render() {
    if (!this._data) {
      return html`<div class="toolbar">${this._menu()}<div class="title">Comfort Pilot</div></div>
        <div class="loading">${this._error ? html`<ha-alert alert-type="error">${this._error}</ha-alert>` : "Loading…"}</div>`;
    }
    return html`
      <div class="toolbar">
        ${this._menu()}
        <div class="title">Comfort Pilot</div>
        ${this._mobile ? nothing : this._tabs("tabs")}
      </div>
      <div class="content">
        ${this._error && this._tab !== "settings"
          ? html`<ha-alert alert-type="error">${this._error}</ha-alert>`
          : nothing}
        ${this._tab === "overview" ? this._overview() : nothing}
        ${this._tab === "schedule" ? this._schedule() : nothing}
        ${this._tab === "history" ? this._historyTab() : nothing}
        ${this._tab === "settings" ? this._settings() : nothing}
      </div>
      ${this._mobile ? this._tabs("bottom-nav") : nothing}
    `;
  }

  _menu() {
    if (this._tab === HOME)
      return html`<ha-menu-button .hass=${this.hass} .narrow=${this.narrow}></ha-menu-button>`;
    return html`<button class="back" title="Back" aria-label="Back" @click=${this._back}>
      <ha-icon icon="mdi:arrow-left"></ha-icon>
    </button>`;
  }

  _tabs(cls) {
    return html`<nav class=${cls}>
      ${[
        ["overview", "Overview", "mdi:home-thermometer"],
        ["schedule", "Schedule", "mdi:calendar-clock"],
        ["history", "History", "mdi:chart-line"],
        ["settings", "Settings", "mdi:cog"],
      ].map(
        ([id, label, icon]) => html`<button
          class="tab ${this._tab === id ? "active" : ""}"
          @click=${() => this._openTab(id)}
          title=${label}
          aria-current=${this._tab === id ? "page" : "false"}
        >
          <ha-icon .icon=${icon}></ha-icon><span>${label}</span>
        </button>`
      )}
    </nav>`;
  }


  // ------------------------------------------------------------ navigation
  //
  // The overview is home. Every other view is a browser history step above it,
  // kept in history.state (the path stays the panel's), so back stays in here.

  get _path() {
    return `/${this.panel?.url_path || "comfort-pilot"}`;
  }

  get _historyView() {
    return window.history.state?.[HISTORY_KEY];
  }

  _writeHistory(method, view) {
    if (window.location.pathname !== this._path) return;
    const { dialog: _dialog, opensDialog: _opens, ...rest } = window.history.state || {};
    window.history[method]({ ...rest, [HISTORY_KEY]: view }, "", this._path);
  }

  _openTab(id) {
    if (id === this._tab && !(id === "schedule" && this._edit)) return;
    if (id === HOME) {
      this._goHome();
      return;
    }
    const depth = (this._historyView?.depth || 0) + 1;
    this._writeHistory("pushState", { tab: id, depth });
    this._applyView({ tab: id });
  }

  _goHome() {
    const depth = this._historyView?.depth || 0;
    this._applyView({ tab: HOME });
    if (depth > 0) window.history.go(-depth);
    else this._writeHistory("replaceState", { tab: HOME, depth: 0 });
  }

  _back() {
    if ((this._historyView?.depth || 0) > 0) window.history.back();
    else if (this._edit && this._tab === "schedule") this._applyView({ tab: "schedule" });
    else this._goHome();
  }

  _applyView(view) {
    const changed = view.tab !== this._tab;
    this._tab = view.tab;
    this._edit = view.edit || null;
    if (view.edit) this._profile = view.edit.profile;
    if (changed) {
      this._error = null;
      this._hover = null;
      window.scrollTo(0, 0);
      this._loadFor(view.tab);
    }
    this._remember();
  }

  _loadFor(tab) {
    if (!this._data || !this.hass) return;
    if (tab === "history") {
      this._loadHistory();
      this._loadLog();
    }
    if (tab === "schedule") this._loadLog();
  }

  // The hour editor under the schedule is its own step: back closes it.
  _openCell(edit) {
    const depth = this._historyView?.depth || 0;
    const open = this._edit && this._historyView?.edit;
    this._edit = edit;
    this._writeHistory(open ? "replaceState" : "pushState", {
      tab: "schedule",
      edit,
      depth: open ? depth : depth + 1,
    });
  }

  _stepCell(by) {
    this._openCell({ ...this._edit, value: this._edit.value + by });
  }

  _closeCell() {
    if (!this._edit) return;
    this._edit = null;
    if (this._historyView?.edit) window.history.back();
  }

  _restore() {
    const tab = new URLSearchParams(window.location.search).get("tab");
    const saved = readStore();
    const current = this._historyView;
    const fresh = Date.now() - (saved.time || 0) < IDLE_MS;
    const kept = stash;
    stash = null;
    if (kept) {
      this._draft = kept.draft;
      this._dirty = kept.dirty;
      this._profile = kept.profile;
    }
    this._lastActive = Date.now();
    if (TABS.includes(tab)) {
      this._openLink(tab);
      return;
    }
    // Idle time never takes unsaved input off the screen.
    const keep = fresh || !!kept;
    if (current) {
      if (keep) this._applyView(current);
      else this._goHome();
      return;
    }
    const last = keep && TABS.includes(saved.tab) ? saved.tab : HOME;
    this._writeHistory("replaceState", { tab: HOME, depth: 0 });
    if (kept?.edit && last === "schedule") {
      this._applyView({ tab: last });
      this._writeHistory("pushState", { tab: last, depth: 1 });
      this._openCell(kept.edit);
    } else if (last !== HOME) {
      this._openTab(last);
    } else {
      this._applyView({ tab: HOME });
    }
  }

  // A link such as /comfort-pilot?tab=settings: that tab, with home beneath it.
  _openLink(tab) {
    this._writeHistory("replaceState", { tab: HOME, depth: 0 });
    if (tab !== HOME) this._writeHistory("pushState", { tab, depth: 1 });
    this._applyView({ tab });
  }

  _popState() {
    if (window.location.pathname !== this._path) return;
    const view = this._historyView;
    if (!view) return;
    this._lastActive = Date.now();
    this._applyView(view);
  }

  // Home Assistant navigated to the panel while it was already open (the
  // sidebar entry, or the settings link in the more-info dialog).
  _locationChanged() {
    if (window.location.pathname !== this._path || this._historyView) return;
    const tab = new URLSearchParams(window.location.search).get("tab");
    this._openLink(TABS.includes(tab) ? tab : HOME);
  }

  // ------------------------------------------------------------------ idle

  // Input that would be lost, or changed and not yet saved.
  get _unsaved() {
    if (this._dirty) return true;
    const e = this._edit;
    const saved = e && this._data?.profiles?.[this._profile]?.[e.day]?.[e.hour];
    return !!e && saved !== undefined && e.value !== Math.round(saved * 2) / 2;
  }

  _activity() {
    const now = Date.now();
    if (now - this._lastActive < 1000) return;
    this._lastActive = now;
    this._remember();
  }

  _checkIdle() {
    if (!this._lastActive || Date.now() - this._lastActive < IDLE_MS) return;
    if (window.location.pathname !== this._path || window.history.state?.dialog) return;
    if (this._unsaved || (this._tab === HOME && !this._edit)) return;
    this._lastActive = Date.now();
    this._goHome();
  }

  _remember() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify({ tab: this._tab, time: this._lastActive }));
    } catch (err) {
      /* private mode: nothing to remember */
    }
  }

  // -------------------------------------------------------------- overview

  _overview() {
    const s = this._data.snapshot;
    const st = STATUS[s.status] || [s.status, "mdi:information-outline"];
    const stat = s.thermostat || {};
    const action = stat.action;
    const running =
      action === "heating" ? "Heating" : action === "cooling" ? "Cooling" : action ? "Idle" : "";
    return html`
      <div class="grid">
        <ha-card class="hero">
          <div class="hero-top">
            <div>
              <div class="label">House</div>
              <div class="big">${this._t(s.house_temperature)}</div>
              <div class="sub">
                ${s.outdoor !== null && s.outdoor !== undefined
                  ? html`<ha-icon icon="mdi:weather-partly-cloudy"></ha-icon> ${this._t(s.outdoor, 0)} outside`
                  : nothing}
                ${stat.humidity ? html` · ${stat.humidity}% humidity` : nothing}
              </div>
            </div>
            <div class="targets">${this._targetControls(s)}</div>
          </div>
          <div class="status ${s.status}">
            <ha-icon .icon=${st[1]}></ha-icon>
            <span>
              ${st[0]}${s.hold
                ? html` until ${this._time(s.hold.until)}`
                : nothing}
            </span>
            ${s.hold
              ? html`<button class="link" @click=${() => this._ws({ type: `${D}/hold/clear` })}>
                  Resume schedule
                </button>`
              : nothing}
          </div>
          <div class="modes">
            ${MODES.map(
              ([id, label, icon]) => html`<button
                class="mode ${s.pilot_mode === id ? "on" : ""} ${id}"
                @click=${() => this._ws({ type: `${D}/mode`, mode: id })}
              >
                <ha-icon .icon=${icon}></ha-icon>${label}
              </button>`
            )}
          </div>
          <div class="thermo-line">
            <ha-icon icon="mdi:thermostat"></ha-icon>
            ${stat.available
              ? html`Thermostat ${stat.mode}${stat.setpoint !== null && stat.setpoint !== undefined
                    ? html` at ${this._t(stat.setpoint, 0)}`
                    : nothing}
                  (reads ${this._t(stat.temperature, 0)})${running
                    ? html` · <b class=${action}>${running}</b>`
                    : nothing}`
              : html`Thermostat unavailable`}
            ${s.pilot_mode === "auto" && s.mode
              ? html`<span class="chip">auto: ${s.mode}</span>`
              : nothing}
          </div>
        </ha-card>

        <ha-card class="feel">
          <div class="card-title">How does it feel?</div>
          <div class="feel-buttons">
            <button class="feel-btn cold" @click=${() => this._feedback("too_cold")}>
              <ha-icon icon="mdi:snowflake"></ha-icon>Too cold
            </button>
            <button class="feel-btn right" @click=${() => this._feedback("just_right")}>
              <ha-icon icon="mdi:emoticon-happy-outline"></ha-icon>Just right
            </button>
            <button class="feel-btn hot" @click=${() => this._feedback("too_hot")}>
              <ha-icon icon="mdi:fire"></ha-icon>Too hot
            </button>
          </div>
          <div class="hint">
            ${s.learning
              ? "Each answer nudges the target now and teaches the schedule for this time of day."
              : "Learning is off: answers adjust the target now but don't change the schedule."}
          </div>
          <div class="toggles">
            <label class="toggle">
              <ha-switch
                .checked=${s.enabled}
                @change=${(e) => this._ws({ type: `${D}/enabled`, enabled: e.target.checked })}
              ></ha-switch>
              Control the thermostat
            </label>
          </div>
        </ha-card>

        <ha-card class="rooms">
          <div class="card-title">
            Rooms
            ${s.periods?.length
              ? html`<span class="muted"
                  >· ${s.periods
                    .map((id) => this._data.settings.periods.find((p) => p.id === id)?.name || id)
                    .join(", ")}</span
                >`
              : nothing}
          </div>
          ${this._roomRows(s)}
          <div class="hint">
            Bars show how much each room counts right now. Change rooms and weights in Settings.
          </div>
        </ha-card>

        <ha-card class="activity">
          <div class="card-title">Recent activity</div>
          ${this._eventList([...this._data.events].reverse().slice(0, 8))}
        </ha-card>
      </div>
    `;
  }

  _targetControls(s) {
    const auto = s.pilot_mode === "auto";
    if (s.pilot_mode === "off") return html`<div class="label">Off</div>`;
    const rows = auto
      ? [
          ["heat", "Heat to", s.targets.heat],
          ["cool", "Cool to", s.targets.cool],
        ]
      : [[s.mode, s.mode === "cool" ? "Cool to" : "Heat to", s.target]];
    return rows.map(
      ([profile, label, value]) => html`<div class="target ${profile}">
        <div class="label">${label}</div>
        <div class="stepper">
          <button @click=${() => this._nudge(profile, value, -1)} title="Lower">
            <ha-icon icon="mdi:minus"></ha-icon>
          </button>
          <span class="tval">${this._t(value)}</span>
          <button @click=${() => this._nudge(profile, value, 1)} title="Raise">
            <ha-icon icon="mdi:plus"></ha-icon>
          </button>
        </div>
        <div class="tiny">learned ${this._t(s.learned[profile])}</div>
      </div>`
    );
  }

  _nudge(profile, value, dir) {
    if (value === null || value === undefined) return;
    const step = this._step;
    const next = Math.round((value + dir * step) / step) * step;
    this._ws({ type: `${D}/target`, value: next, profile });
  }

  _feedback(kind) {
    this._ws({ type: `${D}/feedback`, kind });
  }

  _roomRows(s) {
    const rooms = s.rooms || [];
    if (!rooms.length) return html`<div class="empty">No rooms yet: add them in Settings.</div>`;
    const maxW = Math.max(1, ...rooms.map((r) => r.weight));
    const total = rooms.filter((r) => r.temperature !== null).reduce((a, r) => a + r.weight, 0);
    return html`<div class="room-list">
      ${rooms.map((r) => {
        const share = r.temperature !== null && total > 0 ? Math.round((r.weight / total) * 100) : 0;
        const diff = r.temperature !== null && s.target !== null ? r.temperature - s.target : null;
        return html`<div class="room ${r.temperature === null ? "stale" : ""}">
          <div class="room-name">${r.name}</div>
          <div class="room-temp ${diff === null ? "" : diff < -1 ? "cold" : diff > 1 ? "hot" : "ok"}">
            ${this._t(r.temperature)}
          </div>
          <div class="bar"><div style="width:${(r.weight / maxW) * 100}%"></div></div>
          <div class="share">${r.temperature === null ? "no data" : `${share}%`}</div>
        </div>`;
      })}
    </div>`;
  }

  _eventList(events) {
    if (!events.length) return html`<div class="empty">Nothing yet.</div>`;
    return html`<div class="events">
      ${events.map(
        (e) => html`<div class="event ev-${e.kind}">
          <ha-icon .icon=${this._eventIcon(e)}></ha-icon>
          <span class="msg">${e.message}${e.via ? html` <span class="muted">(${e.via})</span>` : nothing}</span>
          <span class="when">${this._dateTime(e.time)}</span>
        </div>`
      )}
    </div>`;
  }

  _eventIcon(e) {
    if (e.kind === "adjust") {
      return {
        too_hot: "mdi:fire",
        too_cold: "mdi:snowflake",
        just_right: "mdi:emoticon-happy-outline",
        thermostat: "mdi:gesture-tap",
      }[e.source] || "mdi:target";
    }
    return {
      write: "mdi:thermostat",
      mode: "mdi:swap-horizontal",
      hold: "mdi:calendar-sync",
      window: "mdi:window-open-variant",
      setting: "mdi:cog",
      schedule: "mdi:calendar-edit",
      check: "mdi:message-question-outline",
      error: "mdi:alert",
    }[e.kind] || "mdi:information-outline";
  }

  // -------------------------------------------------------------- schedule

  _schedule() {
    const profiles = this._data.profiles;
    const p = this._profile || "heat";
    const limits = this._data.settings.limits;
    const now = new Date();
    const dayType = now.getDay() === 0 || now.getDay() === 6 ? "weekend" : "weekday";
    const values = [...profiles[p].weekday, ...profiles[p].weekend];
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    const admin = this.hass.user?.is_admin;
    return html`
      <ha-card>
        <div class="card-title row">
          <span>Learned schedule</span>
          <div class="seg">
            ${["heat", "cool"].map(
              (id) => html`<button class="${p === id ? "on" : ""} ${id}" @click=${() => {
                this._closeCell();
                this._profile = id;
              }}>
                <ha-icon .icon=${id === "heat" ? "mdi:fire" : "mdi:snowflake"}></ha-icon>${id === "heat" ? "Heating" : "Cooling"}
              </button>`
            )}
          </div>
        </div>
        <div class="hint">
          Room targets by hour. Comfort Pilot moves these when you change the temperature or say
          it's too hot or cold. Tap an hour to set it by hand.
        </div>
        ${this._mobile
          ? this._heatmapVertical(profiles[p], p, lo, hi, dayType, now)
          : html`<div class="heat-wrap"><div class="heatmap">
            <div></div>
            ${Array.from({ length: 24 }, (_, h) => html`<div class="hh">${h % 3 === 0 ? this._hourLabel(h) : ""}</div>`)}
            ${["weekday", "weekend"].map(
              (day) => html`<div class="dl">${day === "weekday" ? "Mon–Fri" : "Sat–Sun"}</div>
                ${profiles[p][day].map((v, h) => {
                  const current = day === dayType && h === now.getHours();
                  const editing = this._edit && this._edit.day === day && this._edit.hour === h;
                  return html`<button
                    class="cell ${current ? "now" : ""} ${editing ? "editing" : ""}"
                    style="background:${this._cellColor(p, v, lo, hi)}"
                    title="${day} ${this._hourLabel(h)}: ${this._t(v)}"
                    @click=${() => this._openCell({ profile: p, day, hour: h, value: Math.round(v * 2) / 2 })}
                  >
                    ${Math.round(v)}
                  </button>`;
                })}`
            )}
          </div></div>`}
        ${this._edit
          ? html`<div class="editor">
              <span
                >${this._edit.day === "weekday" ? "Weekdays" : "Weekends"} at
                ${this._hourLabel(this._edit.hour)}:</span
              >
              <div class="stepper">
                <button title="Lower" @click=${() => this._stepCell(-this._step)}>
                  <ha-icon icon="mdi:minus"></ha-icon>
                </button>
                <span class="tval">${this._t(this._edit.value)}</span>
                <button title="Raise" @click=${() => this._stepCell(this._step)}>
                  <ha-icon icon="mdi:plus"></ha-icon>
                </button>
              </div>
              <button class="primary" @click=${this._saveCell}>Set</button>
              <button class="link" @click=${this._closeCell}>Cancel</button>
            </div>`
          : nothing}
        <div class="legend-row">
          <span class="muted">Range ${this._t(lo)} – ${this._t(hi)} · limits ${this._t(limits.min, 0)}–${this._t(limits.max, 0)}</span>
          ${admin
            ? html`<button class="link danger" @click=${() => this._resetProfile(p)}>
                Reset ${p === "heat" ? "heating" : "cooling"} schedule
              </button>`
            : nothing}
        </div>
        ${this._profileChart(profiles[p], p)}
      </ha-card>
      <ha-card>
        <div class="card-title">What it has learned from</div>
        ${this._samplesList()}
      </ha-card>
    `;
  }

  _heatCell(p, day, h, v, lo, hi, dayType, now) {
    const current = day === dayType && h === now.getHours();
    const editing = this._edit && this._edit.day === day && this._edit.hour === h;
    return html`<button
      class="cell ${current ? "now" : ""} ${editing ? "editing" : ""}"
      style="background:${this._cellColor(p, v, lo, hi)}"
      title="${day} ${this._hourLabel(h)}: ${this._t(v)}"
      @click=${() => this._openCell({ profile: p, day, hour: h, value: Math.round(v * 2) / 2 })}
    >
      ${this._t(v)}
    </button>`;
  }

  _heatmapVertical(profile, p, lo, hi, dayType, now) {
    return html`<div class="heatmap-v">
      <div></div>
      <div class="hh">Mon–Fri</div>
      <div class="hh">Sat–Sun</div>
      ${Array.from(
        { length: 24 },
        (_, h) => html`<div class="dl">${this._hourLabel(h)}</div>
          ${this._heatCell(p, "weekday", h, profile.weekday[h], lo, hi, dayType, now)}
          ${this._heatCell(p, "weekend", h, profile.weekend[h], lo, hi, dayType, now)}`
      )}
    </div>`;
  }

  _hourLabel(h) {
    const d = new Date(2000, 0, 1, h);
    return d.toLocaleTimeString([], { hour: "numeric" });
  }

  _cellColor(profile, v, lo, hi) {
    const t = hi - lo < 0.5 ? 0.5 : (v - lo) / (hi - lo);
    const color =
      profile === "heat"
        ? "var(--state-climate-heat-color, #ff8100)"
        : "var(--state-climate-cool-color, #2b9af9)";
    const pct = Math.round(18 + t * 62);
    return `color-mix(in srgb, ${color} ${pct}%, var(--card-background-color, #fff))`;
  }

  async _saveCell() {
    const e = this._edit;
    await this._ws({
      type: `${D}/schedule/set`,
      profile: this._profile,
      day: e.day,
      hour: e.hour,
      value: e.value,
    });
    this._closeCell();
  }

  async _resetProfile(p) {
    const label = p === "heat" ? "heating" : "cooling";
    if (!window.confirm(`Reset the ${label} schedule to the defaults? Everything learned for it is lost.`)) return;
    await this._ws({ type: `${D}/schedule/reset`, profile: p });
  }

  _profileChart(profile, p) {
    const w = Math.max(260, this._width);
    const h = 140;
    const pad = { l: 34, r: 8, t: 10, b: 20 };
    const all = [...profile.weekday, ...profile.weekend];
    let lo = Math.floor(Math.min(...all) - 1);
    let hi = Math.ceil(Math.max(...all) + 1);
    const x = (hr) => pad.l + (hr / 24) * (w - pad.l - pad.r);
    const y = (v) => pad.t + (1 - (v - lo) / (hi - lo)) * (h - pad.t - pad.b);
    const line = (vals) =>
      [...vals, vals[0]].map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
    const color = p === "heat" ? "var(--state-climate-heat-color, #ff8100)" : "var(--state-climate-cool-color, #2b9af9)";
    const now = new Date();
    const nowX = x(now.getHours() + now.getMinutes() / 60);
    return html`<div class="chart-box">
      <svg width=${w} height=${h} class="chart">
        ${this._yGrid(lo, hi, y, pad.l, w - pad.r)}
        ${[0, 6, 12, 18, 24].map(
          (hr) => svg`<text x=${x(hr)} y=${h - 4} class="axis" text-anchor=${hr === 0 ? "start" : hr === 24 ? "end" : "middle"}>${this._hourLabel(hr % 24)}</text>`
        )}
        <line x1=${nowX} x2=${nowX} y1=${pad.t} y2=${h - pad.b} class="nowline"></line>
        <path d=${line(profile.weekday)} fill="none" stroke=${color} stroke-width="2.5"></path>
        <path d=${line(profile.weekend)} fill="none" stroke=${color} stroke-width="2" stroke-dasharray="5 4" opacity="0.8"></path>
      </svg>
      <div class="legend">
        <span><i style="background:${color}"></i>Weekdays</span>
        <span><i class="dashed" style="border-color:${color}"></i>Weekends</span>
      </div>
    </div>`;
  }

  _samplesList() {
    const samples = (this._log?.samples || []).slice().reverse().slice(0, 25);
    if (!this._log) return html`<div class="empty">Loading…</div>`;
    if (!samples.length)
      return html`<div class="empty">
        Nothing yet. Change the temperature, or tap Too hot / Too cold, and it starts learning.
      </div>`;
    return html`<div class="table">
      <div class="tr th"><span>When</span><span>What</span><span>Wanted</span><span>House</span></div>
      ${samples.map(
        (s) => html`<div class="tr">
          <span>${this._dateTime(s.time)}</span>
          <span><ha-icon .icon=${s.profile === "heat" ? "mdi:fire" : "mdi:snowflake"} class="tiny-icon ${s.profile}"></ha-icon>
            ${SOURCES[s.source] || s.source}${s.weight < 1 ? html` <span class="muted">(light)</span>` : nothing}</span>
          <span>${this._t(s.desired)}</span>
          <span>${this._t(s.house)}</span>
        </div>`
      )}
    </div>`;
  }

  async _loadLog() {
    try {
      this._log = await this.hass.callWS({ type: `${D}/events`, limit: 1000 });
    } catch (err) {
      this._log = { events: [], samples: [] };
    }
  }

  // --------------------------------------------------------------- history

  _historyTab() {
    const events = (this._log?.events || []).slice().reverse();
    const filtered = events.filter((e) => {
      const f = this._logFilter;
      if (f === "all") return true;
      if (f === "other") return !["adjust", "mode", "write"].includes(e.kind);
      return e.kind === f;
    });
    return html`
      <ha-card>
        <div class="card-title row">
          <span>Temperatures</span>
          <div class="seg">
            ${RANGES.map(
              ([id, label]) => html`<button class=${this._range === id ? "on" : ""} @click=${() => {
                this._range = id;
                this._loadHistory();
              }}>${label}</button>`
            )}
          </div>
        </div>
        ${this._chart()}
      </ha-card>
      <ha-card>
        <div class="card-title row">
          <span>Activity</span>
          <div class="seg small">
            ${EVENT_FILTERS.map(
              ([id, label]) => html`<button class=${this._logFilter === id ? "on" : ""} @click=${() => (this._logFilter = id)}>${label}</button>`
            )}
          </div>
        </div>
        ${this._log ? this._eventList(filtered.slice(0, 200)) : html`<div class="empty">Loading…</div>`}
      </ha-card>
    `;
  }

  _seriesDefs() {
    const ent = this._data.entities || {};
    const settings = this._data.settings;
    const stat = this._data.snapshot.thermostat?.entity_id;
    const defs = [
      { key: "house", label: "House", entity: ent.house_temperature, color: "var(--primary-color)", width: 2.5 },
      { key: "target", label: "Target", entity: ent.target_temperature, color: "var(--success-color, #43a047)", width: 2, dash: "6 4", step: true },
      { key: "stat", label: "Thermostat reads", entity: stat, attr: "current_temperature", color: "var(--secondary-text-color)", width: 1.5 },
      { key: "setpoint", label: "Thermostat set to", entity: stat, attr: "temperature", color: "var(--warning-color, #ffa600)", width: 1.5, step: true, statsEntity: ent.thermostat_setpoint },
    ];
    if (settings.outdoor_sensor) {
      defs.push({ key: "outdoor", label: "Outside", entity: settings.outdoor_sensor, attr: settings.outdoor_sensor.startsWith("weather.") ? "temperature" : null, color: "var(--info-color, #039be5)", width: 1, dash: "2 3" });
    }
    const palette = ["#8e24aa", "#00897b", "#c0ca33", "#6d4c41", "#d81b60", "#3949ab", "#7cb342"];
    settings.rooms.forEach((r, i) => {
      if (r.sensors.length)
        defs.push({ key: `room_${r.id}`, label: r.name, entity: r.sensors[0], color: palette[i % palette.length], width: 1.2, room: true });
    });
    return defs;
  }

  async _loadHistory() {
    const range = RANGES.find((r) => r[0] === this._range);
    const hours = range[2];
    const end = new Date();
    const start = new Date(end.getTime() - hours * 3600 * 1000);
    const defs = this._seriesDefs();
    this._loadingHistory = true;
    const series = {};
    let bands = [];
    try {
      if (range[3] === "history") {
        const ids = [...new Set(defs.map((d) => d.entity).filter(Boolean))];
        const res = await this.hass.callWS({
          type: "history/history_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          entity_ids: ids,
          minimal_response: false,
          no_attributes: false,
          significant_changes_only: false,
        });
        for (const d of defs) {
          const rows = res[d.entity] || [];
          let lastAttrs = {};
          series[d.key] = rows
            .map((row) => {
              if (row.a) lastAttrs = row.a;
              const t = (row.lu ?? row.lc) * 1000;
              const v = d.attr ? num((row.a || lastAttrs)[d.attr]) : num(row.s);
              return [t, Number.isFinite(v) ? v : null];
            })
            .filter((p) => p[0]);
        }
        const stat = this._data.snapshot.thermostat?.entity_id;
        bands = this._actionBands(res[stat] || [], start.getTime(), end.getTime());
      } else {
        const ids = [...new Set(defs.map((d) => d.statsEntity || d.entity).filter((e) => e && e.startsWith("sensor.")))];
        const res = await this.hass.callWS({
          type: "recorder/statistics_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          statistic_ids: ids,
          period: "hour",
          types: ["mean"],
        });
        for (const d of defs) {
          const id = d.statsEntity || d.entity;
          if (d.key === "stat") continue; // the thermostat's reading has no statistics
          series[d.key] = (res[id] || []).map((row) => [row.start, num(row.mean)]);
        }
      }
      this._history = { start: start.getTime(), end: end.getTime(), series, bands, defs };
    } catch (err) {
      this._error = `History: ${err.message || err}`;
    } finally {
      this._loadingHistory = false;
    }
  }

  _actionBands(rows, start, end) {
    const bands = [];
    let cur = null;
    let lastAttrs = {};
    for (const row of rows) {
      if (row.a) lastAttrs = row.a;
      const t = (row.lu ?? row.lc) * 1000;
      const action = (row.a || lastAttrs).hvac_action;
      const kind = action === "heating" || action === "cooling" ? action : null;
      if (cur && cur.kind !== kind) {
        cur.to = t;
        bands.push(cur);
        cur = null;
      }
      if (kind && !cur) cur = { kind, from: Math.max(t, start) };
    }
    if (cur) {
      cur.to = end;
      bands.push(cur);
    }
    return bands;
  }

  _chart() {
    const hist = this._history;
    if (!hist) return html`<div class="chart-box"><div class="empty">${this._loadingHistory ? "Loading…" : ""}</div></div>`;
    const w = Math.max(260, this._width);
    const h = this._mobile ? 220 : 320;
    const pad = { l: this._mobile ? 32 : 40, r: 18, t: 12, b: 34 };
    const visible = hist.defs.filter((d) => this._show[d.key] && hist.series[d.key]?.length);
    const vals = visible.flatMap((d) => hist.series[d.key].map((p) => p[1]).filter((v) => v !== null));
    if (!vals.length)
      return html`<div class="chart-box"><div class="empty">${this._loadingHistory ? "Loading…" : "No data for this range yet."}</div>${this._legend(hist)}</div>`;
    const lo = Math.floor(Math.min(...vals) - 0.5);
    const hi = Math.ceil(Math.max(...vals) + 0.5);
    const x = (t) => pad.l + ((t - hist.start) / (hist.end - hist.start)) * (w - pad.l - pad.r);
    const y = (v) => pad.t + (1 - (v - lo) / (hi - lo || 1)) * (h - pad.t - pad.b);
    const path = (pts, step) => {
      let d = "";
      let prev = null;
      for (const [t, v] of pts) {
        if (v === null) {
          prev = null;
          continue;
        }
        const px = x(Math.max(t, hist.start)).toFixed(1);
        const py = y(v).toFixed(1);
        if (prev === null) d += `M${px},${py}`;
        else if (step) d += `H${px}V${py}`;
        else d += `L${px},${py}`;
        prev = v;
      }
      if (prev !== null && step) d += `H${x(hist.end).toFixed(1)}`;
      return d;
    };
    const hover = this._hover;
    return html`<div class="chart-box">
      <svg
        width=${w}
        height=${h}
        class="chart"
        @mousemove=${(e) => this._onHover(e, w, pad)}
        @mouseleave=${() => (this._hover = null)}
        @touchmove=${(e) => this._onHover(e.touches[0], w, pad, e.currentTarget)}
      >
        ${hist.bands.map(
          (b) => svg`<rect x=${x(b.from)} width=${Math.max(1, x(b.to) - x(b.from))} y=${h - pad.b + 4} height="6" rx="2" class="band ${b.kind}"></rect>`
        )}
        ${this._yGrid(lo, hi, y, pad.l, w - pad.r)}
        ${this._xTicks(hist, x, h, pad)}
        ${visible.map(
          (d) => svg`<path d=${path(hist.series[d.key], d.step)} fill="none" stroke=${d.color} stroke-width=${d.width} stroke-dasharray=${d.dash || ""} stroke-linejoin="round"></path>`
        )}
        ${hover ? svg`<line x1=${hover.x} x2=${hover.x} y1=${pad.t} y2=${h - pad.b} class="nowline"></line>` : nothing}
      </svg>
      ${hover ? this._tooltip(hover, visible, hist, w) : nothing}
      ${this._legend(hist)}
    </div>`;
  }

  _onHover(e, w, pad, target) {
    const svgEl = target || e.currentTarget;
    if (!svgEl || !this._history) return;
    const rect = svgEl.getBoundingClientRect();
    const px = e.clientX - rect.left;
    if (px < pad.l || px > w - pad.r) {
      this._hover = null;
      return;
    }
    const hist = this._history;
    const t = hist.start + ((px - pad.l) / (w - pad.l - pad.r)) * (hist.end - hist.start);
    this._hover = { x: px, t };
  }

  _valueAt(points, t) {
    let v = null;
    for (const [pt, pv] of points) {
      if (pt > t) break;
      v = pv;
    }
    return v;
  }

  _tooltip(hover, visible, hist, w) {
    const tw = 178;
    const left = this._mobile
      ? Math.max(0, Math.min(w - tw, hover.x - tw / 2))
      : hover.x > w / 2
      ? hover.x - tw - 12
      : hover.x + 12;
    const when = new Date(hover.t);
    const band = hist.bands.find((b) => b.from <= hover.t && hover.t <= b.to);
    return html`<div class="tooltip" style="left:${left}px">
      <div class="tt-time">${when.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}</div>
      ${visible.map((d) => {
        const v = this._valueAt(hist.series[d.key], hover.t);
        return html`<div class="tt-row"><i style="background:${d.color}"></i>${d.label}<b>${this._t(v)}</b></div>`;
      })}
      ${band ? html`<div class="tt-row ${band.kind}">${band.kind === "heating" ? "Heating" : "Cooling"}</div>` : nothing}
    </div>`;
  }

  _legend(hist) {
    return html`<div class="legend">
      ${hist.defs.map(
        (d) => html`<button class="leg ${this._show[d.key] ? "" : "off"}" @click=${() => (this._show = { ...this._show, [d.key]: !this._show[d.key] })}>
          <i class=${d.dash ? "dashed" : ""} style=${d.dash ? `border-color:${d.color}` : `background:${d.color}`}></i>${d.label}
        </button>`
      )}
      ${hist.bands.length
        ? html`<span class="leg static"><i class="band-key heating"></i>Heating</span><span class="leg static"><i class="band-key cooling"></i>Cooling</span>`
        : nothing}
    </div>`;
  }

  _yGrid(lo, hi, y, x1, x2) {
    const span = hi - lo;
    const step = span <= 6 ? 1 : span <= 14 ? 2 : span <= 30 ? 5 : 10;
    const lines = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      lines.push(svg`<line x1=${x1} x2=${x2} y1=${y(v)} y2=${y(v)} class="gl"></line>
        <text x=${x1 - 6} y=${y(v) + 4} class="axis" text-anchor="end">${v}°</text>`);
    }
    return lines;
  }

  _xTicks(hist, x, h, pad) {
    const span = hist.end - hist.start;
    const hour = 3600 * 1000;
    const stepH = span <= 26 * hour ? 3 : span <= 80 * hour ? 12 : span <= 8 * 24 * hour ? 24 : 24 * 5;
    const first = new Date(hist.start);
    first.setMinutes(0, 0, 0);
    if (stepH >= 24) first.setHours(0);
    else first.setHours(Math.ceil(first.getHours() / stepH) * stepH);
    const ticks = [];
    for (let t = first.getTime(); t <= hist.end; t += stepH * hour) {
      if (t < hist.start) continue;
      const d = new Date(t);
      const label =
        stepH >= 24
          ? d.toLocaleDateString([], { month: "short", day: "numeric" })
          : d.getHours() === 0
          ? d.toLocaleDateString([], { weekday: "short" })
          : d.toLocaleTimeString([], { hour: "numeric" });
      ticks.push(svg`<line x1=${x(t)} x2=${x(t)} y1=${pad.t} y2=${h - pad.b} class="gl v"></line>
        <text x=${x(t)} y=${h - 8} class="axis" text-anchor="middle">${label}</text>`);
    }
    return ticks;
  }

  // -------------------------------------------------------------- settings

  _settings() {
    if (!this.hass.user?.is_admin)
      return html`<ha-card><div class="empty">Only administrators can change the settings.</div></ha-card>`;
    const s = this._draft;
    if (!s) return nothing;
    return html`
      ${this._dirty || this._error || this._saved
        ? html`<div class="savebar ${this._error ? "error" : ""}">
            <span>${this._error ? this._error : this._dirty ? "Unsaved changes" : "Saved"}</span>
            ${this._dirty
              ? html`<button class="link" @click=${this._discard}>Discard</button>
                  <button class="primary" @click=${this._save}>Save</button>`
              : nothing}
          </div>`
        : nothing}
      ${this._roomsCard(s)} ${this._periodsCard(s)} ${this._comfortCard(s)}
      ${this._controlCard(s)} ${this._awayCard(s)} ${this._windowCard(s)} ${this._checksCard(s)}
    `;
  }

  _set(path, value) {
    const draft = clone(this._draft);
    let node = draft;
    for (const k of path.slice(0, -1)) node = node[k];
    node[path[path.length - 1]] = value;
    this._draft = draft;
    this._dirty = true;
    this._saved = false;
  }

  _discard() {
    this._draft = clone(this._data.settings);
    this._dirty = false;
    this._error = null;
  }

  async _save() {
    try {
      await this._ws({ type: `${D}/settings`, settings: this._draft });
      this._dirty = false;
      this._saved = true;
      setTimeout(() => (this._saved = false), 2500);
    } catch (err) {
      /* shown in the bar */
    }
  }

  _numField(label, path, opts = {}) {
    const value = path.reduce((n, k) => n?.[k], this._draft);
    return html`<label class="field">
      <span>${label}</span>
      <div class="input-wrap">
        <input
          type="number"
          .value=${value ?? ""}
          step=${opts.step ?? "any"}
          min=${opts.min ?? ""}
          max=${opts.max ?? ""}
          @change=${(e) => this._set(path, e.target.value === "" ? null : Number(e.target.value))}
        />
        ${opts.suffix ? html`<span class="suffix">${opts.suffix}</span>` : nothing}
      </div>
      ${opts.help ? html`<small>${opts.help}</small>` : nothing}
    </label>`;
  }

  _timeField(label, path) {
    const value = path.reduce((n, k) => n?.[k], this._draft);
    return html`<label class="field small">
      <span>${label}</span>
      <input type="time" .value=${value} @change=${(e) => this._set(path, e.target.value)} />
    </label>`;
  }

  _switchField(label, path, help) {
    const value = path.reduce((n, k) => n?.[k], this._draft);
    return html`<label class="toggle field-toggle">
      <ha-switch .checked=${!!value} @change=${(e) => this._set(path, e.target.checked)}></ha-switch>
      <span>${label}${help ? html`<small>${help}</small>` : nothing}</span>
    </label>`;
  }

  _name(entityId) {
    return this.hass.states[entityId]?.attributes.friendly_name || entityId;
  }

  _entityChips(path, candidates, placeholder) {
    const selected = path.reduce((n, k) => n?.[k], this._draft) || [];
    const remaining = candidates.filter((c) => !selected.includes(c));
    return html`<div class="chips">
      ${selected.map(
        (id) => html`<span class="echip" title=${id}>
          ${this._name(id)}
          ${this.hass.states[id] && !isNaN(Number(this.hass.states[id].state))
            ? html`<span class="muted">${this._t(Number(this.hass.states[id].state))}</span>`
            : nothing}
          <button @click=${() => this._set(path, selected.filter((s) => s !== id))} title="Remove">
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </span>`
      )}
      ${remaining.length
        ? html`<select
            class="add"
            @change=${(e) => {
              if (e.target.value) this._set(path, [...selected, e.target.value]);
              e.target.value = "";
            }}
          >
            <option value="">${placeholder}</option>
            ${remaining.map((id) => html`<option value=${id}>${this._name(id)} (${id})</option>`)}
          </select>`
        : nothing}
    </div>`;
  }

  _homeBadge(t) {
    const info = (this._data.notify_home || {})[t];
    if (!info || !info.tracker) return html`<span class="badge none">no location: never asked</span>`;
    if (info.home === null) return html`<span class="badge none">location unknown</span>`;
    return info.home
      ? html`<span class="badge home">home</span>`
      : html`<span class="badge away">away</span>`;
  }

  get _tempSensors() {
    return Object.keys(this.hass.states)
      .filter((id) => id.startsWith("sensor.") && this.hass.states[id].attributes.device_class === "temperature")
      .sort();
  }

  _roomsCard(s) {
    return html`<ha-card>
      <div class="card-title">Rooms</div>
      <div class="hint">Each room is the average of its sensors. Use real air sensors: door and button chips read warm.</div>
      ${s.rooms.map(
        (r, i) => html`<div class="room-edit">
          <div class="row">
            <input class="name" .value=${r.name} @change=${(e) => this._set(["rooms", i, "name"], e.target.value)} />
            <button class="icon-btn" title="Remove room" @click=${() => this._removeRoom(i)}>
              <ha-icon icon="mdi:delete-outline"></ha-icon>
            </button>
          </div>
          ${this._entityChips(["rooms", i, "sensors"], this._tempSensors, "Add sensor…")}
        </div>`
      )}
      <button class="link" @click=${this._addRoom}><ha-icon icon="mdi:plus"></ha-icon> Add room</button>
    </ha-card>`;
  }

  _addRoom() {
    const name = window.prompt("Room name");
    if (!name) return;
    let id = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "room";
    const ids = this._draft.rooms.map((r) => r.id);
    let n = 2;
    const base = id;
    while (ids.includes(id)) id = `${base}_${n++}`;
    this._set(["rooms"], [...this._draft.rooms, { id, name, sensors: [] }]);
  }

  _removeRoom(i) {
    const rooms = this._draft.rooms.filter((_, j) => j !== i);
    this._set(["rooms"], rooms);
  }

  _periodsCard(s) {
    return html`<ha-card>
      <div class="card-title">When each room matters</div>
      <div class="hint">
        In each period, give rooms a weight (default 1, 0 = ignore). The bedroom at night, the office
        during work… When periods overlap, the bigger weight wins.
      </div>
      ${s.periods.map(
        (p, i) => html`<div class="period">
          <div class="row wrap">
            <input class="name" .value=${p.name} @change=${(e) => this._set(["periods", i, "name"], e.target.value)} />
            ${this._timeField("From", ["periods", i, "start"])} ${this._timeField("To", ["periods", i, "end"])}
            <button class="icon-btn" title="Remove period" @click=${() => this._set(["periods"], s.periods.filter((_, j) => j !== i))}>
              <ha-icon icon="mdi:delete-outline"></ha-icon>
            </button>
          </div>
          <div class="days">
            ${DAYS.map(
              (d, di) => html`<button
                class="day ${p.days.includes(di) ? "on" : ""}"
                @click=${() =>
                  this._set(
                    ["periods", i, "days"],
                    p.days.includes(di) ? p.days.filter((x) => x !== di) : [...p.days, di].sort()
                  )}
              >${d}</button>`
            )}
          </div>
          <div class="weights">
            ${s.rooms.map((r) => {
              const w = p.weights[r.id] ?? 1;
              return html`<label class="weight">
                <span>${r.name}</span>
                <input
                  type="range"
                  min="0"
                  max="5"
                  step="0.5"
                  .value=${String(w)}
                  @change=${(e) => {
                    const weights = { ...p.weights, [r.id]: Number(e.target.value) };
                    if (weights[r.id] === 1) delete weights[r.id];
                    this._set(["periods", i, "weights"], weights);
                  }}
                />
                <b>${w}</b>
              </label>`;
            })}
          </div>
        </div>`
      )}
      <button class="link" @click=${this._addPeriod}><ha-icon icon="mdi:plus"></ha-icon> Add period</button>
    </ha-card>`;
  }

  _addPeriod() {
    const ids = this._draft.periods.map((p) => p.id);
    let n = 1;
    while (ids.includes(`period_${n}`)) n++;
    this._set(["periods"], [
      ...this._draft.periods,
      { id: `period_${n}`, name: `Period ${n}`, start: "12:00", end: "13:00", days: [0, 1, 2, 3, 4, 5, 6], weights: {} },
    ]);
  }

  _comfortCard(s) {
    const u = this._unit;
    return html`<ha-card>
      <div class="card-title">Comfort and learning</div>
      <div class="fields">
        ${this._numField("Lowest room target", ["limits", "min"], { suffix: u, help: "Never below this, whatever it learns." })}
        ${this._numField("Highest room target", ["limits", "max"], { suffix: u })}
        ${this._numField("Max thermostat push", ["limits", "max_offset"], { suffix: u, help: "How far past the room target the thermostat may be set." })}
        ${this._numField("Starting heat target", ["defaults", "heat"], { suffix: u, help: "Used when a schedule is reset." })}
        ${this._numField("Starting cool target", ["defaults", "cool"], { suffix: u })}
        ${this._numField("Hold after a change", ["hold_minutes"], { suffix: "min", min: 5, step: 5 })}
        ${this._numField("Too hot / too cold step", ["feedback_step"], { suffix: u, step: 0.5 })}
        ${this._numField("Learning rate", ["learning_rate"], { step: 0.05, min: 0.01, max: 1, help: "0.3 = each change moves the schedule 30% of the way." })}
      </div>
      ${this._switchField("Learn from changes and feedback", ["learning_enabled"])}
    </ha-card>`;
  }

  _controlCard(s) {
    const u = this._unit;
    const outdoorOptions = [
      ...Object.keys(this.hass.states).filter((id) => id.startsWith("weather.")),
      ...this._tempSensors,
    ];
    return html`<ha-card>
      <div class="card-title">Heating and cooling</div>
      <label class="field wide">
        <span>Outdoor temperature</span>
        <select @change=${(e) => this._set(["outdoor_sensor"], e.target.value || null)}>
          <option value="" ?selected=${!s.outdoor_sensor}>None</option>
          ${outdoorOptions.map((id) => html`<option value=${id} ?selected=${s.outdoor_sensor === id}>${this._name(id)} (${id})</option>`)}
        </select>
        <small>Used to decide between heating and cooling in Auto.</small>
      </label>
      <div class="fields">
        ${this._numField("Gap between heat and cool", ["min_gap"], { suffix: u, step: 0.5 })}
        ${this._numField("Switch heat ↔ cool past", ["switch_margin"], { suffix: u, step: 0.5, help: "How far past the other target before Auto switches." })}
        ${this._numField("Min time before switching", ["min_dwell_minutes"], { suffix: "min", step: 5 })}
        ${this._numField("Min time between setpoint changes", ["min_write_minutes"], { suffix: "min" })}
        ${this._numField("Ignore sensors silent for", ["stale_minutes"], { suffix: "min", step: 5 })}
        ${this._numField("Smoothing", ["smoothing"], { step: 0.05, min: 0.05, max: 1, help: "Lower = calmer, slower." })}
      </div>
    </ha-card>`;
  }

  _awayCard(s) {
    const people = Object.keys(this.hass.states).filter((id) => id.startsWith("person.")).sort();
    const u = this._unit;
    return html`<ha-card>
      <div class="card-title">Away</div>
      ${this._switchField("Set back when everyone is away", ["away", "enabled"])}
      ${s.away.enabled
        ? html`${this._entityChips(["away", "people"], people, "Add person…")}
            <div class="fields">
              ${this._numField("After away for", ["away", "delay_minutes"], { suffix: "min" })}
              ${this._numField("Away heat target", ["away", "heat"], { suffix: u })}
              ${this._numField("Away cool target", ["away", "cool"], { suffix: u })}
            </div>`
        : nothing}
    </ha-card>`;
  }

  _windowCard(s) {
    const candidates = Object.keys(this.hass.states)
      .filter((id) => {
        if (!id.startsWith("binary_sensor.")) return false;
        const dc = this.hass.states[id].attributes.device_class;
        return ["door", "window", "opening", "garage_door"].includes(dc) || /door|window/.test(id);
      })
      .sort();
    return html`<ha-card>
      <div class="card-title">Doors and windows</div>
      ${this._switchField("Pause while a door or window is open", ["window", "enabled"])}
      ${s.window.enabled
        ? html`${this._entityChips(["window", "sensors"], candidates, "Add door or window…")}
            <div class="fields">
              ${this._numField("Pause after open for", ["window", "open_minutes"], { suffix: "min" })}
              ${this._numField("Resume after closed for", ["window", "close_minutes"], { suffix: "min" })}
            </div>`
        : nothing}
    </ha-card>`;
  }

  _checksCard(s) {
    const targets = this._data.notify_targets || [];
    return html`<ha-card>
      <div class="card-title">Comfort checks</div>
      <div class="hint">
        Now and then, ask on your phone how the temperature feels (Too cold / Just right / Too hot).
        A phone is only asked while its location says it's home.
      </div>
      ${this._switchField("Send comfort checks", ["checks", "enabled"])}
      ${s.checks.enabled
        ? html`<div class="checks">
              ${targets.map(
                (t) => html`<label class="check">
                  <input
                    type="checkbox"
                    .checked=${s.checks.targets.includes(t)}
                    @change=${(e) =>
                      this._set(
                        ["checks", "targets"],
                        e.target.checked ? [...s.checks.targets, t] : s.checks.targets.filter((x) => x !== t)
                      )}
                  />
                  ${(this._data.notify_home || {})[t]?.name || t.replace("mobile_app_", "").replace(/_/g, " ")}
                  ${this._homeBadge(t)}
                </label>`
              )}
              ${targets.length ? nothing : html`<div class="empty">No mobile app devices found.</div>`}
            </div>
            <div class="fields">
              ${this._numField("Checks per day", ["checks", "per_day"], { min: 0, max: 6, step: 1 })}
              ${this._timeField("Not before", ["checks", "start"])} ${this._timeField("Not after", ["checks", "end"])}
            </div>`
        : nothing}
    </ha-card>`;
  }

  // ---------------------------------------------------------------- styles

  static get styles() {
    return css`
      :host {
        display: block;
        min-height: 100vh;
        background: var(--primary-background-color);
        color: var(--primary-text-color);
        font-family: var(--paper-font-body1_-_font-family, var(--ha-font-family-body, Roboto, sans-serif));
        --cp-heat: var(--state-climate-heat-color, #ff8100);
        --cp-cool: var(--state-climate-cool-color, #2b9af9);
        --cp-radius: var(--ha-card-border-radius, 12px);
      }
      .toolbar {
        display: flex;
        align-items: center;
        gap: 8px;
        height: var(--header-height, 56px);
        padding: 0 12px;
        background: var(--app-header-background-color, var(--primary-color));
        color: var(--app-header-text-color, var(--text-primary-color, #fff));
        border-bottom: var(--app-header-border-bottom, none);
        position: sticky;
        top: 0;
        z-index: 2;
      }
      .title {
        font-size: 20px;
        font-weight: 400;
        flex: 1;
        white-space: nowrap;
      }
      .tabs {
        display: flex;
        gap: 2px;
      }
      .tab {
        display: flex;
        align-items: center;
        gap: 6px;
        background: none;
        border: none;
        color: inherit;
        opacity: 0.75;
        padding: 8px 12px;
        border-radius: 18px;
        cursor: pointer;
        font: inherit;
        font-size: 14px;
      }
      .tab.active {
        opacity: 1;
        background: rgba(255, 255, 255, 0.16);
      }
      .bottom-nav {
        position: fixed;
        left: 0;
        right: 0;
        bottom: 0;
        z-index: 3;
        display: grid;
        grid-template-columns: repeat(4, 1fr);
        background: var(--card-background-color);
        border-top: 1px solid var(--divider-color);
        padding-bottom: env(safe-area-inset-bottom, 0px);
      }
      .bottom-nav .tab {
        flex-direction: column;
        gap: 2px;
        min-height: 56px;
        justify-content: center;
        padding: 6px 0;
        border-radius: 0;
        color: var(--secondary-text-color);
        opacity: 1;
        font-size: 12px;
      }
      .back {
        flex: none;
        width: 48px;
        height: 48px;
        display: flex;
        align-items: center;
        justify-content: center;
        background: none;
        border: none;
        border-radius: 50%;
        color: inherit;
        cursor: pointer;
      }
      .bottom-nav .tab.active {
        color: var(--primary-color);
        background: none;
      }
      .heatmap-v {
        display: grid;
        grid-template-columns: 56px 1fr 1fr;
        gap: 3px;
      }
      .heatmap-v .hh {
        text-align: center;
        font-size: 12px;
      }
      .heatmap-v .cell {
        height: 34px;
        font-size: 14px;
      }
      .content {
        max-width: 1200px;
        margin: 0 auto;
        padding: 16px;
        display: flex;
        flex-direction: column;
        gap: 16px;
      }
      .loading {
        padding: 32px;
        text-align: center;
      }
      ha-card {
        padding: 16px;
        display: block;
      }
      .grid {
        display: grid;
        grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
        gap: 16px;
      }
      :host([narrow]) .grid {
        grid-template-columns: 1fr;
      }
      .card-title {
        font-size: 18px;
        font-weight: 500;
        margin-bottom: 12px;
      }
      .card-title.row,
      .row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
      }
      .row.wrap {
        flex-wrap: wrap;
        justify-content: flex-start;
      }
      .muted,
      .hint,
      small,
      .tiny {
        color: var(--secondary-text-color);
      }
      .hint {
        font-size: 13px;
        margin: 4px 0 12px;
      }
      .tiny {
        font-size: 12px;
      }
      .empty {
        color: var(--secondary-text-color);
        padding: 16px 0;
        text-align: center;
      }
      button {
        font: inherit;
      }
      button.link {
        background: none;
        border: none;
        color: var(--primary-color);
        cursor: pointer;
        padding: 6px 8px;
        min-height: 36px;
        display: inline-flex;
        align-items: center;
        gap: 4px;
      }
      button.link.danger {
        color: var(--error-color);
      }
      button.primary {
        background: var(--primary-color);
        color: var(--text-primary-color, #fff);
        border: none;
        border-radius: 18px;
        padding: 8px 18px;
        cursor: pointer;
      }
      .hero-top {
        display: flex;
        justify-content: space-between;
        gap: 16px;
        flex-wrap: wrap;
      }
      .label {
        font-size: 13px;
        color: var(--secondary-text-color);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .big {
        font-size: 64px;
        font-weight: 300;
        line-height: 1.1;
      }
      .sub {
        color: var(--secondary-text-color);
        display: flex;
        align-items: center;
        gap: 4px;
        --mdc-icon-size: 18px;
      }
      .targets {
        display: flex;
        gap: 16px;
      }
      .target {
        text-align: center;
      }
      .target.heat .tval {
        color: var(--cp-heat);
      }
      .target.cool .tval {
        color: var(--cp-cool);
      }
      .stepper {
        display: flex;
        align-items: center;
        gap: 6px;
        margin: 4px 0;
      }
      .stepper button {
        width: 36px;
        height: 36px;
        border-radius: 50%;
        border: 1px solid var(--divider-color);
        background: var(--card-background-color);
        color: var(--primary-text-color);
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        --mdc-icon-size: 20px;
      }
      .tval {
        font-size: 28px;
        min-width: 72px;
        text-align: center;
      }
      .status {
        display: flex;
        align-items: center;
        gap: 8px;
        margin: 16px 0 12px;
        padding: 8px 12px;
        border-radius: var(--cp-radius);
        background: color-mix(in srgb, var(--primary-color) 10%, transparent);
      }
      .status.hold,
      .status.away {
        background: color-mix(in srgb, var(--warning-color, #ffa600) 15%, transparent);
      }
      .status.window_open,
      .status.paused,
      .status.no_sensors {
        background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent);
      }
      .status span {
        flex: 1;
      }
      .modes,
      .seg {
        display: flex;
        gap: 4px;
        flex-wrap: wrap;
      }
      .mode,
      .seg button {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        min-height: 36px;
        padding: 6px 14px;
        border-radius: 18px;
        border: 1px solid var(--divider-color);
        background: none;
        color: var(--primary-text-color);
        cursor: pointer;
        --mdc-icon-size: 18px;
      }
      .seg.small button {
        padding: 4px 10px;
        font-size: 13px;
      }
      .mode.on,
      .seg button.on {
        background: var(--primary-color);
        border-color: var(--primary-color);
        color: var(--text-primary-color, #fff);
      }
      .mode.on.heat,
      .seg button.on.heat {
        background: var(--cp-heat);
        border-color: var(--cp-heat);
      }
      .mode.on.cool,
      .seg button.on.cool {
        background: var(--cp-cool);
        border-color: var(--cp-cool);
      }
      .thermo-line {
        margin-top: 12px;
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: wrap;
        color: var(--secondary-text-color);
        --mdc-icon-size: 18px;
      }
      .thermo-line b.heating {
        color: var(--cp-heat);
      }
      .thermo-line b.cooling {
        color: var(--cp-cool);
      }
      .chip {
        font-size: 12px;
        padding: 2px 8px;
        border-radius: 10px;
        border: 1px solid var(--divider-color);
      }
      .feel-buttons {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
      }
      .feel-btn {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 6px;
        padding: 14px 6px;
        border-radius: var(--cp-radius);
        border: 1px solid var(--divider-color);
        background: var(--card-background-color);
        color: var(--primary-text-color);
        cursor: pointer;
        --mdc-icon-size: 28px;
      }
      .feel-btn:active {
        transform: scale(0.97);
      }
      .feel-btn.cold ha-icon {
        color: var(--cp-cool);
      }
      .feel-btn.hot ha-icon {
        color: var(--cp-heat);
      }
      .feel-btn.right ha-icon {
        color: var(--success-color, #43a047);
      }
      .toggle {
        display: flex;
        align-items: center;
        gap: 12px;
        cursor: pointer;
        padding: 6px 0;
      }
      .toggle small {
        display: block;
      }
      .room-list {
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      .room {
        display: grid;
        grid-template-columns: minmax(90px, 1.3fr) 64px 2fr 48px;
        align-items: center;
        gap: 8px;
      }
      .room.stale {
        opacity: 0.5;
      }
      .room-temp {
        font-weight: 500;
        text-align: right;
      }
      .room-temp.cold {
        color: var(--cp-cool);
      }
      .room-temp.hot {
        color: var(--cp-heat);
      }
      .bar {
        height: 8px;
        background: var(--divider-color);
        border-radius: 4px;
        overflow: hidden;
      }
      .bar div {
        height: 100%;
        background: var(--primary-color);
        border-radius: 4px;
      }
      .share {
        font-size: 12px;
        color: var(--secondary-text-color);
        text-align: right;
      }
      .events {
        display: flex;
        flex-direction: column;
      }
      .event {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 7px 0;
        border-bottom: 1px solid var(--divider-color);
        --mdc-icon-size: 18px;
        font-size: 14px;
      }
      .event:last-child {
        border-bottom: none;
      }
      .event ha-icon {
        color: var(--secondary-text-color);
      }
      .event.ev-adjust ha-icon {
        color: var(--primary-color);
      }
      .event.ev-error ha-icon {
        color: var(--error-color);
      }
      .event .msg {
        flex: 1;
      }
      .event .when {
        font-size: 12px;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }
      .heat-wrap {
        overflow-x: auto;
      }
      .heatmap {
        display: grid;
        grid-template-columns: 64px repeat(24, minmax(22px, 1fr));
        gap: 2px;
        min-width: 640px;
      }
      .hh {
        font-size: 11px;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }
      .dl {
        font-size: 12px;
        color: var(--secondary-text-color);
        display: flex;
        align-items: center;
      }
      .cell {
        border: none;
        border-radius: 4px;
        height: 40px;
        font-size: 12px;
        color: var(--primary-text-color);
        cursor: pointer;
        padding: 0;
      }
      .cell.now {
        outline: 2px solid var(--primary-text-color);
        outline-offset: -2px;
      }
      .cell.editing {
        outline: 2px solid var(--primary-color);
        outline-offset: -2px;
      }
      .editor {
        display: flex;
        align-items: center;
        gap: 12px;
        flex-wrap: wrap;
        margin-top: 12px;
        padding: 8px 12px;
        border-radius: var(--cp-radius);
        background: color-mix(in srgb, var(--primary-color) 8%, transparent);
      }
      .legend-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin: 8px 0;
        flex-wrap: wrap;
        font-size: 13px;
      }
      .chart-box {
        position: relative;
        width: 100%;
      }
      svg.chart {
        display: block;
        touch-action: pan-y;
      }
      .gl {
        stroke: var(--divider-color);
        stroke-width: 1;
      }
      line.gl.v {
        stroke-dasharray: 2 4;
      }
      .axis {
        fill: var(--secondary-text-color);
        font-size: 11px;
      }
      .nowline {
        stroke: var(--primary-text-color);
        stroke-width: 1;
        stroke-dasharray: 3 3;
        opacity: 0.6;
      }
      .band.heating,
      .band-key.heating {
        fill: var(--cp-heat);
        background: var(--cp-heat);
      }
      .band.cooling,
      .band-key.cooling {
        fill: var(--cp-cool);
        background: var(--cp-cool);
      }
      .legend {
        display: flex;
        flex-wrap: wrap;
        gap: 4px 14px;
        margin-top: 8px;
        font-size: 13px;
      }
      .legend span,
      .leg {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: none;
        border: none;
        color: var(--primary-text-color);
        padding: 2px 0;
        min-height: 32px;
        cursor: pointer;
      }
      .leg.static {
        cursor: default;
      }
      .leg.off {
        opacity: 0.4;
        text-decoration: line-through;
      }
      .legend i {
        width: 16px;
        height: 3px;
        border-radius: 2px;
        display: inline-block;
      }
      .legend i.dashed {
        height: 0;
        border-top: 2px dashed;
        background: none;
      }
      .legend i.band-key {
        height: 6px;
      }
      .tooltip {
        position: absolute;
        top: 8px;
        width: 178px;
        background: var(--card-background-color);
        border: 1px solid var(--divider-color);
        border-radius: 8px;
        padding: 8px 10px;
        font-size: 12px;
        pointer-events: none;
        box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0, 0, 0, 0.15));
      }
      .tt-time {
        font-weight: 500;
        margin-bottom: 4px;
      }
      .tt-row {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .tt-row b {
        margin-left: auto;
      }
      .tt-row i {
        width: 10px;
        height: 3px;
        display: inline-block;
      }
      .tt-row.heating {
        color: var(--cp-heat);
      }
      .tt-row.cooling {
        color: var(--cp-cool);
      }
      .table {
        display: flex;
        flex-direction: column;
        font-size: 14px;
      }
      .tr {
        display: grid;
        grid-template-columns: 1.2fr 1.6fr 0.7fr 0.7fr;
        gap: 8px;
        padding: 6px 0;
        border-bottom: 1px solid var(--divider-color);
        align-items: center;
      }
      .tr.th {
        color: var(--secondary-text-color);
        font-size: 12px;
      }
      .tiny-icon {
        --mdc-icon-size: 16px;
      }
      .tiny-icon.heat {
        color: var(--cp-heat);
      }
      .tiny-icon.cool {
        color: var(--cp-cool);
      }
      .savebar {
        position: sticky;
        top: calc(var(--header-height, 56px) + 8px);
        z-index: 1;
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 10px 16px;
        border-radius: var(--cp-radius);
        background: var(--card-background-color);
        box-shadow: var(--ha-card-box-shadow, 0 2px 6px rgba(0, 0, 0, 0.15));
        border-left: 4px solid var(--primary-color);
      }
      .savebar.error {
        border-left-color: var(--error-color);
      }
      .savebar span {
        flex: 1;
      }
      .fields {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
        gap: 12px 16px;
        margin: 8px 0;
      }
      .field {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 14px;
      }
      .field.wide {
        margin-bottom: 8px;
      }
      .field small {
        font-size: 12px;
      }
      .input-wrap {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      input,
      select {
        font: inherit;
        color: var(--primary-text-color);
        background: var(--card-background-color);
        border: 1px solid var(--divider-color);
        border-radius: 8px;
        padding: 8px 10px;
        min-width: 0;
      }
      input[type="number"] {
        width: 100px;
      }
      input.name {
        font-size: 16px;
        font-weight: 500;
        flex: 1;
        min-width: 140px;
      }
      input[type="range"] {
        padding: 0;
        border: none;
        accent-color: var(--primary-color);
        background: none;
        height: 32px;
      }
      input[type="checkbox"] {
        accent-color: var(--primary-color);
        width: 18px;
        height: 18px;
      }
      .suffix {
        color: var(--secondary-text-color);
      }
      .icon-btn {
        background: none;
        border: none;
        color: var(--secondary-text-color);
        cursor: pointer;
        width: 40px;
        height: 40px;
        flex: none;
        padding: 6px;
        border-radius: 50%;
      }
      .room-edit,
      .period {
        padding: 12px 0;
        border-bottom: 1px solid var(--divider-color);
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 8px;
        align-items: center;
      }
      .echip {
        display: inline-flex;
        align-items: center;
        gap: 2px;
        padding: 2px 2px 2px 10px;
        border-radius: 16px;
        background: color-mix(in srgb, var(--primary-color) 12%, transparent);
        font-size: 13px;
      }
      .echip button {
        background: none;
        border: none;
        cursor: pointer;
        color: var(--secondary-text-color);
        display: flex;
        padding: 6px;
        --mdc-icon-size: 16px;
      }
      select.add {
        font-size: 13px;
        min-height: 36px;
        padding: 5px 8px;
        max-width: 260px;
      }
      .days {
        display: flex;
        gap: 4px;
        margin: 8px 0;
        flex-wrap: wrap;
      }
      .day {
        border: 1px solid var(--divider-color);
        background: none;
        color: var(--primary-text-color);
        border-radius: 18px;
        min-height: 36px;
        min-width: 44px;
        padding: 4px 10px;
        cursor: pointer;
        font-size: 13px;
      }
      .day.on {
        background: var(--primary-color);
        border-color: var(--primary-color);
        color: var(--text-primary-color, #fff);
      }
      .weights {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
        gap: 4px 16px;
      }
      .weight {
        display: grid;
        grid-template-columns: 1fr 1.4fr 28px;
        align-items: center;
        gap: 8px;
        font-size: 14px;
      }
      .weight b {
        text-align: right;
      }
      .field.small input {
        width: 120px;
      }
      .checks {
        display: flex;
        flex-wrap: wrap;
        gap: 8px 20px;
        margin: 8px 0;
      }
      .check {
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .field-toggle {
        margin: 4px 0;
      }
      .badge {
        font-size: 11px;
        padding: 1px 8px;
        border-radius: 10px;
        text-transform: none;
        background: color-mix(in srgb, var(--secondary-text-color) 15%, transparent);
        color: var(--secondary-text-color);
      }
      .badge.home {
        background: color-mix(in srgb, var(--success-color, #43a047) 18%, transparent);
        color: var(--success-color, #43a047);
      }
      .card-title.row {
        flex-wrap: wrap;
      }

      @media (max-width: 700px) {
        .toolbar {
          padding: 0 4px;
        }
        .title {
          font-size: 18px;
        }
        .content {
          padding: 8px 8px calc(80px + env(safe-area-inset-bottom, 0px));
          gap: 8px;
        }
        ha-card {
          padding: 12px;
        }
        .grid {
          gap: 8px;
        }
        .card-title {
          font-size: 16px;
          margin-bottom: 8px;
        }
        .hero-top {
          flex-direction: column;
          gap: 8px;
        }
        .big {
          font-size: 48px;
        }
        .hero-top {
          display: block;
        }
        .targets {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
          align-items: start;
          gap: 8px;
          margin-top: 8px;
        }
        .target {
          background: color-mix(in srgb, var(--primary-text-color) 4%, transparent);
          border-radius: var(--cp-radius);
          padding: 8px 4px;
        }
        .stepper {
          justify-content: center;
        }
        .stepper button {
          width: 40px;
          height: 40px;
        }
        .tval {
          font-size: 24px;
          min-width: 60px;
        }
        .status {
          margin: 12px 0 8px;
          flex-wrap: wrap;
        }
        .modes {
          display: grid;
          grid-template-columns: repeat(4, 1fr);
        }
        .mode {
          flex-direction: column;
          gap: 2px;
          padding: 8px 2px;
          border-radius: 10px;
          font-size: 13px;
          justify-content: center;
        }
        .thermo-line {
          font-size: 13px;
        }
        .feel-btn {
          padding: 12px 4px;
          font-size: 13px;
        }
        .room {
          grid-template-columns: 1fr auto auto;
          grid-template-areas: "name temp share" "bar bar bar";
          row-gap: 4px;
        }
        .room-name {
          grid-area: name;
        }
        .room-temp {
          grid-area: temp;
        }
        .share {
          grid-area: share;
          min-width: 40px;
        }
        .bar {
          grid-area: bar;
          height: 6px;
        }
        .event {
          flex-wrap: wrap;
          font-size: 13px;
          gap: 4px 8px;
        }
        .event .when {
          width: 100%;
          padding-left: 26px;
        }
        .seg button {
          padding: 6px 10px;
          font-size: 13px;
        }
        .editor {
          position: sticky;
          bottom: calc(68px + env(safe-area-inset-bottom, 0px));
          background: var(--card-background-color);
          box-shadow: var(--ha-card-box-shadow, 0 2px 8px rgba(0, 0, 0, 0.2));
          border: 1px solid var(--divider-color);
          justify-content: space-between;
        }
        .tr {
          grid-template-columns: 1.1fr 1.5fr 0.7fr;
          font-size: 13px;
        }
        .tr > span:nth-child(4) {
          display: none;
        }
        .fields {
          grid-template-columns: 1fr;
          gap: 10px;
        }
        .field {
          display: grid;
          grid-template-columns: 1fr auto;
          align-items: center;
          gap: 2px 8px;
        }
        .field small {
          grid-column: 1 / -1;
        }
        .field.wide {
          display: flex;
          align-items: stretch;
        }
        .field.wide select {
          width: 100%;
        }
        input[type="number"] {
          width: 80px;
        }
        .weights {
          grid-template-columns: 1fr;
        }
        .period .row.wrap {
          gap: 8px;
        }
        .period input.name {
          flex: 1 1 calc(100% - 48px);
        }
        .row.wrap .field.small {
          display: flex;
          flex: 1;
        }
        .field.small input {
          width: 100%;
          box-sizing: border-box;
        }
        select.add {
          max-width: 100%;
          width: 100%;
        }
        .savebar {
          top: calc(var(--header-height, 56px) + 4px);
          padding: 8px 12px;
        }
        .legend {
          gap: 0 12px;
          font-size: 12px;
        }
      }
    `;
  }
}

customElements.define("comfort-pilot-panel", ComfortPilotPanel);
