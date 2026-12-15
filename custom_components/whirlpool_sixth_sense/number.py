"""Number platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

import asyncio
import math

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WhirlpoolConfigEntry
from .entity import WhirlpoolOvenEntity
from .oven_adapter import TourmalineOvenAdapter

TIMER_DEBOUNCE_SECONDS = 2.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven number entities."""
    entities: list[NumberEntity] = []
    for oven in entry.runtime_data.ovens:
        entities.append(WhirlpoolOvenTimerNumber(oven))
        entities.append(WhirlpoolDisplayBrightnessNumber(oven))
    async_add_entities(entities)


class WhirlpoolOvenTimerNumber(WhirlpoolOvenEntity, NumberEntity):
    """Settable cooking timer duration (in minutes) with debounce."""

    _attr_translation_key = "cook_timer"
    _attr_icon = "mdi:timer-edit-outline"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0
    _attr_native_max_value = 720
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "Upper_timer")
        self._debounce_task: asyncio.Task[None] | None = None
        self._pending_minutes: float | None = None

    def _handle_update(self) -> None:
        if self._debounce_task is None:
            self._pending_minutes = None
            super()._handle_update()

    async def async_will_remove_from_hass(self) -> None:
        if self._debounce_task is not None:
            self._debounce_task.cancel()
            self._debounce_task = None
        await super().async_will_remove_from_hass()

    @property
    def native_value(self) -> float:
        if self._pending_minutes is not None:
            return self._pending_minutes
        seconds = self._oven.cook_time_remaining_seconds
        return float(math.ceil(seconds / 60)) if seconds > 0 else 0.0

    async def async_set_native_value(self, value: float) -> None:
        self._pending_minutes = value
        self.async_write_ha_state()

        if self._debounce_task is not None:
            self._debounce_task.cancel()

        self._debounce_task = self.hass.async_create_task(
            self._async_debounced_set(int(round(value)))
        )

    async def _async_debounced_set(self, minutes: int) -> None:
        try:
            await asyncio.sleep(TIMER_DEBOUNCE_SECONDS)
            await self._oven.set_cook_duration(minutes * 60)
        except asyncio.CancelledError:
            return
        finally:
            self._debounce_task = None
            self._pending_minutes = None
            self.async_write_ha_state()


class WhirlpoolDisplayBrightnessNumber(WhirlpoolOvenEntity, NumberEntity):
    """Display brightness percentage control."""

    _attr_translation_key = "display_brightness"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:brightness-6"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 10
    _attr_mode = NumberMode.SLIDER

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "display_brightness")

    @property
    def native_value(self) -> float | None:
        val = self._oven.display_brightness
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        self._ensure_ok(await self._oven.set_display_brightness(int(round(value))))
