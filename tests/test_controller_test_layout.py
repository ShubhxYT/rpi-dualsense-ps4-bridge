from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ControllerTestLayoutTests(unittest.TestCase):
    def test_touchpad_placeholder_is_below_controller(self):
        source = (ROOT / "dashboard" / "controller_test_server.py").read_text()
        self.assertIn('id="touchpadSurface"', source)
        self.assertIn('id="touchContact0"', source)
        self.assertIn('id="touchContact1"', source)
        self.assertIn("aspect-ratio:16/9", source)
        self.assertIn("renderTouches(s.touches||[],s.touch_path)", source)
        self.assertIn("touch.x/1919*100", source)
        self.assertIn("touch.y/1079*100", source)
        self.assertIn("● Reading '+touchPath", source)
        self.assertIn('"</main><script>"', source)

    def test_streamlit_iframe_has_room_for_both_panels(self):
        source = (ROOT / "dashboard" / "app.py").read_text()
        self.assertIn("height=960", source)


if __name__ == "__main__":
    unittest.main()
