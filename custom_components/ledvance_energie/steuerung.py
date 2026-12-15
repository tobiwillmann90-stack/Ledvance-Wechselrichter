"""Speichersteuerung: Speicher sperren (nicht entladen) und zeitgesteuert aus dem Netz laden.

Schreibt nur, wenn die Steuerung in den Einstellungen eingeschaltet ist.

* Laden: Fernsteuerbefehl des Wechselrichters (RC). 43135 = 1 (Zwangsladen) muss zuerst geschrieben werden,
  dann 43136 (Leistung in 10 W) und 43282 (Zeitablauf in Minuten). Der Wechselrichter fällt nach Ablauf von
  selbst in den Normalbetrieb zurück; Home Assistant erneuert den Befehl jede Minute. Fällt HA aus, endet
  das Laden also spätestens nach RC_TIMEOUT Minuten.
* Sperren: Battery-Reserve-Modus (43110 Bit 4) mit Reserve-SOC 43024 = Ladestand und Netzladeleistung 43394 auf
  dem Minimum. Nur wenn der WR die Netzladeleistung nicht übernimmt: Entlade-SOC 43011 (höchstens 40 %).
  Frühere Fassung (bis 0.3.7): Entlade-SOC 43011 („Überentladungs-SOC“) auf den aktuellen Ladestand. Steigt der Ladestand durch
  PV, wird die Grenze in Schritten von SPERR_SCHRITT % nachgezogen (das Register liegt im EEPROM, deshalb nicht
  bei jedem Prozent). Beim Freigeben wird der vorherige Wert zurückgeschrieben. Danach entlädt der WR erst
  wieder oberhalb Entlade-SOC + Überentladungs-Hysterese (am WR einstellbar, z. B. 5 %).
  Live getestet am LHT-HV-10K F2: 43131 (Entladeleistungsgrenze) wirkt nicht, 43011 wirkt sofort.
  Die Sperre bleibt bewusst über Neustarts bestehen (die Energie soll gehalten werden).
* Erholungsladen: Liegt der Ladestand unter der Entladegrenze (43011), ignoriert der WR den Fernsteuerbefehl und
  auch das Netzladen der Reserve. Er lädt dann nur mit seiner eigenen Zwangsladung, deren Leistung 43027
  („Maximale Netzleistung beim Zwangsaufladen“, 10 W je Einheit) begrenzt. Getestet 14.12.: 1000 W -> ~950 W,
  10 kW -> 9,7 kW. Steht die Zwangsladung still, stößt das Einschalten von Peak-Shaving (43110 Bit 8) sie an.
  Während eines Ladeplans steht 43027 deshalb auf der Plan-Leistung; greift der Fernsteuerbefehl nicht (unter der
  Entladegrenze oder nach dem Anlauf deutlich zu wenig), wird zusätzlich Peak-Shaving eingeschaltet und bei
  Bedarf aus/ein neu angestoßen. Ohne Ladeplan steht 43027 auf ZWANG_RUHE (500 W), Peak-Shaving nur, wenn es
  von uns kam, wird wieder ausgeschaltet.
* Pause: schreibt gar nichts mehr (Werte aus der App bleiben). Beim Pausieren wird nur das eigene Laden beendet
  (Fernsteuerbefehl aus, eigenes Peak-Shaving aus, 43027 auf 500 W).
"""

from __future__ import annotations

import asyncio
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
ENTLADE_SOC_MAX = 40       # % – höher nimmt der WR 43011 nicht an (stillschweigend verworfen, getestet 04.12.)
RESERVE_SOC = 43024        # Backup-/Reserve-SOC %; nur bei aktivem Reserve-Modus schreibbar
SPEICHERMODUS = 43110      # Bitfeld, Bit 4 = Battery-Reserve
RESERVE_BIT = 1 << 4
RESERVE_NETZ = 43394       # Netzladeleistung im Reserve-Modus, 10 W je Einheit (App: „10000 W“ = 1000)
RESERVE_NETZ_SPERRE = 30   # während der Sperre: Netzladeleistung aufs Minimum (App: 300 W)
PRUEF_ANLAUF = 120         # s nach Ladebeginn, bevor die Ladeleistung geprüft wird
PRUEF_DAUER = 180          # s mit zu wenig Ladeleistung, bis gewarnt wird
PRUEF_ANTEIL = 0.3         # „zu wenig“: unter 30 % der bestellten Leistung
ZWANG_NETZ = 43027         # max. Netzleistung der WR-eigenen Zwangsladung (auch Erholungsladen), 10 W je Einheit
ZWANG_RUHE = 50            # ohne Ladeplan: 500 W
ZWANG_MAX = 1000           # 10 kW
PEAK_BIT = 1 << 8          # 43110 Bit 8 = Peak-Shaving (stößt die Zwangsladung an)
HEIL_BIT = 1 << 10         # 43110 Bit 10 = Batterie heilen (langsam bis zum Heilungs-SOC, Zellausgleich)
HEIL_SOC = 43482           # Batterie Heilung SOC (%)
PEAK_ANSTOSS = 120         # s: lädt es mit Peak-Shaving so lange nicht, einmal aus/ein
BMS_NULL_S = 300           # s: so lange Ladestromgrenze 0 A -> Plan beenden (z. B. ein Turm voll)

