"""Diagnostics support for Whirlpool Sixth Sense."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import WhirlpoolConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, "said", "serial_number", "SAID", "SERIAL"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WhirlpoolConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    ovens_data = [oven.get_diagnostics() for oven in entry.runtime_data.ovens]
    microwaves_data = [
        microwave.get_diagnostics() for microwave in entry.runtime_data.microwaves
    ]
    return async_redact_data(
        {
            "entry_data": dict(entry.data),
            "ovens_count": len(ovens_data),
            "ovens": ovens_data,
            "microwaves_count": len(microwaves_data),
            "microwaves": microwaves_data,
        },
        TO_REDACT,
    )
