"""Formular: Lademenge (kWh) und Ladeleistung (kW)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MAX_LADELEISTUNG
from .modbus import ModbusError
from .steuer_entity import SteuerEntity
from .steuerung import ENTLADE_SOC, HEIL_SOC, RESERVE_BIT, RESERVE_SOC, SPEICHERMODUS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN][entry.entry_id]
    add([Menge(c, "menge"), Leistung(c, "leistung"), EntladenBis(c, "entladen_bis"), ReserveSoc(c, "reserve_soc"),
         HeilSoc(c, "heil_soc")])


class Menge(SteuerEntity, NumberEntity):
    _attr_icon = "mdi:battery-plus"
    _attr_native_unit_of_measurement = "kWh"
    _attr_native_min_value = 0.5
    _attr_native_max_value = 50
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.st.menge

    async def async_set_native_value(self, value: float) -> None:
        self.st.menge = float(value)
        self.coordinator.speichern_spaeter()
        self.async_write_ha_state()


class Leistung(SteuerEntity, NumberEntity):
    _attr_icon = "mdi:flash"
    _attr_native_unit_of_measurement = "kW"
    _attr_native_min_value = 0.5
    _attr_native_max_value = MAX_LADELEISTUNG
    _attr_native_step = 0.5
    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> float:
        return self.st.leistung

    async def async_set_native_value(self, value: float) -> None:
        self.st.leistung = float(value)
        self.coordinator.speichern_spaeter()
        self.async_write_ha_state()


class EntladenBis(SteuerEntity, NumberEntity):
    """Der Speicher entlädt nur bis zu diesem Ladestand (0 = aus). PV-Überschuss lädt weiter."""

    _attr_icon = "mdi:battery-arrow-down-outline"
    _attr_native_unit_of_measurement = "%"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> float:
        return self.st.entladen_bis

    async def async_set_native_value(self, value: float) -> None:
        if value:
            self._pruefe()
            self._pruefe_nicht_pausiert()
        self.st.entladen_bis = int(value)
        await self._uebernehmen()


class ReserveSoc(SteuerEntity, NumberEntity):
    """Reserve-SOC der Battery-Reserve (43024) direkt einstellen. Nicht unter der Entladegrenze (verwirft der WR).
    Liegt er über dem Ladestand, lädt der WR mit der Netzladeleistung der Reserve aus dem Netz nach."""

    _attr_icon = "mdi:battery-lock"
    _attr_native_unit_of_measurement = "%"
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    @property
    def native_min_value(self) -> float:
        return float(self.st.halte.get(ENTLADE_SOC) or 5)

    @property
    def native_value(self) -> float | None:
        return self.st.halte.get(RESERVE_SOC)

    async def async_set_native_value(self, value: float) -> None:
        self._pruefe_direkt()
        ziel = int(value)
        grenze = self.st.halte.get(ENTLADE_SOC)
        if grenze is not None and ziel < grenze:
            raise HomeAssistantError(f"Nicht unter der Entladegrenze ({grenze} %) – das nimmt der Wechselrichter nicht an.")
        c = self.coordinator.client
        try:
            m = (await c.read_holding(SPEICHERMODUS, 1))[0]
            if not m & RESERVE_BIT:
                raise HomeAssistantError("Erst die Battery-Reserve einschalten – vorher nimmt der Wechselrichter den Wert nicht an.")
            await c.write_register(RESERVE_SOC, ziel)
            ist = (await c.read_holding(RESERVE_SOC, 1))[0]
        except ModbusError as err:
            raise HomeAssistantError(f"Schreiben fehlgeschlagen: {err}") from err
        self.st.halte[RESERVE_SOC] = ist
        self.async_write_ha_state()
        if ist != ziel:
            raise HomeAssistantError(f"Der Wechselrichter hat {ziel} % nicht übernommen (steht auf {ist} %).")


class HeilSoc(SteuerEntity, NumberEntity):
    """Ziel-Ladestand für „Batterie heilen“ (43482)."""

    _attr_icon = "mdi:battery-arrow-up"
    _attr_native_unit_of_measurement = "%"
    _attr_native_min_value = 50
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> float | None:
        return self.st.halte.get(HEIL_SOC)

    async def async_set_native_value(self, value: float) -> None:
        self._pruefe()
        ziel = int(value)
        c = self.coordinator.client
        try:
            await c.write_register(HEIL_SOC, ziel)
            ist = (await c.read_holding(HEIL_SOC, 1))[0]
        except ModbusError as err:
            raise HomeAssistantError(f"Schreiben fehlgeschlagen: {err}") from err
        self.st.halte[HEIL_SOC] = ist
        self.async_write_ha_state()
        if ist != ziel:
            raise HomeAssistantError(f"Der Wechselrichter hat {ziel} % nicht übernommen (steht auf {ist} %).")
