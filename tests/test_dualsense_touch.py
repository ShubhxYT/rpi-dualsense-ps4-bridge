import importlib.util
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("dualsense_touch", ROOT / "bridge" / "dualsense_touch.py")
dualsense_touch = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = dualsense_touch
SPEC.loader.exec_module(dualsense_touch)


class DualSenseTouchTests(unittest.TestCase):
    def setUp(self):
        self.decoder = dualsense_touch.TypeBTouchDecoder()

    def abs(self, code, value):
        return self.decoder.feed(dualsense_touch.EV_ABS, code, value)

    def sync(self):
        return self.decoder.feed(dualsense_touch.EV_SYN, dualsense_touch.SYN_REPORT, 0)

    def test_scales_full_dualsense_height_to_ds4_height(self):
        self.assertEqual(dualsense_touch.dualsense_to_ds4_touch(0, 0), (0, 0))
        self.assertEqual(dualsense_touch.dualsense_to_ds4_touch(1919, 1079), (1919, 941))
        self.assertEqual(dualsense_touch.dualsense_to_ds4_touch(960, 540), (960, 471))

    def test_decodes_two_contacts_and_release(self):
        for code, value in ((dualsense_touch.ABS_MT_SLOT, 0),
                            (dualsense_touch.ABS_MT_TRACKING_ID, 12),
                            (dualsense_touch.ABS_MT_POSITION_X, 400),
                            (dualsense_touch.ABS_MT_POSITION_Y, 540),
                            (dualsense_touch.ABS_MT_SLOT, 1),
                            (dualsense_touch.ABS_MT_TRACKING_ID, 27),
                            (dualsense_touch.ABS_MT_POSITION_X, 1500),
                            (dualsense_touch.ABS_MT_POSITION_Y, 1079)):
            self.assertFalse(self.abs(code, value))
        self.assertTrue(self.sync())
        self.assertEqual(self.decoder.ds4_positions(), ((400, 471), (1500, 941)))

        self.abs(dualsense_touch.ABS_MT_SLOT, 0)
        self.abs(dualsense_touch.ABS_MT_TRACKING_ID, -1)
        self.sync()
        self.assertEqual(self.decoder.ds4_positions(), (None, (1500, 941)))

    def test_reset_releases_every_slot(self):
        self.abs(dualsense_touch.ABS_MT_TRACKING_ID, 1)
        self.decoder.reset()
        self.assertEqual(self.decoder.ds4_positions(), (None, None))


class BridgeTouchIntegrationTests(unittest.TestCase):
    def test_bridge_queues_touchpad_and_starts_touch_thread(self):
        source = (ROOT / "bridge" / "ffsds4_dualsense_bridge.py").read_text()
        self.assertIn("self.touch_thread.start()", source)
        self.assertIn("self.tracker.touch.queue_touchpad(pos0=pos0, pos1=pos1)", source)
        self.assertIn("self.release_touches(reset=False)", source)
        self.assertIn("event_type == EV_KEY and code == BTN_LEFT", source)
        self.assertIn("pressed = pressed or self.touchpad_pressed", source)


if __name__ == "__main__":
    unittest.main()
