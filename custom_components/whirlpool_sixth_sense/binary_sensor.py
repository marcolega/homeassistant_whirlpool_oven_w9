"""Binary sensor platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from whirlpool.microwave import MicrowaveDoorStatus

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WhirlpoolConfigEntry
from .entity import WhirlpoolMicrowaveEntity, WhirlpoolOvenEntity
from .microwave_adapter import MicrowaveAdapter
from .oven_adapter import TourmalineOvenAdapter


@dataclass(frozen=True, kw_only=True)
class WhirlpoolBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Whirlpool oven binary sensor."""

    value_fn: Callable[[TourmalineOvenAdapter], bool | None]


OVEN_BINARY_SENSORS: tuple[WhirlpoolBinarySensorDescription, ...] = (
    WhirlpoolBinarySensorDescription(
        key="porta",
        translation_key="door",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda oven: oven.door_open,
    ),
    WhirlpoolBinarySensorDescription(
        key="porta_bloccata",
        translation_key="door_locked",
        device_class=BinarySensorDeviceClass.LOCK,
        # BinarySensorDeviceClass.LOCK: True = unlocked, False = locked
        value_fn=lambda oven: None
        if oven.door_locked is None
        else not oven.door_locked,
    ),
    WhirlpoolBinarySensorDescription(
        key="controllo_remoto",
        translation_key="remote_control",
        icon="mdi:remote",
        value_fn=lambda oven: oven.remote_control_enabled,
    ),
    WhirlpoolBinarySensorDescription(
        key="sonda_carne",
        translation_key="meat_probe",
        device_class=BinarySensorDeviceClass.PLUG,
        entity_registry_enabled_default=False,
        value_fn=lambda oven: oven.meat_probe_plugged,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven and microwave binary sensors."""
    entities: list[BinarySensorEntity] = [
        WhirlpoolOvenBinarySensor(oven, description)
        for oven in entry.runtime_data.ovens
        for description in OVEN_BINARY_SENSORS
    ]
    for microwave in entry.runtime_data.microwaves:
        entities.append(WhirlpoolMicrowaveDoorSensor(microwave))
        entities.append(WhirlpoolMicrowaveRemoteControlSensor(microwave))
    async_add_entities(entities)


class WhirlpoolOvenBinarySensor(WhirlpoolOvenEntity, BinarySensorEntity):
    """Binary sensor for a Whirlpool oven."""

    entity_description: WhirlpoolBinarySensorDescription

    def __init__(
        self,
        oven: TourmalineOvenAdapter,
        description: WhirlpoolBinarySensorDescription,
    ) -> None:
        super().__init__(oven, f"binary_{description.key}")
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self._oven)


class WhirlpoolMicrowaveDoorSensor(WhirlpoolMicrowaveEntity, BinarySensorEntity):
    """Door sensor for a Whirlpool microwave."""

    _attr_translation_key = "door"
    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "binary_porta")

    @property
    def is_on(self) -> bool | None:
        door = self._microwave.get_door_status()
        if door is None:
            return None
        return door is MicrowaveDoorStatus.Open


class WhirlpoolMicrowaveRemoteControlSensor(
    WhirlpoolMicrowaveEntity, BinarySensorEntity
):
    """Remote Control switched on from the microwave's panel."""

    _attr_translation_key = "remote_control"
    _attr_icon = "mdi:remote"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "binary_controllo_remoto")

    @property
    def is_on(self) -> bool | None:
        return self._adapter.remote_control_enabled
