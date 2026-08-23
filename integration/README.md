# MR Star / PS4 mode isolation

This integration runs both projects from one Raspberry Pi OS root filesystem
while keeping their processes, Python environments, and single-owner USB
gadgets isolated. It avoids live SD-card repartitioning and makes the selected
mode persistent across reboot.

Before changing shared hardware or adding another project, read
[`PI_PROJECTS_HANDOFF.md`](PI_PROJECTS_HANDOFF.md). It records resource
ownership, transition ordering, recovery behavior, e-ink ownership, and the
rules a future integration must preserve.

Install the PS4 project without activating its services:

```sh
sudo ./install.sh install --yes --target-user pi \
  --credentials /secure/ps4-controller-auth \
  --no-boot-config --defer-activation
sudo env PI_PROJECT_USER=pi PS4_HOTSPOT_PSK='<64-character derived WPA2 PSK>' \
  integration/install-mode-switcher.sh
```

Use the same account for `--target-user` and `PI_PROJECT_USER`. The derived
hotspot PSK is installed only into root-owned `/etc/pi-project-hotspot`; neither
it nor the plaintext passphrase belongs in this repository.

The shared boot configuration must expose `dwc2` in peripheral mode. The
installer's `--no-boot-config` option is appropriate when an existing ECM
gadget already proves that the UDC is available.

Use the switcher:

```sh
pi-project-mode status
sudo pi-project-mode ps4
sudo pi-project-mode mr-star
sudo pi-project-mode ps4-wifi
sudo pi-project-mode ps4-hotspot
```

In MR Star mode, USB is ECM Ethernet and SSH is available at `10.0.0.1`. In
PS4 mode, USB becomes the authenticated controller and the USB SSH connection
necessarily disappears. Its default management network is the local-only
`ShubhPi-PS4` hotspot at `10.0.0.1`. The PS4 dashboard can temporarily replace
that hotspot with the previously active normal Wi-Fi connection. This override
does not change `/etc/pi-project-mode`, does not restore profile autoconnect,
and is therefore discarded on reboot or PS4 mode re-entry.

The switch to PS4 is rejected unless the installed adapter, pinned ffsds4
source, derived 1,424-byte key, all systemd units, and a UDC are present. If
the PS4 services fail after USB handoff, the switcher rolls back to MR Star and
restores USB Ethernet automatically.

The active project's dashboard is always available on port 80. nginx proxies
to PS4's private port 8501 or MR Star's private port 8081 according to which
backend is running. MR Star's webhook remains on port 8082. A project-owned
nginx unit avoids the distribution unit's unnecessary `network-online.target`
dependency because this proxy talks only to localhost.

The mode manager also owns the standalone `dnsmasq` service. It runs only in
MR Star mode, after `usb0` exists, and provides DHCP without opening DNS port
53. Pi-hole is not required.

The shared `mr-star-eink.service` remains active in both modes and is provided
by the MR Star project. Its PS4 screen shows the active management network and
address, USB host state, bridge state, controller connection, and input gate.
The PS4 bridge repository deliberately does not duplicate the Waveshare driver
or the MR Star display implementation.
