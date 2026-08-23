# DualSense to authenticated PS4 USB bridge

Turn a Raspberry Pi Zero 2 W into a wired, PS4-authenticated game controller,
using a Bluetooth DualSense as the physical input device. The Pi remains
enumerated and authenticated even when the DualSense is off, and sends a
neutral controller state until Bluetooth input becomes available.

> [!IMPORTANT]
> This project does not contain controller authentication credentials. Use
> only a `key.pem`, `serial.txt`, and `sig.bin` bundle legally obtained from a
> controller you own. Never commit those files or the derived `ds4key.bin`.

## What works

- Bluetooth pairing, trust, reconnect, and connection status for DualSense.
- Authenticated third-party PS4 controller emulation over USB FunctionFS.
- Face buttons, D-pad, sticks, triggers, shoulder buttons, PS, Create,
  Options, L3/R3, and touchpad click.
- One- and two-finger DualSense touch contacts translated to native DS4 touch
  frames, including contact IDs, release events, and `1920×1080` to
  `1920×942` coordinate scaling.
- PS4 game vibration forwarded from DS4 output report `0x05` to the DualSense
  light and heavy motors.
- Continuous neutral USB reports when the DualSense is disconnected.
- PS4 authentication beyond the usual eight-minute grace period.
- Web dashboard on port 80 with low-latency button, stick, trigger, touchpad,
  and manual vibration tests.
- Runtime input gate: block all PS4 inputs without disconnecting USB or
  interrupting authentication.
- Persistent systemd startup; the input gate defaults to **enabled** on every
  boot.
- Optional transactional MR Star/PS4 integration with USB ownership guards,
  rollback, a local-only PS4 hotspot, temporary normal-Wi-Fi override, shared
  port-80 routing, and a mode-aware e-ink display.
- The earlier experimental bridge modes remain in the repository for recovery
  and comparison; the installer deploys only the validated authenticated mode.

## Quick install on another Pi Zero 2 W

Copy or clone this repository onto a fresh 64-bit Raspberry Pi OS installation,
then run:

```sh
cd ps4-full-bridge
./install.sh
```

The terminal installer provides a guided menu for:

1. Complete installation or repair.
2. Service and file status.
3. Authentication-bundle validation.
4. Conservative uninstall while preserving credentials and boot settings.

It detects the Pi model and dashboard user, validates the three credential
files without displaying them, installs dependencies, pins ffsds4, configures
USB peripheral mode, renders portable systemd units, configures nginx, enables
boot persistence, and reports whether a reboot is required.

Because only one gadget can own the Pi's USB device controller, the installer
disables the known `raspberry-pi-usb-ecm-gadget.service` when present. It does
not alter unrelated Bluetooth services or projects.

Preview every operation without making a change:

```sh
./install.sh install --dry-run --yes \
  --target-user "$USER" \
  --credentials /path/to/ps4-controller-auth
```

For automated image provisioning:

```sh
sudo ./install.sh install --yes \
  --target-user pi \
  --credentials /secure/path/ps4-controller-auth
```

Other useful commands:

```sh
./install.sh status
./install.sh validate --credentials /secure/path/ps4-controller-auth
sudo ./install.sh repair --yes --target-user pi \
  --credentials /secure/path/ps4-controller-auth
sudo ./install.sh uninstall --yes
```

For a Pi that also runs MR Star with USB Ethernet, see
[`integration/README.md`](integration/README.md). That setup installs both
projects independently and uses `pi-project-mode` for guarded, boot-persistent
USB and service switching.

The installer stores replaced files under
`/var/backups/dualsense-ps4-bridge/<timestamp>/`. It never reboots
automatically and uninstall deliberately preserves `/etc/ps4-controller-auth`,
`/opt/ffsds4`, and the Pi boot configuration.

If the installer adds USB peripheral mode for the first time, it enables the
bridge for the next boot but does not attempt to start it before the UDC exists.

## Architecture

```mermaid
flowchart LR
    DS["DualSense<br/>Bluetooth"] --> EV0["event0<br/>buttons + axes"]
    DS --> EV2["event2<br/>two-contact touchpad"]
    EV0 --> AD["DualSense adapter"]
    EV2 --> AD
    AD --> FFS["ffsds4<br/>reports + RSA auth"]
    FFS --> USB["FunctionFS / ConfigFS"]
    USB --> HOST["PS4 or USB host"]
    HOST -->|"DS4 output 0x05"| FB["Rumble forwarder"]
    FB --> DS
    UI["Streamlit dashboard"] --> GATE["Runtime input gate"]
    UI --> TEST["Live input + vibration tests"]
    UI --> MODE["Fixed mode/network commands"]
    GATE --> AD
```

Switching the runtime gate off immediately sends a neutral report, including
released touch contacts, while the USB device stays connected and continues to
answer authentication requests. Dashboard mode/network controls are present
only when the optional dual-project integration is installed; they invoke a
small fixed sudo command allowlist and cannot execute arbitrary commands.

## Repository layout

