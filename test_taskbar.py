import unittest
from unittest.mock import patch

import claude_widget as widget


class TaskbarTests(unittest.TestCase):
    @patch.object(widget.ctypes, "windll")
    def test_failed_draw_restores_main_window_scaling(self, dll):
        switch = dll.user32.SetThreadDpiAwarenessContext
        switch.return_value = 123

        @widget._native_taskbar_pixels
        def draw():
            raise RuntimeError

        with self.assertRaises(RuntimeError):
            draw()
        self.assertEqual([call.args for call in switch.call_args_list], [(-4,), (123,)])

    @patch.object(widget.ctypes, "windll")
    def test_outliers_and_failed_reads(self, dll):
        pixel = dll.gdi32.GetPixel
        pixel.side_effect = [0xffffff, 0x302010, 0x302010, 0xffffff, 0x302010]
        self.assertEqual(widget._taskbar_bg(100, 0, 60), "#102030")
        pixel.side_effect = [-1, 0xffffffff, -1, 0xffffff, 0xffffff]
        self.assertIsNone(widget._taskbar_bg(100, 0, 60))
        self.assertEqual(dll.user32.ReleaseDC.call_count, 2)

    @patch.object(widget, "_taskbar_bg", side_effect=["#eeeeee", "#202020", None])
    def test_stationary_readout_recovers_and_keeps_last_valid_color(self, sample):
        view = widget.TaskbarReadout(None, None, None, None, None)
        slot = (100, 1140, 280, 60)
        with patch.object(widget.time, "monotonic", side_effect=[0, 1, 3, 6]):
            view._refresh_bg(slot)
            view._slot = slot
            view._refresh_bg(slot)
            self.assertEqual(sample.call_count, 1)
            self.assertEqual(view._bg, "#eeeeee")
            view._refresh_bg(slot)
            self.assertEqual(view._bg, "#202020")
            view._refresh_bg(slot)
            self.assertEqual(view._bg, "#202020")
