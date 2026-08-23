"""Conservative BlueZ reconnect helpers for a bonded DualSense."""
from __future__ import annotations

from dataclasses import dataclass
import re
import subprocess
from typing import Callable


DUALSENSE = re.compile(r"DualSense|Wireless Controller|PlayStation", re.I)
MAC = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
Bluetoothctl = Callable[..., str]


def run_bluetoothctl(*args: str, timeout: float = 20) -> str:
    result = subprocess.run(
        ["bluetoothctl", *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=timeout, check=False,
    )
    return result.stdout.strip()


def reconnect_paired_dualsense(run: Bluetoothctl = run_bluetoothctl) -> list[str]:
    """Attempt only bonded, disconnected DualSense records; never alter bonds."""
    outcomes: list[str] = []
    paired = run("devices", "Paired")
    for line in paired.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) != 3 or parts[0] != "Device":
            continue
        mac, name = parts[1].upper(), parts[2]
        if not MAC.fullmatch(mac) or not DUALSENSE.search(name):
            continue
        info = run("info", mac)
        if "Bonded: yes" not in info:
            outcomes.append(f"{mac}: skipped unbonded record")
            continue
        if "Connected: yes" in info:
            outcomes.append(f"{mac}: already connected")
            continue
        run("trust", mac)
        result = run("connect", mac, timeout=25)
        lines = [item.strip() for item in result.splitlines() if item.strip()]
        summary = lines[-1] if lines else "no response"
        outcomes.append(f"{mac}: {summary}")
    return outcomes


@dataclass
class ReconnectBackoff:
    initial: float = 5.0
    maximum: float = 30.0
    delay: float = 5.0
    next_attempt: float = 0.0

    def ready(self, now: float) -> bool:
        return now >= self.next_attempt

    def attempted(self, now: float) -> None:
        self.next_attempt = now + self.delay
        self.delay = min(self.delay * 2.0, self.maximum)

    def reset(self) -> None:
        self.delay = self.initial
        self.next_attempt = 0.0
