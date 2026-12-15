"""Schalter: „Speicher gesperrt“, „Steuerung pausiert“ und die Battery-Reserve des Wechselrichters."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .modbus import ModbusError
from .steuer_entity import SteuerEntity
from .steuerung import HEIL_BIT, RESERVE_BIT, SPEICHERMODUS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN][entry.entry_id]
    add([SperreSchalter(c, "gesperrt"), PauseSchalter(c, "pause"), ReserveSchalter(c, "reserve"),
         HeilenSchalter(c, "heilen")])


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
        self._pruefe_nicht_pausiert()
        self.st.gesperrt = True
        await self._uebernehmen()

    async def async_turn_off(self, **kwargs) -> None:
        self._pruefe()
        self._pruefe_nicht_pausiert()
        self.st.gesperrt = False
        await self._uebernehmen()


class PauseSchalter(SteuerEntity, SwitchEntity):
    """Steuerung pausieren: schreibt nichts mehr, Einstellungen aus der App bleiben. Beim Pausieren wird nur das
    eigene Laden beendet (Fernsteuerbefehl aus, eigenes Peak-Shaving aus, Zwangsladeleistung 500 W)."""

    @property
    def is_on(self) -> bool:
        return self.st.pausiert

    @property
    def icon(self) -> str:
        return "mdi:pause-circle" if self.st.pausiert else "mdi:play-circle-outline"

    async def async_turn_on(self, **kwargs) -> None:
        self.st.pausiert = True
        self.st.pause_offen = True
        await self._uebernehmen()

    async def async_turn_off(self, **kwargs) -> None:
        self.st.pausiert = False
        self.st.pause_offen = False
        await self._uebernehmen()


class ReserveSchalter(SteuerEntity, SwitchEntity):
    """Battery-Reserve des Wechselrichters (43110 Bit 4) direkt ein-/ausschalten."""

    _attr_icon = "mdi:battery-heart-variant"

    @property
    def is_on(self) -> bool | None:
        m = self.st.halte.get(SPEICHERMODUS)
        return None if m is None else bool(m & RESERVE_BIT)

    async def _setzen(self, an: bool) -> None:
        self._pruefe_direkt()
        c = self.coordinator.client
        try:
            m = (await c.read_holding(SPEICHERMODUS, 1))[0]
            neu = m | RESERVE_BIT if an else m & ~RESERVE_BIT
            if neu != m:
                await c.write_register(SPEICHERMODUS, neu)
            ist = (await c.read_holding(SPEICHERMODUS, 1))[0]
        except ModbusError as err:
            raise HomeAssistantError(f"Schreiben fehlgeschlagen: {err}") from err
        self.st.halte[SPEICHERMODUS] = ist
        if bool(ist & RESERVE_BIT) != an:
            raise HomeAssistantError("Der Wechselrichter hat die Einstellung nicht übernommen.")
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        await self._setzen(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._setzen(False)


class HeilenSchalter(SteuerEntity, SwitchEntity):
    """„Batterie heilen“ des Wechselrichters (43110 Bit 10): lädt langsam bis zum Heilungs-SOC, damit sich Türme und
    Zellen angleichen. Wird von der Steuerung nicht verändert."""

    _attr_icon = "mdi:battery-heart"

    @property
    def is_on(self) -> bool | None:
        m = self.st.halte.get(SPEICHERMODUS)
        return None if m is None else bool(m & HEIL_BIT)

    async def _setzen(self, an: bool) -> None:
        self._pruefe()
        c = self.coordinator.client
        try:
            m = (await c.read_holding(SPEICHERMODUS, 1))[0]
            neu = m | HEIL_BIT if an else m & ~HEIL_BIT
            if neu != m:
                await c.write_register(SPEICHERMODUS, neu)
            ist = (await c.read_holding(SPEICHERMODUS, 1))[0]
        except ModbusError as err:
            raise HomeAssistantError(f"Schreiben fehlgeschlagen: {err}") from err
        self.st.halte[SPEICHERMODUS] = ist
        self.async_write_ha_state()
        if bool(ist & HEIL_BIT) != an:
            raise HomeAssistantError("Der Wechselrichter hat die Einstellung nicht übernommen.")

    async def async_turn_on(self, **kwargs) -> None:
        await self._setzen(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._setzen(False)
