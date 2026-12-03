"""Einrichtung über die Oberfläche: Netzwerk (Gateway/Proxy) oder USB-RS485-Stick."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_AKTIV, CONF_STEUERUNG, CONF_BAUDRATE, CONF_DASHBOARD, CONF_DEVICE, CONF_KAPAZITAET, CONF_MIN_SOC, CONF_PROTOCOL, CONF_SLAVE, CONF_TUERME,
    CONF_WP_ENTITY, DEFAULT_KAPAZITAET, DEFAULT_MIN_SOC, DEFAULT_PORT, DEFAULT_SLAVE, DEFAULT_TUERME, DOMAIN, NAME,
    WP_VORSCHLAG,
)
from .modbus import (
    BAUDRATES, DEFAULT_BAUDRATE, PROTO_RTU_OVER_TCP, PROTO_SERIAL, PROTO_TCP, ModbusError, SolisModbus, serial_ports,
)

_LOGGER = logging.getLogger(__name__)

PROTO_SEL = selector.SelectSelector(selector.SelectSelectorConfig(
    options=[PROTO_TCP, PROTO_RTU_OVER_TCP], translation_key="protocol", mode=selector.SelectSelectorMode.LIST))


def client_from_config(d: dict[str, Any]) -> SolisModbus:
    if d.get(CONF_PROTOCOL) == PROTO_SERIAL:
        return SolisModbus(d[CONF_DEVICE], 0, d[CONF_SLAVE], PROTO_SERIAL, baudrate=d.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))
    return SolisModbus(d[CONF_HOST], d[CONF_PORT], d[CONF_SLAVE], d[CONF_PROTOCOL])


async def _test(d: dict[str, Any]) -> tuple[str | None, int | None]:
    """Modellnummer lesen. Ergebnis: (Fehler, Modellnummer)."""
    client = client_from_config(d)
    try:
        vals = await client.read_input(33000, 1)
        return None, vals[0]
    except ModbusError as err:
        _LOGGER.warning("Verbindung zum Wechselrichter fehlgeschlagen: %s", err)
        return ("cannot_connect_serial" if d.get(CONF_PROTOCOL) == PROTO_SERIAL else "cannot_connect"), None
    finally:
        await client.close()


def _uid(d: dict[str, Any]) -> str:
    if d.get(CONF_PROTOCOL) == PROTO_SERIAL:
        return f"serial:{d[CONF_DEVICE]}:{d[CONF_SLAVE]}"
    return f"{d[CONF_HOST]}:{d[CONF_PORT]}:{d[CONF_SLAVE]}"


def _network_schema(d: dict[str, Any]) -> vol.Schema:
    proto = d.get(CONF_PROTOCOL)
    return vol.Schema({
        vol.Required(CONF_HOST, default=d.get(CONF_HOST, "")): str,
        vol.Required(CONF_PORT, default=d.get(CONF_PORT, DEFAULT_PORT)): vol.All(vol.Coerce(int), vol.Range(1, 65535)),
        vol.Required(CONF_SLAVE, default=d.get(CONF_SLAVE, DEFAULT_SLAVE)): vol.All(vol.Coerce(int), vol.Range(1, 247)),
        vol.Required(CONF_PROTOCOL, default=proto if proto in (PROTO_TCP, PROTO_RTU_OVER_TCP) else PROTO_TCP): PROTO_SEL,
    })


async def _serial_schema(hass: HomeAssistant, d: dict[str, Any]) -> vol.Schema:
    ports = await hass.async_add_executor_job(serial_ports)
    dev = d.get(CONF_DEVICE) or (ports[0] if ports else "")
    if dev and dev not in ports:
        ports = [dev, *ports]
    return vol.Schema({
        vol.Required(CONF_DEVICE, default=dev): selector.SelectSelector(selector.SelectSelectorConfig(
            options=ports, custom_value=True, mode=selector.SelectSelectorMode.DROPDOWN)),
        vol.Required(CONF_BAUDRATE, default=str(d.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[str(b) for b in BAUDRATES], mode=selector.SelectSelectorMode.DROPDOWN)),
        vol.Required(CONF_SLAVE, default=d.get(CONF_SLAVE, DEFAULT_SLAVE)): vol.All(vol.Coerce(int), vol.Range(1, 247)),
    })


def _serial_input(user_input: dict[str, Any]) -> dict[str, Any]:
    return {**user_input, CONF_DEVICE: str(user_input[CONF_DEVICE]).strip(),
            CONF_BAUDRATE: int(user_input[CONF_BAUDRATE]), CONF_PROTOCOL: PROTO_SERIAL}


def _title(d: dict[str, Any]) -> str:
    return f"{NAME} ({d[CONF_DEVICE] if d.get(CONF_PROTOCOL) == PROTO_SERIAL else d[CONF_HOST]})"


class LedvanceConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Verbindungsart wählen."""
        return self.async_show_menu(step_id="user", menu_options=["network", "serial"])

    async def _create(self, step_id: str, data: dict[str, Any] | None, schema: vol.Schema) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if data is not None:
            await self.async_set_unique_id(_uid(data))
            self._abort_if_unique_id_configured()
            err, _modell = await _test(data)
            if err:
                errors["base"] = err
            else:
                opts = {CONF_KAPAZITAET: DEFAULT_KAPAZITAET, CONF_TUERME: DEFAULT_TUERME, CONF_MIN_SOC: DEFAULT_MIN_SOC,
                        CONF_DASHBOARD: True}
                if self.hass.states.get(WP_VORSCHLAG) is not None:
                    opts[CONF_WP_ENTITY] = WP_VORSCHLAG
                return self.async_create_entry(title=_title(data), data=data, options=opts)
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)

    async def async_step_network(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._create("network", user_input, _network_schema(user_input or {}))

    async def async_step_serial(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        data = _serial_input(user_input) if user_input is not None else None
        return await self._create("serial", data, await _serial_schema(self.hass, data or {}))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reconfigure", menu_options=["reconfigure_network", "reconfigure_serial"])

    async def _reconfigure(self, step_id: str, data: dict[str, Any] | None, schema: vol.Schema) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if data is not None:
            uid = _uid(data)
            if uid != entry.unique_id:
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_configured()
            err, _ = await _test(data)
            if err:
                errors["base"] = err
            else:
                return self.async_update_reload_and_abort(entry, unique_id=uid, title=_title(data),
                                                          data={**entry.data, **data})
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)

    async def async_step_reconfigure_network(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        d = {**self._get_reconfigure_entry().data, **(user_input or {})}
        return await self._reconfigure("reconfigure_network", user_input, _network_schema(d))

    async def async_step_reconfigure_serial(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        data = _serial_input(user_input) if user_input is not None else None
        d = {**self._get_reconfigure_entry().data, **(data or {})}
        return await self._reconfigure("reconfigure_serial", data, await _serial_schema(self.hass, d))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LedvanceOptionsFlow()


class LedvanceOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        schema = vol.Schema({
            vol.Required(CONF_KAPAZITAET, default=o.get(CONF_KAPAZITAET, DEFAULT_KAPAZITAET)):
                vol.All(vol.Coerce(float), vol.Range(1, 500)),
            vol.Required(CONF_TUERME, default=o.get(CONF_TUERME, DEFAULT_TUERME)): vol.All(vol.Coerce(int), vol.Range(1, 6)),
            vol.Required(CONF_AKTIV, default=o.get(CONF_AKTIV, 0)): vol.All(vol.Coerce(int), vol.Range(0, 6)),
            vol.Required(CONF_MIN_SOC, default=o.get(CONF_MIN_SOC, DEFAULT_MIN_SOC)): vol.All(vol.Coerce(int), vol.Range(0, 50)),
            vol.Optional(CONF_WP_ENTITY, description={"suggested_value": o.get(CONF_WP_ENTITY)}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor", device_class="power")),
            vol.Required(CONF_DASHBOARD, default=o.get(CONF_DASHBOARD, True)): bool,
            vol.Required(CONF_STEUERUNG, default=o.get(CONF_STEUERUNG, False)): bool,
        })
        return self.async_show_form(step_id="init", data_schema=schema)
