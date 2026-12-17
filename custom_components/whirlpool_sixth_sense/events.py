"""Home Assistant bus event for the warnings the Whirlpool cloud sends."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from whirlpool.appliance import Appliance

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

if TYPE_CHECKING:
    from whirlpool.types import ApplianceAlert

EVENT_CLOUD_WARNING = f"{DOMAIN}_warning"


def setup_alert_events(
    hass: HomeAssistant,
    appliances: list[tuple[Appliance, str, str]],
) -> Callable[[], None] | None:
    """Fire EVENT_CLOUD_WARNING for each cloud message that changes a warning.

    ``appliances`` lists each library appliance with its kind and name. The
    library reports the alerts and display messages that change (e.g. the
    oven's "PreheatComplete" notification); the event carries them under
    ``warnings``, each with its value, decoded name and previous value.

    Returns the function that stops the events, or None when the installed
    whirlpool-sixth-sense cannot report alerts.
    """
    if not all(hasattr(app, "register_alert_callback") for app, _, _ in appliances):
        return None

    def _listener(
        said: str, kind: str, name: str
    ) -> Callable[[list[ApplianceAlert]], None]:
        @callback
        def _handle_alerts(alerts: list[ApplianceAlert]) -> None:
            data: dict[str, Any] = {
                "said": said,
                "appliance": kind,
                "name": name,
                "warnings": {
                    alert.attribute: {
                        "value": alert.value,
                        "decoded": alert.decoded,
                        "previous": alert.previous,
                    }
                    for alert in alerts
                },
            }
            device = dr.async_get(hass).async_get_device(
                identifiers={(DOMAIN, said)}
            )
            if device is not None:
                data["device_id"] = device.id
            hass.bus.async_fire(EVENT_CLOUD_WARNING, data)

        return _handle_alerts

    listeners = [
        (app, _listener(app.said, kind, name)) for app, kind, name in appliances
    ]
    for app, listener in listeners:
        app.register_alert_callback(listener)

    def _stop() -> None:
        for app, listener in listeners:
            app.unregister_alert_callback(listener)

    return _stop


@callback
def fire_command_rejected(
    hass: HomeAssistant,
    said: str,
    appliance: str,
    name: str,
    reply: dict[str, Any],
    reasons: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Fire EVENT_CLOUD_WARNING for a command the appliance refused.

    ``reply`` is the cloud's answer to the command, e.g. {"message":
    "Negative acknowlegment received", "status": "02", ...}; it never says
    why. ``reasons`` adds the warnings the appliance's state explains the
    refusal with, e.g. the microwave waiting for the door to be opened.
    """
    data: dict[str, Any] = {
        "said": said,
        "appliance": appliance,
        "name": name,
        "warnings": {
            "command_rejected": {
                "value": reply.get("status"),
                "decoded": reply.get("message"),
                "previous": None,
            },
            **(reasons or {}),
        },
        "message": reply,
    }
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, said)})
    if device is not None:
        data["device_id"] = device.id
    hass.bus.async_fire(EVENT_CLOUD_WARNING, data)
