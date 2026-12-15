"""The Whirlpool Sixth Sense integration."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from aiohttp import ClientError
from whirlpool.appliancesmanager import AppliancesManager
from whirlpool.auth import AccountLockedError, Auth
from whirlpool.backendselector import BackendSelector

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_REGION, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry

from .const import (
    BRANDS_MAP,
    CONF_BRAND,
    DEFAULT_BRAND,
    DEFAULT_REGION,
    DOMAIN,
    REGIONS_MAP,
)
from .events import setup_message_events
from .microwave_adapter import MicrowaveAdapter, discover_microwaves
from .oven_adapter import TourmalineOvenAdapter, discover_ovens

LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class WhirlpoolRuntimeData:
    """Runtime data stored on the config entry."""

    manager: AppliancesManager
    ovens: list[TourmalineOvenAdapter]
    microwaves: list[MicrowaveAdapter]


type WhirlpoolConfigEntry = ConfigEntry[WhirlpoolRuntimeData]


async def async_setup_entry(
    hass: HomeAssistant, entry: WhirlpoolConfigEntry
) -> bool:
    """Set up Whirlpool Sixth Sense from a config entry."""
    region_key = entry.data.get(CONF_REGION, DEFAULT_REGION)
    brand_key = entry.data.get(CONF_BRAND, DEFAULT_BRAND)
    email = entry.data[CONF_EMAIL]
    password = entry.data[CONF_PASSWORD]

    region = REGIONS_MAP.get(region_key, REGIONS_MAP[DEFAULT_REGION])
    brand = BRANDS_MAP.get(brand_key, BRANDS_MAP[DEFAULT_BRAND])

    session = async_get_clientsession(hass)
    backend_selector = BackendSelector(brand, region)
    auth = Auth(backend_selector, email, password, session)

    try:
        await auth.do_auth(store=False)
    except AccountLockedError as err:
        raise ConfigEntryAuthFailed(
            "Account Whirlpool bloccato. Sbloccalo dall'app ufficiale."
        ) from err
    except (ClientError, TimeoutError) as err:
        raise ConfigEntryNotReady(
            f"Impossibile connettersi al cloud Whirlpool: {err}"
        ) from err

    if not auth.is_access_token_valid():
        raise ConfigEntryAuthFailed("Credenziali Whirlpool non valide.")

    manager = AppliancesManager(backend_selector, auth, session)
    try:
        connected = await manager.connect()
    except (ClientError, TimeoutError) as err:
        raise ConfigEntryNotReady(
            f"Errore di connessione agli elettrodomestici Whirlpool: {err}"
        ) from err

    if not connected:
        raise ConfigEntryNotReady("Connessione al cloud Whirlpool fallita.")

    ovens = discover_ovens(manager)
    microwaves = discover_microwaves(manager)
    LOGGER.debug(
        "Discovered %d Whirlpool oven(s) and %d microwave(s)",
        len(ovens),
        len(microwaves),
    )

    entry.runtime_data = WhirlpoolRuntimeData(
        manager=manager, ovens=ovens, microwaves=microwaves
    )

    stop_events = setup_message_events(
        hass,
        manager,
        {
            **{oven.said: ("oven", oven.name) for oven in ovens},
            **{mwo.said: ("microwave", mwo.name) for mwo in microwaves},
        },
    )
    if stop_events is not None:
        entry.async_on_unload(stop_events)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: WhirlpoolConfigEntry
) -> bool:
    """Unload a config entry and cleanly close WebSocket/keepalive tasks."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.manager.disconnect()
    return unload_ok


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: WhirlpoolConfigEntry, device_entry: DeviceEntry
) -> bool:
    """Allow removing a device that is no longer on the Whirlpool account."""
    data = entry.runtime_data
    current = {device.said for device in [*data.ovens, *data.microwaves]}
    return not any(
        domain == DOMAIN and said in current
        for domain, said in device_entry.identifiers
    )
