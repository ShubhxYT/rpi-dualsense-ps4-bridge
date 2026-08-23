from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("installer", ROOT / "installer.py")
assert SPEC and SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = installer
SPEC.loader.exec_module(installer)


class BootConfigurationTests(unittest.TestCase):
    def test_adds_required_lines_once(self):
        first, changed = installer.configure_boot_text("arm_64bit=1\n")
        second, changed_again = installer.configure_boot_text(first)
        self.assertTrue(changed)
        self.assertFalse(changed_again)
        self.assertEqual(first.count("otg_mode=1"), 1)
        self.assertEqual(first.count("dtoverlay=dwc2,dr_mode=peripheral"), 1)
        self.assertEqual(first, second)

    def test_normalizes_existing_dwc2_configuration(self):
        result, changed = installer.configure_boot_text("otg_mode=0\ndtoverlay=dwc2\n")
        self.assertTrue(changed)
        self.assertIn("otg_mode=1", result)
        self.assertIn("dtoverlay=dwc2,dr_mode=peripheral", result)

    def test_refuses_explicit_host_mode(self):
        with self.assertRaises(installer.InstallError):
            installer.configure_boot_text("dtoverlay=dwc2,dr_mode=host\n")


class CredentialTests(unittest.TestCase):
    def test_rejects_non_hex_serial_without_reading_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "key.pem").write_text("-----BEGIN PRIVATE KEY-----\n-----END PRIVATE KEY-----\n")
            (root / "serial.txt").write_text("not-a-hex-serial")
            (root / "sig.bin").write_bytes(bytes(256))
            with self.assertRaisesRegex(installer.InstallError, "serial.txt"):
                installer.validate_credentials(root)


class ServiceRenderingTests(unittest.TestCase):
    @mock.patch.object(installer.pwd, "getpwnam")
    def test_units_use_portable_install_root_and_selected_user(self, getpwnam):
        getpwnam.return_value = mock.Mock(pw_dir="/home/alice")
        config = installer.InstallerConfig("alice", Path("/credentials"))
        bridge = installer.bridge_unit()
        dashboard = installer.dashboard_unit(config)
        self.assertIn("Group=ps4bridge", bridge)
        self.assertIn("raspberry-pi-usb-ecm-gadget.service", bridge)
        self.assertIn("usb-gadget.service", bridge)
        self.assertIn("/opt/dualsense-ps4-bridge", bridge)
        self.assertIn("--log-feedback", bridge)
        self.assertIn("--forward-rumble", bridge)
        self.assertIn("SupplementaryGroups=input", bridge)
        self.assertIn("User=alice", dashboard)
        self.assertIn("Environment=HOME=/home/alice", dashboard)
        self.assertIn("SupplementaryGroups=ps4bridge input", dashboard)
        self.assertNotIn("network-online.target", dashboard)
        self.assertNotIn("User=pi", dashboard)
        self.assertNotIn("/home/pi", bridge + dashboard)


class RunnerTests(unittest.TestCase):
    def test_dry_run_does_not_execute_command(self):
        runner = installer.Runner(dry_run=True)
        with mock.patch.object(installer.subprocess, "run") as run:
            result = runner.run(["false"])
        run.assert_not_called()
        self.assertEqual(result.returncode, 0)

    def test_new_boot_configuration_enables_bridge_without_starting_it(self):
        runner = mock.Mock()
        installer.enable_services(runner, False, start_bridge=False)
        commands = [call.args[0] for call in runner.run.call_args_list]
        self.assertIn(["systemctl", "enable", "ps4-ffsds4-bridge.service"], commands)
        self.assertNotIn(["systemctl", "enable", "--now", "ps4-ffsds4-bridge.service"], commands)

    def test_deferred_activation_leaves_ps4_units_disabled(self):
        runner = mock.Mock()
        installer.defer_services(runner, True)
        commands = [call.args[0] for call in runner.run.call_args_list]
        self.assertIn([
            "systemctl", "disable", "--now", "ps4-ffsds4-bridge.service",
            "ps5-controller-dashboard.service", "ps5-controller-tester.service",
        ], commands)
        self.assertNotIn(["systemctl", "disable", "--now", "usb-gadget.service"], commands)

    def test_python_install_bootstraps_a_real_setuptools(self):
        runner = mock.Mock()
        installer.install_python(runner, True)
        commands = [call.args[0] for call in runner.run.call_args_list]
        self.assertIn([
            "/opt/dualsense-ps4-bridge/.venv/bin/pip", "install", "--upgrade",
            f"setuptools=={installer.SETUPTOOLS_VERSION}", "wheel",
        ], commands)
        self.assertIn([
            "/opt/dualsense-ps4-bridge/.venv/bin/pip", "install", "--upgrade",
            "functionfs==0.9.2", "sty==1.0.6", "streamlit>=1.48,<2",
        ], commands)

    def test_dashboard_installs_native_evdev_binding(self):
        runner = mock.Mock()
        installer.install_dependencies(runner, True)
        commands = [call.args[0] for call in runner.run.call_args_list]
        self.assertTrue(any("python3-evdev" in command for command in commands))


if __name__ == "__main__":
    unittest.main()
