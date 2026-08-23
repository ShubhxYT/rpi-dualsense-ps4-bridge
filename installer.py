#!/usr/bin/env python3
"""Interactive installer for the DualSense-to-PS4 Raspberry Pi bridge.

The installer uses only the Python standard library so it can run on a fresh
Raspberry Pi OS image over SSH. Authentication material is validated without
printing its contents and is copied only to a root-readable directory.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import grp
import os
import platform
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


PROJECT = "dualsense-ps4-bridge"
VERSION = "1.0.0"
FFSDS4_REVISION = "0827203660f59dfa80e36f9accf4aef0ea90a05e"
SETUPTOOLS_VERSION = "75.8.2"
SOURCE_ROOT = Path(__file__).resolve().parent
INSTALL_ROOT = Path("/opt/dualsense-ps4-bridge")
FFSDS4_ROOT = Path("/opt/ffsds4")
AUTH_ROOT = Path("/etc/ps4-controller-auth")
SYSTEMD_ROOT = Path("/etc/systemd/system")
NGINX_AVAILABLE = Path("/etc/nginx/sites-available/ps5-controller-dashboard")
NGINX_ENABLED = Path("/etc/nginx/sites-enabled/ps5-controller-dashboard")
NGINX_DEFAULT = Path("/etc/nginx/sites-enabled/default")
CONTROL_PATH = Path("/usr/local/sbin/ps4-bridge-control")
MODULES_LOAD = Path("/etc/modules-load.d/ps4-bridge.conf")
BACKUP_BASE = Path("/var/backups/dualsense-ps4-bridge")
USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
HEX_SERIAL_RE = re.compile(rb"^[0-9a-fA-F]{16}$")


def lexists(path: Path) -> bool:
    """Like Path.exists(), but true for a broken symbolic link."""
    return os.path.lexists(path)


class InstallError(RuntimeError):
    """A user-facing installation error."""


class Style:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    BLUE = "\033[38;5;75m"
    CYAN = "\033[38;5;81m"
    GREEN = "\033[38;5;78m"
    YELLOW = "\033[38;5;220m"
    RED = "\033[38;5;203m"


class Console:
    def __init__(self, color: bool | None = None) -> None:
        self.color = sys.stdout.isatty() if color is None else color

    def paint(self, value: str, *styles: str) -> str:
        if not self.color:
            return value
        return "".join(styles) + value + Style.RESET

    def clear(self) -> None:
        if self.color and sys.stdout.isatty():
            print("\033[2J\033[H", end="")

    def banner(self) -> None:
        self.clear()
        title = " DualSense → PS4 Bridge "
        width = 66
        print(self.paint("╭" + "─" * (width - 2) + "╮", Style.BLUE))
        print(self.paint("│" + title.center(width - 2) + "│", Style.BLUE, Style.BOLD))
        print(self.paint("│" + f" Raspberry Pi Zero 2 W installer  v{VERSION} ".center(width - 2) + "│", Style.BLUE))
        print(self.paint("╰" + "─" * (width - 2) + "╯", Style.BLUE))
        print()

    def heading(self, value: str) -> None:
        print(self.paint(value, Style.BOLD, Style.CYAN))

    def info(self, value: str) -> None:
        print(f"  {self.paint('●', Style.BLUE)} {value}")

    def success(self, value: str) -> None:
        print(f"  {self.paint('✓', Style.GREEN, Style.BOLD)} {value}")

    def warning(self, value: str) -> None:
        print(f"  {self.paint('!', Style.YELLOW, Style.BOLD)} {value}")

    def error(self, value: str) -> None:
        print(f"  {self.paint('✗', Style.RED, Style.BOLD)} {value}")

    def command(self, value: str) -> None:
        print(self.paint(f"      $ {value}", Style.DIM))

    def step(self, index: int, total: int, value: str) -> None:
        badge = self.paint(f" {index:02d}/{total:02d} ", Style.BOLD, Style.BLUE)
        print(f"\n{badge} {self.paint(value, Style.BOLD)}")

    def prompt(self, label: str, default: str | None = None) -> str:
        suffix = f" [{default}]" if default else ""
        value = input(f"  {label}{suffix}: ").strip()
        return value or (default or "")

    def confirm(self, label: str, default: bool = False) -> bool:
        hint = "Y/n" if default else "y/N"
        while True:
            value = input(f"  {label} [{hint}]: ").strip().lower()
            if not value:
                return default
            if value in ("y", "yes"):
                return True
            if value in ("n", "no"):
                return False
            self.warning("Please answer yes or no.")

    def menu(self, title: str, choices: Sequence[tuple[str, str]]) -> str:
        self.heading(title)
        for index, (_value, label) in enumerate(choices, 1):
            print(f"  {self.paint(str(index), Style.BOLD, Style.BLUE)}  {label}")
        print()
        while True:
            answer = input("  Choose an option: ").strip()
            if answer.isdigit() and 1 <= int(answer) <= len(choices):
                return choices[int(answer) - 1][0]
            self.warning(f"Enter a number from 1 to {len(choices)}.")


CONSOLE = Console()


@dataclass
class InstallerConfig:
    target_user: str
    credentials: Path
    install_dashboard: bool = True
    configure_boot: bool = True
    skip_platform_check: bool = False
    defer_activation: bool = False

    @property
    def target_home(self) -> Path:
        return Path(pwd.getpwnam(self.target_user).pw_dir)


class Runner:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.backup_root = BACKUP_BASE / stamp
        self._backed_up: set[Path] = set()

    def run(
        self,
        command: Sequence[str],
        *,
        check: bool = True,
        capture: bool = False,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        rendered = shlex.join(str(item) for item in command)
        CONSOLE.command(rendered)
        if self.dry_run:
            return subprocess.CompletedProcess(command, 0, "", "")
        result = subprocess.run(
            [str(item) for item in command],
            check=False,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            env=env,
        )
        if check and result.returncode:
            detail = (result.stderr or result.stdout or "").strip()
            raise InstallError(f"Command failed ({result.returncode}): {rendered}\n{detail}")
        return result

    def backup(self, path: Path) -> None:
        if path in self._backed_up or not lexists(path):
            return
        relative = Path(str(path).lstrip("/"))
        destination = self.backup_root / relative
        CONSOLE.info(f"Backup: {path} → {destination}")
        self._backed_up.add(path)
        if self.dry_run:
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            destination.symlink_to(os.readlink(path))
        elif path.is_dir():
            shutil.copytree(path, destination, symlinks=True)
        else:
            shutil.copy2(path, destination)

    def write_text(self, path: Path, content: str, mode: int = 0o644) -> bool:
        current = None
        try:
            current = path.read_text()
        except OSError:
            pass
        if current == content:
            CONSOLE.success(f"Already current: {path}")
            return False
        self.backup(path)
        CONSOLE.info(f"Write: {path}")
        if not self.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f".{path.name}.installer-tmp")
            temporary.write_text(content)
            temporary.chmod(mode)
            os.replace(temporary, path)
        return True

    def copy_file(self, source: Path, destination: Path, mode: int = 0o644) -> None:
        if not source.is_file():
            raise InstallError(f"Required source file is missing: {source}")
        self.backup(destination)
        CONSOLE.info(f"Install: {destination}")
        if not self.dry_run:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            destination.chmod(mode)

    def copy_tree(self, source: Path, destination: Path) -> None:
        if not source.is_dir():
            raise InstallError(f"Required source directory is missing: {source}")
        CONSOLE.info(f"Install tree: {source.name}/ → {destination}")
        if self.dry_run:
            return
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            source,
            destination,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )

    def remove(self, path: Path) -> None:
        if not lexists(path):
            return
        self.backup(path)
        CONSOLE.info(f"Remove: {path}")
        if self.dry_run:
            return
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()

    def symlink(self, target: Path, link: Path) -> None:
        if link.is_symlink() and Path(os.readlink(link)) == target:
            CONSOLE.success(f"Already linked: {link}")
            return
        self.backup(link)
        CONSOLE.info(f"Link: {link} → {target}")
        if not self.dry_run:
            link.parent.mkdir(parents=True, exist_ok=True)
            if lexists(link):
                link.unlink()
            link.symlink_to(target)


def invoking_user() -> str:
    candidate = os.environ.get("SUDO_USER")
    if candidate and candidate != "root":
        return candidate
    return getpass.getuser()


def validate_username(username: str) -> str:
    if not USERNAME_RE.fullmatch(username):
        raise InstallError(f"Invalid Linux username: {username!r}")
    try:
        record = pwd.getpwnam(username)
    except KeyError as error:
        raise InstallError(f"Linux user does not exist: {username}") from error
    if record.pw_uid == 0:
        raise InstallError("The dashboard must not run as root; choose a normal user.")
    return username


def validate_credentials(path: Path) -> None:
    key = path / "key.pem"
    serial = path / "serial.txt"
    signature = path / "sig.bin"
    for item in (key, serial, signature):
        if not item.is_file():
            raise InstallError(f"Missing authentication file: {item}")
    serial_bytes = serial.read_bytes()
    if not HEX_SERIAL_RE.fullmatch(serial_bytes):
        raise InstallError("serial.txt must contain exactly 16 hexadecimal ASCII characters.")
    if signature.stat().st_size != 256:
        raise InstallError("sig.bin must contain exactly 256 binary bytes.")
    pem = key.read_bytes()
    if b"PRIVATE KEY-----" not in pem or len(pem) > 16384:
        raise InstallError("key.pem is not a plausible PEM private key.")
    openssl = shutil.which("openssl")
    if openssl:
        checked = subprocess.run(
            [openssl, "pkey", "-in", str(key), "-check", "-noout"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if checked.returncode:
            raise InstallError("OpenSSL rejected key.pem.")
        modulus = subprocess.run(
            [openssl, "rsa", "-in", str(key), "-noout", "-modulus"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        value = modulus.stdout.strip().partition("=")[2]
        if modulus.returncode or len(value) != 512:
            raise InstallError("key.pem must contain a 2048-bit RSA private key.")


def detect_boot_config() -> Path:
    candidates = (Path("/boot/firmware/config.txt"), Path("/boot/config.txt"))
    return next((path for path in candidates if path.exists()), candidates[0])


def configure_boot_text(text: str) -> tuple[str, bool]:
    """Return an idempotent Pi boot configuration for dwc2 peripheral mode."""
    lines = text.splitlines()
    found_otg = False
    found_dwc2 = False
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            output.append(line)
            continue
        if stripped.startswith("otg_mode="):
            if not found_otg:
                output.append("otg_mode=1")
                found_otg = True
            continue
        if stripped.startswith("dtoverlay=dwc2"):
            if "dr_mode=host" in stripped:
                raise InstallError("Boot config forces dwc2 host mode; refusing to overwrite it.")
            if not found_dwc2:
                output.append("dtoverlay=dwc2,dr_mode=peripheral")
                found_dwc2 = True
            continue
        output.append(line)
    additions: list[str] = []
    if not found_otg:
        additions.append("otg_mode=1")
    if not found_dwc2:
        additions.append("dtoverlay=dwc2,dr_mode=peripheral")
    if additions:
        if output and output[-1].strip():
            output.append("")
        output.append("# DualSense to PS4 USB bridge")
        output.extend(additions)
    result = "\n".join(output).rstrip() + "\n"
    return result, result != text


def platform_summary() -> tuple[str, str, str]:
    try:
        model = Path("/proc/device-tree/model").read_bytes().rstrip(b"\0").decode()
    except OSError:
        model = platform.platform()
    os_name = "unknown"
    try:
        fields = {}
        for line in Path("/etc/os-release").read_text().splitlines():
            key, _, value = line.partition("=")
            fields[key] = value.strip('"')
        os_name = fields.get("PRETTY_NAME", "unknown")
    except OSError:
        pass
    return model, os_name, platform.machine()


def preflight(config: InstallerConfig, *, mutate: bool, dry_run: bool) -> None:
    validate_username(config.target_user)
    validate_credentials(config.credentials)
    required = (
        SOURCE_ROOT / "bridge" / "ffsds4_dualsense_bridge.py",
        SOURCE_ROOT / "bridge" / "make_ds4key.py",
        SOURCE_ROOT / "dashboard" / "app.py",
        SOURCE_ROOT / "dashboard" / "controller_test_server.py",
        SOURCE_ROOT / "dashboard" / "requirements.txt",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise InstallError("Repository is incomplete:\n" + "\n".join(missing))
    if mutate and os.geteuid() != 0 and not dry_run:
        raise InstallError("Installation requires root. Run ./install.sh so it can invoke sudo.")
    model, os_name, machine = platform_summary()
    CONSOLE.info(f"Model: {model}")
    CONSOLE.info(f"OS: {os_name}")
    CONSOLE.info(f"Architecture: {machine}")
    if not config.skip_platform_check and "Raspberry Pi Zero 2 W" not in model:
        raise InstallError(
            "This installer targets Raspberry Pi Zero 2 W. Use --skip-platform-check only after confirming USB gadget support."
        )
    if not config.skip_platform_check and machine not in ("aarch64", "arm64"):
        raise InstallError("The validated setup requires a 64-bit Raspberry Pi OS image.")
    if mutate and not Path("/run/systemd/system").exists() and not dry_run:
        raise InstallError("systemd is not running on this system.")


def bridge_unit() -> str:
    return f"""[Unit]
