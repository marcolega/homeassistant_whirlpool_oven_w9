"""Climate platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WhirlpoolConfigEntry
from .const import (
    DEFAULT_COOK_TIME_SECONDS,
    DEFAULT_TARGET_TEMP,
    MAX_OVEN_TEMP,
    MIN_OVEN_TEMP,
)
from .entity import WhirlpoolMicrowaveSettingEntity, WhirlpoolOvenEntity
from .microwave_adapter import (
    PROGRAM_SPECS,
    MicrowaveAdapter,
    MicrowaveProgram,
    ProgramSpec,
    programs_supported,
)
from .oven_adapter import (
    NO_TEMP_MODES,
    SPECIAL_DEFAULT_TEMPS,
    SELECTABLE_COOK_MODES,
    TourmalineCookMode,
    TourmalineOvenAdapter,
)

_PRESET_TO_MODE: dict[str, TourmalineCookMode] = {
    mode.value: mode for mode in TourmalineCookMode
}

# (default_temp, max_valid_temp) for low-temperature special modes
_MODE_TEMP_LIMITS: dict[TourmalineCookMode, tuple[float, float]] = {
    TourmalineCookMode.RISING: (25.0, 45.0),
    TourmalineCookMode.KEEP_WARM: (65.0, 100.0),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven and microwave climate entities."""
    entities: list[ClimateEntity] = [
        WhirlpoolOvenClimate(oven) for oven in entry.runtime_data.ovens
    ]
    if programs_supported():
        entities.extend(
            WhirlpoolMicrowaveClimate(microwave)
            for microwave in entry.runtime_data.microwaves
        )
    async_add_entities(entities)


