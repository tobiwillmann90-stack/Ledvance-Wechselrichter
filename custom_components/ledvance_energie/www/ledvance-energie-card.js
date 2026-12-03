// LEDVANCE Energie: interaktive Energiefluss-Karte (PV, Netz, Haus, Wärmepumpe, Speichertürme).
// Ohne Abhängigkeiten. Linien laufen in Flussrichtung, schneller bei mehr Leistung. Antippen öffnet die Details.
const LE_DEFAULTS = {
  pv: "sensor.energie_pv_leistung",
  haus: "sensor.energie_hausverbrauch",
  netz: "sensor.energie_netzleistung",           // + Bezug, − Einspeisung
  akku: "sensor.energie_akkuleistung",           // + Laden, − Entladen
  soc: "sensor.energie_akku_ladezustand",
  aktiv: "sensor.energie_akku_aktive_turme",
  sperre: "switch.energie_speicher_gesperrt",       // Speicher gesperrt (entlädt nicht)       // aktive Türme (inaktive werden ausgegraut)
  restzeit: "sensor.energie_akku_restzeit",
  wp: null,                                      // Leistung der Wärmepumpe (optional)
  wp_cop: null,
  pv_heute: "sensor.energie_pv_heute",
  verbrauch_heute: "sensor.energie_verbrauch_heute",
  bezug_heute: "sensor.energie_netzbezug_heute",
  einsp_heute: "sensor.energie_einspeisung_heute",
  autarkie_heute: "sensor.energie_autarkie_heute",
  eigen_heute: "sensor.energie_eigenverbrauch_heute",
  tuerme: 3,
  module: 4,
};

const LE_FARBEN = { pv: "#f5a623", netz_bezug: "#e5484d", netz_einsp: "#30a46c", akku: "#12a594", haus: "#3e63dd", wp: "#0091ff" };

class LedvanceEnergieCard extends HTMLElement {
  setConfig(config) {
    this._c = { ...LE_DEFAULTS, ...(config || {}) };
    if (this._c.wp === "none" || this._c.wp === "") this._c.wp = null;
    this._built = false;
  }

  static getStubConfig() { return {}; }
  getCardSize() { return 8; }
  getGridOptions() { return { columns: "full" }; }

  _num(id) {
    const st = id && this._hass && this._hass.states[id];
    if (!st) return null;
    const v = parseFloat(st.state);
    if (isNaN(v)) return null;
    return st.attributes.unit_of_measurement === "kW" ? v * 1000 : v;
  }

