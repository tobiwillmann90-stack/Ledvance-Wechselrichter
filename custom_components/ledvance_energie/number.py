"""Formular: Lademenge (kWh) und Ladeleistung (kW)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MAX_LADELEISTUNG
from .steuer_entity import SteuerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN][entry.entry_id]
    add([Menge(c, "menge"), Leistung(c, "leistung"), EntladenBis(c, "entladen_bis")])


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
        self.st.entladen_bis = int(value)
        await self._uebernehmen()
