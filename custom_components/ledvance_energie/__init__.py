"""LEDVANCE Energie: Wechselrichter LHT-HV-…-F2 (baugleich Solis S6-EH3P) mit HV-Speicher in Home Assistant."""

from __future__ import annotations

import logging
import os

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .config_flow import client_from_config
from .const import STEUER_ENTITAETEN, CONF_DASHBOARD, CONF_TUERME, CONF_WP_ENTITY, DEFAULT_TUERME, DOMAIN, STATIC_URL
from .coordinator import LedvanceCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.SWITCH, Platform.NUMBER, Platform.TIME, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
WP_PLATZHALTER = "sensor.ledvance_wp_platzhalter"
TUERME_PLATZHALTER = "__LEDVANCE_TUERME__"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Liefert die Energiefluss-Karte unter /ledvance_energie_static/ aus und trägt sie als Ressource ein."""
    _dienste(hass)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, os.path.join(os.path.dirname(__file__), "www"), True)])
    integration = await async_get_integration(hass, DOMAIN)

    async def _resource(_event=None) -> None:
        from .dashboard import CARD, async_ensure_resource

        if not await async_ensure_resource(hass, str(integration.version), STATIC_URL):
            frontend.add_extra_js_url(hass, f"{STATIC_URL}/{CARD}?v={integration.version}")

    if hass.state is CoreState.running:
        hass.async_create_task(_resource())
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _resource)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = client_from_config(dict(entry.data))
    coord = LedvanceCoordinator(hass, entry, client)
    await coord.async_lade()
    await coord.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    o = {**entry.data, **entry.options}
    if o.get(CONF_DASHBOARD, True):
        from .dashboard import FILE, async_register_dashboard, async_remove_dashboard, write_dashboard

        wp = o.get(CONF_WP_ENTITY) or ""
        ids = _entity_ids(hass, entry)
        try:
            fname = await hass.async_add_executor_job(write_dashboard, hass, {
                WP_PLATZHALTER: wp or None, TUERME_PLATZHALTER: str(int(o.get(CONF_TUERME, DEFAULT_TUERME)))}, ids)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Dashboard nicht erzeugt – nutze die mitgelieferte Fassung", exc_info=True)
            fname = FILE
        if async_register_dashboard(hass, fname):
            entry.async_on_unload(lambda: async_remove_dashboard(hass))
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


def _entity_ids(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Standard-ID aus dem Dashboard (sensor.energie_…) → tatsächliche Entitäts-ID im Register."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import slugify

    from .sensor import SENSOREN

    reg = er.async_get(hass)
    ids = {}
    for s in SENSOREN:
        ist = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{s.key}")
        if ist:
            ids[f"sensor.{slugify('Energie ' + s.name)}"] = ist
    for key, (plattform, name) in STEUER_ENTITAETEN.items():
        ist = reg.async_get_entity_id(plattform, DOMAIN, f"{entry.entry_id}_{key}")
        if ist:
            ids[f"{plattform}.{slugify('Energie ' + name)}"] = ist
    return ids


def _dienste(hass: HomeAssistant) -> None:
    """Testdienste: Register lesen (immer) und schreiben (nur mit eingeschalteter Speichersteuerung)."""
    import voluptuous as vol

    from homeassistant.core import ServiceCall, SupportsResponse
    from homeassistant.exceptions import HomeAssistantError

    from .modbus import ModbusError

    def _coord() -> LedvanceCoordinator:
        coords = list(hass.data.get(DOMAIN, {}).values())
        if not coords:
            raise HomeAssistantError("LEDVANCE Energie ist nicht eingerichtet")
        return coords[0]

    async def lesen(call: ServiceCall) -> dict:
        c = _coord()
        a, n = call.data["adresse"], call.data["anzahl"]
        try:
            if call.data["art"] == "input":
                werte = await c.client.read_input(a, n)
            else:
                werte = await c.client.read_holding(a, n)
        except ModbusError as err:
            raise HomeAssistantError(str(err)) from err
        return {"werte": {str(a + i): v for i, v in enumerate(werte)}}

    async def schreiben(call: ServiceCall) -> None:
        c = _coord()
        if not c.steuerung_an:
            raise HomeAssistantError("Schreiben nur mit eingeschalteter Speichersteuerung")
        a, v = call.data["adresse"], call.data["wert"]
        _LOGGER.warning("Register %s wird von Hand auf %s gesetzt", a, v)
        try:
            await c.client.write_register(a, v)
        except ModbusError as err:
            raise HomeAssistantError(str(err)) from err

    hass.services.async_register(DOMAIN, "register_lesen", lesen, vol.Schema({
        vol.Required("adresse"): vol.All(vol.Coerce(int), vol.Range(0, 65535)),
        vol.Optional("anzahl", default=1): vol.All(vol.Coerce(int), vol.Range(1, 40)),
        vol.Optional("art", default="holding"): vol.In(["holding", "input"]),
    }), supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "register_schreiben", schreiben, vol.Schema({
        vol.Required("adresse"): vol.All(vol.Coerce(int), vol.Range(40000, 49999)),
        vol.Required("wert"): vol.All(vol.Coerce(int), vol.Range(0, 65535)),
    }))


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        coord: LedvanceCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coord.steuerung.stopp(coord.client)
        await coord.async_speichere()
        await coord.client.close()
    return ok