Description=Authenticated PS4 controller bridge based on ffsds4
After=local-fs.target bluetooth.target sys-kernel-config.mount
Wants=bluetooth.target
Conflicts=ps4-full-bridge.service ps4-controller-gadget.service ps4-controller-bridge.service raspberry-pi-usb-ecm-gadget.service usb-gadget.service

[Service]
Type=simple
Group=ps4bridge
SupplementaryGroups=input
RuntimeDirectory=ps4-bridge
RuntimeDirectoryMode=0770
Environment=PYTHONPATH={FFSDS4_ROOT}
Environment=PS4_INPUT_GATE=/run/ps4-bridge/input-enabled
ExecStart={INSTALL_ROOT}/.venv/bin/python {INSTALL_ROOT}/bridge/ffsds4_dualsense_bridge.py --aligned --log-feedback --forward-rumble --ds4key {AUTH_ROOT}/ds4key.bin
Restart=on-failure
RestartSec=2
KillSignal=SIGINT
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
"""


def dashboard_unit(config: InstallerConfig) -> str:
    return f"""[Unit]
Description=PS5 controller Bluetooth dashboard
After=bluetooth.service ps4-ffsds4-bridge.service

[Service]
Type=simple
User={config.target_user}
SupplementaryGroups=ps4bridge input
Environment=HOME={config.target_home}
WorkingDirectory={INSTALL_ROOT}/dashboard
ExecStart={INSTALL_ROOT}/.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def tester_unit(config: InstallerConfig) -> str:
    return f"""[Unit]
Description=PS5 controller live input tester
After=bluetooth.service

[Service]
Type=simple
User={config.target_user}
SupplementaryGroups=input
Environment=HOME={config.target_home}
WorkingDirectory={INSTALL_ROOT}/dashboard
ExecStart={INSTALL_ROOT}/.venv/bin/python controller_test_server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def control_script() -> str:
    return """#!/bin/sh
