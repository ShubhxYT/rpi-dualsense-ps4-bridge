import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))

from controller_input import (  # noqa: E402
    ABS_MT_POSITION_X,
    ABS_MT_POSITION_Y,
    ABS_MT_SLOT,
    ABS_MT_TRACKING_ID,
    EV_ABS,
    EV_SYN,
    SYN_REPORT,
    ControllerReader,
)


class ControllerTouchpadTests(unittest.TestCase):
    def setUp(self):
        self.reader = ControllerReader(autostart=False)

    def event(self, event_type, code, value):
        with self.reader._lock:
            self.reader._handle_touch_event(event_type, code, value)

    def test_commits_two_contacts_on_syn_report(self):
        for code, value in ((ABS_MT_SLOT, 0), (ABS_MT_TRACKING_ID, 7),
                            (ABS_MT_POSITION_X, 400), (ABS_MT_POSITION_Y, 500),
                            (ABS_MT_SLOT, 1), (ABS_MT_TRACKING_ID, 9),
                            (ABS_MT_POSITION_X, 1500), (ABS_MT_POSITION_Y, 800)):
            self.event(EV_ABS, code, value)
        self.event(EV_SYN, SYN_REPORT, 0)
        self.assertEqual(
            self.reader.touches,
            [
                {"slot": 0, "tracking_id": 7, "x": 400, "y": 500},
                {"slot": 1, "tracking_id": 9, "x": 1500, "y": 800},
            ],
        )

    def test_minus_one_releases_only_selected_slot(self):
        self.test_commits_two_contacts_on_syn_report()
        self.event(EV_ABS, ABS_MT_SLOT, 0)
        self.event(EV_ABS, ABS_MT_TRACKING_ID, -1)
        self.event(EV_SYN, SYN_REPORT, 0)
        self.assertEqual(self.reader.touches, [{"slot": 1, "tracking_id": 9, "x": 1500, "y": 800}])

    def test_coordinates_are_limited_to_dualsense_range(self):
        for code, value in ((ABS_MT_TRACKING_ID, 2), (ABS_MT_POSITION_X, 9000),
                            (ABS_MT_POSITION_Y, -8)):
            self.event(EV_ABS, code, value)
        self.event(EV_SYN, SYN_REPORT, 0)
        self.assertEqual(self.reader.touches[0]["x"], 1919)
        self.assertEqual(self.reader.touches[0]["y"], 0)


if __name__ == "__main__":
    unittest.main()
