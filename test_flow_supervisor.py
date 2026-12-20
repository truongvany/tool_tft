"""Offline gameplay recovery tests, with no ADB or real progress files."""
import subprocess
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import tool
from flow_supervisor import FlowSupervisor
from screen_markers import PENGU, lobby_dialog


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.enterContext(patch("time.monotonic", side_effect=lambda: self.now))
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        self.adb = self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("ADB")))
        self.phase = Mock()
        bot = self.bot = tool.AutoBot("local", 1, config={"on_phase": self.phase})
        bot._restore, bot._save, bot.log = Mock(), Mock(), Mock()
        bot.started, bot.result_seen = None, False
        bot._screen_size = (960, 540)
        bot.screen_img = np.full((540, 960, 3), 40, np.uint8)
        bot.sleep_and_check = Mock()

    def run_steps(self, rows):
        frames = iter(rows)

        def screen():
            row = next(frames, None)
            if row is None:
                tool.STOP_BOT = True
                return "unknown", None
            self.now, stage, pos, *images = row
            if images:
                self.bot.screen_img = images[0]
            return stage, pos

        self.bot._screen = screen
        self.bot.click = Mock(return_value=True)
        self.bot.chay_tu_choi()
        return [call.args for call in self.bot.click.call_args_list]

    def test_learning_is_per_machine_and_retries_back_off(self):
        guard = FlowSupervisor(Mock())
        for duration in (4, 4.2, 14):
            guard.observe("choi", (1, 2), .4)
            guard.record_tap(3, True)
            self.now += duration
            guard.observe("batdau", (3, 4), .4)
        guard.observe("choi", (1, 2), .4)
        self.assertAlmostEqual(guard.predicted_delay(3), 5.88)
        other = FlowSupervisor(Mock())
        other.observe("choi", (1, 2), .4)
        self.assertEqual(other.predicted_delay(3), 3)
        guard.record_tap(3, False)
        self.assertFalse(guard.ready())
        self.assertTrue(other.ready())
        self.now += 1
        self.assertTrue(guard.ready())
        guard.record_tap(3, True)
        self.now += 6
        self.assertFalse(guard.ready())
        guard.observe("batdau", None, .4)
        self.assertEqual(len(guard.samples["choi"]), 3)

    def test_timeout_drops_stale_pixels_and_does_not_advance(self):
        self.adb.side_effect = subprocess.TimeoutExpired("adb", 8)
        self.assertFalse(self.bot.chup())
        self.assertIsNone(self.bot.screen_img)
        self.assertEqual(self.adb.call_args.kwargs["timeout"], 8)
        self.assertFalse(self.bot.click(100, 200))

    def test_capture_loss_unknown_and_return(self):
        image = self.bot.screen_img
        taps = self.run_steps([(i, "unknown", None, None) for i in range(5)] + [
            (5, "unknown", None, image), (32, "unknown", None), (37, "choi", (810, 450))])
        self.assertEqual(taps, [(810, 450)])
        self.assertEqual([c.args[0] for c in self.phase.call_args_list],
                         ["Mất kết nối", "Đang nhận diện", "Cần kiểm tra máy", "Ở sảnh"])

    def test_retry_takes_fresh_coordinates_and_does_not_spam(self):
        taps = self.run_steps([(i, "choi", (800+i, 450)) for i in range(13)])
        self.assertEqual(taps, [(800, 450), (803, 450), (809, 450)])
        self.phase.assert_called_with("Đang thử lại")

    def test_no_phantom_match_from_stuck_confirmation(self):
        self.run_steps([(0, "surrender", (1, 2)), (1, "confirm", (4, 5)),
                        (4, "confirm", (4, 5)), (6, "unknown", None)])
        self.assertEqual(self.bot.sotran, 0)
        self.assertFalse(self.bot.result_seen)

    def test_result_after_retries_is_counted_only_once(self):
        self.run_steps([(0, "surrender", (1, 2)), (1, "confirm", (4, 5)),
                        (4, "confirm", (4, 5)), (6, "result", (1, 1)), (9, "result", (1, 1))])
        self.assertEqual(self.bot.sotran, 1)

    def test_wait_for_live_board(self):
        self.bot.started = tool.time.time() - 480
        self.bot.action = 6
        changed = self.bot.screen_img.copy()
        changed[0:40] = 150
        taps = self.run_steps([(0, "game", (60, 470)), (1, "game", (60, 470)),
                               (7, "game", (60, 470)), (8, "game", (58, 471), changed)])
        self.assertEqual(taps, [(60, 470), (58, 471)])
        self.phase.assert_any_call("Chờ máy phản hồi")
        self.assertEqual(self.bot.action, 8)

    def test_missing_xp_never_replays_old_position(self):
        self.bot.started = tool.time.time() - 480
        self.bot.action = 9
        self.assertEqual(self.run_steps([(i, "game", None) for i in (0, 7, 16)]), [])
        self.assertEqual(self.bot.action, 29)
        self.assertEqual(self.bot.sotran, 0)

    def test_real_panel_and_x_above_play(self):
        image = self.bot.screen_img
        play = self.bot._resize_template(cv2.imread("choi.png"))
        h, w = play.shape[:2]
        image[430:430+h, 660:660+w] = play
        self.bot.chup = lambda: setattr(self.bot, "screen_img", image) or True
        self.assertEqual(self.bot._screen()[0], "choi")
        cv2.rectangle(image, (210, 120), (750, 410), (170, 170, 170), 2)
        self.assertEqual(self.bot._screen(), ("modal_wait", None))
        image[130:166, 700:736] = PENGU["news_close"][:, :, None]
        self.assertEqual(self.bot._screen(), ("modal_close", (718, 148)))
        self.assertEqual(lobby_dialog(cv2.resize(image, (1920, 1080)))[0], "modal_close")

    def test_tutorial_shop_does_not_trap_return_to_lobby(self):
        image = self.bot.screen_img
        self.bot.pengu_step = "pengu_shop"
        self.bot.chup = lambda: setattr(self.bot, "screen_img", image) or True
        self.assertEqual(self.bot._screen(), ("pengu_wait", None))
        play = self.bot._resize_template(cv2.imread("choi.png"))
        h, w = play.shape[:2]
        image[430:430+h, 660:660+w] = play
        self.assertEqual(self.bot._screen()[0], "choi")
        self.assertIsNone(self.bot.pengu_step)

    def test_new_panel_requires_stable_close_and_resumes(self):
        taps = self.run_steps([(0, "modal_wait", None), (1, "modal_close", (600, 100)),
                               (2, "modal_close", (700, 110)), (3, "modal_close", (700, 110)),
                               (4, "choi", (810, 450))])
        self.assertEqual(taps, [(700, 110), (810, 450)])
        self.assertIsNone(self.bot.pengu_step)


if __name__ == "__main__":
    unittest.main()
