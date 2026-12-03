"""Formular: Ladezeitfenster von–bis."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .steuer_entity import SteuerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN][entry.entry_id]
    add([Zeit(c, "von"), Zeit(c, "bis")])


class Zeit(SteuerEntity, TimeEntity):
    @property
    def icon(self) -> str:
        return "mdi:clock-start" if self.key == "von" else "mdi:clock-end"

    @property
    def native_value(self) -> time:
        return getattr(self.st, self.key)

    async def async_set_value(self, value: time) -> None:
        setattr(self.st, self.key, value.replace(second=0, microsecond=0))
        self.coordinator.speichern_spaeter()
        self.async_write_ha_state()
