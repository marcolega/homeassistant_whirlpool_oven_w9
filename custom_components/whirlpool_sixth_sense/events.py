"""Home Assistant bus event for every message the Whirlpool cloud sends."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from whirlpool.appliancesmanager import AppliancesManager

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

EVENT_CLOUD_MESSAGE = f"{DOMAIN}_message"


def setup_message_events(
    hass: HomeAssistant,
    manager: AppliancesManager,
    appliances: dict[str, tuple[str, str]],
) -> Callable[[], None] | None:
    """Fire EVENT_CLOUD_MESSAGE with each event socket message as sent.

    ``appliances`` maps each SAID to its kind and name. The message is
    passed whole (attributeMap, processedValueMap with the decoded value
    names and previous values, timestamp, ...) under ``message``.

    Returns the function that stops the events, or None when the installed
    whirlpool-sixth-sense cannot pass messages on.
    """
    if not hasattr(manager, "register_message_callback"):
        return None

    @callback
    def _handle_message(message: dict[str, Any]) -> None:
        said = message.get("said")
        data: dict[str, Any] = {"said": said, "message": message}
        if said in appliances:
            data["appliance"], data["name"] = appliances[said]
        device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, said)})
        if device is not None:
            data["device_id"] = device.id
        hass.bus.async_fire(EVENT_CLOUD_MESSAGE, data)

    manager.register_message_callback(_handle_message)
    return lambda: manager.unregister_message_callback(_handle_message)
