"""Schalter „Speicher gesperrt“: Akku entlädt nicht (PV-Überschuss lädt weiter)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .steuer_entity import SteuerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([SperreSchalter(hass.data[DOMAIN][entry.entry_id], "gesperrt")])


class SperreSchalter(SteuerEntity, SwitchEntity):
    _attr_icon = "mdi:battery-lock"

    @property
    def is_on(self) -> bool:
        return self.st.gesperrt

    @property
    def icon(self) -> str:
        return "mdi:battery-lock" if self.st.gesperrt else "mdi:battery-lock-open"

    @property
    def extra_state_attributes(self):
        return {"am_wechselrichter_gesetzt": self.st.sperre_aktiv, "sperrgrenze_soc": self.st.sperr_soc,
                "methode": {"soc": "Entladegrenze (Rückfall, höchstens 40 %)", "reserve": "Battery-Reserve"}.get(self.st.methode),
                "entlade_soc_vorher": self.st.entlade_alt, "warnung": self.st.warnung, "fehler": self.st.fehler}

    async def async_turn_on(self, **kwargs) -> None:
        self._pruefe()
        self.st.gesperrt = True
        await self._uebernehmen()

    async def async_turn_off(self, **kwargs) -> None:
        self._pruefe()
        self.st.gesperrt = False
        await self._uebernehmen()
