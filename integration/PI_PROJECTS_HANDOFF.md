# Raspberry Pi dual-project handoff and safety guide

This document describes the working MR Star/PS4 architecture. Give it to any
developer or LLM before adding, removing, or changing a project on this Pi.
The central constraint is that the Pi has one USB device controller (UDC) and
shared Bluetooth, networking, nginx, and e-ink hardware. New projects must be
integrated through the mode manager rather than claiming those resources
independently.

The paths below describe the current installation account, `shubh`. A fresh
installation may use another account rendered by the installers.

## 1. Filesystem and credential boundaries

The active project directories are:

- `/home/shubh/mr-star-pi` — MR Star BLE light controller and the shared,
  mode-aware e-ink service.
- `/home/shubh/ps4-full-bridge` — editable PS4 bridge source and integration
  assets.
- `/home/shubh/other` — archived experiments and the installed Waveshare/Bjorn
  driver used by the e-ink service. It is not an active project mode.

The installed PS4 runtime is separate from the editable source:

- `/opt/dualsense-ps4-bridge` — deployed bridge and dashboard.
- `/opt/ffsds4` — pinned upstream ffsds4 checkout.
- `/etc/ps4-controller-auth/ds4key.bin` — root-owned controller credential.

Never copy authentication files, Wi-Fi profiles, the installed hotspot
configuration, webhook secrets, or runtime state into a repository or log.

## 2. Mode-manager ownership

`/etc/pi-project-mode` contains exactly `mr-star` or `ps4`.
`pi-project-mode.service` is the only boot owner and runs:

```text
/usr/local/sbin/pi-project-mode apply
```

Operational commands are:

```sh
pi-project-mode status
sudo pi-project-mode mr-star
sudo pi-project-mode ps4
sudo pi-project-mode ps4-wifi
sudo pi-project-mode ps4-hotspot
sudo pi-project-mode apply
```

Do not enable individual project services for direct boot. They are
intentionally disabled and started or stopped transactionally by the mode
manager. Both Streamlit sidebars use only fixed commands allowed by
`/etc/sudoers.d/pi-project-mode-ui`; never replace this with arbitrary sudo.

## 3. Shared services

These services remain active in both modes:

| Service | Responsibility |
|---|---|
| `nginx.service` | Public port-80 proxy to the active dashboard backend |
| `mr-star-eink.service` | Shared Waveshare status display for the selected mode |

nginx prefers the PS4 backend on `127.0.0.1:8501` and falls back to MR Star on
`127.0.0.1:8081`. MR Star's authenticated webhook remains on port 8082.

The e-ink source belongs to the MR Star repository. It reads
`/etc/pi-project-mode`, rate-limits full refreshes, and creates a fresh driver
instance for each update so the Waveshare V4 panel correctly reopens SPI after
sleep. Never run a second e-ink/SPI daemon.

In PS4 mode the display shows:

- hotspot SSID or active normal-Wi-Fi connection;
- management address;
- USB host and bridge state;
- DualSense connection;
- input-gate state.

In MR Star mode it shows BLE-daemon availability, light connection/power,
colour or effect, brightness, recovery state, and the latest action.

Pi-hole is removed. Port 53 is intentionally unused in PS4 mode, while MR Star
uses dnsmasq only for USB DHCP with DNS disabled.

## 4. MR Star mode

MR Star owns the UDC as an ECM USB Ethernet gadget and owns the BLE connection
to the `GATT--DEMO` light through one persistent daemon.

| Unit | Function | Resource |
|---|---|---|
| `usb-gadget.service` | ECM USB Ethernet gadget | UDC and `usb0` |
| `dnsmasq.service` | USB DHCP only | UDP 67; DNS disabled |
| `mr-star-ble-controller.service` | Sole BLE/GATT owner | Unix socket |
| `mr-star-streamlit.service` | Dashboard backend | port 8081 |
| `mr-star-webhook.service` | Authenticated API | port 8082 |

The Pi uses `10.0.0.1/24` on `usb0`; clients receive `10.0.0.2` through
`10.0.0.10`. Direct management is available at:

```text
ssh shubh@10.0.0.1
http://10.0.0.1/
```

Normal Wi-Fi remains managed by NetworkManager in this mode. Only
`mr-star-ble-controller.service` may connect to the light.

## 5. PS4 bridge mode

PS4 mode owns the UDC as an authenticated FunctionFS/configfs controller. A
bonded DualSense supplies input through BlueZ and Linux evdev.

| Unit | Function | Resource |
|---|---|---|
| `ps4-ffsds4-bridge.service` | Authentication, input, touch, and rumble bridge | UDC/configfs, event devices |
| `ps5-controller-dashboard.service` | Pairing and management UI | `127.0.0.1:8501` |
| `ps5-controller-tester.service` | Low-latency live input/touch tester | port 8505 |
| `ps4-hotspot-interface.service` | AP address and NetworkManager handoff | `wlan0`, `10.0.0.1/24` |
| `ps4-hotspot-hostapd.service` | Local WPA2 access point | `ShubhPi-PS4` |
| `ps4-hotspot-dhcp.service` | Two local-only leases | `10.0.0.2`–`10.0.0.3` |

### Controller features

The bridge forwards buttons, axes, triggers, touchpad click, two touch
contacts, and contact releases. DualSense touch Y coordinates are scaled from
1080 rows to the DS4's 942 rows. PS4 DS4 output report `0x05` motor values are
forwarded to the DualSense rumble motors. The runtime input gate is:

