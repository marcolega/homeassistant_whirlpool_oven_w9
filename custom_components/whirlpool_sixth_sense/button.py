"""Button platform for Whirlpool Sixth Sense ovens."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WhirlpoolConfigEntry
from .const import DEFAULT_COOK_TIME_SECONDS, DOMAIN
from .entity import WhirlpoolMicrowaveEntity, WhirlpoolOvenEntity
from .microwave_adapter import MicrowaveAdapter, programs_supported
from .oven_adapter import TourmalineOvenAdapter

TIMER_ADJUSTMENTS: tuple[tuple[int, str, str], ...] = (
    (-30, "timer_sub_30m", "timer_sub_30m"),
    (-15, "timer_sub_15m", "timer_sub_15m"),
    (15, "timer_add_15m", "timer_add_15m"),
    (30, "timer_add_30m", "timer_add_30m"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WhirlpoolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Whirlpool oven buttons."""
    entities: list[ButtonEntity] = []
    for oven in entry.runtime_data.ovens:
        entities.append(WhirlpoolOvenStartButton(oven))
        entities.append(WhirlpoolOvenStopButton(oven))
        for minutes, unique_suffix, translation_key in TIMER_ADJUSTMENTS:
            entities.append(
                WhirlpoolTimerAdjustButton(
                    oven, minutes, unique_suffix, translation_key
                )
            )
    entities.extend(
        WhirlpoolMicrowaveStopButton(microwave)
        for microwave in entry.runtime_data.microwaves
    )
    if programs_supported():
        entities.extend(
            WhirlpoolMicrowaveStartButton(microwave)
            for microwave in entry.runtime_data.microwaves
        )
    async_add_entities(entities)


class WhirlpoolOvenStartButton(WhirlpoolOvenEntity, ButtonEntity):
    """Start the oven with the mode and temperature chosen on its climate.

    Same as turning the climate on; the chosen mode and temperature live
    there.
    """

    _attr_translation_key = "start"
    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "start")

    async def async_press(self) -> None:
        climate_id = er.async_get(self.hass).async_get_entity_id(
            CLIMATE_DOMAIN, DOMAIN, f"{self._oven.said}_Upper_climate"
        )
        if climate_id is None:
            raise HomeAssistantError("Entità climate del forno non trovata.")
        await self.hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: climate_id},
            blocking=True,
            context=self._context,
        )


class WhirlpoolOvenStopButton(WhirlpoolOvenEntity, ButtonEntity):
    """Button to immediately stop cooking."""

    _attr_translation_key = "stop"
    _attr_icon = "mdi:stop-circle-outline"

    def __init__(self, oven: TourmalineOvenAdapter) -> None:
        super().__init__(oven, "stop")

    async def async_press(self) -> None:
        self._ensure_ok(await self._oven.stop_cook())


class WhirlpoolTimerAdjustButton(WhirlpoolOvenEntity, ButtonEntity):
    """Button to add or subtract minutes from the cooking timer."""

    def __init__(
        self,
        oven: TourmalineOvenAdapter,
        minutes: int,
        unique_suffix: str,
        translation_key: str,
    ) -> None:
        super().__init__(oven, unique_suffix)
        self._minutes = minutes
        self._attr_translation_key = translation_key
        self._attr_icon = "mdi:timer-plus" if minutes > 0 else "mdi:timer-minus"

    async def async_press(self) -> None:
        if not self._oven.is_active:
            # Off: change the cook time for the next start, kept in HA
            current = self._oven.next_cook_seconds
            if current is None:
                current = DEFAULT_COOK_TIME_SECONDS
            self._oven.set_next_cook_seconds(current + self._minutes * 60)
            return
        current = self._oven.cook_time_remaining_seconds
        new_seconds = max(0, current + (self._minutes * 60))
        self._ensure_ok(await self._oven.set_cook_duration(new_seconds))


class WhirlpoolMicrowaveStopButton(WhirlpoolMicrowaveEntity, ButtonEntity):
    """Button to immediately stop a microwave cycle."""

    _attr_translation_key = "stop"
    _attr_icon = "mdi:stop-circle-outline"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "stop")

    async def async_press(self) -> None:
        self._ensure_ok(await self._microwave.stop_cook())


class WhirlpoolMicrowaveStartButton(WhirlpoolMicrowaveEntity, ButtonEntity):
    """Start the chosen program with the chosen parameters."""

    _attr_translation_key = "microwave_start"
    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, microwave: MicrowaveAdapter) -> None:
        super().__init__(microwave, "start")

    async def async_press(self) -> None:
        await self._start_program()
