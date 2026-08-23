from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pi_project_mode", ROOT / "integration" / "pi_project_mode.py"
)
assert SPEC and SPEC.loader
mode = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mode
SPEC.loader.exec_module(mode)


class IntegrationAssetTests(unittest.TestCase):
    def test_sudoers_account_is_rendered_by_installer(self):
        template = (ROOT / "integration" / "pi-project-mode-ui.sudoers").read_text()
        installer = (ROOT / "integration" / "install-mode-switcher.sh").read_text()
        self.assertIn("@PROJECT_USER@", template)
        self.assertNotIn("shubh ALL=", template)
        self.assertIn('sed "s/@PROJECT_USER@/$project_user/"', installer)


class StateTests(unittest.TestCase):
    def test_missing_state_defaults_to_mr_star(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(mode, "STATE_PATH", Path(directory) / "mode"):
                self.assertEqual(mode.read_mode(), "mr-star")

    def test_state_write_is_atomic_and_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mode"
            with mock.patch.object(mode, "STATE_PATH", path):
                mode.write_mode("ps4")
                self.assertEqual(mode.read_mode(), "ps4")
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)


class SelectionTests(unittest.TestCase):
    @mock.patch.object(mode, "management_addresses", return_value=[])
    @mock.patch.object(mode, "systemctl")
    @mock.patch.object(mode, "write_mode")
    @mock.patch.object(mode, "require_root")
    @mock.patch.object(mode, "validate_ps4")
    @mock.patch.object(mode, "wifi_command")
    def test_ps4_switch_validates_before_queueing(
        self, wifi_command, validate, require_root, write_mode, systemctl, addresses
    ):
        mode.select_mode("ps4")
        validate.assert_called_once_with()
        wifi_command.assert_called_once_with("prepare")
        write_mode.assert_called_once_with("ps4")
        systemctl.assert_called_once_with("--no-block", "restart", mode.MODE_UNIT)

    @mock.patch.object(mode, "systemctl")
    @mock.patch.object(mode, "write_mode")
    @mock.patch.object(mode, "require_root")
    @mock.patch.object(mode, "validate_ps4")
    def test_mr_star_switch_does_not_require_ps4(
        self, validate, require_root, write_mode, systemctl
    ):
        mode.select_mode("mr-star")
        validate.assert_not_called()
        write_mode.assert_called_once_with("mr-star")


class HotspotConfigTests(unittest.TestCase):
    def test_accepts_derived_psk_and_fixed_safe_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            hostapd = Path(directory) / "hostapd.conf"
            hostapd.write_text("\n".join((
                "country_code=IN", "interface=wlan0", "driver=nl80211",
                "ctrl_interface=/run/hostapd", "ssid=ShubhPi-PS4", "hw_mode=g",
                "channel=11", "ieee80211n=1", "wmm_enabled=1", "wpa=2",
                "wpa_key_mgmt=WPA-PSK", "rsn_pairwise=CCMP", "max_num_sta=2",
                "ap_isolate=1", f"wpa_psk={'a' * 64}",
            )))
            mode.validate_hostapd_config(hostapd)

    def test_rejects_plaintext_passphrase(self):
        with tempfile.TemporaryDirectory() as directory:
            hostapd = Path(directory) / "hostapd.conf"
            hostapd.write_text("wpa_passphrase=secret\n")
            with self.assertRaises(mode.ModeError):
                mode.validate_hostapd_config(hostapd)

    @mock.patch.object(mode.subprocess, "run")
    def test_dhcp_is_two_lease_local_only(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "syntax check OK\n")
        with tempfile.TemporaryDirectory() as directory:
            dnsmasq = Path(directory) / "dnsmasq.conf"
            dnsmasq.write_text("\n".join((
                "port=0", "interface=wlan0", "bind-interfaces", "no-resolv",
                "dhcp-authoritative",
                "dhcp-range=10.0.0.2,10.0.0.3,255.255.255.0,12h",
                "dhcp-lease-max=2", "dhcp-option=3", "dhcp-option=6",
            )))
            mode.validate_dnsmasq_config(dnsmasq)
        run.assert_called_once_with(
            ["dnsmasq", "--test", mock.ANY], text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=10, check=False,
        )

    @mock.patch.object(mode.subprocess, "run")
    def test_rejects_dhcp_gateway_offer(self, run):
        with tempfile.TemporaryDirectory() as directory:
            dnsmasq = Path(directory) / "dnsmasq.conf"
            dnsmasq.write_text("\n".join((
                "port=0", "interface=wlan0", "bind-interfaces", "no-resolv",
                "dhcp-authoritative",
                "dhcp-range=10.0.0.2,10.0.0.3,255.255.255.0,12h",
                "dhcp-lease-max=2", "dhcp-option=3", "dhcp-option=6",
                "dhcp-option=3,10.0.0.1",
            )))
            with self.assertRaisesRegex(mode.ModeError, "must not offer"):
                mode.validate_dnsmasq_config(dnsmasq)
        run.assert_not_called()


