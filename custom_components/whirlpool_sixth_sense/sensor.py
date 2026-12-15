"""Sensor platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import math

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util
from whirlpool.microwave import MicrowaveCavityState

from . import WhirlpoolConfigEntry
from .entity import WhirlpoolMicrowaveEntity, WhirlpoolOvenEntity
from .microwave_adapter import HttpMicrowave, MicrowaveAdapter
from .oven_adapter import OvenState, TimerState, TourmalineOvenAdapter


def _format_hms(seconds: int) -> str:
    if seconds <= 0:
        return "00:00:00"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours:02d}:{mins:02d}:{secs:02d}"


def _remaining_minutes(oven: TourmalineOvenAdapter) -> int:
    seconds = oven.cook_time_remaining_seconds
    if seconds <= 0:
        return 0
    return math.ceil(seconds / 60)


@dataclass(frozen=True, kw_only=True)
class WhirlpoolSensorDescription(SensorEntityDescription):
    """Describes a Whirlpool oven sensor entity."""

    value_fn: Callable[[TourmalineOvenAdapter], StateType]


OVEN_SENSORS: tuple[WhirlpoolSensorDescription, ...] = (
    WhirlpoolSensorDescription(
        key="stato",
        translation_key="oven_state",
        device_class=SensorDeviceClass.ENUM,
        options=[
            OvenState.STANDBY.value,
            OvenState.PREHEATING.value,
            OvenState.COOKING.value,
            OvenState.COMPLETE.value,
        ],
        icon="mdi:stove",
        value_fn=lambda oven: oven.cavity_state.value
        if oven.cavity_state and oven.cavity_state is not OvenState.NOT_PRESENT
        else None,
    ),
    WhirlpoolSensorDescription(
        key="temperatura",
        translation_key="current_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda oven: oven.current_temperature,
    ),
    WhirlpoolSensorDescription(
        key="minuti_rimanenti",
        translation_key="remaining_minutes",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        icon="mdi:timer-sand",
        value_fn=_remaining_minutes,
    ),
    WhirlpoolSensorDescription(
        key="timer_display",
        translation_key="timer_display",
        icon="mdi:timer-outline",
        value_fn=lambda oven: _format_hms(oven.cook_time_remaining_seconds),
    ),
    WhirlpoolSensorDescription(
        key="stato_timer",
        translation_key="timer_state",
        device_class=SensorDeviceClass.ENUM,
        options=[s.value for s in TimerState],
        icon="mdi:progress-check",
        value_fn=lambda oven: oven.timer_state.value,
    ),
    WhirlpoolSensorDescription(
        key="livello_acqua",
        translation_key="water_tank_level",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:water",
        value_fn=lambda oven: oven.water_tank_level,
    ),
)


@dataclass(frozen=True, kw_only=True)
class WhirlpoolMicrowaveSensorDescription(SensorEntityDescription):
    """Describes a Whirlpool microwave sensor entity."""

    value_fn: Callable[[HttpMicrowave], StateType]


MICROWAVE_STATES = [
    "idle",
    "preheating",
    "preheat_reached",
    "delayed_start",
    "cooking",
    "paused",
    "completed",
    "turningOff",
]


def _microwave_state(mwo: HttpMicrowave) -> str | None:
    # The library folds these into its cavity state (preheating counts as
    # cooking, preheat reached as paused); tell them apart when it can
    for getter, state in (
        ("get_preheating", "preheating"),
        ("get_preheat_reached", "preheat_reached"),
        ("get_delayed_start", "delayed_start"),
    ):
        if (fn := getattr(mwo, getter, None)) is not None and fn():
            return state
    cavity = mwo.get_cavity_state()
    return cavity.value if cavity is not None else None
MICROWAVE_TIMER_STATES = ["idle", "running", "paused", "completed"]

MICROWAVE_SENSORS: tuple[WhirlpoolMicrowaveSensorDescription, ...] = (
    WhirlpoolMicrowaveSensorDescription(
        key="stato",
        translation_key="microwave_state",
        device_class=SensorDeviceClass.ENUM,
        options=MICROWAVE_STATES,
        icon="mdi:microwave",
        value_fn=_microwave_state,
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_temperature",
        translation_key="current_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda mwo: mwo.get_display_temperature(),
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_delay_remaining",
        translation_key="delay_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:clock-start",
        value_fn=lambda mwo: fn()
        if (fn := getattr(mwo, "get_delay_time_remaining", None)) is not None
        else None,
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_timer_state",
        translation_key="microwave_timer_state",
        device_class=SensorDeviceClass.ENUM,
        options=MICROWAVE_TIMER_STATES,
        icon="mdi:progress-check",
        value_fn=lambda mwo: mwo.get_cook_timer_state(),
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_remaining",
        translation_key="remaining_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:timer-sand",
        value_fn=lambda mwo: mwo.get_cook_time_remaining(),
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_power",
        translation_key="cook_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        icon="mdi:flash",
        value_fn=lambda mwo: mwo.get_cook_power_watts(),
    ),
    WhirlpoolMicrowaveSensorDescription(
        key="mwo_cycles",
        translation_key="cycle_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:counter",
        value_fn=lambda mwo: mwo.get_cycle_count(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven sensors."""
    entities: list[SensorEntity] = []
    for oven in entry.runtime_data.ovens:
        for description in OVEN_SENSORS:
            entities.append(WhirlpoolOvenSensor(oven, description))
        entities.append(WhirlpoolOvenEndTimeSensor(oven))
    for microwave in entry.runtime_data.microwaves:
        entities.extend(
            WhirlpoolMicrowaveSensor(microwave, description)
            for description in MICROWAVE_SENSORS
        )
        entities.append(WhirlpoolMicrowaveEndTimeSensor(microwave))
    async_add_entities(entities)


