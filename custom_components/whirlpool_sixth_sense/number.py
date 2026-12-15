"""Number platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

import asyncio
import math

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .entity import (
    WhirlpoolMicrowaveEntity,
    WhirlpoolMicrowaveSettingEntity,
    WhirlpoolOvenEntity,
)
from .microwave_adapter import MicrowaveAdapter, ProgramSpec, programs_supported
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
    for microwave in entry.runtime_data.microwaves:
        entities.append(WhirlpoolMicrowaveDisplayBrightnessNumber(microwave))
    if programs_supported():
        for microwave in entry.runtime_data.microwaves:
            entities.append(WhirlpoolMicrowaveTempNumber(microwave))
            entities.append(WhirlpoolMicrowaveDurationNumber(microwave))
            entities.append(WhirlpoolMicrowaveDelayNumber(microwave))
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


class _WhirlpoolMicrowaveSettingNumber(
    WhirlpoolMicrowaveSettingEntity, NumberEntity, RestoreEntity
):
    """A numeric cooking parameter for the next microwave start."""

    _attr_mode = NumberMode.BOX
    _setting: str

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        try:
            value = float(last.state)
        except ValueError:
            return
        if self.native_min_value <= value <= self.native_max_value:
            self._store(value)

    def _applies(self, spec: ProgramSpec) -> bool:
        """Whether the chosen program takes this setting."""
        return True

    @property
    def available(self) -> bool:
        return super().available and self._applies(self._adapter.program_spec)

    def _store(self, value: float) -> None:
        setattr(self._adapter.settings, self._setting, value)

    @property
    def native_value(self) -> float:
        return float(getattr(self._adapter.settings, self._setting))

    async def async_set_native_value(self, value: float) -> None:
        self._store(value)
        self._adapter.settings_changed()


class WhirlpoolMicrowaveTempNumber(_WhirlpoolMicrowaveSettingNumber):
    """Target temperature for the convection and preheat programs."""

    _attr_translation_key = "microwave_target_temp"
    _attr_icon = "mdi:thermometer"
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = 30
    _attr_native_max_value = 225
    _attr_native_step = 5
    _setting = "target_temp"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "target_temp")

    def _applies(self, spec: ProgramSpec) -> bool:
        return spec.temp_range is not None

    @property
    def native_min_value(self) -> float:
        temp_range = self._adapter.program_spec.temp_range
        return temp_range[0] if temp_range else self._attr_native_min_value

    @property
    def native_max_value(self) -> float:
        temp_range = self._adapter.program_spec.temp_range
        return temp_range[1] if temp_range else self._attr_native_max_value

    def _store(self, value: float) -> None:
        self._adapter.settings.target_temp = int(round(value))


class WhirlpoolMicrowaveDurationNumber(_WhirlpoolMicrowaveSettingNumber):
    """Cook time for the next start; 0 means no cook time."""

    _attr_translation_key = "microwave_duration"
    _attr_icon = "mdi:timer-edit-outline"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0
    _attr_native_max_value = 180
    _attr_native_step = 0.5
    _setting = "duration_minutes"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "duration")

    def _applies(self, spec: ProgramSpec) -> bool:
        return spec.duration_allowed


class WhirlpoolMicrowaveDelayNumber(_WhirlpoolMicrowaveSettingNumber):
    """Delayed start for the next start, on the programs that allow it."""

    _attr_translation_key = "microwave_delay"
    _attr_icon = "mdi:clock-start"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0
    _attr_native_max_value = 1440
    _attr_native_step = 1
    _setting = "delay_minutes"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "delay")

    def _applies(self, spec: ProgramSpec) -> bool:
        return spec.delay_allowed

    def _store(self, value: float) -> None:
        self._adapter.settings.delay_minutes = int(round(value))


class WhirlpoolMicrowaveDisplayBrightnessNumber(
    WhirlpoolMicrowaveEntity, NumberEntity
):
    """Display brightness percentage of a microwave."""

    _attr_translation_key = "display_brightness"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:brightness-6"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 10
    _attr_mode = NumberMode.SLIDER

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "display_brightness")

    @property
    def native_value(self) -> float | None:
        val = self._adapter.display_brightness
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        self._ensure_ok(
            await self._adapter.set_display_brightness(int(round(value)))
        )
