from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))
SPEC = importlib.util.spec_from_file_location(
    "controller_vibration", ROOT / "dashboard" / "controller_vibration.py"
)
assert SPEC and SPEC.loader
controller_vibration = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = controller_vibration
SPEC.loader.exec_module(controller_vibration)


class FakeDevice:
    def __init__(self, path: str):
        self.path = path
        self.effects = []
        self.writes = []
        self.closed = False

    def capabilities(self):
        return {0x15: [0x50]}

    def upload_effect(self, effect):
        self.effects.append(effect)
        return 7

    def write(self, *event):
        self.writes.append(event)

    def close(self):
        self.closed = True


class VibrationTests(unittest.TestCase):
    def setUp(self):
        self.devices = []

        def input_device(path):
            device = FakeDevice(path)
            self.devices.append(device)
            return device

        ff = SimpleNamespace(
            Rumble=lambda **values: SimpleNamespace(**values),
            EffectType=lambda **values: SimpleNamespace(**values),
            Trigger=lambda *values: values,
            Replay=lambda *values: values,
            Effect=lambda *values: SimpleNamespace(values=values),
        )
        self.evdev = SimpleNamespace(
            InputDevice=input_device,
            ecodes=SimpleNamespace(EV_FF=0x15, FF_RUMBLE=0x50),
            ff=ff,
        )

    def test_percentage_scaling(self):
        self.assertEqual(controller_vibration.percent_to_magnitude(0), 0)
        self.assertEqual(controller_vibration.percent_to_magnitude(100), 0xFFFF)
        self.assertEqual(controller_vibration.percent_to_magnitude(50), 32768)

    def test_reuses_effect_and_stops_it(self):
        with mock.patch.object(controller_vibration, "evdev", self.evdev), mock.patch.object(
            controller_vibration, "find_controller_event", return_value="/dev/input/event0"
        ):
            output = controller_vibration.ControllerVibration()
            path = output.play(strong_percent=60, weak_percent=0, duration_ms=500)
            output.play(strong_percent=0, weak_percent=40, duration_ms=250)
            self.assertTrue(output.stop())

        self.assertEqual(path, "/dev/input/event0")
        self.assertEqual(len(self.devices), 1)
        self.assertEqual(len(self.devices[0].effects), 2)
        self.assertEqual(self.devices[0].effects[0].values[1], -1)
        self.assertEqual(self.devices[0].effects[1].values[1], 7)
        self.assertEqual(self.devices[0].writes, [(0x15, 7, 1), (0x15, 7, 1), (0x15, 7, 0)])

    def test_missing_controller_has_clear_error(self):
        with mock.patch.object(controller_vibration, "evdev", self.evdev), mock.patch.object(
            controller_vibration, "find_controller_event", return_value=None
        ):
            with self.assertRaisesRegex(controller_vibration.VibrationError, "No connected"):
                controller_vibration.ControllerVibration().play(
                    strong_percent=50, weak_percent=0, duration_ms=500
                )


if __name__ == "__main__":
    unittest.main()