```text
/run/ps4-bridge/input-enabled
```

`1` passes controller input and `0` sends a fully neutral state, including
released touches, while USB authentication stays connected. The gate defaults
to enabled whenever the bridge service starts.

### Default hotspot

PS4 mode normally disables infrastructure-profile autoconnect and starts
`ShubhPi-PS4` at `10.0.0.1`. The network is deliberately local-only:

- at most two associated stations and two DHCP leases;
- no DNS service;
- no default gateway offer;
- no forwarding, NAT, or Internet sharing.

Use `ssh shubh@10.0.0.1` or `http://10.0.0.1/`. Never put the hotspot password
or derived WPA2 PSK in this document or repository.

### Temporary normal-Wi-Fi override

The PS4 dashboard can stop the hotspot and reconnect the Wi-Fi profile that was
active before entering PS4 mode. This affects only the current PS4 session:

- it does not change `/etc/pi-project-mode`;
- saved infrastructure-profile autoconnect remains disabled;
- reboot or PS4 mode re-entry always restores the hotspot-first default;
- returning to MR Star restores the saved profile autoconnect settings even if
  the hotspot was already disabled.

## 6. Transaction ordering and rollback

### MR Star to PS4

1. Validate installed files, credentials, units, wireless interface, UDC, and
   hotspot configuration.
2. Atomically save and disable known-network autoconnect without first dropping
   the current connection.
3. Stop MR Star services and release ECM USB.
4. Start the hotspot interface, hostapd, and isolated DHCP.
5. Confirm AP mode and `10.0.0.1` before starting the PS4 bridge/dashboard.
6. If any step fails, remove the hotspot, restore NetworkManager/Wi-Fi and USB
   ECM, restart MR Star, and write `mr-star` back to the state file.

### PS4 to MR Star

1. Stop the PS4 reconnect loop and explicitly disconnect every connected
   PlayStation controller.
2. Require a disconnected quiet window to catch late reconnect attempts.
3. Stop PS4 services and hotspot units, flushing `10.0.0.1` from `wlan0`.
4. Return `wlan0` to NetworkManager and restore saved autoconnect settings.
5. Bind ECM, assign `10.0.0.1` to `usb0`, and start DHCP and MR Star services.
6. If controller disconnect fails, restore PS4 mode rather than allowing both
   projects to contend for hardware.

## 7. Resource ownership matrix

| Resource | MR Star | PS4 | Rule |
|---|---|---|---|
| USB UDC | ECM Ethernet | Authenticated controller | Exactly one owner |
| Bluetooth | RGB light | DualSense HID | Do not globally reset another mode's device |
| `10.0.0.1` | `usb0` | `wlan0` hotspot | Never simultaneous |
| Port 80 | nginx → 8081 | nginx → 8501 | nginx is the public owner |
| Port 53 | unused | unused | Do not add DNS casually |
| E-ink/SPI | shared daemon | shared daemon | One driver process |
| Mode state | `mr-star` | `ps4` | Mode manager is sole writer |

## 8. Adding another project

1. Add a validated mode name and explicit required-file/unit checks.
2. Declare UDC role, Bluetooth devices, ports, GPIO/SPI/I2C, addresses, and
   persistent storage.
3. Define reverse-order stop and start lists.
4. Confirm hardware release before starting the next mode; preserve the UDC
   free-state guard and controller quiet-window behavior.
5. Add full rollback to the previous state, network ownership, USB role, and
   services.
6. Give the dashboard a private backend port and extend shared nginx.
7. Extend the shared e-ink renderer rather than starting another display
   service.
8. Expose only fixed UI commands and exact sudoers entries.
9. Add ordering, rollback, state, and recovery tests.
10. Test every transition and one reboot per mode, then return the Pi to the
    user's original mode.

Do not solve conflicts with another SD card, a second configfs builder,
parallel boot-enabled project units, or global Bluetooth/network resets.

## 9. Verification and recovery

General checks:

```sh
pi-project-mode status
systemctl is-enabled pi-project-mode.service
systemctl is-active nginx.service mr-star-eink.service
cat /etc/pi-project-mode
sudo nginx -t
sudo dnsmasq --test
sudo ss -lntup
```

MR Star checks:

```sh
systemctl is-active usb-gadget.service dnsmasq.service \
  mr-star-ble-controller.service mr-star-streamlit.service \
  mr-star-webhook.service
ip address show usb0
curl -I http://10.0.0.1/
```

PS4 checks:

```sh
systemctl is-active ps4-ffsds4-bridge.service \
  ps5-controller-dashboard.service ps5-controller-tester.service
cat /sys/class/udc/*/state
bluetoothctl devices Connected
curl -I http://127.0.0.1/
```

Expected inactive services are not failures. E-ink retains its last pixels
without power, so always check the service and journal rather than judging the
daemon solely by the panel image.

Mode-manager installations keep timestamped backups under
`/var/backups/pi-project-mode/`. Useful logs are:

```sh
journalctl -u pi-project-mode.service -b --no-pager
journalctl -u ps4-ffsds4-bridge.service -b --no-pager
journalctl -u mr-star-ble-controller.service -b --no-pager
journalctl -u mr-star-eink.service -b --no-pager
```

Before destructive work, record the selected mode, UDC state, service states,
connected Bluetooth devices, listening ports, management addresses, and
NetworkManager ownership. Preserve credentials and unrelated user data.