class WhirlpoolOvenSensor(WhirlpoolOvenEntity, SensorEntity):
    """Generic sensor entity for Whirlpool ovens."""

    entity_description: WhirlpoolSensorDescription

    def __init__(
        self,
        oven: TourmalineOvenAdapter,
        description: WhirlpoolSensorDescription,
    ) -> None:
        super().__init__(oven, f"sensor_{description.key}")
        self.entity_description = description

    @property
    def native_value(self) -> StateType:
        return self.entity_description.value_fn(self._oven)


class WhirlpoolMicrowaveSensor(WhirlpoolMicrowaveEntity, SensorEntity):
    """Generic sensor entity for Whirlpool microwaves."""

    entity_description: WhirlpoolMicrowaveSensorDescription

    def __init__(
        self,
        microwave: MicrowaveAdapter,
        description: WhirlpoolMicrowaveSensorDescription,
    ) -> None:
        super().__init__(microwave, f"sensor_{description.key}")
        self.entity_description = description

    @property
    def native_value(self) -> StateType:
        return self.entity_description.value_fn(self._microwave)


class WhirlpoolOvenEndTimeSensor(WhirlpoolOvenEntity, SensorEntity):
    """Timestamp sensor for estimated cooking completion time."""

    _attr_translation_key = "cook_end_time"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "sensor_fine_cottura")
        self._cached_end: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        remaining = self._oven.cook_time_remaining_seconds
        if not self._oven.is_active or remaining <= 0:
            self._cached_end = None
            return None

        now = dt_util.utcnow()
        estimated = now + timedelta(seconds=remaining)
        # Hysteresis: avoid jittering the timestamp on minor drift
        if self._cached_end is None or abs(estimated - self._cached_end) > timedelta(
            seconds=60
        ):
            self._cached_end = estimated
        return self._cached_end


class WhirlpoolMicrowaveEndTimeSensor(WhirlpoolMicrowaveEntity, SensorEntity):
    """Estimated end of the running microwave cycle, like the oven's."""

    _attr_translation_key = "cook_end_time"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "sensor_fine_cottura")
        self._cached_end: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        mwo = self._microwave
        remaining = mwo.get_cook_time_remaining()
        if (
            mwo.get_cavity_state() is not MicrowaveCavityState.Cooking
            or not remaining
            or remaining <= 0
        ):
            self._cached_end = None
            return None

        estimated = dt_util.utcnow() + timedelta(seconds=remaining)
        # Microwave cycles are short: tolerate less drift than the oven
        if self._cached_end is None or abs(estimated - self._cached_end) > timedelta(
            seconds=15
        ):
            self._cached_end = estimated
        return self._cached_end
