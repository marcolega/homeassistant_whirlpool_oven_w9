"""Thin adapter over whirlpool-sixth-sense Appliance for Tourmaline W9 ovens."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
import logging
from typing import Any

from whirlpool.appliance import Appliance
from whirlpool.appliancesmanager import AppliancesManager
from whirlpool.httpapi.appliance import Appliance as HttpAppliance

LOGGER = logging.getLogger(__name__)

# System-level attributes
ATTR_ONLINE = "Online"
ATTR_CONTROL_LOCK = "Sys_OperationSetControlLock"
ATTR_DISPLAY_BRIGHTNESS = "Sys_DisplaySetBrightnessPercent"
ATTR_REMOTE_CONTROL_ENABLED = "XCat_RemoteSetRemoteControlEnable"

# Cavity attribute postfixes (Upper cavity for single-cavity EU ovens)
CAVITY_PREFIX_UPPER = "OvenUpperCavity"

POSTFIX_STATUS_STATE = "OpStatusState"
POSTFIX_RAW_TEMP = "OpStatusRawTemp"
POSTFIX_DISPLAY_TEMP = "DisplStatusDisplayTemp"
POSTFIX_TARGET_TEMP = "CycleSetTargetTemp"
POSTFIX_COOK_MODE = "CycleSetCommonMode"
POSTFIX_STEAM_LEVEL = "CycleSetSteamLevel"
POSTFIX_STEAM_PERCENT = "CycleSetSteamPercent"
POSTFIX_PREHEAT_ON = "CycleSetPreheatOn"
POSTFIX_BROIL_LEVEL = "CycleSetBroilLevel"
POSTFIX_FOOD = "CycleSetMultiRackFood"
POSTFIX_FROZEN_CUSTOM_FOOD = "CycleSetFrozenCustomFood"
POSTFIX_FROZEN_BAKE_FOOD = "CycleSetFrozenBakeFood"
POSTFIX_SET_OPERATION = "OpSetOperations"
POSTFIX_LIGHT_ON = "DisplaySetLightOn"
POSTFIX_DOOR_OPEN = "OpStatusDoorOpen"
POSTFIX_DOOR_LOCKED = "OpStatusDoorLocked"
POSTFIX_WATER_TANK_LEVEL = "OpStatusWaterTankLevel"
POSTFIX_MEAT_PROBE_PLUGGED = "AlertStatusMeatProbePluggedIn"
POSTFIX_MEAT_PROBE_TEMP = "DisplStatusMeatProbeDisplayTemp"
POSTFIX_COOK_TIME_SET = "TimeSetCookTimeSet"
POSTFIX_COOK_TIME_REMAINING = "TimeStatusCookTimeRemaining"
POSTFIX_COOK_TIME_ELAPSED = "TimeStatusCycleTimeElapsed"
POSTFIX_COOK_TIME_STATE = "OpStatusCookTimeState"

OP_CANCEL = "1"
OP_START = "2"
OP_MODIFY = "4"


class OvenState(StrEnum):
    """Normalized cavity operational state."""

    STANDBY = "standby"
    PREHEATING = "preheating"
    COOKING = "cooking"
    COMPLETE = "complete"
    NOT_PRESENT = "not_present"


_RAW_STATE_MAP: dict[str, OvenState] = {
    "0": OvenState.STANDBY,
    "1": OvenState.PREHEATING,
    "2": OvenState.COOKING,
    "3": OvenState.COMPLETE,
    "4": OvenState.NOT_PRESENT,
}


class TimerState(StrEnum):
    """Normalized cooking timer state."""

    STANDBY = "standby"
    RUNNING = "running"
    COMPLETED = "completed"


_RAW_TIMER_STATE_MAP: dict[str, TimerState] = {
    "0": TimerState.STANDBY,
    "1": TimerState.RUNNING,
    "3": TimerState.COMPLETED,
}


class TourmalineCookMode(StrEnum):
    """Whirlpool W9 Tourmaline cooking modes (Italian preset names preserved)."""

    STANDBY = "none"
    BAKE = "Statico"
    CONVECT_BAKE = "Cottura ventilata"
    BROIL = "Grill"
    CONVECT_BROIL = "Turbo grill"
    CONVECT_ROAST = "Speciale: Maxi cooking"
    KEEP_WARM = "Speciale: Mantenere in caldo"
    FORCED_AIR = "Termoventilato"
    STEAM = "Vapore"
    RISING = "Speciale: Lievitazione"
    RAPID_PREHEAT = "Preriscaldamento veloce"
    CONVENIENCE_FOOD = "Speciale: Piatti pronti"
    ECO_FORCED_AIR = "Speciale: Eco termoventilato"
    DEFROST = "Speciale: Scongelamento"
    # Special functions: started with a food code instead of a mode
    PIZZA = "Cook 4: Pizza"
    TARTS = "Cook 4: Crostate"
    BISCUITS = "Cook 4: Biscotti secchi"
    COOK_4_MENU = "Cook 4: Cook 4 menu"
    # Frozen food ("Cottura surgelati" in the official app)
    FROZEN_CUSTOM = "Surgelati: Personalizza"
    FROZEN_FRIES = "Surgelati: Patate fritte"
    FROZEN_BREAD = "Surgelati: Pane"
    FROZEN_STRUDEL = "Surgelati: Strudel"
    FROZEN_LASAGNA = "Surgelati: Lasagne"
    FROZEN_PIZZA = "Surgelati: Pizza"


COOK_MODE_TO_CODE: dict[TourmalineCookMode, str] = {
    TourmalineCookMode.STANDBY: "0",
    TourmalineCookMode.RAPID_PREHEAT: "1",
    TourmalineCookMode.BAKE: "2",
    TourmalineCookMode.CONVECT_BAKE: "6",
    TourmalineCookMode.BROIL: "8",
    TourmalineCookMode.CONVECT_BROIL: "9",
    TourmalineCookMode.FORCED_AIR: "14",
    TourmalineCookMode.STEAM: "14",
    TourmalineCookMode.CONVECT_ROAST: "16",
    TourmalineCookMode.RISING: "23",
    TourmalineCookMode.KEEP_WARM: "24",
    TourmalineCookMode.CONVENIENCE_FOOD: "20",
    TourmalineCookMode.ECO_FORCED_AIR: "25",
    TourmalineCookMode.DEFROST: "26",
}

_CODE_TO_COOK_MODE: dict[str, TourmalineCookMode] = {
    "0": TourmalineCookMode.STANDBY,
    "1": TourmalineCookMode.RAPID_PREHEAT,
    "2": TourmalineCookMode.BAKE,
    "3": TourmalineCookMode.FORCED_AIR,
    "6": TourmalineCookMode.CONVECT_BAKE,
    "8": TourmalineCookMode.BROIL,
    "9": TourmalineCookMode.CONVECT_BROIL,
    "14": TourmalineCookMode.FORCED_AIR,
    "16": TourmalineCookMode.CONVECT_ROAST,
    "19": TourmalineCookMode.RISING,
    "23": TourmalineCookMode.RISING,
    "24": TourmalineCookMode.KEEP_WARM,
    "20": TourmalineCookMode.CONVENIENCE_FOOD,
    "25": TourmalineCookMode.ECO_FORCED_AIR,
    "26": TourmalineCookMode.DEFROST,
}

# Special functions: food code and the temperature the official app proposes
# (food attribute, code, temperature)
FOOD_MODES: dict[TourmalineCookMode, tuple[str, str, float]] = {
    TourmalineCookMode.COOK_4_MENU: (POSTFIX_FOOD, "1", 190.0),
    TourmalineCookMode.BISCUITS: (POSTFIX_FOOD, "2", 135.0),
    TourmalineCookMode.TARTS: (POSTFIX_FOOD, "4", 160.0),
    TourmalineCookMode.PIZZA: (POSTFIX_FOOD, "5", 220.0),
    TourmalineCookMode.FROZEN_CUSTOM: (POSTFIX_FROZEN_CUSTOM_FOOD, "1", 200.0),
    TourmalineCookMode.FROZEN_FRIES: (POSTFIX_FROZEN_CUSTOM_FOOD, "2", 230.0),
    TourmalineCookMode.FROZEN_BREAD: (POSTFIX_FROZEN_CUSTOM_FOOD, "3", 180.0),
    TourmalineCookMode.FROZEN_STRUDEL: (POSTFIX_FROZEN_CUSTOM_FOOD, "5", 200.0),
    TourmalineCookMode.FROZEN_LASAGNA: (POSTFIX_FROZEN_BAKE_FOOD, "4", 230.0),
    TourmalineCookMode.FROZEN_PIZZA: (POSTFIX_FROZEN_BAKE_FOOD, "5", 250.0),
}
_FOOD_CODE_TO_MODE: dict[tuple[str, str], TourmalineCookMode] = {
    (postfix, code): mode for mode, (postfix, code, _temp) in FOOD_MODES.items()
}
_FOOD_POSTFIXES: tuple[str, ...] = tuple(
    dict.fromkeys(postfix for postfix, _code, _temp in FOOD_MODES.values())
)

# Modes the official app starts without a temperature: the oven picks it
NO_TEMP_MODES: frozenset[TourmalineCookMode] = frozenset(
    {
        TourmalineCookMode.CONVENIENCE_FOOD,
        TourmalineCookMode.DEFROST,
        TourmalineCookMode.BISCUITS,
    }
)

# Temperature to show when choosing a special mode (what the app/oven uses)
SPECIAL_DEFAULT_TEMPS: dict[TourmalineCookMode, float] = {
    **{mode: temp for mode, (_postfix, _code, temp) in FOOD_MODES.items()},
    TourmalineCookMode.CONVENIENCE_FOOD: 170.0,
}

# Modes for which the official app offers preheating
PREHEAT_MODES: frozenset[TourmalineCookMode] = frozenset(
    {
        TourmalineCookMode.BAKE,
        TourmalineCookMode.CONVECT_BAKE,
        TourmalineCookMode.FORCED_AIR,
        # The Cook 4 functions; the official app offers no preheat for frozen food
        TourmalineCookMode.COOK_4_MENU,
        TourmalineCookMode.BISCUITS,
        TourmalineCookMode.TARTS,
        TourmalineCookMode.PIZZA,
    }
)

# Grill modes and their levels (the oven display shows low/medium/high)
BROIL_MODES: frozenset[TourmalineCookMode] = frozenset(
    {TourmalineCookMode.BROIL, TourmalineCookMode.CONVECT_BROIL}
)
BROIL_LEVELS: dict[str, str] = {"low": "1", "medium": "3", "high": "5"}
DEFAULT_BROIL_LEVEL = "high"

# Grouped like the official app menus (Speciale, Cook 4, Cottura surgelati)
SELECTABLE_COOK_MODES: list[str] = [
    TourmalineCookMode.BAKE.value,
    TourmalineCookMode.CONVECT_BAKE.value,
    TourmalineCookMode.FORCED_AIR.value,
    TourmalineCookMode.BROIL.value,
    TourmalineCookMode.CONVECT_BROIL.value,
    TourmalineCookMode.RAPID_PREHEAT.value,
    TourmalineCookMode.STEAM.value,
    TourmalineCookMode.CONVENIENCE_FOOD.value,
    TourmalineCookMode.DEFROST.value,
    TourmalineCookMode.RISING.value,
    TourmalineCookMode.ECO_FORCED_AIR.value,
    TourmalineCookMode.CONVECT_ROAST.value,
    TourmalineCookMode.KEEP_WARM.value,
    TourmalineCookMode.TARTS.value,
    TourmalineCookMode.PIZZA.value,
    TourmalineCookMode.COOK_4_MENU.value,
    TourmalineCookMode.BISCUITS.value,
    TourmalineCookMode.FROZEN_CUSTOM.value,
    TourmalineCookMode.FROZEN_FRIES.value,
    TourmalineCookMode.FROZEN_BREAD.value,
    TourmalineCookMode.FROZEN_STRUDEL.value,
    TourmalineCookMode.FROZEN_LASAGNA.value,
    TourmalineCookMode.FROZEN_PIZZA.value,
]


def discover_ovens(manager: AppliancesManager) -> list[TourmalineOvenAdapter]:
    """Return adapters for all recognized ovens and unsupported cooking models.

    whirlpool-sixth-sense==2.2.0 loads models like
    ddm_cooking_bio_self_clean_steam_tourmaline_v1 into unsupported_appliances
    while still connecting them to the WebSocket + 5-min keepalive. Checking
    both lists ensures seamless compatibility today and across future bumps.
    """
    # Microwaves the library recognizes get their own entities
    seen: set[str] = {appliance.said for appliance in manager.microwaves}
    adapters: list[TourmalineOvenAdapter] = []

    candidates: list[Appliance] = [
        *manager.ovens,
        *manager.unsupported_appliances,
    ]
    for appliance in candidates:
        if appliance.said in seen:
            continue
        if not isinstance(appliance, HttpAppliance):
            continue

        info = appliance.appliance_info
        data_model = str(info.raw_info.get("DATA_MODEL_KEY", "")).lower()
        category = (info.category or "").lower()
        is_oven = (
            appliance in manager.ovens
            or (
                ("cooking" in data_model or category == "cooking")
                and "_mwo_" not in data_model
            )
        )
        if not is_oven:
            continue

        seen.add(appliance.said)
        adapters.append(TourmalineOvenAdapter(appliance))

    return adapters


class TourmalineOvenAdapter:
    """Clean attribute/command wrapper around a whirlpool-sixth-sense HttpAppliance."""

    def __init__(
        self,
        appliance: HttpAppliance,
        cavity_prefix: str = CAVITY_PREFIX_UPPER,
    ) -> None:
        self._appliance = appliance
        self._prefix = f"{cavity_prefix}_"
        # Cook time for the next start, kept in Home Assistant while the oven
        # is off: the oven ignores a cook time sent while idle
        self._next_cook_seconds: int | None = None
        self._next_cook_listeners: list[Callable[[], None]] = []
        # Choices for the next start, kept in Home Assistant like the cook time
        self._selected_mode: TourmalineCookMode = TourmalineCookMode.BAKE
        self._preheat = False
        self._broil_level = DEFAULT_BROIL_LEVEL
        # Last mode and target the running cook got: the cloud echoes a
        # modify with 0 for every attribute it did not carry
        self._running_mode: TourmalineCookMode | None = None
        self._running_target: float | None = None

    @property
    def next_cook_seconds(self) -> int | None:
        return self._next_cook_seconds

    def set_next_cook_seconds(self, seconds: int) -> None:
        self._next_cook_seconds = max(0, int(seconds))
        self._notify_next_cook()

    def _notify_next_cook(self) -> None:
        for listener in list(self._next_cook_listeners):
            listener()

    @property
    def selected_mode(self) -> TourmalineCookMode:
        """Mode chosen on the climate for the next start."""
        return self._selected_mode

    def set_selected_mode(self, mode: TourmalineCookMode) -> None:
        if mode is not self._selected_mode:
            self._selected_mode = mode
            self._notify_next_cook()

    @property
    def shown_mode(self) -> TourmalineCookMode:
        """The running mode, or the one chosen for the next start."""
        if self.is_active:
            mode = self.cook_mode or self._running_mode
            if mode is not None and mode is not TourmalineCookMode.STANDBY:
                return mode
        return self._selected_mode

    @property
    def preheat(self) -> bool:
        """Preheat chosen for the next start."""
        return self._preheat

    def set_preheat(self, on: bool) -> None:
        self._preheat = bool(on)
        self._notify_next_cook()

    @property
    def broil_level(self) -> str:
        """Grill level: chosen for the next start, or the running one."""
        if self.is_active and self.shown_mode in BROIL_MODES:
            raw = self._get_cavity_attr(POSTFIX_BROIL_LEVEL)
            for name, code in BROIL_LEVELS.items():
                if code == raw:
                    return name
        return self._broil_level

    def choose_broil_level(self, level: str) -> None:
        """Grill level for the next start; sends nothing."""
        if level not in BROIL_LEVELS:
            raise ValueError(level)
        self._broil_level = level
        self._notify_next_cook()

    async def set_broil_level(self, level: str) -> bool:
        """Choose the grill level; a running grill changes at once."""
        self.choose_broil_level(level)
        mode = self.shown_mode
        if self.is_active and mode in BROIL_MODES and (
            target := self.target_temperature
        ):
            return await self.set_cook(mode=mode, target_temp=target, modify=True)
        return True

    def add_next_cook_listener(self, listener: Callable[[], None]) -> None:
        self._next_cook_listeners.append(listener)

    def remove_next_cook_listener(self, listener: Callable[[], None]) -> None:
        if listener in self._next_cook_listeners:
            self._next_cook_listeners.remove(listener)

    @property
    def appliance(self) -> HttpAppliance:
        return self._appliance

    @property
    def said(self) -> str:
        return self._appliance.said

    @property
    def name(self) -> str:
        return self._appliance.name or "Forno"

    @property
    def model_number(self) -> str | None:
        return self._appliance.appliance_info.model_number or None

    @property
    def serial_number(self) -> str | None:
        return self._appliance.appliance_info.serial_number or None

    @property
    def data_model(self) -> str:
        raw = self._appliance.appliance_info.raw_info
        return str(raw.get("DATA_MODEL_KEY") or self.model_number or "Sixth Sense Oven")

    @property
    def last_command_reply(self) -> dict[str, Any] | None:
        """The cloud's reply to the last command, when the library keeps it."""
        return getattr(self._appliance, "last_command_reply", None)

    def register_callback(self, callback: Callable[[], None]) -> None:
        self._appliance.register_attr_callback(callback)

    def unregister_callback(self, callback: Callable[[], None]) -> None:
        self._appliance.unregister_attr_callback(callback)

    def _get_attr(self, key: str) -> str | None:
        raw = self._appliance.get_raw_data()
        if not raw:
            return None
        entry = raw.get("attributes", {}).get(key)
        if not isinstance(entry, dict):
            return None
        val = entry.get("value")
        return None if val is None else str(val)

    def _get_cavity_attr(self, postfix: str) -> str | None:
        return self._get_attr(self._prefix + postfix)

    def _get_int(self, key: str) -> int | None:
        val = self._get_attr(key)
        if val is None:
            return None
        try:
            return int(val)
        except ValueError:
            return None

    def _get_cavity_int(self, postfix: str) -> int | None:
        return self._get_int(self._prefix + postfix)

    def _get_cavity_bool(self, postfix: str) -> bool | None:
        val = self._get_cavity_attr(postfix)
        return None if val is None else val == "1"

    def has_cavity_attr(self, postfix: str) -> bool:
        raw = self._appliance.get_raw_data()
        if not raw:
            return False
        return (self._prefix + postfix) in raw.get("attributes", {})

    @property
    def online(self) -> bool:
        val = self._appliance.get_online()
        if val is not None:
            return val
        return self._appliance.get_raw_data() is not None

    @property
    def cavity_state(self) -> OvenState | None:
        raw = self._get_cavity_attr(POSTFIX_STATUS_STATE)
        if raw is None:
            return None
        return _RAW_STATE_MAP.get(raw)

    @property
    def is_active(self) -> bool:
        return self.cavity_state in (OvenState.PREHEATING, OvenState.COOKING)

    @property
    def current_temperature(self) -> float | None:
        raw_temp = self._get_cavity_int(POSTFIX_RAW_TEMP)
        if raw_temp is not None and raw_temp > 0:
            return round(raw_temp / 10, 1)
        display_temp = self._get_cavity_int(POSTFIX_DISPLAY_TEMP)
        if display_temp is not None and display_temp > 0:
            return round(display_temp / 10, 1)
        return None

    @property
    def target_temperature(self) -> float | None:
        raw_temp = self._get_cavity_int(POSTFIX_TARGET_TEMP)
        if raw_temp is None or raw_temp <= 0:
            # A modify echo reports 0: keep the target the cook really has
            return self._running_target if self.is_active else None
        self._running_target = round(raw_temp / 10, 1)
        return self._running_target

    @property
    def cook_mode(self) -> TourmalineCookMode | None:
        for postfix in _FOOD_POSTFIXES:
            food = self._get_cavity_attr(postfix)
            if food and food != "0" and (
                food_mode := _FOOD_CODE_TO_MODE.get((postfix, food))
            ) is not None:
                return food_mode
        code = self._get_cavity_attr(POSTFIX_COOK_MODE)
        if code is None:
            return None
        if code == "14":
            steam_level = self._get_cavity_int(POSTFIX_STEAM_LEVEL) or 0
            steam_pct = self._get_cavity_int(POSTFIX_STEAM_PERCENT) or 0
            if steam_level > 0 or steam_pct > 0:
                return TourmalineCookMode.STEAM
            return TourmalineCookMode.FORCED_AIR
        return _CODE_TO_COOK_MODE.get(code)

    @property
    def cook_time_remaining_seconds(self) -> int:
        remaining = self._get_cavity_int(POSTFIX_COOK_TIME_REMAINING)
        if remaining is not None and remaining > 0:
            return remaining
        if not self.is_active:
            set_time = self._get_cavity_int(POSTFIX_COOK_TIME_SET)
            if set_time is not None and set_time > 0:
                return set_time
        return 0

    @property
    def cook_time_set_seconds(self) -> int:
        return self._get_cavity_int(POSTFIX_COOK_TIME_SET) or 0

    @property
    def cook_time_elapsed_seconds(self) -> int:
        return self._get_cavity_int(POSTFIX_COOK_TIME_ELAPSED) or 0

    @property
    def timer_state(self) -> TimerState:
        raw = self._get_cavity_attr(POSTFIX_COOK_TIME_STATE)
        if raw is None:
            return TimerState.STANDBY
        return _RAW_TIMER_STATE_MAP.get(raw, TimerState.STANDBY)

    @property
    def light_on(self) -> bool | None:
        return self._get_cavity_bool(POSTFIX_LIGHT_ON)

    @property
    def control_locked(self) -> bool | None:
        val = self._get_attr(ATTR_CONTROL_LOCK)
        return None if val is None else val == "1"

    @property
    def door_open(self) -> bool | None:
        return self._get_cavity_bool(POSTFIX_DOOR_OPEN)

    @property
    def door_locked(self) -> bool | None:
        return self._get_cavity_bool(POSTFIX_DOOR_LOCKED)

    @property
    def water_tank_level(self) -> int | None:
        return self._get_cavity_int(POSTFIX_WATER_TANK_LEVEL)

    @property
    def meat_probe_plugged(self) -> bool | None:
        return self._get_cavity_bool(POSTFIX_MEAT_PROBE_PLUGGED)

    @property
    def meat_probe_temp(self) -> float | None:
        raw_temp = self._get_cavity_int(POSTFIX_MEAT_PROBE_TEMP)
        if raw_temp is None or raw_temp <= 0:
            return None
        return round(raw_temp / 10, 1)

    @property
    def display_brightness(self) -> int | None:
        return self._get_int(ATTR_DISPLAY_BRIGHTNESS)

    @property
    def remote_control_enabled(self) -> bool | None:
        val = self._get_attr(ATTR_REMOTE_CONTROL_ENABLED)
        return None if val is None else val == "1"

    @property
    def preheat_enabled(self) -> bool | None:
        return self._get_cavity_bool(POSTFIX_PREHEAT_ON)

    async def set_light(self, on: bool) -> bool:
        return await self._appliance.send_attributes(
            {self._prefix + POSTFIX_LIGHT_ON: "1" if on else "0"}
        )

    async def set_control_locked(self, locked: bool) -> bool:
        return await self._appliance.send_attributes(
            {ATTR_CONTROL_LOCK: "1" if locked else "0"}
        )

    async def set_display_brightness(self, percent: int) -> bool:
        # The appliance refuses 0%: the lowest brightness it takes is 10%.
        clamped = max(10, min(100, int(percent)))
        return await self._appliance.send_attributes(
            {ATTR_DISPLAY_BRIGHTNESS: str(clamped)}
        )

    async def set_cook(
        self,
        mode: TourmalineCookMode,
        target_temp: float,
        cook_time_seconds: int | None = None,
        modify: bool = False,
    ) -> bool:
        if mode is TourmalineCookMode.STANDBY:
            return await self.stop_cook()

        if modify and cook_time_seconds is None:
            # Without the cook time a modify removes the timer (the oven then
            # counts 12 hours): carry the time left
            cook_time_seconds = self.cook_time_remaining_seconds or None

        if mode in FOOD_MODES:
            # The official app starts these with the food code, no mode
            food_postfix, food_code, _default = FOOD_MODES[mode]
            attrs: dict[str, str] = {
                self._prefix + food_postfix: food_code,
                self._prefix + POSTFIX_TARGET_TEMP: str(round(target_temp * 10)),
            }
        else:
            attrs = {
                self._prefix + POSTFIX_COOK_MODE: COOK_MODE_TO_CODE[mode],
                self._prefix + POSTFIX_TARGET_TEMP: str(round(target_temp * 10)),
            }
        if mode in NO_TEMP_MODES:
            # Like the official app: the oven picks the temperature
            attrs.pop(self._prefix + POSTFIX_TARGET_TEMP)
        if mode in BROIL_MODES:
            attrs[self._prefix + POSTFIX_BROIL_LEVEL] = BROIL_LEVELS[
                self._broil_level
            ]
        if mode is TourmalineCookMode.STEAM and self.has_cavity_attr(
            POSTFIX_STEAM_LEVEL
        ):
            current_steam = self._get_cavity_int(POSTFIX_STEAM_LEVEL) or 1
            attrs[self._prefix + POSTFIX_STEAM_LEVEL] = str(max(1, current_steam))
        elif mode is TourmalineCookMode.FORCED_AIR and self.has_cavity_attr(
            POSTFIX_STEAM_LEVEL
        ):
            attrs[self._prefix + POSTFIX_STEAM_LEVEL] = "0"

        if modify:
            if (preheat := self.preheat_enabled) is not None:
                attrs[self._prefix + POSTFIX_PREHEAT_ON] = "1" if preheat else "0"
        elif mode in PREHEAT_MODES:
            attrs[self._prefix + POSTFIX_PREHEAT_ON] = "1" if self._preheat else "0"

        if cook_time_seconds is not None and cook_time_seconds > 0:
            attrs[self._prefix + POSTFIX_COOK_TIME_SET] = str(int(cook_time_seconds))

        attrs[self._prefix + POSTFIX_SET_OPERATION] = OP_MODIFY if modify else OP_START
        self._running_mode = mode
        self._running_target = target_temp
        return await self._appliance.send_attributes(attrs)

    async def set_cook_duration(self, seconds: int) -> bool:
        clamped = max(0, int(seconds))
        if self.is_active and clamped > 0:
            # A modify carrying only the time makes the oven report target 0:
            # send it with the running mode and temperature
            mode = self.cook_mode or self._running_mode
            target = self.target_temperature
            if mode is not None and mode is not TourmalineCookMode.STANDBY and target:
                return await self.set_cook(
                    mode=mode,
                    target_temp=target,
                    cook_time_seconds=clamped,
                    modify=True,
                )
        attrs: dict[str, str] = {
            self._prefix + POSTFIX_COOK_TIME_SET: str(clamped),
        }
        if self.is_active:
            attrs[self._prefix + POSTFIX_SET_OPERATION] = OP_MODIFY
        return await self._appliance.send_attributes(attrs)

    async def stop_cook(self) -> bool:
        return await self._appliance.send_attributes(
            {self._prefix + POSTFIX_SET_OPERATION: OP_CANCEL}
        )

    def get_diagnostics(self) -> dict[str, Any]:
        raw = self._appliance.get_raw_data() or {}
        return {
            "data_model": self.data_model,
            "model_number": self.model_number,
            "online": self.online,
            "attributes": raw.get("attributes", {}),
        }