class ApplyTests(unittest.TestCase):
    @mock.patch.object(mode, "wifi_command")
    @mock.patch.object(mode, "disconnect_ps4_controllers")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "wait_for_free_udc")
    @mock.patch.object(mode, "active", return_value="active")
    @mock.patch.object(mode, "unit_exists", return_value=True)
    @mock.patch.object(mode, "stop_units")
    @mock.patch.object(mode, "systemctl")
    def test_mr_star_apply_keeps_an_active_ecm_gadget_bound(
        self, systemctl, stop_units, unit_exists, active, wait, start_units,
        disconnect, wifi_command
    ):
        mode.apply_mr_star()
        disconnect.assert_called_once_with()
        wait.assert_not_called()
        self.assertNotIn(mock.call("start", mode.USB_UNIT), systemctl.mock_calls)
        start_units.assert_called_once_with(mode.MR_STAR_START)
        wifi_command.assert_called_once_with("client-restore", check=False)

    @mock.patch.object(mode, "_bluetoothctl")
    def test_disconnects_connected_dualsense_and_waits_for_bluez(self, bluetoothctl):
        paired = "Device 4C:B9:9B:02:D2:D3 DualSense Wireless Controller\nDevice AA:BB:CC:DD:EE:FF Mouse\n"
        bluetoothctl.side_effect = [
            subprocess.CompletedProcess([], 0, paired),
            subprocess.CompletedProcess([], 0, "Connected: yes\n"),
            subprocess.CompletedProcess([], 0, "Successful disconnected\n"),
            subprocess.CompletedProcess([], 0, paired),
            subprocess.CompletedProcess([], 0, "Connected: no\n"),
        ]
        mode.disconnect_ps4_controllers(timeout=0.1, settle=0, poll=0)
        self.assertIn(mock.call("disconnect", "4C:B9:9B:02:D2:D3"), bluetoothctl.mock_calls)

    @mock.patch.object(mode, "_bluetoothctl")
    def test_disconnect_failure_stops_the_mode_handoff(self, bluetoothctl):
        bluetoothctl.side_effect = [
            subprocess.CompletedProcess([], 0, "Device 4C:B9:9B:02:D2:D3 DualSense Wireless Controller\n"),
            subprocess.CompletedProcess([], 0, "Connected: yes\n"),
            subprocess.CompletedProcess([], 1, "Failed to disconnect\n"),
        ]
        with self.assertRaisesRegex(mode.ModeError, "Could not disconnect controller"):
            mode.disconnect_ps4_controllers(timeout=0.1, settle=0, poll=0)

    @mock.patch.object(mode, "_bluetoothctl")
    def test_disconnects_a_late_inflight_reconnect(self, bluetoothctl):
        paired = "Device 4C:B9:9B:02:D2:D3 DualSense Wireless Controller\n"
        bluetoothctl.side_effect = [
            subprocess.CompletedProcess([], 0, ""),
            subprocess.CompletedProcess([], 0, paired),
            subprocess.CompletedProcess([], 0, "Connected: yes\n"),
            subprocess.CompletedProcess([], 0, "Successful disconnected\n"),
            subprocess.CompletedProcess([], 0, paired),
            subprocess.CompletedProcess([], 0, "Connected: no\n"),
            subprocess.CompletedProcess([], 0, paired),
            subprocess.CompletedProcess([], 0, "Connected: no\n"),
        ]
        mode.disconnect_ps4_controllers(timeout=0.2, settle=0.005, poll=0.01)
        self.assertIn(mock.call("disconnect", "4C:B9:9B:02:D2:D3"), bluetoothctl.mock_calls)

    @mock.patch.object(mode, "write_mode")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "disconnect_ps4_controllers", side_effect=mode.ModeError("BlueZ failed"))
    @mock.patch.object(mode, "active", return_value="active")
    @mock.patch.object(mode, "stop_units")
    def test_failed_disconnect_restores_ps4_mode(
        self, stop_units, active, disconnect, start_units, write_mode
    ):
        with self.assertRaisesRegex(mode.ModeError, "BlueZ failed"):
            mode.apply_mr_star()
        stop_units.assert_called_once_with(mode.PS4_CORE_STOP)
        write_mode.assert_called_once_with("ps4")
        start_units.assert_called_once_with(mode.PS4_CORE_START)

    @mock.patch.object(mode, "apply_mr_star")
    @mock.patch.object(mode, "read_mode", return_value="mr-star")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "require_root")
    def test_selected_mode_always_starts_shared_display(
        self, require_root, start_units, read_mode, apply_mr_star
    ):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(mode, "LOCK_PATH", Path(directory) / "mode.lock"):
                mode.apply_selected_mode()
        apply_mr_star.assert_called_once_with()
        start_units.assert_called_once_with(mode.SHARED_START)

    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "wait_for_hotspot")
    @mock.patch.object(mode, "wait_for_free_udc")
    @mock.patch.object(mode, "active", return_value="active")
    @mock.patch.object(mode, "validate_ps4")
    @mock.patch.object(mode, "stop_units")
    def test_ps4_reapply_keeps_the_active_gadget(
        self, stop_units, validate, active, wait, wait_hotspot, start_units
    ):
        mode.apply_ps4()
        wait.assert_not_called()
        wait_hotspot.assert_called_once_with()
        self.assertEqual(start_units.call_args_list, [
            mock.call(mode.HOTSPOT_START),
            mock.call(mode.PS4_CORE_START[1:]),
        ])

    @mock.patch.object(mode, "write_mode")
    @mock.patch.object(mode, "wifi_command")
    @mock.patch.object(mode, "wait_for_hotspot", side_effect=mode.ModeError("hotspot failed"))
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "wait_for_free_udc")
    @mock.patch.object(mode, "active", return_value="inactive")
    @mock.patch.object(mode, "unit_exists", return_value=True)
    @mock.patch.object(mode, "stop_units")
    @mock.patch.object(mode, "systemctl")
    @mock.patch.object(mode, "validate_ps4")
    def test_hotspot_failure_rolls_back_to_mr_star(
        self, validate, systemctl, stop_units, unit_exists, active, wait,
        start_units, wait_hotspot, wifi_command, write_mode
    ):
        with self.assertRaisesRegex(mode.ModeError, "hotspot failed"):
            mode.apply_ps4()
        self.assertIn(mock.call(mode.HOTSPOT_STOP), stop_units.mock_calls)
        wifi_command.assert_called_once_with("client-restore", check=False)
        self.assertIn(mock.call("start", mode.USB_UNIT), systemctl.mock_calls)
        self.assertIn(mock.call(mode.MR_STAR_START), start_units.mock_calls)
        write_mode.assert_called_once_with("mr-star")


