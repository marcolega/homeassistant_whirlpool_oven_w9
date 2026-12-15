"""Select platform for Whirlpool Sixth Sense ovens and microwaves."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .entity import WhirlpoolMicrowaveSettingEntity, WhirlpoolOvenEntity
from .microwave_adapter import (
    PROGRAM_SPECS,
    MicrowaveAdapter,
    MicrowaveProgram,
    programs_supported,
)
from .oven_adapter import BROIL_LEVELS, BROIL_MODES, TourmalineOvenAdapter


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven grill level and microwave program selects."""
    entities: list[SelectEntity] = [
        WhirlpoolOvenBroilLevelSelect(oven) for oven in entry.runtime_data.ovens
    ]
    if not programs_supported():
        async_add_entities(entities)
        return
    for microwave in entry.runtime_data.microwaves:
        entities.append(WhirlpoolMicrowaveProgramSelect(microwave))
        entities.append(WhirlpoolMicrowavePowerSelect(microwave))
    async_add_entities(entities)


class WhirlpoolMicrowaveProgramSelect(
    WhirlpoolMicrowaveSettingEntity, SelectEntity, RestoreEntity
):
    """Manual program to run with the start button."""

    _attr_translation_key = "microwave_program"
    _attr_icon = "mdi:microwave"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "program")
        self._attr_options = [program.value for program in MicrowaveProgram]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state in (
            self.options
        ):
            self._adapter.select_program(last.state)

    @property
    def current_option(self) -> str:
        return self._adapter.settings.program

    async def async_select_option(self, option: str) -> None:
        self._adapter.select_program(option)


class WhirlpoolMicrowavePowerSelect(
    WhirlpoolMicrowaveSettingEntity, SelectEntity, RestoreEntity
):
    """Microwave power for the programs that use it."""

    _attr_translation_key = "microwave_power"
    _attr_icon = "mdi:flash"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "power")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        all_watts = PROGRAM_SPECS[MicrowaveProgram.Microwave].power_watts
        if (last := await self.async_get_last_state()) and last.state in (
            [str(w) for w in all_watts]
        ):
            self._adapter.settings.power_watts = int(last.state)
            # Keep the restored power within the restored program's limits.
            self._adapter.select_program(self._adapter.settings.program)

    @property
    def available(self) -> bool:
        return super().available and bool(self._adapter.program_spec.power_watts)

    @property
    def options(self) -> list[str]:
        """Only the powers the chosen program accepts."""
        watts = self._adapter.program_spec.power_watts or PROGRAM_SPECS[
            MicrowaveProgram.Microwave
        ].power_watts
        return [str(w) for w in watts]

    @property
    def current_option(self) -> str:
        return str(self._adapter.settings.power_watts)

    async def async_select_option(self, option: str) -> None:
        self._adapter.settings.power_watts = int(option)
        self._adapter.settings_changed()


class WhirlpoolOvenBroilLevelSelect(WhirlpoolOvenEntity, SelectEntity, RestoreEntity):
    """Grill level: for the next start, or changes a running grill.

    Unavailable for the modes without the grill.
    """

    _attr_translation_key = "oven_broil_level"
    _attr_icon = "mdi:grill"
    _attr_options = list(BROIL_LEVELS)

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "broil_level")

    @property
    def available(self) -> bool:
        return super().available and self._oven.shown_mode in BROIL_MODES

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._oven.add_next_cook_listener(self.async_write_ha_state)
        if (last := await self.async_get_last_state()) and last.state in (
            self.options
        ):
            self._oven.choose_broil_level(last.state)

    async def async_will_remove_from_hass(self) -> None:
        self._oven.remove_next_cook_listener(self.async_write_ha_state)
        await super().async_will_remove_from_hass()

    @property
    def current_option(self) -> str:
        return self._oven.broil_level

    async def async_select_option(self, option: str) -> None:
        if self._oven.is_active and self._oven.remote_control_enabled is False:
            raise HomeAssistantError(
                "Controllo remoto disattivato sul forno: abilitalo dal pannello "
                "fisico del forno prima di modificare la cottura."
            )
        self._ensure_ok(await self._oven.set_broil_level(option))
