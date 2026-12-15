"""Home Assistant bus event for the warnings the Whirlpool cloud sends."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from whirlpool.appliancesmanager import AppliancesManager

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

EVENT_CLOUD_WARNING = f"{DOMAIN}_warning"

# Attributes that carry warnings and requests to the user rather than
# readings: alerts and fault codes (``...AlertStatus...``), Remote Control
# and the display messages.
WARNING_ATTRIBUTES = (
    "XCat_RemoteSetRemoteControlEnable",
    "Mwo_DisplaySetZonedMessage",
)


def _is_warning_attribute(attribute: str) -> bool:
    return "AlertStatus" in attribute or attribute in WARNING_ATTRIBUTES


def warning_changes(message: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The warning attributes the message changes, with their decoded names.

    A full resync repeats unchanged values; those are left out by comparing
    with the previous values the cloud sends along.
    """
    processed = message.get("processedValueMap") or {}
    previous = processed.get("previousValueMap") or {}
    return {
        attribute: {
            "value": value,
            "decoded": processed.get(attribute),
            "previous": previous.get(attribute),
        }
        for attribute, value in (message.get("attributeMap") or {}).items()
        if _is_warning_attribute(attribute)
        and (attribute not in previous or str(previous[attribute]) != str(value))
    }


def setup_message_events(
    hass: HomeAssistant,
    manager: AppliancesManager,
    appliances: dict[str, tuple[str, str]],
) -> Callable[[], None] | None:
    """Fire EVENT_CLOUD_WARNING for each cloud message that changes a warning.

    ``appliances`` maps each SAID to its kind and name. The changed warnings
    are under ``warnings``; the message is passed whole (attributeMap,
    processedValueMap with the decoded value names and previous values,
    timestamp, ...) under ``message``.

    Returns the function that stops the events, or None when the installed
    whirlpool-sixth-sense cannot pass messages on.
    """
    if not hasattr(manager, "register_message_callback"):
        return None

    @callback
    def _handle_message(message: dict[str, Any]) -> None:
        if not (warnings := warning_changes(message)):
            return
        said = message.get("said")
        data: dict[str, Any] = {
            "said": said,
            "warnings": warnings,
            "message": message,
        }
        if said in appliances:
            data["appliance"], data["name"] = appliances[said]
        device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, said)})
        if device is not None:
            data["device_id"] = device.id
        hass.bus.async_fire(EVENT_CLOUD_WARNING, data)

    manager.register_message_callback(_handle_message)
    return lambda: manager.unregister_message_callback(_handle_message)
