"""Microwave support for Whirlpool Sixth Sense built-in microwaves."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from whirlpool.appliancesmanager import AppliancesManager

try:
    from whirlpool.httpapi.microwave import Microwave as HttpMicrowave
except ImportError:  # whirlpool-sixth-sense without the HTTP microwave
    HttpMicrowave = None  # type: ignore[assignment,misc]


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

    def register_callback(self, callback: Callable[[], None]) -> None:
        self._microwave.register_attr_callback(callback)

    def unregister_callback(self, callback: Callable[[], None]) -> None:
        self._microwave.unregister_attr_callback(callback)

    def get_diagnostics(self) -> dict[str, Any]:
        raw = self._microwave.get_raw_data() or {}
        return {
            "data_model": self.data_model,
            "model_number": self.model_number,
            "online": self.online,
            "attributes": raw.get("attributes", {}),
        }