```text
.
├── bridge/       # Primary ffsds4 adapter and credential converter
├── dashboard/    # Bluetooth UI, live tester, and nginx configuration
├── examples/     # Reference deployment files for manual installations
├── integration/  # MR Star/PS4 mode manager, hotspot, USB ECM, and handoff guide
├── legacy/       # Retained experimental bridge and recovery tools
├── tests/        # Installer and legacy protocol tests
├── install.sh    # Runnable sudo-aware launcher
├── installer.py  # Dependency-free interactive TUI and automation CLI
├── LICENSE
└── THIRD_PARTY_NOTICES.md
```

## Tested platform

- Raspberry Pi Zero 2 W
- Debian 13 (Trixie), 64-bit
- Linux `dwc2` in USB peripheral mode
- Python 3.13
- DualSense connected through BlueZ
- PlayStation 4 and laptop USB hosts

Other Pi boards require a USB controller and connector that support USB device
mode. A power-only connector or host-only USB port cannot provide the gadget
connection.

## Prerequisites

The tested installation uses:

```sh
sudo apt install bluez git nginx python3-venv python3-pycryptodome \
  python3-evdev libaio1t64 libaio-dev python3-yappi
```

USB peripheral mode must be enabled at boot. On the tested Pi:

```ini
# /boot/firmware/config.txt
otg_mode=1
dtoverlay=dwc2,dr_mode=peripheral
```

Do not copy these lines blindly to a different Pi model; confirm its supported
OTG configuration first.

## Authentication files

Place the three source files outside the repository:

```text
/etc/ps4-controller-auth/
├── key.pem      # 2048-bit RSA private key
├── serial.txt   # exactly 16 hexadecimal ASCII characters
└── sig.bin      # exactly 256 binary bytes
```

Protect them and build the combined ffsds4 key block:

```sh
sudo chown -R root:root /etc/ps4-controller-auth
sudo chmod 700 /etc/ps4-controller-auth
sudo chmod 600 /etc/ps4-controller-auth/*
sudo python3 bridge/make_ds4key.py \
  /etc/ps4-controller-auth \
  /etc/ps4-controller-auth/ds4key.bin
```

The converter validates sizes and RSA structure, pads and decodes the GP2040-CE
serial representation, and writes the 1,424-byte result atomically with mode
`0600`. It never prints private key material.

## ffsds4 dependency

