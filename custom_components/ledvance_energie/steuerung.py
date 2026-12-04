"""Speichersteuerung: Speicher sperren (nicht entladen) und zeitgesteuert aus dem Netz laden.

Schreibt nur, wenn die Steuerung in den Einstellungen eingeschaltet ist.

* Laden: Fernsteuerbefehl des Wechselrichters (RC). 43135 = 1 (Zwangsladen) muss zuerst geschrieben werden,
  dann 43136 (Leistung in 10 W) und 43282 (Zeitablauf in Minuten). Der Wechselrichter fällt nach Ablauf von
  selbst in den Normalbetrieb zurück; Home Assistant erneuert den Befehl jede Minute. Fällt HA aus, endet
  das Laden also spätestens nach RC_TIMEOUT Minuten.
* Sperren: Entlade-SOC 43011 („Überentladungs-SOC“) auf den aktuellen Ladestand. Steigt der Ladestand durch
  PV, wird die Grenze in Schritten von SPERR_SCHRITT % nachgezogen (das Register liegt im EEPROM, deshalb nicht
  bei jedem Prozent). Beim Freigeben wird der vorherige Wert zurückgeschrieben. Danach entlädt der WR erst
  wieder oberhalb Entlade-SOC + Überentladungs-Hysterese (am WR einstellbar, z. B. 5 %).
  Live getestet am LHT-HV-10K F2: 43131 (Entladeleistungsgrenze) wirkt nicht, 43011 wirkt sofort.
  Die Sperre bleibt bewusst über Neustarts bestehen (die Energie soll gehalten werden).
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any

from .modbus import ModbusError, SolisModbus

_LOGGER = logging.getLogger(__name__)

RC_MODUS = 43135        # 0 = aus, 1 = Zwangsladen, 2 = Zwangsentladen
RC_LADEN = 43136        # Zwangsladeleistung, 10 W je Einheit
RC_TIMEOUT = 43282      # Minuten, danach Rückfall in den Normalbetrieb
ENTLADE_SOC = 43011     # Überentladungs-SOC in %
RC_TIMEOUT_MIN = 5
ERNEUERN_S = 60         # Ladebefehl und Sperre so oft erneuern/prüfen
ENTLADE_SOC_FALLBACK = 10  # %, falls der ursprüngliche Wert unbekannt ist
SPERR_SCHRITT = 5          # % – Sperrgrenze erst nachziehen, wenn der Ladestand so weit darüber liegt
SPERR_MAX = 100
PRUEF_ANLAUF = 120         # s nach Ladebeginn, bevor die Ladeleistung geprüft wird
PRUEF_DAUER = 180          # s mit zu wenig Ladeleistung, bis gewarnt wird
PRUEF_ANTEIL = 0.3         # „zu wenig“: unter 30 % der bestellten Leistung

# Haltewerte zum Mitlesen (Diagnose): Block 43128–43137, 43282, 43010–43011
HALTE_BLOECKE = [(43128, 10), (43282, 1), (43010, 2)]

STATUS_TEXT = {
    None: "Kein Ladeplan",
    "geplant": "Geplant",
    "laedt": "Lädt",
    "fertig": "Fertig",
    "abgebrochen": "Abgebrochen",
}


def fenster(jetzt: datetime, von: time, bis: time) -> tuple[datetime, datetime]:
    """Nächstes Zeitfenster von–bis (über Mitternacht möglich). Läuft es gerade, beginnt es heute."""
    start = jetzt.replace(hour=von.hour, minute=von.minute, second=0, microsecond=0)
    ende = jetzt.replace(hour=bis.hour, minute=bis.minute, second=0, microsecond=0)
    if ende <= start:
        ende += timedelta(days=1)
    if ende - timedelta(days=1) > jetzt and start - timedelta(days=1) <= jetzt:
        # Fenster hat gestern begonnen und läuft noch (z. B. 22:00–05:00, jetzt 01:00)
        start -= timedelta(days=1)
        ende -= timedelta(days=1)
    elif ende <= jetzt:
        start += timedelta(days=1)
        ende += timedelta(days=1)
    return start, ende


def _t(s: str | None, default: time) -> time:
    try:
        h, m = (int(x) for x in str(s).split(":")[:2])
        return time(h, m)
    except (TypeError, ValueError):
        return default


class Speichersteuerung:
    """Zustand und Ablauf; die Schreibzugriffe laufen über den übergebenen Modbus-Client."""

    def __init__(self) -> None:
        self.gesperrt = False
        self.entlade_alt: int | None = None   # ursprünglicher Wert von 43011 (Entlade-SOC %)
        self.sperre_aktiv = False             # 43011 steht (laut uns) auf der Sperrgrenze
        self.sperr_soc: int | None = None     # aktuell geschriebene Sperrgrenze
        self.menge = 5.0                      # kWh (Formular)
        self.leistung = 3.0                   # kW (Formular)
        self.von = time(2, 0)
        self.bis = time(5, 0)
        self.plan: dict[str, Any] | None = None
        self.halte: dict[int, int] = {}       # zuletzt gelesene Haltewerte
        self.fehler: str | None = None
        self._laden_aktiv = False
        self._letzte_schrift = 0.0
        self._letzte_pruefung = 0.0
        self._letzter_tick: float | None = None
        self._laden_seit: float | None = None   # Beginn des Zwangsladens (für die Plausibilitätsprüfung)
        self._zu_wenig = 0.0                    # s, die der Akku deutlich weniger lädt als bestellt

    # ------------------------------------------------------------------ Speichern
    def als_dict(self) -> dict[str, Any]:
        return {"gesperrt": self.gesperrt, "entlade_alt": self.entlade_alt, "sperre_aktiv": self.sperre_aktiv,
                "sperr_soc": self.sperr_soc,
                "menge": self.menge, "leistung": self.leistung, "von": self.von.strftime("%H:%M"),
                "bis": self.bis.strftime("%H:%M"), "plan": self.plan}

    def laden(self, d: dict[str, Any] | None) -> None:
        d = d or {}
        self.gesperrt = bool(d.get("gesperrt", False))
        self.entlade_alt = d.get("entlade_alt")
        self.sperre_aktiv = bool(d.get("sperre_aktiv", False))
        self.sperr_soc = d.get("sperr_soc")
        self.menge = float(d.get("menge", self.menge))
        self.leistung = float(d.get("leistung", self.leistung))
        self.von = _t(d.get("von"), self.von)
        self.bis = _t(d.get("bis"), self.bis)
        self.plan = d.get("plan")

    # ------------------------------------------------------------------ Bedienung
    def planen(self, jetzt: datetime) -> dict[str, Any]:
        start, ende = fenster(jetzt, self.von, self.bis)
        self.plan = {"von": start.isoformat(), "bis": ende.isoformat(), "kwh": round(self.menge, 2),
                     "kw": round(self.leistung, 2), "geladen": 0.0, "status": "geplant", "grund": None,
                     "warnung": None}
        return self.plan

    def abbrechen(self) -> None:
        if self.plan and self.plan.get("status") in ("geplant", "laedt"):
            self.plan["status"] = "abgebrochen"
            self.plan["grund"] = "von Hand abgebrochen"

    @property
    def status(self) -> str | None:
        return self.plan.get("status") if self.plan else None

    def status_text(self) -> str:
        p = self.plan
        if not p:
            return STATUS_TEXT[None]
        st = p.get("status")
        von, bis = datetime.fromisoformat(p["von"]), datetime.fromisoformat(p["bis"])
        f = lambda x: f"{x:.1f}".replace(".", ",")
        if st == "geplant":
            tag = "" if von.date() == datetime.now(von.tzinfo).date() else f"{von:%d.%m.} "
            return f"Geplant: {tag}{von:%H:%M}–{bis:%H:%M}, {f(p['kwh'])} kWh mit {f(p['kw'])} kW"
        w = f" – ⚠️ {p['warnung']}" if p.get("warnung") else ""
        if st == "laedt":
            return f"Lädt: {f(p['geladen'])} von {f(p['kwh'])} kWh (bis {bis:%H:%M}){w}"
        if st == "fertig":
            return f"Fertig: {f(p['geladen'])} kWh geladen ({p.get('grund') or ''})".replace(" ()", "") + w
        return f"Abgebrochen nach {f(p['geladen'])} kWh"

    # ------------------------------------------------------------------ Ablauf (alle 10 s)
    async def tick(self, client: SolisModbus, jetzt: datetime, mono: float, d: dict[str, Any]) -> bool:
        """Plan abarbeiten und Sperre durchsetzen. Ergebnis: True, wenn sich der Zustand geändert hat."""
        geaendert = False
        dt = 0.0 if self._letzter_tick is None else min(30.0, max(0.0, mono - self._letzter_tick))
        self._letzter_tick = mono
        p = self.plan
        soll_laden = False
        if p and p["status"] in ("geplant", "laedt"):
            von, bis = datetime.fromisoformat(p["von"]), datetime.fromisoformat(p["bis"])
            if jetzt >= bis:
                geaendert |= self._fertig("Zeitfenster vorbei" if p["status"] == "laedt" else "Zeitfenster verpasst")
            elif jetzt >= von:
                if p["status"] == "geplant":
                    p["status"] = "laedt"
                    geaendert = True
                elif d.get("akku_laden") is not None:
                    p["geladen"] = round(p["geladen"] + d["akku_laden"] * dt / 3.6e6, 3)
                soc = d.get("soc")
                if p["geladen"] >= p["kwh"] - 0.005:
                    geaendert |= self._fertig("Ziel erreicht")
                elif soc is not None and soc >= 100:
                    geaendert |= self._fertig("Speicher voll")
                else:
                    soll_laden = True
                    geaendert |= self._pruefe_leistung(p, d.get("akku_laden"), mono, dt)
        elif p and p["status"] == "abgebrochen" and self._laden_aktiv:
            geaendert = True
        try:
            await self._laden_setzen(client, soll_laden, mono)
            await self._sperre_setzen(client, self.gesperrt, mono, d.get("soc"))
            self.fehler = None
        except ModbusError as err:
            self.fehler = str(err)
            _LOGGER.warning("Speichersteuerung: Schreiben fehlgeschlagen: %s", err)
        return geaendert

    def _pruefe_leistung(self, p: dict[str, Any], ist: float | None, mono: float, dt: float) -> bool:
        """Lädt der Akku nach dem Anlauf über PRUEF_DAUER deutlich weniger als bestellt, Warnung im Plan vermerken.

        Gesehen am LHT-HV-10K F2: Nach Erreichen der Entlade-SOC lädt der WR von sich aus langsam nach
        (ca. 200–300 W, „Erholungsladen“). Solange das läuft, nimmt er den Zwangsladebefehl an, setzt ihn aber
        nicht um.
        """
        if self._laden_seit is None:
            self._laden_seit = mono
        if ist is None or mono - self._laden_seit < PRUEF_ANLAUF:
            return False
        soll = p["kw"] * 1000
        if ist < PRUEF_ANTEIL * soll:
            self._zu_wenig += dt
        else:
            self._zu_wenig = 0.0
            if p.get("warnung") and ist >= 0.6 * soll:
                p["warnung"] = None
                return True
            return False
        if self._zu_wenig >= PRUEF_DAUER and not p.get("warnung"):
            p["warnung"] = f"Wechselrichter lädt nur {ist:.0f} W statt {soll:.0f} W"
            _LOGGER.warning("Ladeplan: %s (Erholungsladen nach Erreichen der Entladegrenze?)", p["warnung"])
            return True
        return False

    def _fertig(self, grund: str) -> bool:
        assert self.plan is not None
        self.plan["status"] = "fertig"
        self.plan["grund"] = grund
        if self.plan["geladen"] > 0.05:
            self.gesperrt = True  # gekaufte Energie halten, bis von Hand freigegeben
        return True

    async def _laden_setzen(self, client: SolisModbus, an: bool, mono: float) -> None:
        if an:
            if not self._laden_aktiv or mono - self._letzte_schrift >= ERNEUERN_S:
                w = int(round((self.plan or {}).get("kw", self.leistung) * 100))  # kW → 10 W
                await client.write_register(RC_MODUS, 1)   # zuerst einschalten, sonst übernimmt der WR nichts
                await client.write_register(RC_LADEN, max(0, min(w, 6000)))
                await client.write_register(RC_TIMEOUT, RC_TIMEOUT_MIN)
                if not self._laden_aktiv:
                    _LOGGER.info("Zwangsladen gestartet: %s W", w * 10)
                self._laden_aktiv = True
                self._letzte_schrift = mono
        elif self._laden_aktiv:
            await client.write_register(RC_MODUS, 0)
            self._laden_aktiv = False
            self._laden_seit, self._zu_wenig = None, 0.0
            _LOGGER.info("Zwangsladen beendet")

    async def _sperre_setzen(self, client: SolisModbus, sperren: bool, mono: float, soc: float | None) -> None:
        if sperren:
            if soc is None:
                return
            ziel = int(max(min(soc, SPERR_MAX), 0))
            if not self.sperre_aktiv:
                if self.entlade_alt is None:
                    self.entlade_alt = (await client.read_holding(ENTLADE_SOC, 1))[0]
                ziel = max(ziel, self.entlade_alt)
                await client.write_register(ENTLADE_SOC, ziel)
                self.sperre_aktiv, self.sperr_soc = True, ziel
                self._letzte_pruefung = mono
                _LOGGER.info("Speicher gesperrt: Entlade-SOC %s %% (vorher %s %%)", ziel, self.entlade_alt)
            elif mono - self._letzte_pruefung >= ERNEUERN_S:
                self._letzte_pruefung = mono
                if self.sperr_soc is not None and ziel >= self.sperr_soc + SPERR_SCHRITT:
                    await client.write_register(ENTLADE_SOC, ziel)   # PV hat nachgeladen: Grenze nachziehen
                    self.sperr_soc = ziel
                    _LOGGER.info("Sperrgrenze nachgezogen: %s %%", ziel)
                elif (await client.read_holding(ENTLADE_SOC, 1))[0] != self.sperr_soc:
                    await client.write_register(ENTLADE_SOC, self.sperr_soc)   # z. B. in der App verstellt
                    _LOGGER.info("Sperrgrenze erneuert: %s %%", self.sperr_soc)
        elif self.sperre_aktiv:
            alt = ENTLADE_SOC_FALLBACK if self.entlade_alt is None else self.entlade_alt
            await client.write_register(ENTLADE_SOC, alt)
            self.sperre_aktiv, self.sperr_soc, self.entlade_alt = False, None, None
            _LOGGER.info("Speicher freigegeben: Entlade-SOC wieder %s %%", alt)

    async def aus(self, client: SolisModbus) -> None:
        """Steuerung wurde ausgeschaltet: Zwangsladen beenden und Sperre aufheben."""
        self.abbrechen()
        self.gesperrt = False
        await self._laden_setzen(client, False, 0.0)
        await self._sperre_setzen(client, False, 0.0, None)

    @property
    def schreibt(self) -> bool:
        return self._laden_aktiv or self.sperre_aktiv

    async def stopp(self, client: SolisModbus) -> None:
        """Beim Entladen der Integration: Zwangsladen beenden (die Sperre bleibt)."""
        if self._laden_aktiv:
            try:
                await client.write_register(RC_MODUS, 0)
            except ModbusError as err:
                _LOGGER.warning("Zwangsladen konnte nicht beendet werden (endet nach %s min von selbst): %s",
                                RC_TIMEOUT_MIN, err)
            self._laden_aktiv = False
