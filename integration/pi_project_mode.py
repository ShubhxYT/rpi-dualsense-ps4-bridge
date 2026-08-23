#!/usr/bin/env python3
"""Switch one Pi between the MR Star and authenticated PS4 USB roles."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time


STATE_PATH = Path(os.environ.get("PI_PROJECT_MODE_STATE", "/etc/pi-project-mode"))
LOCK_PATH = Path(os.environ.get("PI_PROJECT_MODE_LOCK", "/run/lock/pi-project-mode.lock"))
MODE_UNIT = "pi-project-mode.service"
USB_UNIT = "usb-gadget.service"
WIFI_COMMAND = "/usr/local/sbin/pi-project-wifi"
HOTSPOT_SSID = "ShubhPi-PS4"
HOTSPOT_ADDRESS = "10.0.0.1"
HOSTAPD_CONFIG = Path("/etc/pi-project-hotspot/hostapd.conf")
DNSMASQ_CONFIG = Path("/etc/pi-project-hotspot/dnsmasq.conf")
REQUIRED_COMMANDS = ("hostapd", "hostapd_cli", "iw", "dnsmasq", "nmcli", "ip")
HOTSPOT_START = (
    "ps4-hotspot-interface.service",
    "ps4-hotspot-hostapd.service",
    "ps4-hotspot-dhcp.service",
)
HOTSPOT_STOP = tuple(reversed(HOTSPOT_START))
SHARED_START = ("mr-star-eink.service", "nginx.service")

MR_STAR_START = (
    "mr-star-ble-controller.service",
    "mr-star-streamlit.service",
    "mr-star-webhook.service",
    "dnsmasq.service",
)
MR_STAR_STOP = tuple(reversed(MR_STAR_START))
PS4_CORE_START = (
    "ps4-ffsds4-bridge.service",
    "ps5-controller-dashboard.service",
    "ps5-controller-tester.service",
)
PS4_CORE_STOP = tuple(reversed(PS4_CORE_START))
PS4_START = HOTSPOT_START + PS4_CORE_START
PS4_STOP = PS4_CORE_STOP + HOTSPOT_STOP

PS4_REQUIREMENTS = (
    Path("/opt/dualsense-ps4-bridge/bridge/ffsds4_dualsense_bridge.py"),
    Path("/opt/ffsds4/ffsds4lib/ds4.py"),
    Path("/etc/ps4-controller-auth/ds4key.bin"),
    Path(WIFI_COMMAND),
    HOSTAPD_CONFIG,
    DNSMASQ_CONFIG,
)
PS4_KEY_PATH = Path("/etc/ps4-controller-auth/ds4key.bin")
DUALSENSE_NAMES = ("dualsense", "wireless controller", "playstation")


class ModeError(RuntimeError):
    pass


def systemctl(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["systemctl", *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=False,
    )
    if check and result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ModeError(f"systemctl {' '.join(args)} failed: {detail}")
    return result


def require_root() -> None:
    if os.geteuid() != 0:
        raise ModeError("Changing mode requires root; run with sudo.")


def read_mode() -> str:
    try:
        value = STATE_PATH.read_text().strip()
    except OSError:
        return "mr-star"
    return value if value in ("mr-star", "ps4") else "mr-star"


def write_mode(mode: str) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{STATE_PATH.name}.", dir=STATE_PATH.parent, text=True,
    )
    try:
        with os.fdopen(descriptor, "w") as stream:
            stream.write(mode + "\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, STATE_PATH)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def unit_exists(unit: str) -> bool:
    result = systemctl("show", "--property=LoadState", "--value", unit, check=False)
    return result.returncode == 0 and result.stdout.strip() not in ("", "not-found")


def config_lines(path: Path) -> list[str]:
    try:
        return [
            line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    except OSError as error:
        raise ModeError(f"Cannot read hotspot configuration {path}: {error}") from error


def validate_hostapd_config(path: Path = HOSTAPD_CONFIG) -> None:
    """Validate the security and radio settings without bringing up an AP."""
    lines = config_lines(path)
    values: dict[str, list[str]] = {}
    for line in lines:
        if "=" not in line:
            raise ModeError(f"Invalid hostapd configuration line: {line}")
        key, value = line.split("=", 1)
        values.setdefault(key, []).append(value)

    expected = {
        "country_code": "IN",
        "interface": "wlan0",
        "driver": "nl80211",
        "ctrl_interface": "/run/hostapd",
        "ssid": HOTSPOT_SSID,
        "hw_mode": "g",
        "channel": "11",
        "ieee80211n": "1",
        "wmm_enabled": "1",
        "wpa": "2",
        "wpa_key_mgmt": "WPA-PSK",
        "rsn_pairwise": "CCMP",
        "max_num_sta": "2",
        "ap_isolate": "1",
    }
    for key, expected_value in expected.items():
        if values.get(key) != [expected_value]:
            raise ModeError(
                f"Unsafe hotspot setting {key}; expected {expected_value!r}."
            )
    if "wpa_passphrase" in values:
        raise ModeError("The plaintext hotspot password must not be stored in hostapd.conf.")
    psk = values.get("wpa_psk", [])
    if len(psk) != 1 or re.fullmatch(r"[0-9A-Fa-f]{64}", psk[0]) is None:
        raise ModeError("The hotspot requires one 64-character derived WPA2 PSK.")

    file_stat = path.stat()
    if os.geteuid() == 0 and (
        file_stat.st_uid != 0 or stat.S_IMODE(file_stat.st_mode) & 0o077
    ):
        raise ModeError("The hotspot credential configuration must be root-owned and private.")


def validate_dnsmasq_config(path: Path = DNSMASQ_CONFIG) -> None:
    """Require a two-lease, DHCP-only network with no gateway or DNS offer."""
    lines = config_lines(path)
    required = {
        "port=0",
        "interface=wlan0",
        "bind-interfaces",
        "no-resolv",
        "dhcp-authoritative",
        "dhcp-range=10.0.0.2,10.0.0.3,255.255.255.0,12h",
        "dhcp-lease-max=2",
        "dhcp-option=3",
        "dhcp-option=6",
    }
    missing = sorted(required.difference(lines))
    if missing:
        raise ModeError("Unsafe hotspot DHCP configuration; missing: " + ", ".join(missing))
    forbidden_prefixes = ("server=", "dhcp-option=3,", "dhcp-option=6,")
    forbidden = [line for line in lines if line.startswith(forbidden_prefixes)]
    if forbidden:
        raise ModeError("Hotspot DHCP must not offer DNS or a default gateway.")

    result = subprocess.run(
        ["dnsmasq", "--test", f"--conf-file={path}"], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10, check=False,
    )
    if result.returncode:
        raise ModeError(f"dnsmasq rejected the hotspot configuration: {result.stdout.strip()}")


def validate_ps4() -> None:
    missing = [str(path) for path in PS4_REQUIREMENTS if not path.is_file()]
    if missing:
        raise ModeError("PS4 mode is not fully installed; missing: " + ", ".join(missing))
    key = PS4_KEY_PATH
    if key.stat().st_size != 1424:
        raise ModeError(f"PS4 derived credential has the wrong size: {key}")
    missing_commands = [command for command in REQUIRED_COMMANDS if shutil.which(command) is None]
    if missing_commands:
        raise ModeError("PS4 mode is missing commands: " + ", ".join(missing_commands))
    validate_hostapd_config()
    validate_dnsmasq_config()
    missing_units = [unit for unit in PS4_START if not unit_exists(unit)]
    if missing_units:
        raise ModeError("PS4 systemd units are missing: " + ", ".join(missing_units))
    if not any(Path("/sys/class/udc").iterdir()):
        raise ModeError("No USB device controller is available.")
    if not Path("/sys/class/net/wlan0").exists():
        raise ModeError("The wlan0 hotspot interface is unavailable.")


def stop_units(units: tuple[str, ...]) -> None:
    existing = [unit for unit in units if unit_exists(unit)]
    if existing:
        systemctl("stop", *existing)


def start_units(units: tuple[str, ...]) -> None:
    for unit in units:
        if not unit_exists(unit):
            raise ModeError(f"Required service is missing: {unit}")
        systemctl("start", unit)


def wifi_command(command: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [WIFI_COMMAND, command], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=30, check=False,
    )
    if check and result.returncode:
        raise ModeError(f"Wi-Fi {command} failed: {result.stdout.strip()}")
    return result


def hotspot_has_address() -> bool:
    result = subprocess.run(
        ["ip", "-j", "address", "show", "dev", "wlan0"], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    if result.returncode:
        return False
    try:
        links = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False
    return any(
        info.get("family") == "inet" and info.get("local") == HOTSPOT_ADDRESS
        for link in links for info in link.get("addr_info", [])
    )


def client_wifi_addresses() -> list[str]:
    result = subprocess.run(
        ["ip", "-j", "address", "show", "dev", "wlan0"], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    if result.returncode:
        return []
    try:
        links = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    return [
        str(info["local"]) for link in links for info in link.get("addr_info", [])
        if info.get("family") == "inet"
        and info.get("scope") == "global"
        and info.get("local") != HOTSPOT_ADDRESS
    ]


def wait_for_hotspot(timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hostapd = subprocess.run(
            ["hostapd_cli", "-i", "wlan0", "ping"], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
        if (
            active(HOTSPOT_START[1]) == "active"
            and active(HOTSPOT_START[2]) == "active"
            and hotspot_has_address()
            and "PONG" in hostapd.stdout
        ):
            return
        time.sleep(0.25)
    raise ModeError("PS4 hotspot did not become ready.")


def wait_for_client_wifi(timeout: float = 30.0) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        addresses = client_wifi_addresses()
        if addresses and active(HOTSPOT_START[1]) != "active":
            return addresses
        time.sleep(0.25)
    raise ModeError("Normal Wi-Fi did not receive an address.")


def _bluetoothctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bluetoothctl", *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=8, check=False,
    )


def connected_dualsense_macs() -> tuple[str, ...]:
    """Return only paired PlayStation controllers that BlueZ reports connected."""
    paired = _bluetoothctl("devices", "Paired")
    if paired.returncode:
        return ()
    connected: list[str] = []
    for line in paired.stdout.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) != 3 or fields[0] != "Device":
            continue
        mac, name = fields[1].upper(), fields[2]
        if not any(word in name.lower() for word in DUALSENSE_NAMES):
            continue
        info = _bluetoothctl("info", mac)
        if info.returncode == 0 and "Connected: yes" in info.stdout:
            connected.append(mac)
    return tuple(connected)


def disconnect_ps4_controllers(
    timeout: float = 8.0, settle: float = 2.0, poll: float = 0.25,
) -> None:
    """Disconnect DualSense links and reject late in-flight reconnects."""
    deadline = time.monotonic() + timeout
    quiet_since: float | None = None
    disconnected: set[str] = set()
    while time.monotonic() < deadline:
        controllers = connected_dualsense_macs()
        if controllers:
            quiet_since = None
            for mac in controllers:
                print(f"Disconnecting PS4 controller: {mac}")
                result = _bluetoothctl("disconnect", mac)
                if result.returncode and "not connected" not in result.stdout.lower():
                    detail = result.stdout.strip() or "bluetoothctl failed"
                    raise ModeError(f"Could not disconnect controller {mac}: {detail}")
                disconnected.add(mac)
        else:
            now = time.monotonic()
            quiet_since = now if quiet_since is None else quiet_since
            if now - quiet_since >= settle:
                if disconnected:
                    print("PS4 controller disconnected.")
                return
        time.sleep(poll)
    raise ModeError("Timed out waiting for the PS4 controller to disconnect.")


def wait_for_free_udc(timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        owners = []
        gadget_root = Path("/sys/kernel/config/usb_gadget")
        if gadget_root.exists():
            for udc_file in gadget_root.glob("*/UDC"):
                try:
                    if udc_file.read_text().strip():
                        owners.append(udc_file)
                except OSError:
                    pass
        if not owners:
            return
        time.sleep(0.1)
    raise ModeError("USB controller was not released by the previous gadget.")


def apply_mr_star() -> None:
    ps4_was_active = active(PS4_CORE_START[0]) == "active"
    stop_units(PS4_CORE_STOP)
    if ps4_was_active:
        try:
            disconnect_ps4_controllers()
        except ModeError as error:
            # Do not leave the machine between modes if BlueZ refuses the
            # requested disconnect. Restore the previous working PS4 mode.
            write_mode("ps4")
            try:
                start_units(PS4_CORE_START)
            except Exception as rollback_error:
                raise ModeError(f"{error}; PS4 rollback failed: {rollback_error}") from error
            raise
    stop_units(HOTSPOT_STOP)
    # Also restore after a partially-started hotspot whose interface unit never
    # reached active state and therefore did not receive ExecStop.
    wifi_command("client-restore", check=False)
    if not unit_exists(USB_UNIT):
        raise ModeError(f"Required service is missing: {USB_UNIT}")
    if active(USB_UNIT) != "active":
        wait_for_free_udc()
        systemctl("start", USB_UNIT)
    start_units(MR_STAR_START)


def apply_ps4() -> None:
    validate_ps4()
    stop_units(MR_STAR_STOP)
    bridge_active = active(PS4_CORE_START[0]) == "active"
    if not bridge_active:
        if unit_exists(USB_UNIT):
            systemctl("stop", USB_UNIT)
        wait_for_free_udc()
    try:
        start_units(HOTSPOT_START)
        wait_for_hotspot()
        if not bridge_active:
            start_units((PS4_CORE_START[0],))
        start_units(PS4_CORE_START[1:])
    except Exception:
        stop_units(PS4_CORE_STOP)
        stop_units(HOTSPOT_STOP)
        wifi_command("client-restore", check=False)
        wait_for_free_udc()
        systemctl("start", USB_UNIT)
        start_units(MR_STAR_START)
        write_mode("mr-star")
        raise


def apply_selected_mode() -> None:
    require_root()
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        mode = read_mode()
        print(f"Applying Raspberry Pi project mode: {mode}")
        # The shared display should also come up when a selected project fails,
        # so it can show the fault instead of retaining stale e-ink content.
        start_units(SHARED_START)
        if mode == "ps4":
            apply_ps4()
        else:
            apply_mr_star()
        print(f"Active mode: {mode}")


def switch_ps4_network(target: str) -> None:
    """Temporarily choose PS4 hotspot or normal Wi-Fi without changing mode."""
    require_root()
    if read_mode() != "ps4":
        raise ModeError("The temporary network switch is only available in PS4 mode.")
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if active(PS4_CORE_START[0]) != "active":
            raise ModeError("The PS4 bridge is not active yet.")
        if target == "wifi":
            if active(HOTSPOT_START[1]) != "active" and client_wifi_addresses():
                print("PS4 session is already using normal Wi-Fi.")
                return
            stop_units(HOTSPOT_STOP)
            try:
                wifi_command("session-client")
                addresses = wait_for_client_wifi()
            except Exception as error:
                try:
                    start_units(HOTSPOT_START)
                    wait_for_hotspot()
                except Exception as rollback_error:
                    raise ModeError(
                        f"{error}; hotspot rollback failed: {rollback_error}"
                    ) from error
                raise ModeError(f"{error}; PS4 hotspot was restored.") from error
            print(
                "PS4 is using normal Wi-Fi for this session at "
                + ", ".join(addresses)
                + ". The hotspot will return after reboot or PS4 mode re-entry."
            )
            return

        if target != "hotspot":
            raise ModeError(f"Unsupported PS4 network target: {target}")
        if active(HOTSPOT_START[1]) == "active" and hotspot_has_address():
            print(f"PS4 hotspot {HOTSPOT_SSID} is already active.")
            return
        validate_ps4()
        try:
            start_units(HOTSPOT_START)
            wait_for_hotspot()
        except Exception as error:
            stop_units(HOTSPOT_STOP)
            try:
                wifi_command("session-client")
                wait_for_client_wifi()
            except Exception as rollback_error:
                raise ModeError(
                    f"{error}; normal Wi-Fi rollback failed: {rollback_error}"
                ) from error
            raise ModeError(f"{error}; normal Wi-Fi was restored.") from error
        print(
            f"PS4 hotspot {HOTSPOT_SSID} is active at {HOTSPOT_ADDRESS}. "
            "Reconnect this device to the hotspot."
        )


def management_addresses() -> list[str]:
    result = subprocess.run(
        ["ip", "-j", "address", "show"], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=False,
    )
    if result.returncode:
        return []
    addresses = []
    try:
        links = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    for link in links:
        if link.get("ifname") in ("lo", "usb0"):
            continue
        for info in link.get("addr_info", []):
            if info.get("family") == "inet" and info.get("scope") == "global":
                addresses.append(f"{link['ifname']}: {info['local']}")
    return addresses


def select_mode(mode: str) -> None:
    require_root()
    if mode == "ps4":
        validate_ps4()
        # Persistently disable client autoconnect before the selected state is
        # written. A power loss after this point cannot make a PS4-mode boot
        # join a remembered infrastructure network.
        wifi_command("prepare")
    try:
        write_mode(mode)
        systemctl("--no-block", "restart", MODE_UNIT)
    except Exception:
        if mode == "ps4":
            wifi_command("client-restore", check=False)
        raise
    print(f"Queued switch to {mode} mode.")
    if mode == "ps4":
        print(f"Join hotspot {HOTSPOT_SSID}, then use SSH or HTTP at {HOTSPOT_ADDRESS}.")
    else:
        print("USB Ethernet will be available at 10.0.0.1 after enumeration.")


def active(unit: str) -> str:
    result = systemctl("is-active", unit, check=False)
    return result.stdout.strip() or "not-found"


def show_status() -> None:
    selected_mode = read_mode()
    print(f"Selected mode: {selected_mode}")
    print(f"Mode manager: {active(MODE_UNIT)}")
    print(f"USB Ethernet: {active(USB_UNIT)}")
    print(f"MR Star core: {active(MR_STAR_START[0])}")
    print(f"PS4 bridge: {active(PS4_CORE_START[0])}")
    print(f"PS4 hotspot: {active(HOTSPOT_START[1])}")
    if selected_mode != "ps4":
        ps4_network = "inactive (MR Star selected)"
    elif active(HOTSPOT_START[1]) == "active" and hotspot_has_address():
        ps4_network = "hotspot"
    elif client_wifi_addresses():
        ps4_network = "normal Wi-Fi (session only)"
    else:
        ps4_network = "unavailable"
    print(f"PS4 network: {ps4_network}")
    print(f"Hotspot SSID: {HOTSPOT_SSID}")
    print(f"Hotspot address: {HOTSPOT_ADDRESS if hotspot_has_address() else 'inactive'}")
    print(f"Shared e-ink: {active(SHARED_START[0])}")
    addresses = management_addresses()
    if addresses:
        print("Management addresses:")
        for address in addresses:
            print(f"  {address}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=(
        "status", "mr-star", "ps4", "apply", "ps4-wifi", "ps4-hotspot",
    ))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "status":
            show_status()
        elif args.command == "apply":
            apply_selected_mode()
        elif args.command == "ps4-wifi":
            switch_ps4_network("wifi")
        elif args.command == "ps4-hotspot":
            switch_ps4_network("hotspot")
        else:
            select_mode(args.command)
        return 0
    except ModeError as error:
        print(f"pi-project-mode: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
