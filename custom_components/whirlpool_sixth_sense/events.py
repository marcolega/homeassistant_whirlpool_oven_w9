"""Home Assistant bus event for every update an appliance sends."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

EVENT_APPLIANCE_UPDATE = f"{DOMAIN}_update"


class _Appliance(Protocol):
    said: str
    name: str

    def raw_attributes(self) -> dict[str, str]: ...
    def register_callback(self, callback: Callable[[], None]) -> None: ...
    def unregister_callback(self, callback: Callable[[], None]) -> None: ...


class ApplianceUpdateEvents:
    """Fire EVENT_APPLIANCE_UPDATE with the attributes each update changed.

    The library tells callbacks that something changed, not what; the last
    values seen are kept here to work out the difference.
    """

    def __init__(self, hass: HomeAssistant, appliance: _Appliance, kind: str) -> None:
        self._hass = hass
        self._appliance = appliance
        self._kind = kind
        self._last = appliance.raw_attributes()
        appliance.register_callback(self._handle_update)

    def stop(self) -> None:
        self._appliance.unregister_callback(self._handle_update)

    @callback
    def _handle_update(self) -> None:
        current = self._appliance.raw_attributes()
        changes = {
            attr: value
            for attr, value in current.items()
            if self._last.get(attr) != value
        }
        self._last = current
        if not changes:
            return
        data: dict[str, Any] = {
            "said": self._appliance.said,
            "name": self._appliance.name,
            "appliance": self._kind,
            "changes": changes,
        }
        device = dr.async_get(self._hass).async_get_device(
            identifiers={(DOMAIN, self._appliance.said)}
        )
        if device is not None:
            data["device_id"] = device.id
        self._hass.bus.async_fire(EVENT_APPLIANCE_UPDATE, data)