  _fmtW(w) {
    if (w === null) return "–";
    const a = Math.abs(w);
    return a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 1 : 2).replace(".", ",")} kW` : `${Math.round(a)} W`;
  }

  _more(id) {
    if (!id) return;
    const ev = new Event("hass-more-info", { bubbles: true, composed: true });
    ev.detail = { entityId: id };
    this.dispatchEvent(ev);
  }

  _build() {
    const c = this._c, wp = !!c.wp, n = Math.max(1, Math.min(6, parseInt(c.tuerme, 10) || 3));
    const tw = 34, gap = 12, totalW = n * tw + (n - 1) * gap, x0 = 300 - totalW / 2;
    let tuerme = "";
    for (let i = 0; i < n; i++) {
      const x = x0 + i * (tw + gap);
      let fugen = "";
      for (let m = 1; m < c.module; m++) fugen += `<line x1="${x}" x2="${x + tw}" y1="${352 + m * (64 / c.module)}" y2="${352 + m * (64 / c.module)}" class="fuge"/>`;
      tuerme += `<g class="turm" data-turm="${i}"><rect x="${x}" y="352" width="${tw}" height="64" rx="5" class="huelle"/>
        <rect x="${x + 3}" y="413" width="${tw - 6}" height="0" rx="3" class="fuell" data-turm="${i}"/>${fugen}
        <rect x="${x + tw / 2 - 6}" y="347" width="12" height="5" rx="1.5" class="pol"/></g>`;
    }
    this.attachShadow && !this.shadowRoot && this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; }
        ha-card { padding: 12px 12px 8px; overflow:hidden; }
        svg { width:100%; height:auto; display:block; font-family: var(--paper-font-body1_-_font-family, inherit); }
        .lbl { fill: var(--secondary-text-color); font-size: 13px; text-anchor: middle; }
        .val { fill: var(--primary-text-color); font-size: 17px; font-weight: 600; text-anchor: middle; }
        .sub { fill: var(--secondary-text-color); font-size: 12px; text-anchor: middle; }
        .node { cursor: pointer; }
        .node circle.bg { fill: var(--card-background-color, #fff); stroke-width: 3; }
        .node:hover circle.bg { filter: brightness(1.08); }
        .linie { fill:none; stroke: var(--divider-color, #ccc); stroke-width: 3; stroke-linecap: round; opacity:.55; }
        .fluss { fill:none; stroke-width: 4; stroke-linecap: round; stroke-dasharray: 2 14; opacity: 0;
                 animation: le-lauf 1s linear infinite; transition: opacity .4s; }
        .fluss.an { opacity: 1; }
        .fluss.rueck { animation-direction: reverse; }
        @keyframes le-lauf { to { stroke-dashoffset: -16; } }
        .huelle { fill: var(--card-background-color,#fff); stroke: ${LE_FARBEN.akku}; stroke-width: 2.5; }
        .fuell { fill: ${LE_FARBEN.akku}; opacity: .85; transition: height .8s, y .8s; }
        .fuge { stroke: var(--card-background-color,#fff); stroke-width: 1.5; opacity:.9; }
        .pol { fill: ${LE_FARBEN.akku}; }
        .turm { transition: opacity .6s; }
        .turm.aus { opacity: .35; }
        .turm.aus .huelle { stroke: var(--disabled-text-color, #9e9e9e); }
        .turm.aus .pol { fill: var(--disabled-text-color, #9e9e9e); }
        .turm.aus .fuell { display: none; }
        .hub { fill: var(--secondary-background-color, #eee); stroke: var(--divider-color,#bbb); stroke-width: 2; }
        .tage { display:grid; grid-template-columns: repeat(6, 1fr); gap: 4px; margin-top: 4px; }
        .tag { text-align:center; padding: 6px 2px; border-radius: 10px; background: var(--secondary-background-color, #f3f3f3); cursor:pointer; }
        .tag b { display:block; font-size: 15px; color: var(--primary-text-color); }
        .tag span { font-size: 11px; color: var(--secondary-text-color); }
        @media (max-width: 500px) { .tage { grid-template-columns: repeat(3, 1fr); } }
      </style>
      <ha-card>
        <svg viewBox="0 0 600 470">
          <!-- Linien: PV→WR, Netz↔WR, WR→Haus, WR↔Akku, Haus→WP -->
          <path id="p-pv" class="linie" d="M300 112 V 180"/><path class="fluss" data-l="pv" d="M300 112 V 180" stroke="${LE_FARBEN.pv}"/>
          <path class="linie" d="M128 210 H 270"/><path class="fluss" data-l="netz" d="M128 210 H 270"/>
          <path class="linie" d="M330 210 H 472"/><path class="fluss" data-l="haus" d="M330 210 H 472" stroke="${LE_FARBEN.haus}"/>
          <path class="linie" d="M300 240 V 330"/><path class="fluss" data-l="akku" d="M300 240 V 330" stroke="${LE_FARBEN.akku}"/>
          ${wp ? `<path class="linie" d="M520 258 V 362"/><path class="fluss" data-l="wp" d="M520 258 V 362" stroke="${LE_FARBEN.wp}"/>` : ""}
          <circle cx="300" cy="210" r="28" class="hub"/>
          <path d="M288 216 q6 -14 12 0 t12 0" stroke="var(--secondary-text-color)" stroke-width="2.4" fill="none"/>
          <!-- PV -->
          <g class="node" data-e="pv"><circle class="bg" cx="300" cy="66" r="44" stroke="${LE_FARBEN.pv}"/>
            <g stroke="${LE_FARBEN.pv}" stroke-width="3" stroke-linecap="round">
              <circle cx="300" cy="52" r="9" fill="${LE_FARBEN.pv}"/>
              <path d="M300 34v5M300 65v5M282 52h5M313 52h5M288 40l3.5 3.5M308.5 60.5l3.5 3.5M312 40l-3.5 3.5M291.5 60.5l-3.5 3.5"/></g>
            <text class="val" x="300" y="92" data-v="pv">–</text></g>
          <text class="lbl" x="300" y="14">Photovoltaik</text>
          <!-- Netz -->
          <g class="node" data-e="netz"><circle class="bg" cx="84" cy="210" r="44" stroke="var(--divider-color,#999)" data-ring="netz"/>
            <path d="M84 178 l-11 30 h22 z M76 196 h16 M73 205 h22 M84 178 v-4" stroke="var(--secondary-text-color)" stroke-width="2.4" fill="none" stroke-linejoin="round"/>
            <text class="val" x="84" y="232" data-v="netz">–</text></g>
          <text class="lbl" x="84" y="272" data-t="netz">Netz</text>
          <!-- Haus -->
          <g class="node" data-e="haus"><circle class="bg" cx="520" cy="210" r="44" stroke="${LE_FARBEN.haus}"/>
            <path d="M505 200 l15 -14 l15 14 v14 h-30 z M516 214 v-8 h8 v8" stroke="${LE_FARBEN.haus}" stroke-width="2.6" fill="none" stroke-linejoin="round"/>
            <text class="val" x="520" y="236" data-v="haus">–</text></g>
          <text class="lbl" x="520" y="${wp ? 278 : 272}" text-anchor="middle" dx="${wp ? 46 : 0}">Haus</text>
          ${wp ? `<g class="node" data-e="wp"><circle class="bg" cx="520" cy="400" r="38" stroke="${LE_FARBEN.wp}"/>
            <path d="M504 386 h32 v18 h-32 z M512 395 a4 4 0 1 0 0.1 0 M528 404 v6 M512 404 v6" stroke="${LE_FARBEN.wp}" stroke-width="2.4" fill="none"/>
            <text class="val" x="520" y="424" data-v="wp" style="font-size:15px">–</text></g>
            <text class="lbl" x="520" y="455">Wärmepumpe <tspan data-v="cop"></tspan></text>` : ""}
          <!-- Akku -->
          <g class="node" data-e="soc">${tuerme}
            <text class="val" x="300" y="${436}" data-v="akku" style="font-size:15px">–</text></g>
          <text class="lbl" x="${x0 - 14}" y="388" text-anchor="end" style="text-anchor:end">Speicher</text>
          <text class="val" x="${x0 - 14}" y="408" style="text-anchor:end" data-v="soc">–</text>
          <text class="sub" x="${x0 - 14}" y="424" style="text-anchor:end" data-v="aktiv"></text>
          <text class="sub" x="300" y="456" data-v="rest"></text>
        </svg>
        <div class="tage">
          <div class="tag" data-e="pv_heute"><b data-v="pv_heute">–</b><span>PV heute</span></div>
          <div class="tag" data-e="verbrauch_heute"><b data-v="verbrauch_heute">–</b><span>Verbrauch</span></div>
          <div class="tag" data-e="bezug_heute"><b data-v="bezug_heute">–</b><span>Netzbezug</span></div>
          <div class="tag" data-e="einsp_heute"><b data-v="einsp_heute">–</b><span>Einspeisung</span></div>
          <div class="tag" data-e="autarkie_heute"><b data-v="autarkie_heute">–</b><span>Autarkie</span></div>
          <div class="tag" data-e="eigen_heute"><b data-v="eigen_heute">–</b><span>Eigenverbrauch</span></div>
        </div>
      </ha-card>`;
    this.shadowRoot.querySelectorAll("[data-e]").forEach((el) => {
      el.addEventListener("click", () => this._more(this._c[el.dataset.e]));
    });
    this._built = true;
  }

  _fluss(name, w, rueck, farbe) {
    const el = this.shadowRoot.querySelector(`.fluss[data-l="${name}"]`);
    if (!el) return;
    const an = w !== null && Math.abs(w) >= 20;
    el.classList.toggle("an", an);
    el.classList.toggle("rueck", !!rueck);
    if (farbe) el.setAttribute("stroke", farbe);
    if (an) {
      // 20 W → 2,4 s je Strich, 10 kW → 0,35 s
      const d = Math.max(0.35, 2.4 - Math.log10(Math.abs(w) / 20) * 0.75);
      el.style.animationDuration = `${d.toFixed(2)}s`;
    }
  }

  _setText(key, text) {
    const el = this.shadowRoot.querySelector(`[data-v="${key}"]`);
    if (el) el.textContent = text;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._c) return;
    if (!this._built) this._build();
    const c = this._c;
    const pv = this._num(c.pv), haus = this._num(c.haus), netz = this._num(c.netz), akku = this._num(c.akku);
    const soc = this._num(c.soc), wp = this._num(c.wp);
    this._setText("pv", this._fmtW(pv));
    this._setText("haus", this._fmtW(haus));
    this._setText("netz", this._fmtW(netz));
    this._setText("akku", akku === null ? "–" : `${akku > 20 ? "lädt " : akku < -20 ? "entlädt " : ""}${this._fmtW(akku)}`);
    this._setText("soc", soc === null ? "–" : `${Math.round(soc)} %`);
    const t = this.shadowRoot.querySelector('[data-t="netz"]');
    if (t) t.textContent = netz === null ? "Netz" : netz > 20 ? "Netzbezug" : netz < -20 ? "Einspeisung" : "Netz";
    const ring = this.shadowRoot.querySelector('[data-ring="netz"]');
    if (ring) ring.setAttribute("stroke", netz > 20 ? LE_FARBEN.netz_bezug : netz < -20 ? LE_FARBEN.netz_einsp : "var(--divider-color,#999)");
    // Flüsse: Netz→WR bei Bezug, WR→Netz bei Einspeisung; WR→Akku beim Laden, Akku→WR beim Entladen
    this._fluss("pv", pv, false);
    this._fluss("netz", netz, netz !== null && netz < 0, netz !== null && netz < 0 ? LE_FARBEN.netz_einsp : LE_FARBEN.netz_bezug);
    this._fluss("haus", haus, false);
    this._fluss("akku", akku, akku !== null && akku < 0);
    if (c.wp) {
      this._fluss("wp", wp, false);
      this._setText("wp", this._fmtW(wp));
      const cop = this._num(c.wp_cop);
      this._setText("cop", cop !== null && wp > 50 ? `· COP ${cop.toFixed(1).replace(".", ",")}` : "");
    }
    // Türme: inaktive ausgrauen
    const n = this.shadowRoot.querySelectorAll(".turm").length;
    const ak = this._num(c.aktiv);
    const aktiv = ak === null ? n : Math.max(0, Math.min(n, Math.round(ak)));
    this.shadowRoot.querySelectorAll(".turm").forEach((t, i) => t.classList.toggle("aus", i >= aktiv));
    const sp = c.sperre && this._hass.states[c.sperre];
    const gesperrt = !!sp && sp.state === "on";
    this._setText("aktiv", [aktiv < n ? `${aktiv} von ${n} aktiv` : "", gesperrt ? "🔒 gesperrt" : ""].filter(Boolean).join(" · "));
    // Türme: gemeinsamer Ladezustand
    const h = soc === null ? 0 : Math.max(0, Math.min(100, soc)) / 100 * 58;
    this.shadowRoot.querySelectorAll(".fuell").forEach((r) => {
      r.setAttribute("height", h.toFixed(1));
      r.setAttribute("y", (413 - h).toFixed(1));
      r.style.opacity = soc !== null && soc < 15 ? ".55" : ".85";
    });
    const rest = this._hass.states[c.restzeit];
    if (rest && !isNaN(parseFloat(rest.state))) {
      const m = parseFloat(rest.state), art = rest.attributes.art || "";
      const txt = m >= 600 ? `${Math.round(m / 60)} h` : m >= 60 ? `${Math.floor(m / 60)} h ${Math.round(m % 60)} min` : `${Math.round(m)} min`;
      this._setText("rest", `${txt} ${art}`);
    } else this._setText("rest", "");
    const kwh = (id) => { const v = this._num(this._c[id]); return v === null ? "–" : `${v.toFixed(1).replace(".", ",")} kWh`; };
    const pct = (id) => { const v = this._num(this._c[id]); return v === null ? "–" : `${Math.round(v)} %`; };
    for (const k of ["pv_heute", "verbrauch_heute", "bezug_heute", "einsp_heute"]) this._setText(k, kwh(k));
    for (const k of ["autarkie_heute", "eigen_heute"]) this._setText(k, pct(k));
  }
}

if (!customElements.get("ledvance-energie-card")) {
  customElements.define("ledvance-energie-card", LedvanceEnergieCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "ledvance-energie-card", name: "LEDVANCE Energiefluss",
    description: "PV, Netz, Haus, Wärmepumpe und Speichertürme mit animierten Energieflüssen" });
}