class WhirlpoolOvenClimate(WhirlpoolOvenEntity, ClimateEntity, RestoreEntity):
    """Representation of a Whirlpool W9 oven as a ClimateEntity.

    Like the microwave: while the oven is off, choosing a mode or a temperature
    only prepares the next start, which heat (or the start button) makes.
    While it cooks, they change the running cook.
    """

    _attr_name = None
    _attr_translation_key = "oven"
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_OVEN_TEMP
    _attr_max_temp = MAX_OVEN_TEMP
    _attr_target_temperature_step = 5.0
    _attr_preset_modes = SELECTABLE_COOK_MODES

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "Upper_climate")
        if "steam" not in oven.data_model.lower():
            # Steam only on the ovens that have it (the model says so)
            self._attr_preset_modes = [
                mode
                for mode in SELECTABLE_COOK_MODES
                if mode != TourmalineCookMode.STEAM.value
            ]
        self._idle_target: float = DEFAULT_TARGET_TEMP
        self._normal_target: float = DEFAULT_TARGET_TEMP
        self._timer_task: asyncio.Task[None] | None = None

    @property
    def _last_mode(self) -> TourmalineCookMode:
        """Mode for the next start, kept on the adapter for the other entities."""
        return self._oven.selected_mode

    @_last_mode.setter
    def _last_mode(self, mode: TourmalineCookMode) -> None:
        self._oven.set_selected_mode(mode)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._oven.add_next_cook_listener(self.async_write_ha_state)
        if (last := await self.async_get_last_state()) is None:
            return
        mode = _PRESET_TO_MODE.get(last.attributes.get("preset_mode") or "")
        if mode is not None and mode is not TourmalineCookMode.STANDBY:
            self._last_mode = mode
        try:
            temp = float(last.attributes.get(ATTR_TEMPERATURE))
        except (TypeError, ValueError):
            return
        if MIN_OVEN_TEMP <= temp <= MAX_OVEN_TEMP:
            self._idle_target = temp

    async def async_will_remove_from_hass(self) -> None:
        self._oven.remove_next_cook_listener(self.async_write_ha_state)
        if self._timer_task is not None:
            self._timer_task.cancel()
            self._timer_task = None
        await super().async_will_remove_from_hass()

    def _schedule_timer_apply(self, seconds: int) -> None:
        """Apply cook duration shortly after Start (W9 ignores TimeSetCookTimeSet in Start)."""
        if self._timer_task is not None:
            self._timer_task.cancel()

        async def _apply() -> None:
            try:
                await asyncio.sleep(2.5)
                # Stopped meanwhile: the oven would refuse the change
                if self._oven.is_active:
                    await self._oven.set_cook_duration(seconds)
            except asyncio.CancelledError:
                return
            finally:
                if self._timer_task is asyncio.current_task():
                    self._timer_task = None

        self._timer_task = self.hass.async_create_task(_apply())

    @property
    def native_current_temperature(self) -> float | None:
        """Return actual internal cavity temperature."""
        return self._oven.current_temperature

    @property
    def native_target_temperature(self) -> float | None:
        """Return the running target, or the one chosen for the next start."""
        if self._oven.is_active and (target := self._oven.target_temperature):
            return target
        return self._idle_target

    @property
    def hvac_mode(self) -> HVACMode:
        """Derive HVAC mode directly from real appliance state."""
        return HVACMode.HEAT if self._oven.is_active else HVACMode.OFF

    @property
    def preset_mode(self) -> str:
        """Return the running mode, or the one chosen for the next start."""
        if not self._oven.is_active:
            return self._last_mode.value
        return self._oven.shown_mode.value

    async def async_turn_on(self) -> None:
        """Turn on the oven with the last used cooking mode."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Stop cooking."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Start or stop cooking."""
        if hvac_mode == HVACMode.OFF:
            if self._timer_task is not None:
                self._timer_task.cancel()
                self._timer_task = None
            self._ensure_ok(await self._oven.stop_cook())
        elif hvac_mode == HVACMode.HEAT and not self._oven.is_active:
            await self._async_start(self._last_mode)
        self.async_write_ha_state()

    def _check_remote_control(self) -> None:
        if self._oven.remote_control_enabled is False:
            raise HomeAssistantError(
                "Controllo remoto disattivato sul forno: abilitalo dal pannello "
                "fisico del forno prima di avviare o modificare la cottura."
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Choose the mode for the next start, or change the running one.

        'none' stops a running cook.
        """
        mode = _PRESET_TO_MODE.get(preset_mode)
        if mode is None or mode is TourmalineCookMode.STANDBY:
            if self._oven.is_active:
                self._ensure_ok(await self._oven.stop_cook())
            self.async_write_ha_state()
            return

        if not self._oven.is_active:
            was_food = self._last_mode in SPECIAL_DEFAULT_TEMPS
            self._last_mode = mode
            if mode in SPECIAL_DEFAULT_TEMPS:
                # Start from the temperature the official app proposes
                if not was_food:
                    self._normal_target = self._idle_target
                self._idle_target = SPECIAL_DEFAULT_TEMPS[mode]
            elif was_food:
                # Back to the temperature chosen before the special function
                self._idle_target = self._normal_target
            if limits := _MODE_TEMP_LIMITS.get(mode):
                default_temp, max_valid = limits
                if self._idle_target > max_valid:
                    self._idle_target = default_temp
            self.async_write_ha_state()
            return

        await self._async_start(mode)

    async def _async_start(self, mode: TourmalineCookMode) -> None:
        """Start cooking in mode, stopping a different running mode first."""
        self._check_remote_control()

        target_temp = self.native_target_temperature or DEFAULT_TARGET_TEMP
        if limits := _MODE_TEMP_LIMITS.get(mode):
            default_temp, max_valid = limits
            if target_temp > max_valid:
                target_temp = default_temp

        if not self._oven.is_active and self._oven.next_cook_seconds is not None:
            # Chosen on the cook time entity while the oven was off; 0 = none
            cook_time = self._oven.next_cook_seconds
        else:
            cook_time = (
                self._oven.cook_time_remaining_seconds
                if self._oven.cook_time_set_seconds > 0
                else DEFAULT_COOK_TIME_SECONDS
            )

        # Whirlpool ovens ignore mode changes while running: cancel first cleanly.
        if self._oven.is_active and self._oven.cook_mode is not mode:
            self._ensure_ok(await self._oven.stop_cook())
            await asyncio.sleep(0.5)

        self._last_mode = mode
        self._ensure_ok(
            await self._oven.set_cook(
                mode=mode,
                target_temp=target_temp,
                cook_time_seconds=cook_time,
                modify=False,
            )
        )
        if cook_time and cook_time > 0:
            self._schedule_timer_apply(cook_time)
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set target temperature, modifying an active cook or starting one."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return

        if self._oven.shown_mode in NO_TEMP_MODES:
            raise HomeAssistantError(
                f"{self._oven.shown_mode.value}: la temperatura la sceglie il forno."
            )

        if not self._oven.is_active:
            # Like the microwave: only the temperature for the next start
            self._idle_target = float(temp)
            self.async_write_ha_state()
            return

        self._check_remote_control()

        is_active = self._oven.is_active
        mode = (
            self._oven.cook_mode
            if is_active and self._oven.cook_mode not in (None, TourmalineCookMode.STANDBY)
            else self._last_mode
        )
        cook_time = (
            None
            if is_active
            else (
                self._oven.cook_time_remaining_seconds
                if self._oven.cook_time_set_seconds > 0
                else DEFAULT_COOK_TIME_SECONDS
            )
        )

        self._ensure_ok(
            await self._oven.set_cook(
                mode=mode,
                target_temp=float(temp),
                cook_time_seconds=cook_time,
                modify=is_active,
            )
        )
        # The next start uses the temperature last chosen, also while cooking
        self._idle_target = float(temp)
        if not is_active and cook_time and cook_time > 0:
            self._schedule_timer_apply(cook_time)
        self.async_write_ha_state()


# Range offered when the shown program takes no temperature
_MWO_MIN_TEMP = 30.0
_MWO_MAX_TEMP = 225.0


class WhirlpoolMicrowaveClimate(WhirlpoolMicrowaveSettingEntity, ClimateEntity):
    """The microwave as a ClimateEntity, like the oven.

    Presets are the manual programs. While the microwave is idle, preset and
    target temperature are the settings for the next start (shared with the
    program select and the temperature number); while it cooks they show the
    running program and its target, read from the microwave.
    """

    _attr_name = None
    _attr_translation_key = "microwave"
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 5.0

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "climate")
        self._attr_preset_modes = [program.value for program in MicrowaveProgram]

    @property
    def _is_active(self) -> bool:
        if self._adapter.running_program is not None:
            return True
        state = self._microwave.get_cavity_state()
        return state is not None and state.name in ("Cooking", "Paused")

    @property
    def _shown_program(self) -> str:
        if self._is_active and (running := self._adapter.running_program):
            return running
        return self._adapter.settings.program

    @property
    def _shown_spec(self) -> ProgramSpec:
        return PROGRAM_SPECS[MicrowaveProgram(self._shown_program)]

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = (
            ClimateEntityFeature.PRESET_MODE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )
        spec = self._shown_spec
        if spec.temp_range is not None or spec.fixed_temp is not None:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if spec.power_watts:
            features |= ClimateEntityFeature.FAN_MODE
        return features

    # The microwave power is shown as the fan mode, named "Potenza"
    @property
    def fan_modes(self) -> list[str]:
        return [str(watts) for watts in self._shown_spec.power_watts]

    @property
    def fan_mode(self) -> str | None:
        if not self._shown_spec.power_watts:
            return None
        if self._is_active and (watts := self._microwave.get_cook_power_watts()):
            return str(watts)
        return str(self._adapter.settings.power_watts)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Choose the microwave power for the next start."""
        self._check_idle()
        watts = int(fan_mode)
        if watts not in self._adapter.program_spec.power_watts:
            raise HomeAssistantError(
                f"Potenza {watts} W non prevista dal programma scelto."
            )
        self._adapter.settings.power_watts = watts
        self._adapter.settings_changed()

    @property
    def min_temp(self) -> float:
        spec = self._shown_spec
        if spec.temp_range is not None:
            return float(spec.temp_range[0])
        if spec.fixed_temp is not None:
            return float(spec.fixed_temp)
        return _MWO_MIN_TEMP

    @property
    def max_temp(self) -> float:
        spec = self._shown_spec
        if spec.temp_range is not None:
            return float(spec.temp_range[1])
        if spec.fixed_temp is not None:
            return float(spec.fixed_temp)
        return _MWO_MAX_TEMP

    @property
    def native_current_temperature(self) -> float | None:
        """Cavity temperature: the microwave reports it only during a cycle."""
        return self._microwave.get_display_temperature()

    @property
    def native_target_temperature(self) -> float | None:
        if self._is_active and (temp := self._adapter.running_target_temp):
            return temp
        spec = self._shown_spec
        if spec.temp_range is not None:
            return float(self._adapter.settings.target_temp)
        if spec.fixed_temp is not None:
            return float(spec.fixed_temp)
        return None

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT if self._is_active else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        if not self._is_active:
            return HVACAction.OFF
        mwo = self._microwave
        if (fn := getattr(mwo, "get_preheating", None)) is not None and fn():
            return HVACAction.PREHEATING
        state = mwo.get_cavity_state()
        if state is not None and state.name == "Cooking":
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def preset_mode(self) -> str:
        return self._shown_program

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Start the chosen program with the chosen settings, or stop."""
        if hvac_mode == HVACMode.OFF:
            self._ensure_ok(await self._microwave.stop_cook())
        elif hvac_mode == HVACMode.HEAT:
            await self._start_program()
        self.async_write_ha_state()

    def _check_idle(self) -> None:
        if self._is_active:
            raise HomeAssistantError(
                "Il microonde sta cuocendo: ferma la cottura prima di cambiare "
                "programma, temperatura o potenza."
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Choose the program for the next start."""
        self._check_idle()
        self._adapter.select_program(preset_mode)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Choose the temperature for the next start."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        self._check_idle()
        if self._adapter.program_spec.temp_range is None:
            raise HomeAssistantError(
                "Il programma scelto non prevede una temperatura regolabile."
            )
        self._adapter.set_target_temp(float(temp))
        if (hvac_mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(hvac_mode)
