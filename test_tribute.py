"""Simulated landscape frames and ADB-free mission flow."""
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import tool
import tribute


def mission(n):
    frame = np.full((893, 1622, 3), (43, 14, 8), np.uint8)
    cv2.putText(frame, "< TRO VE", (68, 61), 0, 1, (143, 201, 221), 4)
    cv2.putText(frame, "Nhiem Vu Tri An", (98, 151), 0, 1.5, (255,)*3, 6)
    frame[587:608, 215:622] = (255, 103, 141)
    frame[762:782, 215:622] = (65, 60, 60)
    if n == 20:
        frame[762:782, 215:622] = (255, 103, 141)
        cv2.polylines(frame, [np.array([[147,772],[155,781],[175,761]])], False, (220,145,255), 6)
    else:
        frame[762:782, 215:215+round(n*407/20)] = (252, 148, 245)
        cv2.putText(frame, f"{n}/20", (130, 780), 0, .68, (212,226,231), 2)
    return frame


class TributeTests(unittest.TestCase):
    @patch("tribute._counter", return_value=None)
    def test_track_without_tesseract(self, counter):
        for n in range(21):
            for size in [(960,540), (1280,720), (1920,1080)]:
                with self.subTest(n=n, size=size):
                    frame = cv2.resize(mission(n), size)
                    self.assertTrue(tribute.back_position(frame))
                    self.assertEqual(tribute.read_progress(frame), n)

    def test_disagreement_and_missing_check(self):
        with patch("tribute._counter", return_value=8):
            self.assertIsNone(tribute.read_progress(mission(9)))
        frame = mission(20)
        frame[740:800, 120:184] = 0
        self.assertIsNone(tribute.read_progress(frame))

    @patch("tribute.pytesseract.image_to_string", return_value=" 9 / 20\n")
    @patch("tribute.Path.is_file", return_value=True)
    def test_counter_ocr(self, exists, ocr):
        self.assertEqual(tribute.read_progress(mission(9)), 9)
        ocr.assert_called_once()
        ocr.return_value = "10/20"
        self.assertIsNone(tribute.read_progress(mission(9)))

    def run_bot(self, n, prior=0, miss=False, no_return=False):
        fallback, received = Mock(return_value=None), Mock()
        bot = tool.AutoBot("test", 1, config={"confirm_limit":fallback, "on_tribute":received,
                                             "progress_key":"test"})
        lobby = np.zeros((900,1600,3), np.uint8)
        cv2.circle(lobby, (1400,560), 68, (205,64,163), -1)
        cv2.circle(lobby, (1400,560), 35, (202,222,252), -1)
        bot.screen_img = lobby
        bot.log = bot._save = bot._restore = bot.sleep_and_check = Mock()
        bot.sotran = prior
        bot.click = Mock()
        bot.started, bot.action, bot.result_seen = None, 0, False
        frames = iter([("choi",(1,1)), ("choi",(2,2)), ("choi",(3,3))])
        def screen():
            if no_return and bot.click.call_count >= 2:
                if bot._screen.call_count >= 12:
                    tool.STOP_BOT = True
                return "loading", None
            frame = next(frames, None)
            if not frame:
                tool.STOP_BOT = True
                return "unknown", None
            return frame
        bot._screen = Mock(side_effect=screen)
        def capture():
            bot.screen_img = mission(n) if not miss else lobby
            return True
        bot.chup = capture
        with patch.object(tool, "STOP_BOT", False), patch("tribute._counter", return_value=None):
            bot.chay_tu_choi()
        return bot, fallback, received

    def test_order_and_resume(self):
        for prior in (0, 3):
            bot, fallback, received = self.run_bot(9, prior)
            fallback.assert_not_called()
            received.assert_called_once_with(bot)
            self.assertEqual((bot.sotran, bot.gioi_han_tran), (9, 20))
            self.assertEqual([c.args for c in bot.click.call_args_list],
                             [(1400,560), (146,49), (3,3)])

    def test_completed_returns_without_playing(self):
        bot, fallback, received = self.run_bot(20)
        self.assertEqual((bot.sotran, bot.gioi_han_tran), (20, 20))
        self.assertEqual(bot.click.call_count, 2)
        fallback.assert_not_called()

    def test_missing_page_does_not_play(self):
        bot, fallback, received = self.run_bot(9, miss=True)
        fallback.assert_not_called()
        received.assert_not_called()
        self.assertEqual([c.args for c in bot.click.call_args_list], [(1400,560)]*3)

    def test_no_lobby_after_back(self):
        bot, fallback, received = self.run_bot(9, no_return=True)
        fallback.assert_not_called()
        received.assert_not_called()
        self.assertEqual(bot.click.call_count, 2)

    @patch("tribute.read_progress", side_effect=[2, 9, 9])
    def test_wait_for_stable_reading(self, read):
        bot, fallback, received = self.run_bot(9)
        self.assertEqual(read.call_count, 3)
        self.assertEqual((bot.sotran, bot.gioi_han_tran), (9, 20))

    @patch("tool.run_adb", side_effect=AssertionError("Unexpected ADB call"))
    @patch("tribute._counter", return_value=None)
    def test_machine_02_from_lobby_to_final_result(self, counter, adb):
        # Exercise the real screen classifier, including the first lobby frame
        # where the event shortcut is still loading.
        fallback, received = Mock(return_value=None), Mock()
        bot = tool.AutoBot("127.0.0.1:16448", 2, config={
            "label": "Test02", "progress_key": "test02",
            "confirm_limit": fallback, "on_tribute": received})
        bot._screen_size = (960, 540)
        def button(name, x, y):
            frame = np.zeros((540, 960, 3), np.uint8)
            tpl = bot._resize_template(cv2.imread(name + ".png"))
            h, w = tpl.shape[:2]
            frame[y:y+h, x:x+w] = tpl
            return frame, (x+w//2, y+h//2)

        initial, play = button("choi", 662, 434)
        lobby = initial.copy()
        cv2.circle(lobby, (840,337), 41, (205,64,163), -1)
        cv2.circle(lobby, (840,337), 21, (202,222,252), -1)
        page = cv2.resize(mission(9), bot._screen_size)
        room, start = button("batdau", 645, 419)
        result, _ = button("choilai", 400, 375)
        frames = iter([initial, lobby, page, page, lobby, lobby] + [room, result] * 11)
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        bot.click, bot.log, bot.sleep_and_check, bot._save = Mock(), Mock(), Mock(), Mock()
        with patch.object(bot, "_state_path") as path:
            path.return_value.read_text.side_effect = FileNotFoundError
            bot.chay_tu_choi()
        self.assertEqual([c.args for c in bot.click.call_args_list[:4]],
                         [(840,337), (86,30), play, start])
        self.assertEqual((bot.sotran, bot.gioi_han_tran), (20, 20))
        self.assertIsNone(next(frames, None))
        received.assert_called_once_with(bot)
        fallback.assert_not_called()
