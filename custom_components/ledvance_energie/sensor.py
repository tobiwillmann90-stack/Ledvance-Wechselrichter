"""Sensoren: Leistungen, Akku, Netz, Energie (inkl. Zähler für das Energie-Dashboard)."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass as DC, SensorEntity, SensorStateClass as SC
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME
from .coordinator import LedvanceCoordinator

M, TI = SC.MEASUREMENT, SC.TOTAL_INCREASING
DIAG = EntityCategory.DIAGNOSTIC


def geraet(c: LedvanceCoordinator) -> DeviceInfo:
    k = c.kennung
    return DeviceInfo(
        identifiers={(DOMAIN, c.entry.entry_id)}, name="LEDVANCE Wechselrichter", manufacturer="LEDVANCE",
        model="LHT-HV F2 (baugleich Solis S6-EH3P)",
        sw_version=f"DSP {k.get('dsp', '?')} / HMI {k.get('hmi', '?')}" if k else None)


@dataclass(frozen=True)
class S:
    key: str
    name: str
    unit: str | None = None
    dc: DC | None = None
    sc: SC | None = M
    icon: str | None = None
    prec: int | None = None
    cat: EntityCategory | None = None


SENSOREN = [
    # Leistungen (W)
    S("pv_leistung", "PV-Leistung", "W", DC.POWER, icon="mdi:solar-power", prec=0),
    S("pv_p1", "PV String 1 Leistung", "W", DC.POWER, icon="mdi:solar-panel", prec=0),
    S("pv_p2", "PV String 2 Leistung", "W", DC.POWER, icon="mdi:solar-panel", prec=0),
    S("haus", "Hausverbrauch", "W", DC.POWER, icon="mdi:home-lightning-bolt", prec=0),
    S("haus_ohne_wp", "Hausverbrauch ohne Wärmepumpe", "W", DC.POWER, icon="mdi:home", prec=0),
    S("netz", "Netzleistung", "W", DC.POWER, icon="mdi:transmission-tower", prec=0),
    S("netz_bezug", "Netzbezug", "W", DC.POWER, icon="mdi:transmission-tower-import", prec=0),
    S("netz_einspeisung", "Einspeisung", "W", DC.POWER, icon="mdi:transmission-tower-export", prec=0),
    S("akku", "Akkuleistung", "W", DC.POWER, icon="mdi:home-battery", prec=0),
    S("akku_laden", "Akku Ladeleistung", "W", DC.POWER, icon="mdi:battery-arrow-up", prec=0),
    S("akku_entladen", "Akku Entladeleistung", "W", DC.POWER, icon="mdi:battery-arrow-down", prec=0),
    S("wr_leistung", "Wechselrichter Leistung", "W", DC.POWER, icon="mdi:sine-wave", prec=0),
    S("backup_last", "Backup-Last", "W", DC.POWER, icon="mdi:power-plug-battery", prec=0),
    S("z_p_l1", "Netz L1 Leistung", "W", DC.POWER, icon="mdi:transmission-tower", prec=0, cat=DIAG),
    S("z_p_l2", "Netz L2 Leistung", "W", DC.POWER, icon="mdi:transmission-tower", prec=0, cat=DIAG),
    S("z_p_l3", "Netz L3 Leistung", "W", DC.POWER, icon="mdi:transmission-tower", prec=0, cat=DIAG),
    # Akku
    S("soc", "Akku Ladezustand", "%", DC.BATTERY, icon=None, prec=0),
    S("soh", "Akku Gesundheit", "%", None, icon="mdi:battery-heart-variant", prec=0),
    S("akku_inhalt", "Akku Inhalt", "kWh", DC.ENERGY_STORAGE, icon="mdi:battery-charging-high", prec=1),
    S("akku_nutzbar", "Akku nutzbar", "kWh", DC.ENERGY_STORAGE, icon="mdi:battery-charging-medium", prec=1),
    S("aktive_tuerme", "Akku aktive Türme", None, None, M, "mdi:battery-sync", 0),
    S("akku_kapazitaet_aktiv", "Akku Kapazität aktiv", "kWh", DC.ENERGY_STORAGE, M, "mdi:battery-high", 1),
    S("akku_restzeit", "Akku Restzeit", "min", DC.DURATION, icon="mdi:timer-sand", prec=0),
    S("akku_u", "Akku Spannung", "V", DC.VOLTAGE, prec=1),
    S("akku_i", "Akku Strom", "A", DC.CURRENT, prec=1),
    S("bms_u", "BMS Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("bms_i", "BMS Strom", "A", DC.CURRENT, prec=1, cat=DIAG),
    S("bms_ladegrenze", "BMS Ladestromgrenze", "A", DC.CURRENT, prec=1, cat=DIAG),
    S("bms_entladegrenze", "BMS Entladestromgrenze", "A", DC.CURRENT, prec=1, cat=DIAG),
    S("zelle_t_min", "Akku Zelltemperatur min", "°C", DC.TEMPERATURE, prec=1),
    S("zelle_t_max", "Akku Zelltemperatur max", "°C", DC.TEMPERATURE, prec=1),
    S("zelle_u_min", "Akku Zellspannung min", "V", DC.VOLTAGE, prec=3, cat=DIAG),
    S("zelle_u_max", "Akku Zellspannung max", "V", DC.VOLTAGE, prec=3, cat=DIAG),
    S("bms_fehler1", "BMS Fehler 1", None, None, None, "mdi:alert", cat=DIAG),
    S("bms_fehler2", "BMS Fehler 2", None, None, None, "mdi:alert", cat=DIAG),
    # PV
    S("pv_u1", "PV String 1 Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("pv_i1", "PV String 1 Strom", "A", DC.CURRENT, prec=1, cat=DIAG),
    S("pv_u2", "PV String 2 Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("pv_i2", "PV String 2 Strom", "A", DC.CURRENT, prec=1, cat=DIAG),
    # Netz / Wechselrichter
    S("z_u_l1", "Netz L1 Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("z_u_l2", "Netz L2 Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("z_u_l3", "Netz L3 Spannung", "V", DC.VOLTAGE, prec=1, cat=DIAG),
    S("z_i_l1", "Netz L1 Strom", "A", DC.CURRENT, prec=2, cat=DIAG),
    S("z_i_l2", "Netz L2 Strom", "A", DC.CURRENT, prec=2, cat=DIAG),
    S("z_i_l3", "Netz L3 Strom", "A", DC.CURRENT, prec=2, cat=DIAG),
    S("frequenz", "Netzfrequenz", "Hz", DC.FREQUENCY, prec=2, cat=DIAG),
    S("wr_temp", "Wechselrichter Temperatur", "°C", DC.TEMPERATURE, prec=1),
    S("status_text", "Wechselrichter Status", None, None, None, "mdi:information-outline"),
    S("status", "Wechselrichter Statuscode", None, None, None, "mdi:numeric", cat=DIAG),
    S("alarm", "Wechselrichter Alarmcode", None, None, None, "mdi:alert-outline", cat=DIAG),
    # Energie heute
    # Speichersteuerung
    S("ladeplan", "Ladeplan", None, None, None, "mdi:battery-clock"),
    S("rc_modus", "WR Fernsteuerung Modus", None, None, None, "mdi:remote", cat=DIAG),
    S("rc_ladeleistung", "WR Zwangsladeleistung", "W", DC.POWER, None, "mdi:battery-charging", cat=DIAG),
    S("rc_timeout", "WR Fernsteuerung Zeitablauf", "min", None, None, "mdi:timer-outline", cat=DIAG),
    S("ladegrenze_leistung", "WR Ladeleistungsgrenze", "W", DC.POWER, None, "mdi:battery-arrow-up", cat=DIAG),
    S("entladegrenze_leistung", "WR Entladeleistungsgrenze", "W", DC.POWER, None, "mdi:battery-arrow-down", cat=DIAG),
    S("max_lade_soc", "WR max. Lade-SOC", "%", None, None, "mdi:battery-high", cat=DIAG),
    S("entlade_soc_wr", "WR Entladegrenze SOC", "%", None, None, "mdi:battery-low", cat=DIAG),
    S("reserve_soc", "WR Reserve-SOC", "%", None, None, "mdi:battery-lock", cat=DIAG),
    S("speichermodus", "WR Speichermodus", None, None, None, "mdi:cog", cat=DIAG),
    S("reserve_netzladung", "WR Netzladeleistung Reserve", "W", DC.POWER, None, "mdi:transmission-tower-import", cat=DIAG),
    S("zwang_netzleistung", "WR Netzleistung Zwangsladung", "W", DC.POWER, None, "mdi:transmission-tower-import", cat=DIAG),
    S("pv_heute", "PV heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:solar-power", 1),
    S("verbrauch_heute", "Verbrauch heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:home-lightning-bolt", 1),
    S("bezug_heute", "Netzbezug heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:transmission-tower-import", 1),
    S("einsp_heute", "Einspeisung heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:transmission-tower-export", 1),
    S("akku_laden_heute", "Akku geladen heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:battery-arrow-up", 1),
    S("akku_entladen_heute", "Akku entladen heute", "kWh", DC.ENERGY, SC.TOTAL, "mdi:battery-arrow-down", 1),
    S("pv_gestern", "PV gestern", "kWh", DC.ENERGY, None, "mdi:solar-power", 1),
    S("pv_monat", "PV Monat", "kWh", DC.ENERGY, None, "mdi:solar-power", 0),
    S("pv_jahr", "PV Jahr", "kWh", DC.ENERGY, None, "mdi:solar-power", 0),
    S("autarkie_jetzt", "Autarkie jetzt", "%", None, M, "mdi:home-percent", 0),
    S("autarkie_heute", "Autarkie heute", "%", None, M, "mdi:home-percent-outline", 0),
    S("eigenverbrauch_heute", "Eigenverbrauch heute", "%", None, M, "mdi:recycle", 0),
    # Gesamtzähler (Energie-Dashboard)
    S("pv_gesamt", "PV Erzeugung gesamt", "kWh", DC.ENERGY, TI, "mdi:solar-power", 1),
    S("verbrauch_gesamt", "Verbrauch gesamt", "kWh", DC.ENERGY, TI, "mdi:home-lightning-bolt", 1),
    S("bezug_gesamt", "Netzbezug gesamt", "kWh", DC.ENERGY, TI, "mdi:transmission-tower-import", 1),
    S("einspeisung_gesamt", "Einspeisung gesamt", "kWh", DC.ENERGY, TI, "mdi:transmission-tower-export", 1),
    S("akku_laden_gesamt", "Akku geladen gesamt", "kWh", DC.ENERGY, TI, "mdi:battery-arrow-up", 1),
    S("akku_entladen_gesamt", "Akku entladen gesamt", "kWh", DC.ENERGY, TI, "mdi:battery-arrow-down", 1),
    S("z_bezug_gesamt", "Zähler Netzbezug gesamt", "kWh", DC.ENERGY, TI, "mdi:meter-electric", 2, DIAG),
    S("z_einsp_gesamt", "Zähler Einspeisung gesamt", "kWh", DC.ENERGY, TI, "mdi:meter-electric-outline", 2, DIAG),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c: LedvanceCoordinator = hass.data[DOMAIN][entry.entry_id]
    add(LedvanceSensor(c, s) for s in SENSOREN)


class LedvanceSensor(CoordinatorEntity[LedvanceCoordinator], SensorEntity):
    def __init__(self, c: LedvanceCoordinator, s: S) -> None:
        super().__init__(c)
        self.s = s
        self._attr_unique_id = f"{c.entry.entry_id}_{s.key}"
        self._attr_name = f"Energie {s.name}"
        self._attr_native_unit_of_measurement = s.unit
        self._attr_device_class = s.dc
        self._attr_state_class = s.sc
        self._attr_icon = s.icon
        self._attr_suggested_display_precision = s.prec
        self._attr_entity_category = s.cat
        self._attr_device_info = geraet(c)

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get(self.s.key)

    @property
    def extra_state_attributes(self):
        if self.s.key == "ladeplan":
            st = self.coordinator.steuerung
            return {**(st.plan or {}), "gesperrt": st.gesperrt, "entladen_bis": st.entladen_bis,
                    "sperrgrenze_soc": st.sperr_soc, "sperre_am_wr": st.sperre_aktiv,
                    "fehler": st.fehler, "steuerung": self.coordinator.steuerung_an}
        if self.s.key == "akku_restzeit" and self.coordinator.data:
            return {"art": self.coordinator.data.get("akku_restzeit_art")}
        if self.s.key == "netz":
            return {"vorzeichen": "+ Bezug, − Einspeisung"}
        if self.s.key == "akku":
            return {"vorzeichen": "+ Laden, − Entladen"}
        if self.s.key.startswith("z_p_l"):
            return {"vorzeichen": "+ Einspeisung, − Bezug"}
        if self.s.key == "soc" and self.coordinator.data:
            return {"tuerme": self.coordinator.tuerme, "aktive_tuerme": self.coordinator.data.get("aktive_tuerme"),
                    "kapazitaet_kwh": self.coordinator.data.get("akku_kapazitaet_aktiv")}
        if self.s.key == "aktive_tuerme" and self.coordinator.data:
            d = self.coordinator.data
            return {"ermittlung": d.get("aktive_tuerme_art"), "tuerme_gesamt": self.coordinator.tuerme,
                    "bms_ladegrenze": d.get("bms_ladegrenze"), "bms_entladegrenze": d.get("bms_entladegrenze")}
        return None
