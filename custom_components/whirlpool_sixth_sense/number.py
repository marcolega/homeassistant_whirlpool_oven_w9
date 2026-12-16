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
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .const import DEFAULT_COOK_TIME_SECONDS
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


class WhirlpoolOvenTimerNumber(WhirlpoolOvenEntity, NumberEntity, RestoreEntity):
    """Cooking timer in minutes.

    While the oven cooks it shows the minutes left and a change modifies the
    running cook (debounced). While it is off it is the cook time for the next
    start, kept in Home Assistant: the oven ignores a cook time sent while idle.
    """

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

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._oven.add_next_cook_listener(self.async_write_ha_state)
        if self._oven.next_cook_seconds is not None:
            return
        if (last := await self.async_get_last_state()) is None:
            return
        try:
            minutes = float(last.state)
        except ValueError:
            return
        if self.native_min_value <= minutes <= self.native_max_value:
            self._oven.set_next_cook_seconds(round(minutes) * 60)

    def _handle_update(self) -> None:
        if self._debounce_task is None:
            self._pending_minutes = None
            super()._handle_update()

    async def async_will_remove_from_hass(self) -> None:
        self._oven.remove_next_cook_listener(self.async_write_ha_state)
        if self._debounce_task is not None:
            self._debounce_task.cancel()
            self._debounce_task = None
        await super().async_will_remove_from_hass()

    @property
    def native_value(self) -> float:
        if self._pending_minutes is not None:
            return self._pending_minutes
        if not self._oven.is_active:
            seconds = self._oven.next_cook_seconds
            if seconds is None:
                seconds = DEFAULT_COOK_TIME_SECONDS
            return float(round(seconds / 60))
        seconds = self._oven.cook_time_remaining_seconds
        return float(math.ceil(seconds / 60)) if seconds > 0 else 0.0

    async def async_set_native_value(self, value: float) -> None:
        minutes = int(round(value))
        if not self._oven.is_active:
            self._oven.set_next_cook_seconds(minutes * 60)
            return

        self._pending_minutes = float(minutes)
        self.async_write_ha_state()

        if self._debounce_task is not None:
            self._debounce_task.cancel()

        self._debounce_task = self.hass.async_create_task(
            self._async_debounced_set(minutes)
        )

    async def _async_debounced_set(self, minutes: int) -> None:
        try:
            await asyncio.sleep(TIMER_DEBOUNCE_SECONDS)
            self._ensure_ok(await self._oven.set_cook_duration(minutes * 60))
        except asyncio.CancelledError:
            return
        finally:
            # A newer press replaced this task: leave its state alone
            if self._debounce_task is asyncio.current_task():
                self._debounce_task = None
                self._pending_minutes = None
                self.async_write_ha_state()


class WhirlpoolDisplayBrightnessNumber(WhirlpoolOvenEntity, NumberEntity):
    """Display brightness percentage control."""

    _attr_translation_key = "display_brightness"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:brightness-6"
    _attr_native_unit_of_measurement = PERCENTAGE
    # The appliance refuses 0%; 10% is the lowest it takes.
    _attr_native_min_value = 10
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
        value = self._restore_value(
            value, last.attributes.get("unit_of_measurement")
        )
        if self.native_min_value <= value <= self.native_max_value:
            self._store(value)

    def _restore_value(self, value: float, unit: str | None) -> float:
        """Value to restore from the last state, in today's unit."""
        return value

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
    """Cook time for the next start in seconds; 0 means no cook time.

    While a cycle runs it shows the time left instead.

    The step grows with the time, like the microwave's own panel: 5 s up to
    1 minute, 10 s up to 2 minutes, 30 s up to 10 minutes, then 1 minute.
    """

    _attr_translation_key = "microwave_duration"
    _attr_icon = "mdi:timer-edit-outline"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = 0
    _attr_native_max_value = 10800
    _setting = "duration_seconds"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "duration")

    def _applies(self, spec: ProgramSpec) -> bool:
        return spec.duration_allowed

    @property
    def _remaining(self) -> int | None:
        """Time left of the running cycle, shown in place of the setting."""
        state = self._microwave.get_cavity_state()
        if state is None or state.name not in ("Cooking", "Paused"):
            return None
        remaining = self._microwave.get_cook_time_remaining()
        return remaining if remaining and remaining > 0 else None

    @property
    def native_value(self) -> float:
        if (remaining := self._remaining) is not None:
            return float(remaining)
        return float(self._adapter.settings.duration_seconds)

    async def async_set_native_value(self, value: float) -> None:
        if self._remaining is not None:
            raise HomeAssistantError(
                "Il microonde sta cuocendo: il tempo si può cambiare a cottura "
                "ferma."
            )
        await super().async_set_native_value(value)

    @property
    def native_step(self) -> float:
        seconds = int(self.native_value)
        if seconds < 60:
            return 5
        if seconds < 120:
            return 10
        if seconds < 600:
            return 30
        return 60

    def _restore_value(self, value: float, unit: str | None) -> float:
        # Up to 2.2.10 the cook time was kept in minutes
        return value * 60 if unit == UnitOfTime.MINUTES else value

    def _store(self, value: float) -> None:
        self._adapter.settings.duration_seconds = max(0, round(value))


class WhirlpoolMicrowaveDelayNumber(_WhirlpoolMicrowaveSettingNumber):
    """Delayed start for the next start, on the programs that allow it.

    While a delayed start waits it shows the minutes left instead.
    """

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

    @property
    def _remaining(self) -> int | None:
        """Minutes left before a delayed start, shown in place of the setting."""
        mwo = self._microwave
        if not getattr(mwo, "get_delayed_start", lambda: False)():
            return None
        seconds = mwo.get_delay_time_remaining()
        return math.ceil(seconds / 60) if seconds and seconds > 0 else None

    @property
    def available(self) -> bool:
        # Shown while the delay runs even if another program is now chosen
        return self._remaining is not None or super().available

    @property
    def native_value(self) -> float:
        if (remaining := self._remaining) is not None:
            return float(remaining)
        return float(self._adapter.settings.delay_minutes)

    async def async_set_native_value(self, value: float) -> None:
        if self._remaining is not None:
            raise HomeAssistantError(
                "Avvio ritardato in corso: il ritardo si può cambiare solo a "
                "microonde fermo."
            )
        await super().async_set_native_value(value)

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
    # The appliance refuses 0%; 10% is the lowest it takes.
    _attr_native_min_value = 10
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
