#!/usr/bin/env python3
"""Forward classic DS4 rumble levels to a Bluetooth DualSense via evdev."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

try:
    import evdev
except ModuleNotFoundError:  # The bridge logs a useful error on partial installs.
    evdev = None  # type: ignore[assignment]


LOG = logging.getLogger("ffsds4.dualsense.rumble")
EFFECT_LENGTH_MS = 1000
FEEDBACK_TIMEOUT_SECONDS = 0.5


class RumbleError(RuntimeError):
    """A DualSense force-feedback operation failed."""


def byte_to_magnitude(value: int) -> int:
    """Scale a DS4 8-bit motor value to Linux's unsigned 16-bit range."""
    if not 0 <= value <= 0xFF:
        raise ValueError("motor value must be between 0 and 255")
    return value * 0x101


class DualSenseRumbleOutput:
    """Own one reusable, file-descriptor-scoped DualSense rumble effect."""

    def __init__(self, path_provider: Callable[[], str | None]) -> None:
        self._path_provider = path_provider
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
            raise RumbleError("Python evdev support is not installed")
        path = self._path_provider()
        if not path:
            self._reset(stop=True)
            raise RumbleError("no connected DualSense input device was found")
        if self._device is not None and self._path == path:
            return self._device, path

        self._reset(stop=True)
        try:
            device = evdev.InputDevice(path)
            capabilities = device.capabilities()
            if evdev.ecodes.FF_RUMBLE not in capabilities.get(evdev.ecodes.EV_FF, []):
                device.close()
                raise RumbleError(f"{path} does not advertise FF_RUMBLE")
        except RumbleError:
            raise
        except OSError as error:
            raise RumbleError(f"could not open {path}: {error}") from error

        self._device = device
        self._path = path
        return device, path

    def set_motors(self, *, strong: int, weak: int) -> str | None:
        """Apply 8-bit DS4 motor levels, or explicitly stop both motors."""
        strong_magnitude = byte_to_magnitude(strong)
        weak_magnitude = byte_to_magnitude(weak)

        if strong_magnitude == 0 and weak_magnitude == 0:
            if self._device is not None and self._effect_id is not None and evdev is not None:
                try:
                    self._device.write(evdev.ecodes.EV_FF, self._effect_id, 0)
                except OSError as error:
                    path = self._path or "controller"
                    self._reset(stop=False)
                    raise RumbleError(f"could not stop vibration on {path}: {error}") from error
            return self._path

        device, path = self._ensure_device()
        rumble = evdev.ff.Rumble(
            strong_magnitude=strong_magnitude,
            weak_magnitude=weak_magnitude,
        )
        effect = evdev.ff.Effect(
            evdev.ecodes.FF_RUMBLE,
            self._effect_id if self._effect_id is not None else -1,
            0,
            evdev.ff.Trigger(0, 0),
            evdev.ff.Replay(EFFECT_LENGTH_MS, 0),
            evdev.ff.EffectType(ff_rumble_effect=rumble),
        )
        try:
            self._effect_id = device.upload_effect(effect)
            device.write(evdev.ecodes.EV_FF, self._effect_id, 1)
        except OSError as error:
            self._reset(stop=False)
            raise RumbleError(f"could not send vibration to {path}: {error}") from error
        return path


class PS4RumbleForwarder:
    """Apply the latest PS4 motor state off the FunctionFS callback thread."""

    def __init__(
        self,
        path_provider: Callable[[], str | None],
        *,
        timeout: float = FEEDBACK_TIMEOUT_SECONDS,
    ) -> None:
        self._output = DualSenseRumbleOutput(path_provider)
        self._timeout = timeout
        self._condition = threading.Condition()
        self._desired = (0, 0)
        self._applied: tuple[int, int] | None = None
        self._last_feedback = 0.0
        self._thread = threading.Thread(target=self._run, name="PS4RumbleForwarder", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def submit(self, *, strong: int, weak: int) -> None:
        byte_to_magnitude(strong)
        byte_to_magnitude(weak)
        with self._condition:
            self._desired = (strong, weak)
            self._last_feedback = time.monotonic()
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait(timeout=self._timeout / 2)
                desired = self._desired
                if time.monotonic() - self._last_feedback >= self._timeout:
                    desired = (0, 0)
                if desired == self._applied:
                    continue

            try:
                self._output.set_motors(strong=desired[0], weak=desired[1])
            except RumbleError as error:
                LOG.warning("PS4 rumble forwarding unavailable: %s", error)
                # Retry on a subsequent report or timeout after reconnect.
                with self._condition:
                    self._applied = None
                time.sleep(0.25)
                continue

            with self._condition:
                was_active = bool(self._applied and any(self._applied))
                is_active = any(desired)
                self._applied = desired
            if is_active and not was_active:
                LOG.info("PS4 rumble forwarding active")
            elif was_active and not is_active:
                LOG.info("PS4 rumble forwarding stopped")
