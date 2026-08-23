"""Short DualSense rumble tests through Linux's force-feedback API."""

from __future__ import annotations

import threading
from typing import Any

from controller_input import find_controller_event

try:
    import evdev
except ModuleNotFoundError:  # Keep the dashboard able to explain a partial install.
    evdev = None  # type: ignore[assignment]


class VibrationError(RuntimeError):
    """A controller vibration test could not be started or stopped."""


def percent_to_magnitude(percent: int) -> int:
    """Convert a 0-100 UI percentage to the Linux FF 16-bit magnitude."""
    if not 0 <= percent <= 100:
        raise ValueError("vibration intensity must be between 0 and 100")
    return round(percent * 0xFFFF / 100)


class ControllerVibration:
    """Own one reusable, file-descriptor-scoped FF_RUMBLE effect."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._device: Any | None = None
        self._path: str | None = None
        self._effect_id: int | None = None

    def _reset(self, *, stop: bool) -> None:
        if self._device is not None:
            if stop and self._effect_id is not None and evdev is not None:
                try:
                    self._device.write(evdev.ecodes.EV_FF, self._effect_id, 0)
                except OSError:
                    pass
            try:
                self._device.close()
            except OSError:
                pass
        self._device = None
        self._path = None
        self._effect_id = None

    def _ensure_device(self) -> tuple[Any, str]:
        if evdev is None:
            raise VibrationError("Python evdev support is not installed")
        path = find_controller_event()
        if not path:
            self._reset(stop=True)
            raise VibrationError("No connected DualSense input device was found")
        if self._device is not None and self._path == path:
            return self._device, path

        self._reset(stop=True)
        try:
            device = evdev.InputDevice(path)
            capabilities = device.capabilities()
            if evdev.ecodes.FF_RUMBLE not in capabilities.get(evdev.ecodes.EV_FF, []):
                device.close()
                raise VibrationError(f"{path} does not advertise FF_RUMBLE")
        except VibrationError:
            raise
        except OSError as error:
            raise VibrationError(f"Could not open {path} for vibration: {error}") from error

        self._device = device
        self._path = path
        return device, path

    def play(self, *, strong_percent: int, weak_percent: int, duration_ms: int) -> str:
        """Play or update a finite classic-rumble effect and return its event path."""
        if not 50 <= duration_ms <= 5000:
            raise ValueError("vibration duration must be between 50 and 5000 ms")
        strong = percent_to_magnitude(strong_percent)
        weak = percent_to_magnitude(weak_percent)
        if strong == 0 and weak == 0:
            raise ValueError("at least one vibration motor must be enabled")

        with self._lock:
            device, path = self._ensure_device()
            rumble = evdev.ff.Rumble(strong_magnitude=strong, weak_magnitude=weak)
            effect = evdev.ff.Effect(
                evdev.ecodes.FF_RUMBLE,
                self._effect_id if self._effect_id is not None else -1,
                0,
                evdev.ff.Trigger(0, 0),
                evdev.ff.Replay(duration_ms, 0),
                evdev.ff.EffectType(ff_rumble_effect=rumble),
            )
            try:
                self._effect_id = device.upload_effect(effect)
                device.write(evdev.ecodes.EV_FF, self._effect_id, 1)
            except OSError as error:
                self._reset(stop=False)
                raise VibrationError(f"Could not send vibration to {path}: {error}") from error
            return path

    def stop(self) -> bool:
        """Stop the active test effect, if one has been uploaded."""
        with self._lock:
            if self._device is None or self._effect_id is None or evdev is None:
                return False
            try:
                self._device.write(evdev.ecodes.EV_FF, self._effect_id, 0)
            except OSError as error:
                path = self._path or "controller"
                self._reset(stop=False)
                raise VibrationError(f"Could not stop vibration on {path}: {error}") from error
            return True
