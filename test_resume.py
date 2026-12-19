"""Offline regression tests. No emulator input or real progress files."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import tool


class ResumeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("ADB")))
        self.clock = self.enterContext(patch.object(tool.time, "time", return_value=10000))

    def run_frames(self, device, frames, limit=2):
        tool.STOP_BOT = False
        bot = tool.AutoBot(device, 1, config={"gioi_han_tran": limit})
        bot.log = Mock()
        bot.click = Mock()
        bot.sleep_and_check = Mock()
        bot._screen_size = (960, 540)
        frames = iter(frames)

        def screen():
            name = next(frames, None)
            if name is None:
                tool.STOP_BOT = True
            return name, (57, 482)

        bot._screen = screen
        bot.chay_tu_choi()
        return bot

    def test_room_returns_to_lobby_and_retries_before_play(self):
        bot = tool.AutoBot("A", 1, config={"on_tribute": Mock()})
        bot._screen = Mock(side_effect=[
            ("batdau", (1,1)), ("batdau", (1,1)),
            ("dauthuong", (2,2)), ("dauthuong", (2,2)),
            ("choi", (3,3)), ("choi", (4,4)), ("choi", (5,5)),
            ("batdau", (6,6)), ("result", (7,7))])
        bot.screen_img = Mock()
        bot._tribute_progress = Mock(side_effect=[None, 19])
        bot.log, bot.sleep_and_check, bot.click = Mock(), Mock(), Mock()
        with patch("tribute.back_position", return_value=(10, 10)):
            bot.chay_tu_choi()
        self.assertEqual([c.args for c in bot.click.call_args_list],
                         [(10,10), (10,10), (5,5), (6,6)])
        self.assertEqual((bot.sotran, bot.gioi_han_tran), (20, 20))
        self.assertEqual(bot._tribute_progress.call_count, 2)
        bot.config["on_tribute"].assert_called_once_with(bot)

    def test_room_back_is_bounded_and_never_starts_unverified_game(self):
        bot = tool.AutoBot("A", 1, config={"on_tribute": Mock()})
        bot.log, bot.sleep_and_check, bot.click = Mock(), Mock(), Mock()
        bot.screen_img = Mock()
        frames = iter(["batdau"]*8)
        def screen():
            if not next(frames, None):
                tool.STOP_BOT = True
            return "batdau", (3,3)
        bot._screen = screen
        with patch("tribute.back_position", return_value=None), patch("tool.run_adb") as adb:
            bot.chay_tu_choi()
        self.assertEqual(adb.call_count, 2)
        adb.assert_called_with(["-s", "A", "shell", "input", "keyevent", "KEYCODE_BACK"])
        bot.click.assert_not_called()
        bot.config["on_tribute"].assert_not_called()

    def test_independent_clocks_and_restart(self):
        self.run_frames("A", ["game"])
        self.clock.return_value += 120
        self.run_frames("B", ["game"])
        self.clock.return_value += 240
        a = self.run_frames("A", ["unknown", "game"])
        b = self.run_frames("B", ["game"])
        self.assertIn("01:30", str(a.log.call_args_list))
        self.assertIn("03:30", str(b.log.call_args_list))
        a.click.assert_not_called()
        b.click.assert_not_called()
        self.clock.return_value += 90
        a = self.run_frames("A", ["game"] * 7)
        self.assertEqual(a.action, 7)
        self.assertEqual(self.run_frames("A", ["game"]).action, 8)
        self.run_frames("B", ["game"]).click.assert_not_called()

    def test_result_once_and_final_stop(self):
        first = self.run_frames("A", ["game", "result", "result"])
        self.assertEqual(first.sotran, 1)
        next_bot = self.run_frames("A", ["result", "batdau", "accept", "game", "result"])
        self.assertEqual(next_bot.sotran, 2)
        self.assertEqual(next_bot.click.call_count, 3)
        self.assertIn("done", str(next_bot.log.call_args))
        self.assertEqual(self.run_frames("A", ["result"]).sotran, 0)

    def test_reconnect_preserves_clock_and_count(self):
        self.run_frames("A", ["result", "batdau", "game"])
        self.clock.return_value += 270
        bot = self.run_frames("A", ["reconnect", "reconnect", "unknown", "game"])
        self.assertEqual(bot.sotran, 1)
        self.assertIn("03:00", str(bot.log.call_args_list))
        bot.click.assert_called_once()

    def test_loading_bar_blocks_false_game_mode_match(self):
        import cv2
        import numpy as np
        bot = tool.AutoBot("loading", 1)
        def capture():
            bot.screen_img = frame
            return True
        bot.chup = capture
        bot._screen_size = (960, 540)
        frame = np.zeros((540, 960, 3), dtype=np.uint8)
        tile = bot._resize_template(cv2.imread("dauthuong.png"))
        h, w = tile.shape[:2]
        frame[180:180+h, 410:410+w] = tile
        self.assertEqual(bot._screen()[0], "dauthuong")
        frame[506:516,205:660] = (41,28,22)
        frame[506,205:660] = (153,112,45)
        frame[515,205:660] = (175,123,52)
        self.assertEqual(bot._screen(), ("loading", None))
        self.run_frames("loading", ["loading", "loading"]).click.assert_not_called()

    def test_direct_entry(self):
        for stage in ("choi", "dauthuong", "batdau", "accept", "surrender"):
            with self.subTest(stage=stage):
                self.run_frames(stage, [stage]).click.assert_called_once_with(57, 482)
        exit_bot = self.run_frames("exit", ["surrender", "confirm"])
        self.assertEqual(exit_bot.click.call_count, 2)
        self.assertEqual(exit_bot.action, 30)
        self.run_frames("other", ["unknown", "locked", "unknown"]).click.assert_not_called()
        final = self.run_frames("final", ["game", "result"], 1)
        final.click.assert_not_called()
        self.assertEqual(final.sotran, 1)

    def test_clear_stale_state(self):
        self.run_frames("A", ["game"])
        self.clock.return_value += 460
        self.run_frames("A", ["batdau"])
        self.run_frames("A", ["game"]).click.assert_not_called()
        self.clock.return_value += 3700
        self.run_frames("A", ["game"]).click.assert_not_called()

    def test_screen_detection(self):
        import cv2
        import numpy as np
        bot = tool.AutoBot("test", 1)
        bot._screen_size = (960, 540)
        def capture():
            bot.screen_img = frame
            return True
        bot.chup = capture
        for name, stage, x, y in [
            ("choi", "choi", 650, 420), ("batdau", "batdau", 650, 420),
            ("dauthuong", "dauthuong", 220, 100), ("chapnhan", "accept", 400, 380),
            ("muaxp", "game", 30, 460), ("nhandien", "game", 10, 10),
            ("choilai", "result", 400, 380), ("xacnhan", "confirm", 480, 300),
            ("dauhang", "surrender", 400, 300), (None, "unknown", 0, 0)]:
            with self.subTest(name=name):
                frame = np.zeros((540, 960, 3), dtype=np.uint8)
                bot.action = 29 if name in ("xacnhan", "dauhang") else 0
                bot.surrender_sent = False
                if name:
                    tpl = bot._resize_template(cv2.imread(name + ".png"))
                    h, w = tpl.shape[:2]
                    frame[y:y+h, x:x+w] = tpl
                if name == "xacnhan":
                    self.assertNotEqual(bot._screen()[0], "confirm")
                    bot.surrender_sent = True
                self.assertEqual(bot._screen()[0], stage)


if __name__ == "__main__":
    unittest.main()
