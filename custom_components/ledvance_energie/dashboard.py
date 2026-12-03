"""Stellt das Dashboard „PV-Anlage“ bereit (YAML-Dashboard aus der Integration) und die Energiefluss-Karte."""

from __future__ import annotations

import inspect
import logging
import os
import re

from homeassistant.components import frontend, persistent_notification
from homeassistant.components.lovelace import dashboard as ll_dashboard
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)

URL_PATH = "pv-anlage"
TITLE = "PV-Anlage"
ICON = "mdi:solar-power-variant"
FILE = os.path.join(os.path.dirname(__file__), "dashboard.yaml")
GEN_NAME = "ledvance_energie.dashboard.yaml"
CARD = "ledvance-energie-card.js"


def write_dashboard(hass: HomeAssistant, ersatz: dict[str, str | None], ids: dict[str, str] | None = None) -> str:
    """Mitgeliefertes Dashboard mit Platzhaltern (z. B. Wärmepumpen-Entität) nach .storage schreiben (blockierend)."""
    with open(FILE, encoding="utf-8") as fh:
        text = fh.read()
    if ids:  # tatsächliche Entitäts-IDs einsetzen (HA kann Bereich/Gerät voranstellen, Nutzer kann umbenennen)
        text = re.sub(r"(?:sensor|switch|number|time|button)\.energie_[a-z0-9_]+", lambda m: ids.get(m.group(0), m.group(0)), text)
    for k, v in ersatz.items():
        if v is None:  # Zeilen mit diesem Platzhalter ganz weglassen (z. B. keine Wärmepumpe)
            text = "\n".join(z for z in text.split("\n") if k not in z)
        else:
            text = text.replace(k, v)
    path = hass.config.path(".storage", GEN_NAME)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# Automatisch erzeugt von der LEDVANCE-Energie-Integration. Nicht bearbeiten.\n")
        fh.write(text)
    return path


def _ours(hass: HomeAssistant, dash) -> bool:
    return getattr(dash, "path", None) in (FILE, hass.config.path(".storage", GEN_NAME))


@callback
def async_register_dashboard(hass: HomeAssistant, filename: str = FILE) -> bool:
    ll = hass.data.get(LOVELACE_DATA)
    if ll is None:
        _LOGGER.warning("Lovelace ist nicht geladen – Dashboard wird nicht angelegt")
        return False
    existing = ll.dashboards.get(URL_PATH)
    panels = hass.data.get(frontend.DATA_PANELS, {})
    ours = isinstance(existing, ll_dashboard.LovelaceYAML) and _ours(hass, existing)
    if (existing is not None or URL_PATH in panels) and not ours:
        persistent_notification.async_create(
            hass, f"Es gibt bereits ein Dashboard mit der Adresse /{URL_PATH}. Das Dashboard „PV-Anlage“ der "
            "LEDVANCE-Integration wird deshalb nicht angelegt.", "LEDVANCE: Dashboard nicht angelegt",
            "ledvance_energie_dashboard")
        return False
    conf = {"mode": "yaml", "filename": filename, "title": TITLE, "icon": ICON,
            "show_in_sidebar": True, "require_admin": False}
    kwargs = {"frontend_url_path": URL_PATH, "require_admin": False, "show_in_sidebar": True,
              "sidebar_title": TITLE, "sidebar_icon": ICON, "config": {"mode": "yaml"}, "update": URL_PATH in panels}
    params = inspect.signature(frontend.async_register_built_in_panel).parameters
    kwargs = {k: v for k, v in kwargs.items() if k in params}
    ll.dashboards[URL_PATH] = ll_dashboard.LovelaceYAML(hass, URL_PATH, conf)
    try:
        frontend.async_register_built_in_panel(hass, "lovelace", **kwargs)
    except Exception:  # noqa: BLE001
        ll.dashboards.pop(URL_PATH, None)
        _LOGGER.exception("Dashboard konnte nicht registriert werden")
        return False
    persistent_notification.async_dismiss(hass, "ledvance_energie_dashboard")
    return True


@callback
def async_remove_dashboard(hass: HomeAssistant) -> None:
    ll = hass.data.get(LOVELACE_DATA)
    if ll is None:
        return
    existing = ll.dashboards.get(URL_PATH)
    if isinstance(existing, ll_dashboard.LovelaceYAML) and _ours(hass, existing):
        ll.dashboards.pop(URL_PATH, None)
        frontend.async_remove_panel(hass, URL_PATH)


async def async_ensure_resource(hass: HomeAssistant, version: str, static_url: str) -> bool:
    """Energiefluss-Karte als Lovelace-Ressource eintragen."""
    ll = hass.data.get(LOVELACE_DATA)
    res = getattr(ll, "resources", None)
    if res is None or not hasattr(res, "async_create_item"):
        return False
    base = f"{static_url}/{CARD}"
    url = f"{base}?v={version}"
    try:
        await res.async_get_info()
        found = [i for i in res.async_items() if str(i.get("url", "")).split("?")[0] == base]
        for extra in found[1:]:
            await res.async_delete_item(extra["id"])
        if found:
            if found[0].get("url") != url:
                await res.async_update_item(found[0]["id"], {"res_type": "module", "url": url})
        else:
            await res.async_create_item({"res_type": "module", "url": url})
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Lovelace-Ressource für die Energiefluss-Karte konnte nicht eingetragen werden")
        return False
    return True
