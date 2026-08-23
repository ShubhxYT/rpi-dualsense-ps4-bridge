from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pi_project_wifi", ROOT / "integration" / "pi_project_wifi.py"
)
assert SPEC and SPEC.loader
wifi = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = wifi
SPEC.loader.exec_module(wifi)


class WifiProfileTests(unittest.TestCase):
    @mock.patch.object(wifi, "run")
    def test_restore_is_noop_for_an_existing_client_connection(self, run):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(wifi, "STATE_PATH", Path(directory) / "missing.json"), \
                    mock.patch.object(wifi, "status", return_value={
                        "hotspot_address": "10.0.0.1", "addresses": ["192.168.1.223"],
                    }):
                wifi.restore_clients()
        run.assert_not_called()

    @mock.patch.object(wifi, "run")
    def test_profiles_parse_without_secrets(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, (
            "uuid-one:802-11-wireless:yes\n"
            "uuid-two:802-11-wireless:no\n"
            "uuid-three:tun:yes\n"
        ))
        self.assertEqual(wifi.wifi_profiles(), [
            {"uuid": "uuid-one", "autoconnect": True},
            {"uuid": "uuid-two", "autoconnect": False},
        ])

    @mock.patch.object(wifi, "run")
    def test_active_profile_ids_are_saved_without_names_or_secrets(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, (
            "uuid-one:802-11-wireless\n"
            "uuid-three:tun\n"
        ))
        self.assertEqual(wifi.active_wifi_uuids(), {"uuid-one"})

    @mock.patch.object(wifi, "run")
    @mock.patch.object(wifi, "active_wifi_uuids", return_value={"one"})
    def test_prepare_saves_once_and_disables_all_clients(self, active, run):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "wifi.json"
            profiles = [
                {"uuid": "one", "autoconnect": True},
                {"uuid": "two", "autoconnect": False},
            ]
            with mock.patch.object(wifi, "STATE_PATH", state), \
                    mock.patch.object(wifi, "wifi_profiles", return_value=profiles):
                wifi.prepare_hotspot()
                first = state.read_text()
                wifi.prepare_hotspot()
            self.assertEqual(json.loads(first), {"profiles": [
                {"uuid": "one", "autoconnect": True, "active": True},
                {"uuid": "two", "autoconnect": False, "active": False},
            ]})
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)
            active.assert_called_once_with()
            self.assertEqual(run.call_args_list, [
                mock.call("nmcli", "connection", "modify", "one", "connection.autoconnect", "no"),
                mock.call("nmcli", "connection", "modify", "two", "connection.autoconnect", "no"),
                mock.call("nmcli", "connection", "modify", "one", "connection.autoconnect", "no"),
                mock.call("nmcli", "connection", "modify", "two", "connection.autoconnect", "no"),
            ])

    @mock.patch.object(wifi, "run")
    def test_restore_returns_saved_autoconnect_values(self, run):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "wifi.json"
            state.write_text(json.dumps({"profiles": [
                {"uuid": "one", "autoconnect": True},
                {"uuid": "two", "autoconnect": False},
            ]}))
            with mock.patch.object(wifi, "STATE_PATH", state):
                wifi.restore_clients()
            self.assertFalse(state.exists())
        self.assertIn(
            mock.call("nmcli", "connection", "modify", "one", "connection.autoconnect", "yes", check=False),
            run.mock_calls,
        )
        self.assertIn(
            mock.call("nmcli", "connection", "modify", "two", "connection.autoconnect", "no", check=False),
            run.mock_calls,
        )
        self.assertEqual(
            run.call_args,
            mock.call("nmcli", "device", "connect", wifi.INTERFACE, check=False, timeout=20),
        )

    @mock.patch.object(wifi, "prepare_hotspot")
    @mock.patch.object(wifi, "run")
    def test_hotspot_uses_fixed_local_address(self, run, prepare):
        wifi.start_hotspot_interface()
        prepare.assert_called_once_with()
        self.assertIn(
            mock.call("ip", "address", "replace", "10.0.0.1/24", "dev", "wlan0"),
            run.mock_calls,
        )
        self.assertIn(
            mock.call("nmcli", "device", "set", "wlan0", "managed", "no"),
            run.mock_calls,
        )

    @mock.patch.object(wifi, "run")
    def test_session_client_keeps_autoconnect_disabled_and_state_saved(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "connected")
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "wifi.json"
            state.write_text(json.dumps({"profiles": [
                {"uuid": "active-one", "autoconnect": True, "active": True},
                {"uuid": "disabled-two", "autoconnect": False, "active": False},
            ]}))
            with mock.patch.object(wifi, "STATE_PATH", state):
                wifi.start_session_client()
                self.assertTrue(state.exists())
        self.assertIn(
            mock.call(
                "nmcli", "connection", "up", "uuid", "active-one", "ifname", "wlan0",
                check=False, timeout=25,
            ),
            run.mock_calls,
        )
        self.assertFalse(any(
            call.args[:3] == ("nmcli", "connection", "modify")
            for call in run.mock_calls
        ))

    @mock.patch.object(wifi, "run")
    def test_hotspot_stop_does_not_restore_profile_settings(self, run):
        wifi.stop_hotspot_interface()
        self.assertFalse(any(
            call.args[:3] == ("nmcli", "connection", "modify")
            for call in run.mock_calls
        ))


if __name__ == "__main__":
    unittest.main()