set -eu
GATE=/run/ps4-bridge/input-enabled
case "${1:-}" in
  status)
    systemctl --no-pager --full status ps4-ffsds4-bridge.service ps5-controller-dashboard.service ps5-controller-tester.service
    ;;
  inputs-on)
    test -e "$GATE" || { echo "bridge runtime gate is unavailable" >&2; exit 1; }
    printf '1\n' >"$GATE"
    ;;
  inputs-off)
    test -e "$GATE" || { echo "bridge runtime gate is unavailable" >&2; exit 1; }
    printf '0\n' >"$GATE"
    ;;
  restart)
    systemctl restart ps4-ffsds4-bridge.service
    ;;
  logs)
    exec journalctl -u ps4-ffsds4-bridge.service -f
    ;;
  *)
    echo 'usage: ps4-bridge-control {status|inputs-on|inputs-off|restart|logs}' >&2
    exit 2
    ;;
esac
"""


def install_dependencies(runner: Runner, dashboard: bool) -> None:
    packages = [
        "bluez", "git", "openssl", "python3-venv",
        "python3-pycryptodome", "python3-evdev", "libaio1t64", "libaio-dev", "python3-yappi",
    ]
    if dashboard:
        packages.append("nginx")
    runner.run(["apt-get", "update"])
    runner.run(["apt-get", "install", "-y", *packages])


def install_group(runner: Runner, config: InstallerConfig) -> None:
    if "ps4bridge" not in {entry.gr_name for entry in grp.getgrall()}:
        runner.run(["groupadd", "--system", "ps4bridge"])
    else:
        CONSOLE.success("System group exists: ps4bridge")
    runner.run(["usermod", "-a", "-G", "ps4bridge,input", config.target_user])


def install_sources(runner: Runner) -> None:
    runner.copy_tree(SOURCE_ROOT / "bridge", INSTALL_ROOT / "bridge")
    runner.copy_tree(SOURCE_ROOT / "dashboard", INSTALL_ROOT / "dashboard")
    for filename in ("README.md", "SECURITY.md", "THIRD_PARTY_NOTICES.md", "LICENSE"):
        runner.copy_file(SOURCE_ROOT / filename, INSTALL_ROOT / filename)
    runner.copy_file(SOURCE_ROOT / "installer.py", INSTALL_ROOT / "installer.py", 0o755)
    runner.copy_file(SOURCE_ROOT / "install.sh", INSTALL_ROOT / "install.sh", 0o755)


def install_ffsds4(runner: Runner) -> None:
    if FFSDS4_ROOT.exists() and not (FFSDS4_ROOT / ".git").is_dir() and not runner.dry_run:
        raise InstallError(f"{FFSDS4_ROOT} exists but is not a Git checkout; refusing to overwrite it.")
    if FFSDS4_ROOT.exists():
        runner.run(["git", "-C", str(FFSDS4_ROOT), "fetch", "--depth", "1", "origin", FFSDS4_REVISION])
    else:
        runner.run(["git", "clone", "--filter=blob:none", "https://github.com/dogtopus/ffsds4.git", str(FFSDS4_ROOT)])
        runner.run(["git", "-C", str(FFSDS4_ROOT), "fetch", "--depth", "1", "origin", FFSDS4_REVISION])
    runner.run(["git", "-C", str(FFSDS4_ROOT), "checkout", "--detach", FFSDS4_REVISION])


def install_python(runner: Runner, dashboard: bool) -> None:
    venv = INSTALL_ROOT / ".venv"
    runner.run(["python3", "-m", "venv", "--system-site-packages", str(venv)])
    # Debian 13 exposes setuptools as an incomplete namespace package through
    # system-site-packages. Install a real Python 3.13-compatible backend before
    # asking the setup.py-based functionfs 0.9.2 release for metadata.
    runner.run([
        str(venv / "bin" / "pip"), "install", "--upgrade",
        f"setuptools=={SETUPTOOLS_VERSION}", "wheel",
    ])
    packages = ["functionfs==0.9.2", "sty==1.0.6"]
    if dashboard:
        packages.append("streamlit>=1.48,<2")
    runner.run([
        str(venv / "bin" / "pip"), "install", "--upgrade",
        *packages,
    ])


def install_credentials(runner: Runner, config: InstallerConfig) -> None:
    CONSOLE.info("Installing root-only authentication bundle (contents will not be displayed)")
    if not runner.dry_run:
        AUTH_ROOT.mkdir(parents=True, exist_ok=True)
        AUTH_ROOT.chmod(0o700)
    for filename in ("key.pem", "serial.txt", "sig.bin"):
        runner.copy_file(config.credentials / filename, AUTH_ROOT / filename, 0o600)
    runner.run([
        str(INSTALL_ROOT / ".venv" / "bin" / "python"),
        str(INSTALL_ROOT / "bridge" / "make_ds4key.py"),
        str(AUTH_ROOT),
        str(AUTH_ROOT / "ds4key.bin"),
    ])
    if not runner.dry_run:
        (AUTH_ROOT / "ds4key.bin").chmod(0o600)


def install_services(runner: Runner, config: InstallerConfig) -> None:
    runner.write_text(SYSTEMD_ROOT / "ps4-ffsds4-bridge.service", bridge_unit())
    if config.install_dashboard:
        runner.write_text(SYSTEMD_ROOT / "ps5-controller-dashboard.service", dashboard_unit(config))
        runner.write_text(SYSTEMD_ROOT / "ps5-controller-tester.service", tester_unit(config))
    runner.write_text(CONTROL_PATH, control_script(), 0o755)
    runner.write_text(MODULES_LOAD, "libcomposite\n")
    runner.run(["modprobe", "libcomposite"])
    runner.run(["systemctl", "daemon-reload"])


def install_nginx(runner: Runner) -> None:
    runner.copy_file(
        SOURCE_ROOT / "dashboard" / "nginx-ps5-controller-dashboard.conf",
        NGINX_AVAILABLE,
    )
    runner.remove(NGINX_DEFAULT)
    runner.symlink(NGINX_AVAILABLE, NGINX_ENABLED)
    runner.run(["nginx", "-t"])


def enable_services(runner: Runner, dashboard: bool, *, start_bridge: bool) -> None:
    for conflicting in (
        "ps4-full-bridge.service", "ps4-controller-gadget.service",
        "ps4-controller-bridge.service", "raspberry-pi-usb-ecm-gadget.service",
        "usb-gadget.service",
    ):
        runner.run(["systemctl", "disable", "--now", conflicting], check=False)
    runner.run(["systemctl", "enable", "--now", "bluetooth.service"])
    if start_bridge:
        runner.run(["systemctl", "enable", "--now", "ps4-ffsds4-bridge.service"])
    else:
        # A newly enabled dwc2 overlay does not expose a UDC until reboot.
        # Enable the bridge for that boot without creating a misleading failure.
        runner.run(["systemctl", "enable", "ps4-ffsds4-bridge.service"])
    if dashboard:
        runner.run(["systemctl", "enable", "--now", "ps5-controller-dashboard.service", "ps5-controller-tester.service", "nginx.service"])


def defer_services(runner: Runner, dashboard: bool) -> None:
    """Leave installed units dormant for an external mode manager."""
    units = ["ps4-ffsds4-bridge.service"]
    if dashboard:
        units.extend(("ps5-controller-dashboard.service", "ps5-controller-tester.service"))
    runner.run(["systemctl", "disable", "--now", *units], check=False)
    runner.run(["systemctl", "enable", "--now", "bluetooth.service"])


def perform_install(config: InstallerConfig, runner: Runner) -> None:
    CONSOLE.banner()
    CONSOLE.heading("Preflight")
    preflight(config, mutate=True, dry_run=runner.dry_run)
    CONSOLE.success("Credentials have the expected format and RSA structure")
    if runner.dry_run:
        CONSOLE.warning("Dry-run mode: no files, packages, services, or boot settings will change")

    total = 10
    CONSOLE.step(1, total, "Install operating-system dependencies")
    install_dependencies(runner, config.install_dashboard)

    CONSOLE.step(2, total, "Create the restricted runtime-sharing group")
    install_group(runner, config)

    CONSOLE.step(3, total, "Back up and configure USB peripheral boot mode")
    reboot_required = False
    if config.configure_boot:
        boot_path = detect_boot_config()
        original = boot_path.read_text() if boot_path.exists() else ""
        updated, reboot_required = configure_boot_text(original)
        runner.write_text(boot_path, updated)
    else:
        CONSOLE.warning("Boot configuration skipped; confirm dwc2 peripheral mode manually")

    CONSOLE.step(4, total, "Install bridge and dashboard source")
    install_sources(runner)

    CONSOLE.step(5, total, "Fetch and pin the ffsds4 protocol implementation")
    install_ffsds4(runner)

    CONSOLE.step(6, total, "Create the isolated Python environment")
    install_python(runner, config.install_dashboard)

    CONSOLE.step(7, total, "Validate and install authentication credentials")
    install_credentials(runner, config)

    CONSOLE.step(8, total, "Render and install systemd services")
    install_services(runner, config)

    CONSOLE.step(9, total, "Configure the port-80 dashboard")
    if config.install_dashboard:
        install_nginx(runner)
    else:
        CONSOLE.info("Dashboard installation skipped")

    CONSOLE.step(10, total, "Enable services and verify startup")
    if config.defer_activation:
        defer_services(runner, config.install_dashboard)
        CONSOLE.info("PS4 services installed but left dormant for a mode manager")
    else:
        enable_services(runner, config.install_dashboard, start_bridge=not reboot_required)

    print()
    if runner.dry_run:
        CONSOLE.success("Dry-run completed; review the plan above")
        return
    CONSOLE.success("Installation completed")
    CONSOLE.info(f"Backups: {runner.backup_root}")
    CONSOLE.info("Dashboard: http://<pi-ip>/")
    CONSOLE.info("Control: sudo ps4-bridge-control status")
    if reboot_required:
        CONSOLE.warning("USB boot configuration changed. Reboot once before connecting the PS4.")
        CONSOLE.info("Run: sudo reboot")
    else:
        CONSOLE.success("USB boot configuration was already present; no installer-requested reboot")


def unit_state(unit: str) -> tuple[str, str]:
    def query(command: str) -> str:
        result = subprocess.run(
            ["systemctl", command, unit], text=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=False,
        )
        return result.stdout.strip() or "not-found"
    return query("is-enabled"), query("is-active")


def show_status() -> int:
    CONSOLE.banner()
    CONSOLE.heading("Installation status")
    model, os_name, machine = platform_summary()
    CONSOLE.info(f"{model} · {os_name} · {machine}")
    units = ["ps4-ffsds4-bridge.service", "ps5-controller-dashboard.service", "ps5-controller-tester.service", "nginx.service", "bluetooth.service"]
    print()
    print(f"  {'SERVICE':38} {'BOOT':12} {'NOW':12}")
    print(f"  {'─' * 38} {'─' * 12} {'─' * 12}")
    for unit in units:
        enabled, active = unit_state(unit)
        active_text = CONSOLE.paint(active, Style.GREEN if active == "active" else Style.YELLOW)
        print(f"  {unit:38} {enabled:12} {active_text}")
    print()
    checks = [
        ("Application", INSTALL_ROOT / "bridge" / "ffsds4_dualsense_bridge.py"),
        ("Upstream ffsds4", FFSDS4_ROOT / "ffsds4lib" / "ds4.py"),
        ("Derived credential", AUTH_ROOT / "ds4key.bin"),
        ("Runtime input gate", Path("/run/ps4-bridge/input-enabled")),
    ]
    failed = False
    for label, path in checks:
        if path.exists():
            CONSOLE.success(f"{label}: {path}")
        else:
            CONSOLE.warning(f"{label}: missing ({path})")
            failed = True
    try:
        gate = Path("/run/ps4-bridge/input-enabled").read_text().strip()
        CONSOLE.info(f"PS4 inputs: {'enabled' if gate != '0' else 'blocked (neutral)'}")
    except OSError:
        pass
    return 1 if failed else 0


def uninstall(runner: Runner, confirmed: bool) -> None:
    if not confirmed:
        raise InstallError("Uninstall requires --yes or interactive confirmation.")
    if os.geteuid() != 0 and not runner.dry_run:
        raise InstallError("Uninstall requires root.")
    CONSOLE.banner()
    CONSOLE.warning("Removing services and application files; credentials and boot settings will be preserved")
    units = ("ps4-ffsds4-bridge.service", "ps5-controller-dashboard.service", "ps5-controller-tester.service")
    for unit in units:
        runner.run(["systemctl", "disable", "--now", unit], check=False)
    for unit in units:
        runner.remove(SYSTEMD_ROOT / unit)
    runner.remove(NGINX_ENABLED)
    runner.remove(NGINX_AVAILABLE)
    runner.remove(CONTROL_PATH)
    runner.remove(MODULES_LOAD)
    runner.remove(INSTALL_ROOT)
    runner.run(["systemctl", "daemon-reload"])
    runner.run(["systemctl", "restart", "nginx.service"], check=False)
    CONSOLE.success("Application removed")
    CONSOLE.info(f"Preserved credentials: {AUTH_ROOT}")
    CONSOLE.info(f"Preserved upstream source: {FFSDS4_ROOT}")
    CONSOLE.info(f"Backups: {runner.backup_root}")


def collect_config(args: argparse.Namespace, interactive: bool) -> InstallerConfig:
    default_user = args.target_user or invoking_user()
    if interactive:
        username = CONSOLE.prompt("Dashboard Linux user", default_user)
        credential_default = str(args.credentials or (SOURCE_ROOT.parent / "ps4-controller-auth"))
        credential_path = Path(CONSOLE.prompt("Directory containing key.pem, serial.txt, and sig.bin", credential_default)).expanduser()
        dashboard = CONSOLE.confirm("Install the Streamlit dashboard and nginx on port 80?", True)
        configure_boot = CONSOLE.confirm("Configure dwc2 USB peripheral mode at boot?", True)
    else:
        username = default_user
        if not args.credentials:
            raise InstallError("--credentials is required in non-interactive mode.")
        credential_path = args.credentials.expanduser()
        dashboard = not args.no_dashboard
        configure_boot = not args.no_boot_config
    return InstallerConfig(
        target_user=validate_username(username),
        credentials=credential_path.resolve(),
        install_dashboard=dashboard,
        configure_boot=configure_boot,
        skip_platform_check=args.skip_platform_check,
        defer_activation=args.defer_activation,
    )


def interactive_main(args: argparse.Namespace) -> int:
    while True:
        CONSOLE.banner()
        action = CONSOLE.menu("Main menu", (
            ("install", "Install or repair the complete bridge"),
            ("status", "Show installation and service status"),
            ("validate", "Validate an authentication bundle"),
            ("uninstall", "Uninstall services (preserve credentials)"),
            ("exit", "Exit"),
        ))
        if action == "exit":
            return 0
        if action == "status":
            show_status()
            input("\n  Press Enter to return to the menu…")
            continue
        if action == "validate":
            path = Path(CONSOLE.prompt("Authentication directory", str(SOURCE_ROOT.parent / "ps4-controller-auth"))).expanduser()
            validate_credentials(path)
            CONSOLE.success("Credential files have valid sizes, encoding, and RSA structure")
            input("\n  Press Enter to return to the menu…")
            continue
        if action == "uninstall":
            CONSOLE.warning("This removes installed application files and services, but preserves credentials and boot configuration.")
            phrase = CONSOLE.prompt("Type UNINSTALL to continue")
            if phrase == "UNINSTALL":
                uninstall(Runner(args.dry_run), True)
                return 0
            CONSOLE.info("Uninstall cancelled")
            continue
        config = collect_config(args, True)
        print()
        CONSOLE.heading("Installation summary")
        CONSOLE.info(f"Dashboard user: {config.target_user}")
        CONSOLE.info(f"Credentials: {config.credentials}")
        CONSOLE.info(f"Dashboard: {'yes' if config.install_dashboard else 'no'}")
        CONSOLE.info(f"USB boot configuration: {'yes' if config.configure_boot else 'no'}")
        if not CONSOLE.confirm("Proceed with installation?", False):
            CONSOLE.info("Installation cancelled")
            continue
        perform_install(config, Runner(args.dry_run))
        return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install and manage the authenticated DualSense-to-PS4 bridge on Raspberry Pi Zero 2 W.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("action", nargs="?", choices=("install", "repair", "status", "validate", "uninstall"), help="Action; omit for the interactive TUI")
    parser.add_argument("--target-user", help="Normal Linux user that runs the dashboard")
    parser.add_argument("--credentials", type=Path, help="Directory containing key.pem, serial.txt, and sig.bin")
    parser.add_argument("--dry-run", action="store_true", help="Print the complete plan without changing the system")
    parser.add_argument("--yes", action="store_true", help="Confirm a non-interactive install or uninstall")
    parser.add_argument("--no-dashboard", action="store_true", help="Do not install Streamlit, the live tester, or nginx")
    parser.add_argument("--no-boot-config", action="store_true", help="Do not edit Raspberry Pi boot configuration")
    parser.add_argument("--skip-platform-check", action="store_true", help="Allow unsupported hardware after manual USB gadget verification")
    parser.add_argument("--defer-activation", action="store_true", help="Install units without enabling or starting them; intended for an external mode manager")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    global CONSOLE
    CONSOLE = Console(color=False if args.no_color else None)
    try:
        if args.action is None:
            if not sys.stdin.isatty():
                raise InstallError("No interactive terminal detected. Specify an action such as install, status, or validate.")
            return interactive_main(args)
        if args.action == "status":
            return show_status()
        if args.action == "validate":
            if not args.credentials:
                raise InstallError("validate requires --credentials DIR")
            validate_credentials(args.credentials.expanduser().resolve())
            CONSOLE.success("Credential files have valid sizes, encoding, and RSA structure")
            return 0
        if args.action == "uninstall":
            uninstall(Runner(args.dry_run), args.yes)
            return 0
        if not args.yes and not sys.stdin.isatty():
            raise InstallError("Non-interactive installation requires --yes.")
        config = collect_config(args, interactive=False)
        if not args.yes and not CONSOLE.confirm("Proceed with installation?", False):
            return 0
        perform_install(config, Runner(args.dry_run))
        return 0
    except KeyboardInterrupt:
        print()
        CONSOLE.warning("Cancelled by user")
        return 130
    except InstallError as error:
        print()
        CONSOLE.error(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
