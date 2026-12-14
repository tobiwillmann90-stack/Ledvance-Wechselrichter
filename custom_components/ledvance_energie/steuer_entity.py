"""Gemeinsame Basis der Bedienelemente für die Speichersteuerung."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import STEUER_ENTITAETEN
from .coordinator import LedvanceCoordinator
from .sensor import geraet


class SteuerEntity(CoordinatorEntity[LedvanceCoordinator]):
    def __init__(self, c: LedvanceCoordinator, key: str) -> None:
        super().__init__(c)
        self.key = key
        self._attr_unique_id = f"{c.entry.entry_id}_{key}"
        self._attr_name = f"Energie {STEUER_ENTITAETEN[key][1]}"
        self._attr_device_info = geraet(c)

    @property
    def st(self):
        return self.coordinator.steuerung

    def _pruefe(self) -> None:
        if not self.coordinator.steuerung_an:
            raise HomeAssistantError(
                "Die Speichersteuerung ist ausgeschaltet. Einschalten unter Einstellungen → Geräte & Dienste → "
                "LEDVANCE Energie → Konfigurieren → „Speichersteuerung erlauben“.")

    def _pruefe_nicht_pausiert(self) -> None:
        if self.st.pausiert:
            raise HomeAssistantError("Die Steuerung ist pausiert – erst „Steuerung pausiert“ ausschalten.")

    def _pruefe_direkt(self) -> None:
        """Direkte Bedienung der Battery-Reserve: Schreiben erlaubt, Reserve nicht gerade von uns gesteuert."""
        self._pruefe()
        if self.st.sperre_aktiv and not self.st.pausiert:
            raise HomeAssistantError(
                "Die Battery-Reserve wird gerade von „Speicher gesperrt“ bzw. „Speicher entladen bis“ gesteuert und "
                "würde zurückgesetzt. Erst diese ausschalten oder „Steuerung pausiert“ einschalten.")

    async def _uebernehmen(self) -> None:
        """Änderung speichern und sofort abarbeiten (nicht erst beim nächsten Abruf)."""
        self.coordinator.speichern_spaeter()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()