# Haltewerte zum Mitlesen (Diagnose): Block 43128–43137, 43282, 43010–43011
HALTE_BLOECKE = [(43128, 10), (43282, 1), (43010, 2), (43024, 1), (43027, 1), (43110, 1), (43394, 1),
                 (HEIL_SOC, 1)]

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
        self.sperr_roh: int | None = None     # eigene Sperrgrenze ohne Anhebung auf die Entladegrenze
        self.methode: str | None = None       # "soc" (43011, bis 40 %) oder "reserve" (Reserve-Modus, darüber)
        self.modus_alt: int | None = None     # 43110 vor der Reserve-Sperre
        self.netz_alt: int | None = None      # 43394 vor der Reserve-Sperre
        self.warnung: str | None = None
        self.entladen_bis = 0                 # % – Speicher nur bis hierhin entladen (0 = aus)
        self._basis: list | None = None       # (gesperrt, entladen_bis) bei der letzten Festlegung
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
        self.pausiert = False                   # schreibt nichts (Werte aus der App bleiben)
        self.pause_offen = False                # beim Pausieren einmal das eigene Laden beenden
        self.peak_gesetzt = False               # Peak-Shaving wurde von uns eingeschaltet
        self.weg: str | None = None             # womit gerade geladen wird (Anzeige)
        self._zwang_an = False                  # 43027 steht auf der Plan-Leistung
        self._zwang_pruef = -1e9
        self._peak_zeit = 0.0
        self._bms_null_seit: float | None = None

    # ------------------------------------------------------------------ Speichern
    def als_dict(self) -> dict[str, Any]:
        return {"gesperrt": self.gesperrt, "entlade_alt": self.entlade_alt, "sperre_aktiv": self.sperre_aktiv,
                "sperr_soc": self.sperr_soc, "sperr_roh": self.sperr_roh, "methode": self.methode, "modus_alt": self.modus_alt,
                "netz_alt": self.netz_alt, "warnung": self.warnung, "entladen_bis": self.entladen_bis,
                "basis": self._basis,
                "menge": self.menge, "leistung": self.leistung, "von": self.von.strftime("%H:%M"),
                "bis": self.bis.strftime("%H:%M"), "plan": self.plan, "pausiert": self.pausiert,
                "peak_gesetzt": self.peak_gesetzt, "zwang_an": self._zwang_an}

    def laden(self, d: dict[str, Any] | None) -> None:
        d = d or {}
        self.gesperrt = bool(d.get("gesperrt", False))
        self.entlade_alt = d.get("entlade_alt")
        self.sperre_aktiv = bool(d.get("sperre_aktiv", False))
        self.sperr_soc = d.get("sperr_soc")
        self.sperr_roh = d.get("sperr_roh")
        self.methode = d.get("methode") or ("soc" if self.sperre_aktiv else None)
        self.modus_alt = d.get("modus_alt")
        self.netz_alt = d.get("netz_alt")
        self.warnung = d.get("warnung")
        self.entladen_bis = int(d.get("entladen_bis", 0) or 0)
        self._basis = d.get("basis")
        self.menge = float(d.get("menge", self.menge))
        self.leistung = float(d.get("leistung", self.leistung))
        self.von = _t(d.get("von"), self.von)
        self.bis = _t(d.get("bis"), self.bis)
        self.plan = d.get("plan")
        self.pausiert = bool(d.get("pausiert", False))
        self.peak_gesetzt = bool(d.get("peak_gesetzt", False))
        self._zwang_an = bool(d.get("zwang_an", False))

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
                elif self._bms_sperrt(d.get("bms_ladegrenze"), mono):
                    # z. B. ein Turm hat die obere Spannungsgrenze erreicht: weiter Anstoßen bringt nichts
                    geaendert |= self._fertig("BMS lässt nicht mehr laden (Ladestromgrenze 0 A)")
                else:
                    soll_laden = True
                    geaendert |= self._pruefe_leistung(p, d.get("akku_laden"), mono, dt)
        elif p and p["status"] == "abgebrochen" and self._laden_aktiv:
            geaendert = True
        try:
            await self._laden_setzen(client, soll_laden, mono)
            await self._zwang_setzen(client, soll_laden, mono, d)
            await self._sperre_setzen(client, self.gesperrt, mono, d.get("soc"), self.entladen_bis)
            self.fehler = None
        except ModbusError as err:
            self.fehler = str(err)
            _LOGGER.warning("Speichersteuerung: Schreiben fehlgeschlagen: %s", err)
        return geaendert

    def _bms_sperrt(self, grenze: float | None, mono: float) -> bool:
        if grenze is None or grenze > 0:
            self._bms_null_seit = None
            return False
        if self._bms_null_seit is None:
            self._bms_null_seit = mono
        return mono - self._bms_null_seit >= BMS_NULL_S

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
            p["warnung"] = f"Wechselrichter lädt nur {ist:.0f} W statt {soll:.0f} W" + (
                " (trotz Zwangsladung über Peak-Shaving)" if self.peak_gesetzt else "")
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

    async def _peak(self, client: SolisModbus, an: bool) -> bool:
        """Peak-Shaving-Bit setzen/löschen. Ergebnis: True, wenn sich etwas geändert hat."""
        modus = (await client.read_holding(SPEICHERMODUS, 1))[0]
        neu = modus | PEAK_BIT if an else modus & ~PEAK_BIT
        if neu == modus:
            return False
        await client.write_register(SPEICHERMODUS, neu)
        self.halte[SPEICHERMODUS] = neu
        return True

    async def _zwang_ruhe(self, client: SolisModbus) -> None:
        """Eigenes Laden über die Zwangsladung beenden: Peak-Shaving (nur unseres) aus, 43027 auf 500 W."""
        if self.peak_gesetzt:
            await self._peak(client, False)
            self.peak_gesetzt = False
            _LOGGER.info("Peak-Shaving wieder aus")
        await client.write_register(ZWANG_NETZ, ZWANG_RUHE)
        self.halte[ZWANG_NETZ] = ZWANG_RUHE
        self._zwang_an = False
        self.weg = None

    async def _zwang_setzen(self, client: SolisModbus, an: bool, mono: float, d: dict[str, Any]) -> None:
        """Zwangsladung des WR (greift auch im Erholungsladen unter der Entladegrenze) passend zum Ladeplan."""
        if not an:
            if self._zwang_an or self.peak_gesetzt:
                await self._zwang_ruhe(client)
                self._zwang_pruef = mono
            elif mono - self._zwang_pruef >= ERNEUERN_S:
                self._zwang_pruef = mono
                ist = self.halte.get(ZWANG_NETZ)
                if ist is not None and ist != ZWANG_RUHE:
                    await client.write_register(ZWANG_NETZ, ZWANG_RUHE)
                    self.halte[ZWANG_NETZ] = ZWANG_RUHE
                    _LOGGER.info("Zwangsladeleistung %s W -> %s W (kein Ladeplan)", ist * 10, ZWANG_RUHE * 10)
            return
        p = self.plan or {}
        soll_w = float(p.get("kw", self.leistung)) * 1000
        w = max(ZWANG_RUHE, min(ZWANG_MAX, int(round(soll_w / 10))))
        if not self._zwang_an or (mono - self._zwang_pruef >= ERNEUERN_S and self.halte.get(ZWANG_NETZ) != w):
            await client.write_register(ZWANG_NETZ, w)
            self.halte[ZWANG_NETZ] = w
            self._zwang_an = True
            self._zwang_pruef = mono
        soc, grenze, ist = d.get("soc"), self.halte.get(ENTLADE_SOC), d.get("akku_laden")
        unter = soc is not None and grenze is not None and soc < grenze
        schwach = (ist is not None and self._laden_seit is not None and mono - self._laden_seit >= PRUEF_ANLAUF
                   and ist < PRUEF_ANTEIL * soll_w)
        if not self.peak_gesetzt and (unter or schwach):
            if await self._peak(client, True):
                self.peak_gesetzt = True
                _LOGGER.info("Ladeplan: %s – Zwangsladung über Peak-Shaving mit %s W",
                             "unter der Entladegrenze" if unter else "Fernsteuerbefehl greift nicht", w * 10)
            self._peak_zeit = mono
        elif self.peak_gesetzt and mono - self._peak_zeit >= PEAK_ANSTOSS and ist is not None \
                and ist < PRUEF_ANTEIL * soll_w:
            await self._peak(client, False)
            await asyncio.sleep(3)
            await self._peak(client, True)
            self._peak_zeit = mono
            _LOGGER.info("Ladeplan: Zwangsladung lädt nicht – Peak-Shaving neu angestoßen")
        self.weg = "Zwangsladung (Peak-Shaving)" if self.peak_gesetzt else "Fernsteuerbefehl"

    async def pausieren(self, client: SolisModbus) -> None:
        """Pause: eigenes Laden beenden, danach nichts mehr schreiben."""
        if self.plan and self.plan.get("status") == "laedt":
            self.plan["status"] = "abgebrochen"
            self.plan["grund"] = "Steuerung pausiert"
        await self._laden_setzen(client, False, 0.0)
        await self._zwang_ruhe(client)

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

    async def _sperre_setzen(self, client: SolisModbus, gesperrt: bool, mono: float, soc: float | None,
                             bis: int = 0) -> None:
        """Reserve-SOC festlegen. Gesperrt: aktueller Ladestand (nicht entladen). „Entladen bis“ X: der Akku darf
        bis X entladen; liegt er darunter, wird der aktuelle Stand gehalten und mit PV bis X nachgezogen – nie über
        den Ladestand, sonst würde der WR aus dem Netz nachladen."""
        if gesperrt or bis > 0:
            if soc is None:
                return
            jetzt = int(max(min(soc, SPERR_MAX), 0))
            obergrenze = SPERR_MAX if gesperrt else bis
            ziel = min(jetzt, obergrenze)
            basis = [bool(gesperrt), int(bis)]
            if not self.sperre_aktiv:
                if self.entlade_alt is None:
                    self.entlade_alt = (await client.read_holding(ENTLADE_SOC, 1))[0]
                ziel = await self._reserve_an(client, max(ziel, self.entlade_alt))
                self.sperre_aktiv, self.sperr_soc, self._basis = True, ziel, basis
                self._letzte_pruefung = mono
                _LOGGER.info("Speicher gesperrt bei %s %% (%s, %s)", ziel, self.methode,
                             "nicht entladen" if gesperrt else f"entladen bis {bis} %")
            elif basis != self._basis:
                # Sperre/„Entladen bis“ geändert: Grenze neu festlegen (darf auch sinken)
                self._basis = basis
                await self._grenze_setzen(client, max(ziel, self.entlade_alt or 0))
                self._letzte_pruefung = mono
            elif mono - self._letzte_pruefung >= ERNEUERN_S:
                self._letzte_pruefung = mono
                await self._sperre_pruefen(client, ziel, obergrenze)
        elif self.sperre_aktiv:
            await self._freigeben(client)

    async def _grenze_setzen(self, client: SolisModbus, ziel: int) -> None:
        if self.methode == "soc" and not self.warnung:
            # alte Sperre über 43011 (bis 0.3.7): auf den Reserve-Modus umstellen, 43011 zurück
            wirksam = await self._reserve_an(client, ziel)
            if self.methode == "reserve":
                await client.write_register(ENTLADE_SOC, self.entlade_alt if self.entlade_alt is not None
                                            else ENTLADE_SOC_FALLBACK)
            self.sperr_soc = wirksam
            return
        if self.methode == "reserve":
            self.sperr_roh = ziel
            ziel = max(ziel, self.halte.get(ENTLADE_SOC) or 0)
            await client.write_register(RESERVE_SOC, ziel)
            self.sperr_soc = ziel
        else:  # Rückfall über 43011 (höchstens 40 %)
            self.sperr_soc = min(ziel, ENTLADE_SOC_MAX)
            await client.write_register(ENTLADE_SOC, self.sperr_soc)
        _LOGGER.info("Sperrgrenze neu: %s %%", self.sperr_soc)

    async def _soc_sperre(self, client: SolisModbus, ziel: int) -> None:
        await client.write_register(ENTLADE_SOC, ziel)
        self.methode = "soc"

    async def _reserve_an(self, client: SolisModbus, ziel: int) -> int:
        """Reserve-Modus mit Reserve-SOC = Ladestand. Reihenfolge wichtig: erst das Bit (sonst sind 43024/43394
        nicht schreibbar), dann sofort die Netzladeleistung auf 0, dann der Reserve-SOC – liegt der alte
        Reserve-SOC über dem Ladestand, lädt der WR sonst sofort mit voller Leistung aus dem Netz."""
        modus = (await client.read_holding(SPEICHERMODUS, 1))[0]
        if self.modus_alt is None:
            self.modus_alt = modus
        await client.write_register(SPEICHERMODUS, modus | RESERVE_BIT)
        if self.netz_alt is None:
            self.netz_alt = (await client.read_holding(RESERVE_NETZ, 1))[0]
        await client.write_register(RESERVE_NETZ, RESERVE_NETZ_SPERRE)
        if (await client.read_holding(RESERVE_NETZ, 1))[0] > RESERVE_NETZ_SPERRE:
            # Netzladeleistung nicht übernommen: ohne sie wäre die Reserve-Sperre gefährlich (Netzladung mit
            # voller Leistung, sobald der Ladestand unter den Reserve-SOC rutscht) -> zurück, nur bis 40 % sperren
            await client.write_register(SPEICHERMODUS, self.modus_alt & ~RESERVE_BIT)
            self.modus_alt = self.netz_alt = None
            wirksam = min(ziel, ENTLADE_SOC_MAX)
            await self._soc_sperre(client, wirksam)
            self.warnung = ("Reserve-Modus nicht nutzbar – Sperre über die Entladegrenze"
                            + (" (höchstens 40 %)" if ziel > ENTLADE_SOC_MAX else ""))
            _LOGGER.warning("Reserve-Sperre: Netzladeleistung nicht übernommen, sperre über die Entladegrenze")
            return wirksam
        self.sperr_roh = ziel
        ziel = max(ziel, self.halte.get(ENTLADE_SOC) or 0)  # darunter verwirft der WR den Wert
        await client.write_register(RESERVE_SOC, ziel)
        self.methode = "reserve"
        self.warnung = None
        if (await client.read_holding(RESERVE_SOC, 1))[0] != ziel:
            _LOGGER.warning("Reserve-Sperre: Reserve-SOC nicht übernommen (soll %s)", ziel)
        return ziel

    async def _sperre_pruefen(self, client: SolisModbus, ziel: int, obergrenze: int = SPERR_MAX) -> None:
        """Jede Minute: bei PV-Nachladung nachziehen (in Schritten, die Obergrenze aber genau), in der App
        Verstelltes zurücksetzen."""
        nachziehen = self.sperr_soc is not None and (ziel >= self.sperr_soc + SPERR_SCHRITT
                                                     or (ziel == obergrenze and ziel > self.sperr_soc))
        if self.methode == "soc":
            if nachziehen and not self.warnung:
                # über 40 % geht 43011 nicht mehr: auf den Reserve-Modus wechseln, 43011 zurück
                wirksam = await self._reserve_an(client, ziel)
                if self.methode == "reserve":
                    await client.write_register(ENTLADE_SOC, self.entlade_alt if self.entlade_alt is not None
                                                else ENTLADE_SOC_FALLBACK)
                    _LOGGER.info("Sperre auf Reserve-Modus umgestellt (%s %%)", ziel)
                self.sperr_soc = wirksam
            elif nachziehen and ziel > ENTLADE_SOC_MAX:
                if self.sperr_soc < ENTLADE_SOC_MAX:
                    await client.write_register(ENTLADE_SOC, ENTLADE_SOC_MAX)
                    self.sperr_soc = ENTLADE_SOC_MAX
            elif nachziehen:
                await client.write_register(ENTLADE_SOC, ziel)
                self.sperr_soc = ziel
                _LOGGER.info("Sperrgrenze nachgezogen: %s %%", ziel)
            elif (await client.read_holding(ENTLADE_SOC, 1))[0] != self.sperr_soc:
                await client.write_register(ENTLADE_SOC, self.sperr_soc)
                _LOGGER.info("Sperrgrenze erneuert: %s %%", self.sperr_soc)
        else:
            # Reserve-SOC unter der Entladegrenze nimmt der WR nicht an (getestet 14.12.): wirksam ist das Höhere aus
            # der eigenen Grenze und der aktuellen Entladegrenze – sinkt die Entladegrenze wieder, folgt die Reserve.
            grenze = self.halte.get(ENTLADE_SOC)
            if self.sperr_soc is not None:
                if self.sperr_roh is None:  # von 0.6.0 übernommen: angehobenen Wert auf das Nötige zurückführen
                    self.sperr_roh = min(self.sperr_soc, max(ziel, self.entlade_alt or 0))
                if ziel >= self.sperr_roh + SPERR_SCHRITT or (ziel == obergrenze and ziel > self.sperr_roh):
                    self.sperr_roh = ziel  # PV hat nachgeladen: eigene Grenze nachziehen
                wirksam = max(self.sperr_roh, grenze or 0)
                if wirksam != self.sperr_soc:
                    _LOGGER.info("Reserve-SOC %s %% -> %s %% (eigene Grenze %s %%, Entladegrenze %s %%)",
                                 self.sperr_soc, wirksam, self.sperr_roh, grenze)
                    self.sperr_soc = wirksam
            modus = (await client.read_holding(SPEICHERMODUS, 1))[0]
            if not modus & RESERVE_BIT:
                await client.write_register(SPEICHERMODUS, modus | RESERVE_BIT)
                _LOGGER.info("Reserve-Modus war aus – wieder eingeschaltet")
            if (await client.read_holding(RESERVE_NETZ, 1))[0] != RESERVE_NETZ_SPERRE:
                await client.write_register(RESERVE_NETZ, RESERVE_NETZ_SPERRE)
            if (await client.read_holding(RESERVE_SOC, 1))[0] != self.sperr_soc:
                await client.write_register(RESERVE_SOC, self.sperr_soc)

    async def _freigeben(self, client: SolisModbus) -> None:
        if self.methode == "reserve":
            # Netzladeleistung zurück, solange das Bit noch gesetzt ist (sonst nicht schreibbar), dann das Bit
            # aus. Der Reserve-SOC bleibt auf dem Sperrwert: läge er beim nächsten Einschalten über dem
            # Ladestand, würde der WR sofort aus dem Netz laden.
            if self.netz_alt is not None:
                await client.write_register(RESERVE_NETZ, self.netz_alt)
            modus = (await client.read_holding(SPEICHERMODUS, 1))[0]
            # Das Reserve-Bit immer löschen – auch wenn es vorher an war: Mit dem hochgezogenen Reserve-SOC
            # würde der WR sonst bei sinkendem Ladestand aus dem Netz nachladen.
            # nur das Reserve-Bit löschen; was sonst gerade gesetzt ist (Peak-Shaving, Heilen …) bleibt
            ziel = modus & ~RESERVE_BIT
            await client.write_register(SPEICHERMODUS, ziel)
        else:
            alt = ENTLADE_SOC_FALLBACK if self.entlade_alt is None else self.entlade_alt
            await client.write_register(ENTLADE_SOC, alt)
        _LOGGER.info("Speicher freigegeben (%s)", self.methode)
        self.sperre_aktiv, self.sperr_soc, self.entlade_alt, self.sperr_roh = False, None, None, None
        self.methode, self.modus_alt, self.netz_alt, self.warnung, self._basis = None, None, None, None, None

    async def aus(self, client: SolisModbus) -> None:
        """Steuerung wurde ausgeschaltet: Zwangsladen beenden und Sperre aufheben."""
        self.abbrechen()
        self.gesperrt = False
        await self._laden_setzen(client, False, 0.0)
        if self._zwang_an or self.peak_gesetzt:
            await self._zwang_ruhe(client)
        await self._sperre_setzen(client, False, 0.0, None, 0)   # „Entladen bis“ bleibt gespeichert, wirkt aber nicht

    @property
    def schreibt(self) -> bool:
        return self._laden_aktiv or self.sperre_aktiv or self._zwang_an or self.peak_gesetzt

    async def stopp(self, client: SolisModbus) -> None:
        """Beim Entladen der Integration: Zwangsladen beenden (die Sperre bleibt)."""
        if self._laden_aktiv:
            try:
                await client.write_register(RC_MODUS, 0)
            except ModbusError as err:
                _LOGGER.warning("Zwangsladen konnte nicht beendet werden (endet nach %s min von selbst): %s",
                                RC_TIMEOUT_MIN, err)
            self._laden_aktiv = False
        if self._zwang_an or self.peak_gesetzt:
            # sonst lädt der WR im Erholungsladen ohne HA mit der Plan-Leistung weiter
            try:
                await self._zwang_ruhe(client)
            except ModbusError as err:
                _LOGGER.warning("Zwangsladeleistung/Peak-Shaving konnten nicht zurückgesetzt werden: %s", err)
