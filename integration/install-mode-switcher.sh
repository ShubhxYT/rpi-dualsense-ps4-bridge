#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this installer with sudo." >&2
  exit 1
fi

if ! command -v hostapd >/dev/null || ! command -v iw >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y hostapd iw
fi

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
backup_dir="/var/backups/pi-project-mode/$(date +%Y%m%d-%H%M%S)"
project_user=${PI_PROJECT_USER:-${SUDO_USER:-pi}}
case "$project_user" in
  *[!A-Za-z0-9._-]*|'')
    echo "PI_PROJECT_USER contains unsupported characters." >&2
    exit 1
    ;;
esac
if ! getent passwd "$project_user" >/dev/null; then
  echo "PI_PROJECT_USER does not name an existing account: $project_user" >&2
  exit 1
fi
mkdir -p "$backup_dir"

for path in \
  /usr/local/sbin/pi-project-mode \
  /usr/local/bin/pi-project-mode \
  /usr/local/sbin/pi-usb-ecm-gadget \
  /usr/local/sbin/pi-project-wifi \
  /etc/systemd/system/pi-project-mode.service \
  /etc/systemd/system/usb-gadget.service \
  /etc/systemd/system/nginx.service \
  /etc/systemd/system/ps4-hotspot-interface.service \
  /etc/systemd/system/ps4-hotspot-hostapd.service \
  /etc/systemd/system/ps4-hotspot-dhcp.service \
  /etc/systemd/system/bjorn.service \
  /etc/systemd/system/iptables-restore.service \
  /etc/sudoers.d/pi-project-mode-ui \
  /etc/network/interfaces \
  /etc/default/zramswap \
  /etc/dnsmasq.conf \
  /etc/NetworkManager/conf.d/20-pi-project-networkmanager.conf \
  /etc/pi-project-hotspot/hostapd.conf \
  /etc/pi-project-hotspot/dnsmasq.conf
do
  if [ -e "$path" ]; then
    cp -a "$path" "$backup_dir/"
  fi
done

install -m 0755 "$source_dir/pi_project_mode.py" /usr/local/sbin/pi-project-mode
ln -sfn /usr/local/sbin/pi-project-mode /usr/local/bin/pi-project-mode
install -m 0755 "$source_dir/pi-usb-ecm-gadget" /usr/local/sbin/pi-usb-ecm-gadget
install -m 0755 "$source_dir/pi_project_wifi.py" /usr/local/sbin/pi-project-wifi
install -m 0644 "$source_dir/pi-project-mode.service" /etc/systemd/system/pi-project-mode.service
install -m 0644 "$source_dir/usb-gadget.service" /etc/systemd/system/usb-gadget.service
install -m 0644 "$source_dir/nginx.service" /etc/systemd/system/nginx.service
install -m 0644 "$source_dir/ps4-hotspot-interface.service" /etc/systemd/system/ps4-hotspot-interface.service
install -m 0644 "$source_dir/ps4-hotspot-hostapd.service" /etc/systemd/system/ps4-hotspot-hostapd.service
install -m 0644 "$source_dir/ps4-hotspot-dhcp.service" /etc/systemd/system/ps4-hotspot-dhcp.service
sudoers_temp=$(mktemp)
sed "s/@PROJECT_USER@/$project_user/" "$source_dir/pi-project-mode-ui.sudoers" > "$sudoers_temp"
install -m 0440 "$sudoers_temp" /etc/sudoers.d/pi-project-mode-ui
rm -f "$sudoers_temp"
visudo -cf /etc/sudoers.d/pi-project-mode-ui >/dev/null
install -m 0644 "$source_dir/dnsmasq-usb.conf" /etc/dnsmasq.conf
install -m 0644 "$source_dir/20-pi-project-networkmanager.conf" \
  /etc/NetworkManager/conf.d/20-pi-project-networkmanager.conf

mkdir -p /etc/pi-project-hotspot
chmod 0700 /etc/pi-project-hotspot
hotspot_psk=${PS4_HOTSPOT_PSK:-}
if [ -z "$hotspot_psk" ] && [ -f /etc/pi-project-hotspot/hostapd.conf ]; then
  hotspot_psk=$(sed -n 's/^wpa_psk=//p' /etc/pi-project-hotspot/hostapd.conf)
fi
case "$hotspot_psk" in
  *[!0-9a-fA-F]*|'')
    echo "Set PS4_HOTSPOT_PSK to the 64-character derived WPA2 PSK." >&2
    exit 1
    ;;
esac
if [ "${#hotspot_psk}" -ne 64 ]; then
  echo "PS4_HOTSPOT_PSK must contain exactly 64 hexadecimal characters." >&2
  exit 1
fi
hotspot_temp=$(mktemp)
sed "s/@WPA_PSK@/$hotspot_psk/" "$source_dir/hostapd-ps4.conf.in" > "$hotspot_temp"
install -m 0600 "$hotspot_temp" /etc/pi-project-hotspot/hostapd.conf
rm -f "$hotspot_temp"
install -m 0600 "$source_dir/dnsmasq-ps4-hotspot.conf" \
  /etc/pi-project-hotspot/dnsmasq.conf
if [ -d /etc/nginx/sites-available ]; then
  install -m 0644 "$source_dir/nginx-ps5-controller-dashboard-mode.conf" \
    /etc/nginx/sites-available/ps5-controller-dashboard
  ln -sfn /etc/nginx/sites-available/ps5-controller-dashboard \
    /etc/nginx/sites-enabled/ps5-controller-dashboard
  if [ -e /etc/systemd/system/nginx.service.d/pi-project-mode.conf ]; then
    unlink /etc/systemd/system/nginx.service.d/pi-project-mode.conf
  fi
  nginx -t
fi

if [ ! -e /etc/pi-project-mode ]; then
  printf 'mr-star\n' > /etc/pi-project-mode
fi

systemctl daemon-reload
systemctl disable usb-gadget.service \
  mr-star-ble-controller.service mr-star-streamlit.service \
  mr-star-webhook.service mr-star-eink.service dnsmasq.service \
  ps4-ffsds4-bridge.service ps5-controller-dashboard.service \
  ps5-controller-tester.service nginx.service \
  ps4-hotspot-interface.service ps4-hotspot-hostapd.service \
  ps4-hotspot-dhcp.service hostapd.service 2>/dev/null || true
systemctl disable --now dhcpcd.service 2>/dev/null || true
# Retire owners left by the older SD-card installations. The mode manager owns
# usb0, no project uses the obsolete Bjorn daemon, PS4 networking is explicitly
# non-routed, and Raspberry Pi OS already provides the active zram0 swap unit.
systemctl disable --now bjorn.service iptables-restore.service \
  zramswap.service 2>/dev/null || true
systemctl mask --now ifup@usb0.service 2>/dev/null || true
systemctl enable pi-project-mode.service

echo "Mode switcher installed. Existing services were not stopped."
echo "Current selection: $(cat /etc/pi-project-mode)"
echo "Backups: $backup_dir"
echo "Commands: sudo pi-project-mode mr-star | ps4 | ps4-wifi | ps4-hotspot | status"
echo "Active project dashboard: http://<pi-address>/"