class SessionNetworkTests(unittest.TestCase):
    @mock.patch.object(mode, "wait_for_client_wifi", return_value=["192.168.1.223"])
    @mock.patch.object(mode, "client_wifi_addresses", return_value=[])
    @mock.patch.object(mode, "wifi_command")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "stop_units")
    @mock.patch.object(mode, "active", return_value="active")
    @mock.patch.object(mode, "read_mode", return_value="ps4")
    @mock.patch.object(mode, "require_root")
    def test_session_wifi_stops_only_hotspot_and_keeps_ps4_core(
        self, require_root, read_mode, active, stop_units, start_units,
        wifi_command, addresses, wait_client,
    ):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(mode, "LOCK_PATH", Path(directory) / "mode.lock"):
            mode.switch_ps4_network("wifi")
        stop_units.assert_called_once_with(mode.HOTSPOT_STOP)
        wifi_command.assert_called_once_with("session-client")
        wait_client.assert_called_once_with()
        start_units.assert_not_called()

    @mock.patch.object(mode, "wait_for_hotspot")
    @mock.patch.object(mode, "hotspot_has_address", return_value=False)
    @mock.patch.object(mode, "validate_ps4")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "active", side_effect=lambda unit: (
        "active" if unit == mode.PS4_CORE_START[0] else "inactive"
    ))
    @mock.patch.object(mode, "read_mode", return_value="ps4")
    @mock.patch.object(mode, "require_root")
    def test_session_hotspot_restarts_without_changing_selected_mode(
        self, require_root, read_mode, active, start_units, validate,
        has_address, wait_hotspot,
    ):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(mode, "LOCK_PATH", Path(directory) / "mode.lock"):
            mode.switch_ps4_network("hotspot")
        validate.assert_called_once_with()
        start_units.assert_called_once_with(mode.HOTSPOT_START)
        wait_hotspot.assert_called_once_with()

    @mock.patch.object(mode, "wait_for_hotspot")
    @mock.patch.object(mode, "start_units")
    @mock.patch.object(mode, "wait_for_client_wifi", side_effect=mode.ModeError("client failed"))
    @mock.patch.object(mode, "client_wifi_addresses", return_value=[])
    @mock.patch.object(mode, "wifi_command")
    @mock.patch.object(mode, "stop_units")
    @mock.patch.object(mode, "active", return_value="active")
    @mock.patch.object(mode, "read_mode", return_value="ps4")
    @mock.patch.object(mode, "require_root")
    def test_failed_session_wifi_restores_hotspot(
        self, require_root, read_mode, active, stop_units, wifi_command,
        addresses, wait_client, start_units, wait_hotspot,
    ):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(mode, "LOCK_PATH", Path(directory) / "mode.lock"), \
                self.assertRaisesRegex(mode.ModeError, "hotspot was restored"):
            mode.switch_ps4_network("wifi")
        start_units.assert_called_once_with(mode.HOTSPOT_START)
        wait_hotspot.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
