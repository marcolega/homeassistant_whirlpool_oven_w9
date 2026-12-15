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
    CONVECT_ROAST = "Maxi cooking"
    KEEP_WARM = "Mantenere in caldo"
    FORCED_AIR = "Termoventilato"
    STEAM = "Vapore"
    RISING = "Speciale lievitazione"
    RAPID_PREHEAT = "Preriscaldamento veloce"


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
}

SELECTABLE_COOK_MODES: list[str] = [
    TourmalineCookMode.BAKE.value,
    TourmalineCookMode.CONVECT_BAKE.value,
    TourmalineCookMode.BROIL.value,
    TourmalineCookMode.CONVECT_BROIL.value,
    TourmalineCookMode.CONVECT_ROAST.value,
    TourmalineCookMode.KEEP_WARM.value,
    TourmalineCookMode.FORCED_AIR.value,
    TourmalineCookMode.STEAM.value,
    TourmalineCookMode.RISING.value,
    TourmalineCookMode.RAPID_PREHEAT.value,
    TourmalineCookMode.STANDBY.value,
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

    def raw_attributes(self) -> dict[str, str]:
        """Every attribute value the cloud reported, as strings."""
        raw = self._appliance.get_raw_data() or {}
        return {
            key: str(entry.get("value"))
            for key, entry in raw.get("attributes", {}).items()
            if isinstance(entry, dict)
        }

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
            return None
        return round(raw_temp / 10, 1)

    @property
    def cook_mode(self) -> TourmalineCookMode | None:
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
        clamped = max(0, min(100, int(percent)))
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

        attrs: dict[str, str] = {
            self._prefix + POSTFIX_COOK_MODE: COOK_MODE_TO_CODE[mode],
            self._prefix + POSTFIX_TARGET_TEMP: str(round(target_temp * 10)),
        }
        if mode is TourmalineCookMode.STEAM and self.has_cavity_attr(
            POSTFIX_STEAM_LEVEL
        ):
            current_steam = self._get_cavity_int(POSTFIX_STEAM_LEVEL) or 1
            attrs[self._prefix + POSTFIX_STEAM_LEVEL] = str(max(1, current_steam))
        elif mode is TourmalineCookMode.FORCED_AIR and self.has_cavity_attr(
            POSTFIX_STEAM_LEVEL
        ):
            attrs[self._prefix + POSTFIX_STEAM_LEVEL] = "0"

        if modify and (preheat := self.preheat_enabled) is not None:
            attrs[self._prefix + POSTFIX_PREHEAT_ON] = "1" if preheat else "0"

        if cook_time_seconds is not None and cook_time_seconds > 0:
            attrs[self._prefix + POSTFIX_COOK_TIME_SET] = str(int(cook_time_seconds))

        attrs[self._prefix + POSTFIX_SET_OPERATION] = OP_MODIFY if modify else OP_START
        return await self._appliance.send_attributes(attrs)

    async def set_cook_duration(self, seconds: int) -> bool:
        clamped = max(0, int(seconds))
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
