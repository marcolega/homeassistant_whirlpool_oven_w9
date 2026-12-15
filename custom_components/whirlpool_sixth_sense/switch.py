"""Switch platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .entity import (
    WhirlpoolMicrowaveEntity,
    WhirlpoolMicrowaveSettingEntity,
    WhirlpoolOvenEntity,
)
from .microwave_adapter import MicrowaveAdapter, programs_supported
from .oven_adapter import PREHEAT_MODES, TourmalineOvenAdapter


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven and microwave switch entities."""
    entities: list[SwitchEntity] = [
        WhirlpoolControlLockSwitch(oven) for oven in entry.runtime_data.ovens
    ]
    entities.extend(
        WhirlpoolOvenPreheatSwitch(oven) for oven in entry.runtime_data.ovens
    )
    entities.extend(
        WhirlpoolMicrowaveControlLockSwitch(microwave)
        for microwave in entry.runtime_data.microwaves
        if microwave.microwave.supports_control_lock()
    )
    if programs_supported():
        entities.extend(
            WhirlpoolMicrowavePreheatSwitch(microwave)
            for microwave in entry.runtime_data.microwaves
        )
    async_add_entities(entities)


class WhirlpoolControlLockSwitch(WhirlpoolOvenEntity, SwitchEntity):
    """Control panel lock switch for a Whirlpool oven."""

    _attr_translation_key = "control_lock"
    _attr_icon = "mdi:lock"

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "control_lock")

    @property
    def is_on(self) -> bool | None:
        return self._oven.control_locked

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._ensure_ok(await self._oven.set_control_locked(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._ensure_ok(await self._oven.set_control_locked(False))


class WhirlpoolMicrowaveControlLockSwitch(WhirlpoolMicrowaveEntity, SwitchEntity):
    """Control panel lock switch for a Whirlpool microwave."""

    _attr_translation_key = "control_lock"
    _attr_icon = "mdi:lock"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "control_lock")

    @property
    def is_on(self) -> bool | None:
        return self._microwave.get_control_locked()

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._ensure_ok(await self._microwave.set_control_locked(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._ensure_ok(await self._microwave.set_control_locked(False))


class WhirlpoolMicrowavePreheatSwitch(
    WhirlpoolMicrowaveSettingEntity, SwitchEntity, RestoreEntity
):
    """Preheat choice for the next convection bake start."""

    _attr_translation_key = "microwave_preheat"
    _attr_icon = "mdi:thermometer-chevron-up"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "preheat")

    @property
    def available(self) -> bool:
        return super().available and self._adapter.program_spec.preheat_selectable

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self._adapter.settings.preheat = last.state == "on"

    @property
    def is_on(self) -> bool:
        return self._adapter.settings.preheat

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._adapter.settings.preheat = True
        self._adapter.settings_changed()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._adapter.settings.preheat = False
        self._adapter.settings_changed()


class WhirlpoolOvenPreheatSwitch(WhirlpoolOvenEntity, SwitchEntity, RestoreEntity):
    """Preheat choice for the next oven start, like the microwave's.

    Unavailable for the modes the official app offers no preheat for.
    """

    _attr_translation_key = "oven_preheat"
    _attr_icon = "mdi:thermometer-chevron-up"

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "preheat")

    @property
    def available(self) -> bool:
        return super().available and self._oven.shown_mode in PREHEAT_MODES

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._oven.add_next_cook_listener(self.async_write_ha_state)
        if (last := await self.async_get_last_state()) is not None and (
            last.state in ("on", "off")
        ):
            self._oven.set_preheat(last.state == "on")

    async def async_will_remove_from_hass(self) -> None:
        self._oven.remove_next_cook_listener(self.async_write_ha_state)
        await super().async_will_remove_from_hass()

    @property
    def is_on(self) -> bool:
        if self._oven.is_active and (running := self._oven.preheat_enabled) is not None:
            return running
        return self._oven.preheat

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._oven.set_preheat(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._oven.set_preheat(False)
