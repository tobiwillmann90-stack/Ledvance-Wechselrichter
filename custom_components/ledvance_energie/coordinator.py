"""Liest den Wechselrichter zyklisch und rechnet die Energiewerte."""

from __future__ import annotations

import logging
import math
import time
from collections import deque
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    AKTIV_FENSTER, CONF_AKTIV, CONF_STEUERUNG, TURM_STROM, CONF_KAPAZITAET, CONF_MIN_SOC, CONF_TUERME, CONF_WP_ENTITY, DEFAULT_KAPAZITAET, DEFAULT_MIN_SOC, DEFAULT_TUERME,
    DOMAIN, SCAN_SEKUNDEN,
)
from .modbus import ModbusError, SolisModbus
from .steuerung import HALTE_BLOECKE, Speichersteuerung
from .registers import BLOECKE, KENNUNG, OPTIONAL, dekodiere, status_text

_LOGGER = logging.getLogger(__name__)

# Mitgelesene Einstellungen des Wechselrichters (Holding-Register) → (Adresse, Faktor)
HALTE_WERTE = {
    "rc_modus": (43135, 1), "rc_ladeleistung": (43136, 10), "rc_timeout": (43282, 1),
    "ladegrenze_leistung": (43130, 10), "entladegrenze_leistung": (43131, 10),
    "max_lade_soc": (43010, 1), "entlade_soc_wr": (43011, 1),
    "reserve_soc": (43024, 1), "speichermodus": (43110, 1), "reserve_netzladung": (43394, 10),
    "zwang_netzleistung": (43027, 10),
}

# Zähler für das Energie-Dashboard: Schlüssel → (heute, gestern, Gesamtregister in ganzen kWh)
ZAEHLER = {
    "pv": ("pv_heute", "pv_gestern", "pv_gesamt_kwh"),
    "akku_laden": ("akku_laden_heute", "akku_laden_gestern", "akku_laden_gesamt_kwh"),
    "akku_entladen": ("akku_entladen_heute", "akku_entladen_gestern", "akku_entladen_gesamt_kwh"),
    "verbrauch": ("verbrauch_heute", "verbrauch_gestern", "verbrauch_gesamt_kwh"),
    "bezug": ("bezug_heute", "bezug_gestern", "bezug_gesamt_kwh"),
    "einspeisung": ("einsp_heute", "einsp_gestern", "einsp_gesamt_kwh"),
}


def zaehler_schritt(z: dict[str, Any] | None, heute: float, gestern: float | None, gesamt: float | None,
                   tag: str) -> dict[str, Any]:
    """Gesamtzähler mit 0,1-kWh-Auflösung aus dem Tageswert fortschreiben.

    z: {'basis': kWh bis Tagesbeginn, 'heute': zuletzt gesehener Tageswert, 'stand': zuletzt ausgegebener Stand,
        'tag': Datum des letzten Werts}. Ein Tageswechsel zählt nur, wenn sich das Datum geändert hat und der
    Tageswert gefallen ist – kleine Rücksprünge am selben Tag werden ignoriert.
    """
    if z is None:  # erster Lauf: Gesamtregister (ganze kWh) als Ausgangspunkt
        basis = max(0.0, (gesamt or 0) - heute)
        return {"basis": basis, "heute": heute, "stand": round(basis + heute, 2), "tag": tag}
    basis, alt, alt_tag = z["basis"], z["heute"], z.get("tag")
    if tag != alt_tag and heute < alt - 0.05:
        # Vortag vollständig nehmen (falls HA den letzten Teil verpasst hat), sonst den letzten Stand
        basis += max(alt, gestern) if gestern is not None and gestern <= alt + 50 else alt
    else:
        if heute < alt:  # Rücksprung am selben Tag: alten Tageswert halten
            heute = alt
        if tag != alt_tag:  # neues Datum, aber der WR hat „heute“ noch nicht zurückgesetzt
            tag = alt_tag
    if gesamt is not None and basis < gesamt - heute - 1:  # z. B. nach Tagen ohne HA: am Gesamtregister ausrichten
        basis = gesamt - heute - 1
    stand = max(z["stand"], round(basis + heute, 2))  # nie rückwärts
    return {"basis": basis, "heute": heute, "stand": stand, "tag": tag}


class LedvanceCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SolisModbus) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=SCAN_SEKUNDEN))
        self.entry = entry
        self.client = client
        self.kennung: dict[str, int] = {}
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.zaehler: dict[str, dict[str, float]] = {}
        self._ohne: set[int] = set()            # optionale Blöcke, die der WR nicht kennt
        self._grenzen: deque[tuple[float, float]] = deque()  # (Zeit, Stromgrenze) für die Turmerkennung
        self.steuerung = Speichersteuerung()
        self._halte_zeit = -1e9
        self._ausfall_seit: float | None = None  # monotonic: seit wann der Wechselrichter nicht antwortet

    @property
    def opt(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    @property
    def kapazitaet(self) -> float:
        return float(self.opt.get(CONF_KAPAZITAET, DEFAULT_KAPAZITAET))

    @property
    def tuerme(self) -> int:
        return int(self.opt.get(CONF_TUERME, DEFAULT_TUERME))

    @property
    def steuerung_an(self) -> bool:
        return bool(self.opt.get(CONF_STEUERUNG, False))

    def _speicherdaten(self) -> dict[str, Any]:
        return {"zaehler": self.zaehler, "steuerung": self.steuerung.als_dict()}

    async def async_lade(self) -> None:
        gespeichert = await self._store.async_load() or {}
        self.zaehler = gespeichert.get("zaehler", {})
        self.steuerung.laden(gespeichert.get("steuerung"))

    async def async_speichere(self) -> None:
        await self._store.async_save(self._speicherdaten())

    def speichern_spaeter(self) -> None:
        self._store.async_delay_save(self._speicherdaten, 5)

    async def _async_update_data(self) -> dict[str, Any]:
        regs: dict[int, int] = {}
        try:
            if not self.kennung:
                vals = await self.client.read_input(*KENNUNG)
                self.kennung = {"modell": vals[0], "dsp": vals[1], "hmi": vals[2], "protokoll": vals[3]}
            for start, n in BLOECKE:
                for i, v in enumerate(await self.client.read_input(start, n)):
                    regs[start + i] = v
        except ModbusError as err:
            if self._ausfall_seit is None:
                self._ausfall_seit = time.monotonic()
            raise UpdateFailed(str(err)) from err
        if self._ausfall_seit is not None:
            dauer = time.monotonic() - self._ausfall_seit
            self._ausfall_seit = None
            if dauer >= 60:
                _LOGGER.warning("Verbindung zum Wechselrichter wieder da nach %.0f min Ausfall", dauer / 60)
        for start, n in OPTIONAL:
            if start in self._ohne:
                continue
            try:
                for i, v in enumerate(await self.client.read_input(start, n)):
                    regs[start + i] = v
            except ModbusError as err:
                if "Fehlercode" in str(err):
                    self._ohne.add(start)
                    _LOGGER.info("Register %s+%s werden nicht unterstützt (%s)", start, n, err)
        jetzt_mono = time.monotonic()
        if jetzt_mono - self._halte_zeit >= 60:  # Einstellungen des WR mitlesen (nur Anzeige)
            self._halte_zeit = jetzt_mono
            for start, n in HALTE_BLOECKE:
                if start in self._ohne:
                    continue
                try:
                    for i, v in enumerate(await self.client.read_holding(start, n)):
                        self.steuerung.halte[start + i] = v
                except ModbusError as err:
                    if "Fehlercode" in str(err):
                        self._ohne.add(start)
        d = dekodiere(regs)
        d.update(self.kennung)
        self._ableiten(d)
        st = self.steuerung
        if self.steuerung_an and st.pausiert:
            if st.pause_offen:  # einmal das eigene Laden beenden, danach nichts mehr schreiben
                try:
                    await st.pausieren(self.client)
                    st.pause_offen = False
                except ModbusError as err:
                    _LOGGER.warning("Pause: eigenes Laden konnte nicht beendet werden: %s", err)
                self.speichern_spaeter()
        elif self.steuerung_an:
            if await st.tick(self.client, dt_util.now(), jetzt_mono, d):
                self.speichern_spaeter()
        elif st.schreibt:
            try:
                await st.aus(self.client)
            except ModbusError as err:
                _LOGGER.warning("Steuerung ausgeschaltet, Rücknahme fehlgeschlagen: %s", err)
            self.speichern_spaeter()
        d["ladeplan"] = (("Pausiert – " if st.pausiert else "") + st.status_text()) if self.steuerung_an \
            else "Steuerung aus"
        h = st.halte
        for key, (addr, faktor) in HALTE_WERTE.items():
            d[key] = h[addr] * faktor if addr in h else None
        return d

    # ------------------------------------------------------------------ abgeleitete Werte
    def wp_leistung(self) -> float | None:
        ent = self.opt.get(CONF_WP_ENTITY)
        st = self.hass.states.get(ent) if ent else None
        if st is None:
            return None
        try:
            v = float(st.state)
        except (TypeError, ValueError):
            return None
        return v * 1000 if st.attributes.get("unit_of_measurement") == "kW" else v

    def aktive_tuerme(self, d: dict[str, Any], jetzt: float | None = None) -> tuple[int, str]:
        """Anzahl aktiver Türme: fest aus den Einstellungen oder aus der Stromgrenze des BMS (40 A je Turm).

        Das BMS meldet die Summe der Grenzen aller zugeschalteten Türme. Bei Kälte oder fast vollem/leerem
        Speicher drosselt es; deshalb zählt der Höchstwert der letzten Stunde (Lade- oder Entladegrenze).
        Ein zugeschalteter Turm wird sofort erkannt, ein abgeschalteter nach spätestens einer Stunde.
        """
        fest = int(self.opt.get(CONF_AKTIV, 0) or 0)
        if fest:
            return max(1, min(self.tuerme, fest)), "eingestellt"
        jetzt = time.monotonic() if jetzt is None else jetzt
        g = max((x for x in (d.get("bms_ladegrenze"), d.get("bms_entladegrenze")) if x is not None), default=None)
        if g is not None and g > 0:
            self._grenzen.append((jetzt, g))
        while self._grenzen and self._grenzen[0][0] < jetzt - AKTIV_FENSTER:
            self._grenzen.popleft()
        if not self._grenzen:
            return self.tuerme, "unbekannt"
        hoechst = max(x for _, x in self._grenzen)
        return max(1, min(self.tuerme, math.ceil((hoechst - 1) / TURM_STROM))), "automatisch"

    def _ableiten(self, d: dict[str, Any]) -> None:
        # PV je String
        for n in (1, 2, 3, 4):
            u, i = d.get(f"pv_u{n}"), d.get(f"pv_i{n}")
            d[f"pv_p{n}"] = round(u * i) if u is not None and i is not None else None
        # Netz: + Bezug, − Einspeisung (Zähler meldet + = Einspeisung)
        zp = d.get("z_p")
        d["netz"] = None if zp is None else -zp
        d["netz_bezug"] = None if zp is None else max(-zp, 0)
        d["netz_einspeisung"] = None if zp is None else max(zp, 0)
        # Akku: + Laden, − Entladen
        p, r = d.get("akku_p_betrag"), d.get("akku_richtung")
        if p is None or r is None:
            d["akku"] = d["akku_laden"] = d["akku_entladen"] = None
        else:
            p = abs(p)
            d["akku"] = p if r == 0 else -p
            d["akku_laden"] = p if r == 0 else 0
            d["akku_entladen"] = p if r == 1 else 0
        # Akku-Inhalt und Restzeit
        aktiv, art = self.aktive_tuerme(d)
        d["aktive_tuerme"], d["aktive_tuerme_art"] = aktiv, art
        soc, kap = d.get("soc"), self.kapazitaet * aktiv / max(1, self.tuerme)
        d["akku_kapazitaet_aktiv"] = round(kap, 2)
        min_soc = float(self.opt.get(CONF_MIN_SOC, DEFAULT_MIN_SOC))
        d["akku_inhalt"] = None if soc is None else round(soc / 100 * kap, 2)
        d["akku_nutzbar"] = None if soc is None else round(max(0.0, soc - min_soc) / 100 * kap, 2)
        rest = None
        if soc is not None and d.get("akku"):
            if d["akku"] < -50:
                rest = max(0.0, soc - min_soc) / 100 * kap * 1000 / -d["akku"] * 60
            elif d["akku"] > 50:
                rest = (100 - soc) / 100 * kap * 1000 / d["akku"] * 60
        d["akku_restzeit"] = None if rest is None else round(rest)
        d["akku_restzeit_art"] = None if rest is None else ("bis leer" if d["akku"] < 0 else "bis voll")
        # Haus, Wärmepumpe
        wp = self.wp_leistung()
        d["wp"] = None if wp is None else round(wp)
        haus = d.get("haus")
        d["haus_ohne_wp"] = None if haus is None else (haus if wp is None else max(0, round(haus - wp)))
        # Autarkie / Eigenverbrauch
        if haus and d["netz_bezug"] is not None:
            d["autarkie_jetzt"] = round(max(0.0, min(1.0, (haus - d["netz_bezug"]) / haus)) * 100)
        else:
            d["autarkie_jetzt"] = None
        vh, bh, ph, eh = (d.get(k) for k in ("verbrauch_heute", "bezug_heute", "pv_heute", "einsp_heute"))
        d["autarkie_heute"] = round(max(0.0, 1 - bh / vh) * 100) if vh and bh is not None else None
        d["eigenverbrauch_heute"] = round(max(0.0, 1 - eh / ph) * 100) if ph and eh is not None else None
        d["status_text"] = status_text(d.get("status"))
        # Gesamtzähler (Energie-Dashboard)
        geaendert = False
        tag = dt_util.now().date().isoformat()
        for key, (k_heute, k_gestern, k_gesamt) in ZAEHLER.items():
            h = d.get(k_heute)
            if h is None:
                continue
            neu = zaehler_schritt(self.zaehler.get(key), h, d.get(k_gestern), d.get(k_gesamt), tag)
            if neu != self.zaehler.get(key):
                self.zaehler[key] = neu
                geaendert = True
            d[f"{key}_gesamt"] = neu["stand"]
        if geaendert:
            self._store.async_delay_save(self._speicherdaten, 60)
