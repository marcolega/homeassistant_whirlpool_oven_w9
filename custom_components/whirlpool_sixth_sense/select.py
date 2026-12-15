"""Select platform for Whirlpool Sixth Sense microwaves."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .entity import WhirlpoolMicrowaveSettingEntity
from .microwave_adapter import (
    PROGRAM_SPECS,
    MicrowaveAdapter,
    MicrowaveProgram,
    programs_supported,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool microwave program selects."""
    if not programs_supported():
        return
    entities: list[SelectEntity] = []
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
