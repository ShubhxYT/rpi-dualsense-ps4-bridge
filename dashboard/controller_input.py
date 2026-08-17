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
INPUT_EVENT = struct.Struct("@llHHi")  # Linux input_event on 64-bit Raspberry Pi OS


def find_controller_events() -> tuple[str, ...]:
    """Find the main controller and touchpad nodes; exclude motion sensors."""
    try:
        blocks = Path("/proc/bus/input/devices").read_text().split("\n\n")
    except OSError:
        return ()
    paths: list[str] = []
    for block in blocks:
        if not re.search(r'Name=".*(Wireless Controller|DualSense|PlayStation).*"', block, re.I):
            continue
        if "Motion Sensors" in block:
            continue
        match = re.search(r"Handlers=.*\b(event\d+)\b", block)
        if match:
            paths.append(f"/dev/input/{match.group(1)}")
    return tuple(paths)


def find_controller_event() -> str | None:
    return next(iter(find_controller_events()), None)


class ControllerReader:
    """A background reader for controller and touchpad input; never writes to them."""

    def __init__(self) -> None:
        self.path: str | None = None
        self.buttons: dict[int, int] = {}
        self.axes: dict[int, int] = {}
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True, name="controller-input-reader")
        self._thread.start()

    def snapshot(self) -> tuple[str | None, dict[int, int], dict[int, int]]:
        with self._lock:
            return self.path, dict(self.buttons), dict(self.axes)

    def _run(self) -> None:
        fds: dict[str, int] = {}
        while True:
            paths = find_controller_events()
            if paths != tuple(fds):
                for fd in fds.values():
                    os.close(fd)
                fds = {}
                with self._lock:
                    self.path = paths[0] if paths else None
                    self.buttons.clear()
                    self.axes.clear()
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
                main_fd = fds[paths[0]]
                for fd in ready:
                    data = os.read(fd, INPUT_EVENT.size * 64)
                    for offset in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size):
                        _, _, event_type, code, value = INPUT_EVENT.unpack_from(data, offset)
                        with self._lock:
                            if event_type == EV_KEY:
                                self.buttons[code] = value
                            elif event_type == EV_ABS and fd == main_fd:
                                self.axes[code] = value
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
                threading.Event().wait(1)
