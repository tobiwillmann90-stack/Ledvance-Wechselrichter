"""Knöpfe: Ladeplan anlegen und abbrechen."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .steuer_entity import SteuerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN][entry.entry_id]
    add([Planen(c, "planen"), Abbrechen(c, "abbrechen")])


class Planen(SteuerEntity, ButtonEntity):
    _attr_icon = "mdi:calendar-check"

    async def async_press(self) -> None:
        self._pruefe()
        self.st.planen(dt_util.now())
        await self._uebernehmen()


class Abbrechen(SteuerEntity, ButtonEntity):
    _attr_icon = "mdi:calendar-remove"

    async def async_press(self) -> None:
        self.st.abbrechen()
        await self._uebernehmen()
