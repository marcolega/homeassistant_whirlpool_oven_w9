"""Base entity class for Whirlpool Sixth Sense."""

from __future__ import annotations

from typing import Any, NoReturn

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER
from .events import fire_command_rejected
from .microwave_adapter import ATTR_LIMITED_CYCLE, MicrowaveAdapter
from .oven_adapter import TourmalineOvenAdapter

# What the microwave's display says while it waits for the door.
DOOR_CHECK_MESSAGE = "Apri e chiudi la porta prima di iniziare"
# The cloud's status for a command the appliance refused; "-1" means the
# appliance did not answer in time.
COMMAND_REFUSED = "02"


class WhirlpoolEntity(Entity):
    """Shared base class for all Whirlpool Sixth Sense entities."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        device: TourmalineOvenAdapter | MicrowaveAdapter,
        unique_id_suffix: str,
    ) -> None:
        self._device = device
        self._attr_unique_id = f"{device.said}_{unique_id_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.said)},
            name=device.name,
            manufacturer=MANUFACTURER,
            model=device.data_model,
            model_id=device.model_number,
            serial_number=device.serial_number,
        )

    @property
    def available(self) -> bool:
        """Return True if the appliance is online."""
        return self._device.online

    def _handle_update(self) -> None:
        """Push state update into Home Assistant."""
        self.schedule_update_ha_state()

    async def async_added_to_hass(self) -> None:
        """Register WebSocket/API update callback."""
        self._device.register_callback(self._handle_update)

    async def async_will_remove_from_hass(self) -> None:
        """Cleanly unregister callback on unload/removal."""
        self._device.unregister_callback(self._handle_update)

    def _ensure_ok(self, result: bool) -> None:
        if not result:
            self._command_failed()

    def _command_failed(self) -> NoReturn:
        """Raise for a failed command, firing a warning if it was refused."""
        reply = self._device.last_command_reply
        if reply and reply.get("status") is not None:
            is_microwave = isinstance(self._device, MicrowaveAdapter)
            reasons: dict[str, dict[str, Any]] = {}
            refused = str(reply.get("status")) == COMMAND_REFUSED
            if refused and is_microwave and self._device.door_check_required:
                reasons[ATTR_LIMITED_CYCLE] = {
                    "value": "1",
                    "decoded": DOOR_CHECK_MESSAGE,
                    "previous": None,
                }
            fire_command_rejected(
                self.hass,
                self._device.said,
                "microwave" if is_microwave else "oven",
                self._device.name,
                reply,
                reasons,
            )
            if refused:
                raise HomeAssistantError(f"{self._device.name}: comando non accettato.")
            raise HomeAssistantError(
                f"{self._device.name}: nessuna risposta al comando, riprova."
            )
        raise HomeAssistantError(
            f"{self._device.name}: comando non riuscito, il cloud Whirlpool non "
            "risponde."
        )


class WhirlpoolOvenEntity(WhirlpoolEntity):
    """Shared base class for all Whirlpool Sixth Sense oven entities."""

    def __init__(self, oven: TourmalineOvenAdapter, unique_id_suffix: str) -> None:
        super().__init__(oven, unique_id_suffix)
        self._oven = oven


class WhirlpoolMicrowaveEntity(WhirlpoolEntity):
    """Shared base class for all Whirlpool Sixth Sense microwave entities."""

    def __init__(self, adapter: MicrowaveAdapter, unique_id_suffix: str) -> None:
        super().__init__(adapter, unique_id_suffix)
        self._adapter = adapter
        self._microwave = adapter.microwave

    async def _start_program(self) -> None:
        """Start the chosen program with the chosen settings."""
        if self._adapter.remote_control_enabled is False:
            raise HomeAssistantError(
                "Controllo remoto disattivato sul microonde: abilitalo dal "
                "pannello del microonde prima di avviare la cottura."
            )
        try:
            await self._adapter.start_program()
        except ValueError as err:
            raise HomeAssistantError(f"Parametri non validi: {err}") from err
        except RuntimeError:
            self._command_failed()


class WhirlpoolMicrowaveSettingEntity(WhirlpoolMicrowaveEntity):
    """A cooking parameter kept in Home Assistant until the start button.

    Not tied to an appliance attribute: it refreshes when a setting changes.
    """

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._adapter.add_settings_listener(self._handle_update)

    async def async_will_remove_from_hass(self) -> None:
        self._adapter.remove_settings_listener(self._handle_update)
        await super().async_will_remove_from_hass()
