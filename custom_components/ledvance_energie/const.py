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

DEFAULT_PORT = 502
DEFAULT_SLAVE = 1
DEFAULT_KAPAZITAET = 48.0   # kWh: 3 Türme × 4 Module × 4 kWh
DEFAULT_TUERME = 3
DEFAULT_MIN_SOC = 10        # % Entladegrenze (für Restzeit und nutzbaren Inhalt)
WP_VORSCHLAG = "sensor.wp_leistung_elektrisch"  # Avarma-Integration
SCAN_SEKUNDEN = 10

STATIC_URL = "/ledvance_energie_static"
