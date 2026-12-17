"""Microwave support for Whirlpool Sixth Sense built-in microwaves."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from whirlpool.appliancesmanager import AppliancesManager

ATTR_DISPLAY_BRIGHTNESS = "Sys_DisplaySetBrightnessPercent"
ATTR_REMOTE_CONTROL_ENABLED = "XCat_RemoteSetRemoteControlEnable"
ATTR_CYCLE_TARGET_TEMP = "Mwo_CycleSetTargetTemp"
# 1 after a power cycle (and at times on its own) until the door is opened
# and closed; meanwhile the microwave refuses microwave cooking and its
# display says "Apri e chiudi la porta prima di iniziare".
ATTR_LIMITED_CYCLE = "Mwo_CycleStatusLimitedCycle"

try:
    from whirlpool.httpapi.microwave import Microwave as HttpMicrowave
except ImportError:  # whirlpool-sixth-sense without the HTTP microwave
    HttpMicrowave = None  # type: ignore[assignment,misc]

try:
    from whirlpool.httpapi.microwave import (
        PROGRAM_SPECS,
        MicrowaveProgram,
        ProgramSpec,
    )
except ImportError:  # whirlpool-sixth-sense without microwave programs
    PROGRAM_SPECS = None  # type: ignore[assignment]
    MicrowaveProgram = None  # type: ignore[assignment,misc]
    ProgramSpec = None  # type: ignore[assignment,misc]


def programs_supported() -> bool:
    """Whether the installed library can start microwave programs."""
    return PROGRAM_SPECS is not None


@dataclass
class MicrowaveCookSettings:
    """Program and parameters chosen in Home Assistant for the next start.

    They live only in Home Assistant until the start button sends them.
    """

    program: str = "microwave"
    power_watts: int = 1000
    target_temp: int = 160
    duration_seconds: int = 60
    delay_minutes: int = 0
    preheat: bool = False


def discover_microwaves(manager: AppliancesManager) -> list[MicrowaveAdapter]:
    """Return adapters for the HTTP microwaves on the account."""
    if HttpMicrowave is None:
        return []
    return [
        MicrowaveAdapter(appliance)
        for appliance in manager.microwaves
        if isinstance(appliance, HttpMicrowave)
    ]


class MicrowaveAdapter:
    """Device identity wrapper around a whirlpool-sixth-sense HTTP microwave.

    It exposes the same identity/callback interface as the oven adapter so
    that the shared base entity can use either; the microwave state itself is
    read from the library object (``adapter.microwave``).
    """

    def __init__(self, microwave: HttpMicrowave) -> None:
        self._microwave = microwave
        self.settings = MicrowaveCookSettings()
        self._settings_listeners: list[Callable[[], None]] = []

    @property
    def microwave(self) -> HttpMicrowave:
        return self._microwave

    @property
    def said(self) -> str:
        return self._microwave.said

    @property
    def name(self) -> str:
        return self._microwave.name or "Microonde"

    @property
    def model_number(self) -> str | None:
        return self._microwave.appliance_info.model_number or None

    @property
    def serial_number(self) -> str | None:
        return self._microwave.appliance_info.serial_number or None

    @property
    def data_model(self) -> str:
        raw = self._microwave.appliance_info.raw_info
        return str(
            raw.get("DATA_MODEL_KEY") or self.model_number or "Sixth Sense Microwave"
        )

    @property
    def online(self) -> bool:
        val = self._microwave.get_online()
        if val is not None:
            return val
        return self._microwave.get_raw_data() is not None

    def _get_attr(self, key: str) -> str | None:
        raw = self._microwave.get_raw_data()
        if not raw:
            return None
        entry = raw.get("attributes", {}).get(key)
        if not isinstance(entry, dict):
            return None
        val = entry.get("value")
        return None if val is None else str(val)

    @property
    def remote_control_enabled(self) -> bool | None:
        """Whether Remote Control is on, set from the microwave's panel."""
        val = self._get_attr(ATTR_REMOTE_CONTROL_ENABLED)
        return None if val is None else val == "1"

    @property
    def door_check_required(self) -> bool:
        """Whether the door must be opened and closed before cooking."""
        return self._get_attr(ATTR_LIMITED_CYCLE) == "1"

    @property
    def display_brightness(self) -> int | None:
        val = self._get_attr(ATTR_DISPLAY_BRIGHTNESS)
        try:
            return None if val is None else int(val)
        except ValueError:
            return None

    async def set_display_brightness(self, percent: int) -> bool:
        # The appliance refuses 0%: the lowest brightness it takes is 10%.
        clamped = max(10, min(100, int(percent)))
        return await self._microwave.send_attributes(
            {ATTR_DISPLAY_BRIGHTNESS: str(clamped)}
        )

    @property
    def last_command_reply(self) -> dict[str, Any] | None:
        """The cloud's reply to the last command, when the library keeps it."""
        return getattr(self._microwave, "last_command_reply", None)

    def register_callback(self, callback: Callable[[], None]) -> None:
        self._microwave.register_attr_callback(callback)

    def unregister_callback(self, callback: Callable[[], None]) -> None:
        self._microwave.unregister_attr_callback(callback)

    def add_settings_listener(self, listener: Callable[[], None]) -> None:
        self._settings_listeners.append(listener)

    def remove_settings_listener(self, listener: Callable[[], None]) -> None:
        if listener in self._settings_listeners:
            self._settings_listeners.remove(listener)

    @property
    def running_program(self) -> str | None:
        """Program the microwave is running, read from its mode attributes.

        Each program sets its mode attribute to its own value while it runs
        and back to 0 at the end, e.g. Mwo_ModeSetBroilAndGrill 4.
        """
        if PROGRAM_SPECS is None:
            return None
        for program, spec in PROGRAM_SPECS.items():
            if self._get_attr(spec.mode_attribute) == spec.mode_value:
                return program.value
        return None

    @property
    def running_target_temp(self) -> float | None:
        """Target temperature of the running cycle in degrees Celsius."""
        val = self._get_attr(ATTR_CYCLE_TARGET_TEMP)
        try:
            tenths = None if val is None else int(val)
        except ValueError:
            return None
        return tenths / 10 if tenths else None

    def set_target_temp(self, temp: float) -> None:
        """Set the temperature for the next start, within the program's range."""
        spec = self.program_spec
        if spec.temp_range is None:
            return
        low, high = spec.temp_range
        step = 5
        self.settings.target_temp = min(max(round(temp / step) * step, low), high)
        self.settings_changed()

    @property
    def program_spec(self) -> ProgramSpec:
        """What the chosen program takes."""
        return PROGRAM_SPECS[MicrowaveProgram(self.settings.program)]

    def select_program(self, program: str) -> None:
        """Choose a program and bring power and temperature within its limits."""
        self.settings.program = program
        spec = self.program_spec
        settings = self.settings
        if spec.power_watts and settings.power_watts not in spec.power_watts:
            lower = [w for w in spec.power_watts if w <= settings.power_watts]
            settings.power_watts = max(lower) if lower else min(spec.power_watts)
        if spec.temp_range is not None:
            low, high = spec.temp_range
            settings.target_temp = min(max(settings.target_temp, low), high)
        self.settings_changed()

    def settings_changed(self) -> None:
        """Let the settings entities refresh, e.g. after a program change."""
        for listener in list(self._settings_listeners):
            listener()

    async def start_program(self) -> None:
        """Start the chosen program, passing only what it takes.

        Raises ValueError with the library's message for a value the
        program does not accept.
        """
        spec = self.program_spec
        settings = self.settings
        kwargs: dict[str, Any] = {}
        if spec.power_watts:
            kwargs["power_watts"] = settings.power_watts
        if spec.temp_range is not None:
            kwargs["target_temp"] = settings.target_temp
        if spec.preheat_selectable:
            kwargs["preheat"] = settings.preheat
        if spec.duration_allowed:
            kwargs["duration_seconds"] = settings.duration_seconds
        if spec.delay_allowed:
            kwargs["delay_seconds"] = settings.delay_minutes * 60
        if not await self._microwave.start_program(
            MicrowaveProgram(settings.program), **kwargs
        ):
            raise RuntimeError("start refused")

    def get_diagnostics(self) -> dict[str, Any]:
        raw = self._microwave.get_raw_data() or {}
        return {
            "data_model": self.data_model,
            "model_number": self.model_number,
            "online": self.online,
            "attributes": raw.get("attributes", {}),
        }
