"""Safe, fixed-target project-mode switching for the Streamlit dashboard."""

from __future__ import annotations

import json
import subprocess


ALLOWED_MODES = ("mr-star", "ps4")
NETWORK_COMMANDS = {"wifi": "ps4-wifi", "hotspot": "ps4-hotspot"}
MODE_COMMAND = "/usr/local/sbin/pi-project-mode"


def request_mode(mode: str) -> tuple[bool, str]:
    if mode not in ALLOWED_MODES:
        raise ValueError(f"Unsupported project mode: {mode}")
    try:
        result = subprocess.run(
            ["sudo", "-n", MODE_COMMAND, mode], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=12, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    output = result.stdout.strip()
    return result.returncode == 0, output


def request_ps4_network(target: str) -> tuple[bool, str]:
    try:
        command = NETWORK_COMMANDS[target]
    except KeyError as error:
        raise ValueError(f"Unsupported PS4 network target: {target}") from error
    try:
        result = subprocess.run(
            ["sudo", "-n", MODE_COMMAND, command], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=40, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    output = result.stdout.strip()
    return result.returncode == 0, output


def ps4_network_state() -> str:
    hotspot = subprocess.run(
        ["systemctl", "is-active", "ps4-hotspot-hostapd.service"], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=False,
    )
    if hotspot.stdout.strip() == "active":
        return "hotspot"
    addresses = subprocess.run(
        ["ip", "-j", "address", "show", "dev", "wlan0"], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=False,
    )
    if addresses.returncode == 0:
        try:
            links = json.loads(addresses.stdout)
        except json.JSONDecodeError:
            links = []
        if any(
            info.get("family") == "inet" and info.get("local") != "10.0.0.1"
            for link in links for info in link.get("addr_info", [])
        ):
            return "wifi"
    return "unavailable"
