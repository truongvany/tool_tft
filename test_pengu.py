"""Offline lobby and tutorial checks. No emulator or user data required."""
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import tool
from account_flow import Handoff
from screen_markers import PENGU


def frame(**tiles):
    image = np.zeros((540, 960, 3), np.uint8)
    for name, (x, y) in tiles.items():
        tile = cv2.cvtColor(PENGU[name], cv2.COLOR_GRAY2BGR)
        h, w = tile.shape[:2]
        image[y:y+h, x:x+w] = tile
    return image


class PenguTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("ADB")))
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        bot = self.bot = tool.AutoBot("test", 1, config={"auto_tribute": True})
        bot._screen_size = (960, 540)
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        bot._restore, bot._save = Mock(), Mock()
        bot._complete_match = Mock(wraps=bot._complete_match)
        bot._tribute_progress = Mock(return_value=20)
        self.back = dict(journey=(73,21), skip_icon=(897,55))

    def play(self, images):
        bot = self.bot
        frames = iter(images)
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        bot.chay_tu_choi()

    def test_open_journey_from_lobby_before_play_and_skip_once(self):
        lobby = frame(journey_label=(86,120), journey_book=(57,119))
        tile = self.bot._resize_template(cv2.imread("choi.png"))
        h, w = tile.shape[:2]
        lobby[420:420+h,650:650+w] = tile
        journey = frame(**self.back)
        journey[420:420+h,650:650+w] = tile
        skip = frame(**self.back, skip_title=(449,113), skip=(459,375))
        tick = frame(**self.back, confirm_title=(350,194), confirm_tick=(535,311))
        self.play([lobby, lobby, journey, skip, tick, tick, lobby])
        self.assertEqual([c.args for c in self.bot.click.call_args_list],
                         [(156,132), (916,74), (522,392), (559,327)])
        self.bot._tribute_progress.assert_called_once()
        self.bot._complete_match.assert_not_called()
        self.assertEqual(self.bot.sotran, 20)  # The mocked mission reports 20/20.

    def test_shop_covers_gear_until_blank_tap_works(self):
        shop = frame(shop_hint=(394,221), shop_guide=(316,223), shop_odds=(683,213))
        board = frame(opponent=(869,103), fight=(870,351), gear=(793,12))
        self.bot.pengu_step = "pengu_loading"
        self.bot.started = None
        self.bot.click.side_effect = lambda *args: setattr(tool, "STOP_BOT", True)
        with (patch.object(tool, "run_adb", return_value=Mock(returncode=0)) as adb,
              patch.object(tool.time, "monotonic", side_effect=lambda: self.clock)):
            self.clock = 0
            self.bot.sleep_and_check.side_effect = lambda delay: setattr(self, "clock", self.clock + delay)
            self.play([shop, shop, shop, board])
        self.assertEqual([c.args[0][-3:] for c in adb.call_args_list],
                         [["tap","480","378"], ["tap","614","389"]])
        self.bot.click.assert_called_once_with(812,31)
        self.assertIsNone(self.bot.started)
        self.assertEqual(self.bot.sotran, 0)

    def test_shop_odds_alone_never_trigger_tutorial(self):
        self.bot.chup = lambda: setattr(self.bot, "screen_img", frame(shop_odds=(683,213))) or True
        self.assertNotEqual(self.bot._screen()[0], "pengu_shop")

    def test_inset_settings_overrides_board_and_gear(self):
        image = frame(opponent=(869,103), fight=(870,351), gear=(793,12))
        self.bot.pengu_step = "pengu_settings"
        self.bot.chup = lambda: setattr(self.bot, "screen_img", image) or True
        for key, x, y in [("audio",290,147), ("jump",294,433)]:
            tile = cv2.resize(PENGU[key], None, fx=.78, fy=.78)
            h, w = tile.shape
            image[y:y+h,x:x+w] = tile[:,:,None]
            stage, pos = self.bot._screen()
            if key == "audio":
                self.assertEqual((stage, pos), ("pengu_wait", None))
            else:
                self.assertEqual(stage, "pengu_jump")
                self.assertLessEqual(abs(pos[0]-349), 2)
                self.assertLessEqual(abs(pos[1]-446), 2)

    def test_retry_clear_until_gear_is_visible(self):
        self.bot.pengu_step = "pengu_clear"
        image = frame(opponent=(869,103), fight=(870,351))
        self.bot.chup = lambda: setattr(self.bot, "screen_img", image) or True
        self.assertEqual(self.bot._screen(), ("pengu_clear", (451,308)))

    def test_failed_tap_does_not_advance(self):
        def fail(*args):
            tool.STOP_BOT = True
            return False
        self.bot.click.side_effect = fail
        self.play([frame(opponent=(869,103), fight=(870,351), gear=(793,12))])
        self.bot.click.assert_called_once()
        self.assertIsNone(self.bot.pengu_step)

    def test_pengu_then_news_before_tribute(self):
        board = frame(opponent=(869,103), fight=(870,351), gear=(793,12))
        settings = frame(audio=(227,113), jump=(240,477))
        check = frame()
        tile = self.bot._resize_template(cv2.imread("xacnhan.png"))
        h, w = tile.shape[:2]
        check[300:300+h,480:480+w] = tile
        confirm = frame(**self.back, confirm_title=(350,194), confirm_tick=(535,311))
        news = frame(news_close=(862,51), news_details=(149,465))
        lobby = frame()
        tile = self.bot._resize_template(cv2.imread("choi.png"))
        h, w = tile.shape[:2]
        lobby[420:420+h,650:650+w] = tile
        self.play([frame(card=(503,161), choncc=(520,305)), board, board, settings,
                   check, frame(win=(370,119), points=(349,351), resume=(408,469)),
                   frame(**self.back), frame(**self.back, skip_title=(449,113), skip=(459,375)),
                   confirm, confirm, news, news, lobby])
        clicks = [c.args for c in self.bot.click.call_args_list]
        self.assertEqual(clicks[:3], [(451,308), (812,31), (310,494)])
        self.assertEqual(clicks[4:], [(480,487), (916,74), (522,392), (559,327), (880,69)])
        self.bot._tribute_progress.assert_called_once()
        self.bot._complete_match.assert_not_called()
        self.assertEqual(self.bot.sotran, 20)
        self.assertIsNone(self.bot.started)

    def test_dialog_blocks_background_and_unrelated_x(self):
        for tiles, expected in [
            (dict(**self.back, confirm_title=(350,194)), "pengu_wait"),
            (dict(**self.back, confirm_title=(350,194), confirm_tick=(535,311)), "pengu_skip_ok"),
            (dict(news_close=(862,51)), "unknown"),
            (dict(news_details=(149,465)), "unknown"),
            (dict(gear=(793,12)), "unknown"),
        ]:
            self.bot.chup = lambda: setattr(self.bot, "screen_img", frame(**tiles)) or True
            self.assertEqual(self.bot._screen()[0], expected)

    def test_stop_during_capture_and_device_isolation(self):
        self.bot.pengu_step = "pengu_skip"
        other = tool.AutoBot("second", 2)
        self.assertIsNone(other.pengu_step)
        def capture():
            self.bot.screen_img = frame(**self.back, confirm_title=(350,194), confirm_tick=(535,311))
            tool.STOP_BOT = True
            return True
        self.bot.chup = capture
        self.bot.chay_tu_choi()
        self.bot.click.assert_not_called()
        self.bot._tribute_progress.assert_not_called()

    def test_post_login_handoff_without_visible_play_button(self):
        bot = self.bot
        for overlay in (frame(news_close=(862,51), news_details=(149,465)),
                        frame(opponent=(869,103), fight=(870,351))):
            images = iter([frame(), overlay, overlay])
            def capture():
                bot.screen_img = next(images)
                return True
            bot.chup = capture
            bot.tim_vi_tri_anh = Mock(return_value=None)
            with patch("account_flow.account_screen", side_effect=[
                    ("form", None), (None, None), (None, None)]):
                self.assertTrue(Handoff(bot, Mock()).login())
            bot.click.assert_not_called()
