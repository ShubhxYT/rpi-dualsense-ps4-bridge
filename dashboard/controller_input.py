"""Dependency-free Linux input reader for a Bluetooth game controller."""

from __future__ import annotations

import os
import re
import select
import struct
import threading
from pathlib import Path

EV_KEY = 0x01
EV_ABS = 0x03
EV_SYN = 0x00
SYN_REPORT = 0x00
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39
INPUT_EVENT = struct.Struct("@llHHi")  # Linux input_event on 64-bit Raspberry Pi OS


def find_controller_nodes() -> tuple[str | None, str | None]:
    """Find the main and touchpad nodes, independently of procfs ordering."""
    try:
        blocks = Path("/proc/bus/input/devices").read_text().split("\n\n")
    except OSError:
        return None, None
    main_path: str | None = None
    touch_path: str | None = None
    for block in blocks:
        if not re.search(r'Name=".*(Wireless Controller|DualSense|PlayStation).*"', block, re.I):
            continue
        if "Motion Sensors" in block:
            continue
        match = re.search(r"Handlers=.*\b(event\d+)\b", block)
        if match:
            path = f"/dev/input/{match.group(1)}"
            if "Touchpad" in block:
                touch_path = path
            elif main_path is None:
                main_path = path
    return main_path, touch_path


def find_controller_events() -> tuple[str, ...]:
    """Find the main controller and touchpad nodes; exclude motion sensors."""
    return tuple(path for path in find_controller_nodes() if path is not None)


def find_controller_event() -> str | None:
    return find_controller_nodes()[0]


class ControllerReader:
    """A background reader for controller and touchpad input; never writes to them."""

    def __init__(self, *, autostart: bool = True) -> None:
        self.path: str | None = None
        self.touch_path: str | None = None
        self.buttons: dict[int, int] = {}
        self.axes: dict[int, int] = {}
        self.touches: list[dict[str, int]] = []
        self._touch_slot = 0
        self._touch_slots = [self._new_touch_slot(), self._new_touch_slot()]
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True, name="controller-input-reader")
        if autostart:
            self._thread.start()

    @staticmethod
    def _new_touch_slot() -> dict[str, int]:
        return {"tracking_id": -1, "x": 0, "y": 0}

    def snapshot(self) -> tuple[str | None, dict[int, int], dict[int, int]]:
        with self._lock:
            return self.path, dict(self.buttons), dict(self.axes)

    def snapshot_with_touches(
        self,
    ) -> tuple[str | None, dict[int, int], dict[int, int], str | None, list[dict[str, int]]]:
        """Return controller state plus committed type-B multitouch contacts."""
        with self._lock:
            return (
                self.path,
                dict(self.buttons),
                dict(self.axes),
                self.touch_path,
                [dict(contact) for contact in self.touches],
            )

    def _clear_touch_state(self) -> None:
        self._touch_slot = 0
        self._touch_slots = [self._new_touch_slot(), self._new_touch_slot()]
        self.touches.clear()

    def _handle_touch_event(self, event_type: int, code: int, value: int) -> None:
        """Apply one Linux type-B multitouch event; caller holds ``_lock``."""
        if event_type == EV_ABS:
            if code == ABS_MT_SLOT:
                self._touch_slot = max(0, min(len(self._touch_slots) - 1, value))
                return
            slot = self._touch_slots[self._touch_slot]
            if code == ABS_MT_TRACKING_ID:
                slot["tracking_id"] = value
            elif code == ABS_MT_POSITION_X:
                slot["x"] = max(0, min(1919, value))
            elif code == ABS_MT_POSITION_Y:
                slot["y"] = max(0, min(1079, value))
        elif event_type == EV_SYN and code == SYN_REPORT:
            self.touches = [
                {"slot": index, "tracking_id": slot["tracking_id"], "x": slot["x"], "y": slot["y"]}
                for index, slot in enumerate(self._touch_slots)
                if slot["tracking_id"] >= 0
            ]

    def _run(self) -> None:
        fds: dict[str, int] = {}
        while True:
            main_path, touch_path = find_controller_nodes()
            paths = tuple(path for path in (main_path, touch_path) if path is not None)
            if paths != tuple(fds):
                for fd in fds.values():
                    os.close(fd)
                fds = {}
                with self._lock:
                    self.path = main_path
                    self.touch_path = touch_path
                    self.buttons.clear()
                    self.axes.clear()
                    self._clear_touch_state()
            if not paths:
                threading.Event().wait(1)
                continue
            try:
                for path in paths:
                    # ``dict.setdefault`` evaluates its default eagerly, which
                    # would open and leak a new descriptor every loop.
                    if path not in fds:
                        fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                ready, _, _ = select.select(list(fds.values()), [], [], 0.25)
                main_fd = fds.get(main_path) if main_path else None
                touch_fd = fds.get(touch_path) if touch_path else None
                for fd in ready:
                    data = os.read(fd, INPUT_EVENT.size * 64)
                    for offset in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size):
                        _, _, event_type, code, value = INPUT_EVENT.unpack_from(data, offset)
                        with self._lock:
                            if event_type == EV_KEY:
                                self.buttons[code] = value
                            elif event_type == EV_ABS and fd == main_fd:
                                self.axes[code] = value
                            if fd == touch_fd:
                                self._handle_touch_event(event_type, code, value)
            except BlockingIOError:
                # A device can report readiness just as its event queue is
                # drained.  It is still connected; wait for the next event.
                continue
            except OSError as exc:
                # Keep the server alive if an input node vanishes, while making
                # a hardware/read error visible in its service log.
                print(f"Controller input reader reset: {exc}", flush=True)
                for fd in fds.values():
                    os.close(fd)
                fds = {}
                with self._lock:
                    self.path = None
                    self.touch_path = None
                    self._clear_touch_state()
                threading.Event().wait(1)
