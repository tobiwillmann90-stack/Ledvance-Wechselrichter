"""Konstanten der LEDVANCE-Energie-Integration."""

DOMAIN = "ledvance_energie"
NAME = "LEDVANCE Energie"

CONF_SLAVE = "slave"
CONF_PROTOCOL = "protocol"
CONF_DEVICE = "device"
CONF_BAUDRATE = "baudrate"
CONF_KAPAZITAET = "kapazitaet"
CONF_TUERME = "tuerme"
CONF_MIN_SOC = "min_soc"
CONF_WP_ENTITY = "wp_entity"
CONF_DASHBOARD = "dashboard"
CONF_STEUERUNG = "steuerung"   # Schreibzugriffe (Speicher sperren, Laden aus dem Netz) erlaubt
MAX_LADELEISTUNG = 10.0        # kW, Formulargrenze (Nennleistung des LHT-HV-10K)

# Entitäten der Speichersteuerung: Schlüssel → (Plattform, Name ohne „Energie “)
STEUER_ENTITAETEN = {
    "gesperrt": ("switch", "Speicher gesperrt"),
    "menge": ("number", "Laden Menge"),
    "leistung": ("number", "Laden Leistung"),
    "entladen_bis": ("number", "Speicher entladen bis"),
    "von": ("time", "Laden von"),
    "bis": ("time", "Laden bis"),
    "planen": ("button", "Laden planen"),
    "abbrechen": ("button", "Ladeplan abbrechen"),
    "pause": ("switch", "Steuerung pausiert"),
    "reserve": ("switch", "WR Batterie-Reserve"),
    "reserve_soc": ("number", "WR Batterie-Reserve SOC"),
    "heilen": ("switch", "WR Batterie heilen"),
    "heil_soc": ("number", "WR Batterie Heilung SOC"),
}

DEFAULT_PORT = 502
DEFAULT_SLAVE = 1
DEFAULT_KAPAZITAET = 49.2   # kWh: 3 Türme × 4 Module × 4,096 kWh (LES-HV-4K, Datenblatt)
DEFAULT_TUERME = 3
CONF_AKTIV = "aktive_tuerme"   # 0 = automatisch aus der Entladestromgrenze des BMS
TURM_STROM = 40.0              # A: max. Lade-/Entladestrom je Turm (LES-HV-4K, Datenblatt)
AKTIV_FENSTER = 3600           # s: Höchstwert der Stromgrenze über dieses Fenster
DEFAULT_MIN_SOC = 10        # % Entladegrenze (für Restzeit und nutzbaren Inhalt)
WP_VORSCHLAG = "sensor.wp_leistung_elektrisch"  # Avarma-Integration
SCAN_SEKUNDEN = 10

STATIC_URL = "/ledvance_energie_static"