The authenticated mode is pinned to
[`dogtopus/ffsds4` commit `0827203`](https://github.com/dogtopus/ffsds4/tree/0827203660f59dfa80e36f9accf4aef0ea90a05e):

```sh
sudo git clone https://github.com/dogtopus/ffsds4.git /opt/ffsds4
sudo git -C /opt/ffsds4 checkout 0827203660f59dfa80e36f9accf4aef0ea90a05e

python3 -m venv --system-site-packages ~/.venvs/ffsds4
~/.venvs/ffsds4/bin/pip install functionfs==0.9.2 sty==1.0.6
```

The interactive installer renders portable units under
`/etc/systemd/system`. Generic manual-deployment examples are kept under
[`examples/systemd/`](examples/systemd/); use the installer to render the
correct account and paths for a deployment.

## Dashboard

Install the dashboard dependencies:

```sh
python3 -m venv ~/.venvs/ps5-controller-ui
~/.venvs/ps5-controller-ui/bin/pip install -r dashboard/requirements.txt
```

The installer selects the dashboard account, installs application files under
`/opt/dualsense-ps4-bridge`, and grants only the required `ps4bridge` and
Linux `input` group access. The checked-in dashboard service files use a
generic `pi` account and live under `examples/systemd/`; the installer renders
production units for the selected account.

With nginx configured from
[`dashboard/nginx-ps5-controller-dashboard.conf`](dashboard/nginx-ps5-controller-dashboard.conf),
open:

```text
http://<pi-ip>/
```

Hold **PS + Create** to put the DualSense into pairing mode, scan for nearby
devices, then pair, trust, and connect it.

### Live controller and vibration tests

Start **Live controller test** to inspect buttons, triggers, sticks, and up to
two touch contacts without changing the PS4 report path. The touch surface uses
the DualSense's native `1920×1080` coordinate space. The manual vibration
buttons send short light-motor, heavy-motor, or combined effects directly to
the connected controller; they are independent of automatic PS4 rumble
forwarding.

### PS4 USB input toggle

The sidebar toggle writes a runtime-only state to:

```text
/run/ps4-bridge/input-enabled
```

- **On:** DualSense state is forwarded to USB.
- **Off:** the bridge sends neutral reports and ignores controller input.
- **Reboot/service restart:** the runtime directory is recreated and defaults
  to On.

The toggle does not unbind the USB gadget, stop authentication, or power off
Bluetooth.

### Dual-project sidebar controls

When [`integration/`](integration/README.md) is installed, the sidebar can:

- switch transactionally between PS4 bridge and MR Star;
- replace the PS4 management hotspot with normal Wi-Fi for the current session;
- restore the hotspot without changing the selected project mode.

The normal-Wi-Fi override is intentionally temporary. Rebooting, leaving PS4
mode, or re-entering PS4 mode always restores the hotspot-first default.

## Services and mode control

For a standalone PS4-only installation, the normal persistent services are:

```text
ps4-ffsds4-bridge.service
ps5-controller-dashboard.service
ps5-controller-tester.service
nginx.service
bluetooth.service
```

For the combined MR Star/PS4 installation, individual project units remain
disabled for direct boot. `pi-project-mode.service` is the sole boot owner and
starts only the selected mode. Useful commands are:

```sh
pi-project-mode status
sudo pi-project-mode ps4
sudo pi-project-mode mr-star
sudo pi-project-mode ps4-wifi      # temporary normal Wi-Fi in PS4 mode
sudo pi-project-mode ps4-hotspot   # restore hotspot in the current session
```

PS4 mode defaults to the local-only `ShubhPi-PS4` hotspot at `10.0.0.1` with
two DHCP leases. It deliberately offers no DNS, gateway, forwarding, or
Internet access. MR Star uses the same address on USB ECM instead; the two
interfaces never own it simultaneously. See the detailed
[dual-project handoff and safety guide](integration/PI_PROJECTS_HANDOFF.md)
before adding another mode or service.

The source tree retains the original mode helper for an existing multi-mode
deployment. It is not installed by the portable TUI because the legacy modes
have different dependencies and are not part of the clean-image path:

```sh
sudo legacy/ps4-mode ffsds4  # primary authenticated mode; persists after reboot
sudo legacy/ps4-mode full    # earlier experimental FunctionFS implementation
sudo legacy/ps4-mode basic   # original laptop-tested kernel HID bridge
sudo legacy/ps4-mode status
```

Only one USB gadget mode should be active at a time.

## Verification and troubleshooting

Useful checks:

```sh
systemctl status ps4-ffsds4-bridge.service
journalctl -u ps4-ffsds4-bridge.service -f
bluetoothctl devices Connected
cat /sys/class/udc/*/state
cat /run/ps4-bridge/input-enabled
pi-project-mode status              # combined installation only
```

### Works initially, then freezes after about eight minutes

The PS4 accepted input during its grace period but rejected authentication.
Check the serial representation and confirm that all three credential files
came from the same controller. `serial.txt` is hexadecimal text, not the final
16-byte binary identity field; `make_ds4key.py` performs that conversion.

### Controller disconnect leaves the last direction on screen

First check whether the Pi is still submitting reports. If the failure occurs
at roughly eight minutes, it is normally an authentication rejection rather
than an evdev disconnect problem. With valid authentication, disconnecting the
DualSense produces a neutral USB state.

### Dashboard toggle changes but input does not

Check permissions and the bridge log:

```sh
stat /run/ps4-bridge/input-enabled
journalctl -u ps4-ffsds4-bridge.service --since "2 minutes ago"
```

The runtime directory should be writable by the dashboard account's group.

### Touchpad or vibration does not reach the PS4

Confirm that both evdev nodes are present and that the bridge has `input` group
access:

```sh
grep -A8 -B2 -E 'DualSense.*(Touchpad)?' /proc/bus/input/devices
systemctl show ps4-ffsds4-bridge.service -p SupplementaryGroups
journalctl -u ps4-ffsds4-bridge.service --since "2 minutes ago"
```

Touch input normally appears on a dedicated event node while buttons and axes
use the main controller node. PS4 vibration requires the service to start the
bridge with `--forward-rumble`.

## Tests

The legacy protocol tests are dependency-free:

```sh
python3 -m unittest discover -s tests -v
```

For the primary mode, also verify on real hardware:

1. USB enumeration and PS-button login.
2. Every mapped control and neutral state after Bluetooth disconnect.
3. One- and two-finger touch movement, release, and physical touchpad click.
4. Light/heavy manual vibration and vibration generated by a PS4 game.
5. Input-gate Off/On behavior without USB re-enumeration.
6. Continuous operation for more than ten minutes.
7. Cold boot with the DualSense initially disconnected.
8. On a combined installation, both mode transitions, hotspot and temporary
   Wi-Fi management, rollback, port 80, direct USB Ethernet, and one reboot in
   each selected mode.

## Security

- Authentication files stay root-owned and outside the repository.
- The derived `ds4key.bin` is equally sensitive and must remain mode `0600`.
- The web UI cannot read credentials. Privileged integration actions are
  restricted to four exact `pi-project-mode` commands through sudoers.
- The hotspot template contains only a derived-PSK placeholder. Never commit
  the plaintext passphrase or the installed `/etc/pi-project-hotspot` files.
- Do not expose the dashboard directly to the public internet.
- See [SECURITY.md](SECURITY.md) before publishing logs or filing an issue.

## License and attribution

The ffsds4-based integration is licensed under GPL-3.0-or-later. The earlier
GP2040-CE-derived descriptor assets retain their MIT attribution. See
[LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
