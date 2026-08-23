#!/usr/bin/env python3
"""Own wlan0 as either a NetworkManager client or an offline PS4 hotspot."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


INTERFACE = os.environ.get("PI_PROJECT_WIFI_INTERFACE", "wlan0")
HOTSPOT_ADDRESS = os.environ.get("PI_PROJECT_HOTSPOT_ADDRESS", "10.0.0.1/24")
STATE_PATH = Path(os.environ.get(
    "PI_PROJECT_WIFI_STATE", "/var/lib/pi-project-mode/wifi-autoconnect.json",
))


class WifiError(RuntimeError):
    pass


def run(*args: str, check: bool = True, timeout: float = 25) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=timeout, check=False,
    )
    if check and result.returncode:
        raise WifiError(f"{' '.join(args)} failed: {result.stdout.strip()}")
    return result


def wifi_profiles() -> list[dict[str, object]]:
    result = run(
        "nmcli", "-t", "--escape", "no", "-f", "UUID,TYPE,AUTOCONNECT",
        "connection", "show",
    )
    profiles: list[dict[str, object]] = []
    for line in result.stdout.splitlines():
        fields = line.rsplit(":", 2)
        if len(fields) != 3 or fields[1] != "802-11-wireless":
            continue
        profiles.append({"uuid": fields[0], "autoconnect": fields[2] == "yes"})
    return profiles


def active_wifi_uuids() -> set[str]:
    result = run(
        "nmcli", "-t", "--escape", "no", "-f", "UUID,TYPE",
        "connection", "show", "--active",
    )
    active: set[str] = set()
    for line in result.stdout.splitlines():
        fields = line.rsplit(":", 1)
        if len(fields) == 2 and fields[1] == "802-11-wireless":
            active.add(fields[0])
    return active


def saved_profiles() -> list[dict[str, object]]:
    try:
        saved = json.loads(STATE_PATH.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise WifiError(f"Cannot read saved Wi-Fi profile state: {error}") from error
    profiles = saved.get("profiles")
    if not isinstance(profiles, list):
        raise WifiError("Saved Wi-Fi profile state is invalid.")
    return [profile for profile in profiles if isinstance(profile, dict)]


def _atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def prepare_hotspot() -> None:
    """Persist client autoconnect settings once, then disable every Wi-Fi client."""
    profiles = wifi_profiles()
    if not STATE_PATH.exists():
        active = active_wifi_uuids()
        saved = [dict(profile, active=profile["uuid"] in active) for profile in profiles]
        _atomic_json(STATE_PATH, {"profiles": saved})
    for profile in profiles:
        run(
            "nmcli", "connection", "modify", str(profile["uuid"]),
            "connection.autoconnect", "no",
        )


def stop_hotspot_interface() -> None:
    """Release AP addressing to NetworkManager without restoring autoconnect."""
    run("ip", "address", "flush", "dev", INTERFACE, check=False)
    run("ip", "link", "set", INTERFACE, "down", check=False)
    run("nmcli", "device", "set", INTERFACE, "managed", "yes")
    run("nmcli", "radio", "wifi", "on")


def restore_clients() -> None:
    """Return wlan0 to NetworkManager and restore saved autoconnect settings."""
    if not STATE_PATH.exists():
        current = status()
        if current["hotspot_address"] not in current["addresses"]:
            return
    stop_hotspot_interface()
    if STATE_PATH.exists():
        for profile in saved_profiles():
            value = "yes" if profile.get("autoconnect") else "no"
            run(
                "nmcli", "connection", "modify", str(profile.get("uuid", "")),
                "connection.autoconnect", value, check=False,
            )
        STATE_PATH.unlink()
    run("nmcli", "device", "connect", INTERFACE, check=False, timeout=20)


def start_session_client() -> None:
    """Join a saved network manually while keeping disk autoconnect disabled."""
    if not STATE_PATH.exists():
        raise WifiError("No saved Wi-Fi profile state exists for this PS4 session.")
    stop_hotspot_interface()
    profiles = saved_profiles()
    candidates = [profile for profile in profiles if profile.get("active")]
    candidates.extend(
        profile for profile in profiles
        if profile.get("autoconnect") and profile not in candidates
    )
    if not candidates:
        raise WifiError("No previously active or autoconnect Wi-Fi profile is available.")
    failures: list[str] = []
    for profile in candidates:
        uuid = str(profile.get("uuid", ""))
        if not uuid:
            continue
        result = run(
            "nmcli", "connection", "up", "uuid", uuid, "ifname", INTERFACE,
            check=False, timeout=25,
        )
        if result.returncode == 0:
            return
        failures.append(result.stdout.strip())
    detail = next((failure for failure in failures if failure), "no profile connected")
    raise WifiError(f"Could not join a saved Wi-Fi network: {detail}")


def start_hotspot_interface() -> None:
    prepare_hotspot()
    run("nmcli", "device", "disconnect", INTERFACE, check=False)
    run("nmcli", "device", "set", INTERFACE, "managed", "no")
    run("ip", "link", "set", INTERFACE, "down")
    run("ip", "address", "flush", "dev", INTERFACE)
    run("ip", "link", "set", INTERFACE, "up")
    run("ip", "address", "replace", HOTSPOT_ADDRESS, "dev", INTERFACE)
    run("iw", "reg", "set", "IN", check=False)
    run("iw", "dev", INTERFACE, "set", "power_save", "off", check=False)


def status() -> dict[str, object]:
    result = run("ip", "-j", "address", "show", "dev", INTERFACE, check=False)
    addresses: list[str] = []
    if result.returncode == 0:
        try:
            links = json.loads(result.stdout)
            addresses = [
                info["local"] for link in links for info in link.get("addr_info", [])
                if info.get("family") == "inet"
            ]
        except (json.JSONDecodeError, KeyError):
            pass
    return {
        "interface": INTERFACE,
        "hotspot_address": HOTSPOT_ADDRESS.split("/", 1)[0],
        "addresses": addresses,
        "prepared": STATE_PATH.exists(),
        "session_client": (
            STATE_PATH.exists()
            and bool(addresses)
            and HOTSPOT_ADDRESS.split("/", 1)[0] not in addresses
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=(
        "prepare", "hotspot-start", "hotspot-stop", "session-client",
        "client-restore", "status",
    ))
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare_hotspot()
        elif args.command == "hotspot-start":
            start_hotspot_interface()
        elif args.command == "hotspot-stop":
            stop_hotspot_interface()
        elif args.command == "session-client":
            start_session_client()
        elif args.command == "client-restore":
            restore_clients()
        else:
            print(json.dumps(status(), sort_keys=True))
        return 0
    except (WifiError, OSError, subprocess.TimeoutExpired) as error:
        print(f"pi-project-wifi: {error}", file=os.sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
