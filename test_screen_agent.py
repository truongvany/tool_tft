"""Tests use private frame buffers and a simulated ADB transport."""
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import tool
from screen_agent import ScreenAgent, View
from screen_markers import MARKERS


def settings_frame():
    image = np.zeros((540, 960, 3), np.uint8)
    for key, x, y in (("settings_title", 90, 61), ("general", 86, 124), ("logout", 270, 182)):
        tile = MARKERS[key]
        h, w = tile.shape
        image[y:y+h, x:x+w] = tile[:, :, None]
    return image


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        self.adb = self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("ADB")))
        self.stop, self.pause = threading.Event(), threading.Event()
        self.notice = Mock()
        self.bot = bot = tool.AutoBot("A", 1, config={
            "stop_event": self.stop, "pause_event": self.pause, "agent_notice": self.notice,
            "screen_agent": True})
        bot.started = None
        bot.checking_tribute = bot.result_seen = False
        bot.log = Mock()
        self.probe = tool.AutoBot("A", 1)
        self.probe.click = Mock(return_value=True)
        self.agent = ScreenAgent(bot, self.probe, self.stop.is_set, self.pause.is_set)

    def feed(self, *views):
        self.agent.read = Mock(side_effect=views)
        while self.agent.read.call_count < len(views):
            self.bot._scan_id += 1
            self.agent.tick()
            if self.pause.is_set():
                break

    def test_change_before_repair_discards_target(self):
        popup = View("modal_close", (700, 120))
        self.feed(popup, popup, View("choi", (810, 460)))
        self.probe.click.assert_not_called()

    def test_repair_requires_fresh_target_and_verifies_effect(self):
        self.agent.record("choi", True)
        self.agent.record("choi", True)
        lobby = View("choi", (810, 450))
        self.feed(lobby, lobby, lobby, View("dauthuong", (100, 300)))
        self.probe.click.assert_called_once_with(810, 450)
        self.assertEqual(self.agent.transitions["choi"]["dauthuong"], 1)
        self.assertIsNone(self.agent.sent)
        self.assertIn("Đã xác nhận", self.notice.call_args.args[0])

    def test_repair_invalidates_foreground_frame(self):
        self.bot.agent = self.agent
        self.bot._frame_revision = self.agent.revision
        self.bot._dispatch_input = Mock()
        popup = View("modal_close", (700, 120))
        self.feed(popup, popup, popup)
        self.assertFalse(self.bot._send_input("tap", "50", "50"))
        self.bot._dispatch_input.assert_not_called()
        self.probe.click.assert_called_once_with(700, 120)

    def test_foreground_input_during_capture_cancels_repair(self):
        popup = View("news_close", (818, 75))
        self.feed(popup)
        def capture():
            self.agent.record("news_close", True)
            return popup
        self.agent.read = capture
        self.agent.tick()
        self.probe.click.assert_not_called()

    def test_wrong_room_uses_visible_back_only(self):
        self.bot.checking_tribute = True
        self.feed(*([View("wrong_room", (83, 29))] * 6))
        self.probe.click.assert_called_once_with(83, 29)
        self.assertFalse(self.agent.allowed(View("batdau", (720, 451))))
        self.assertFalse(self.agent.allowed(View("wrong_room")))

    def test_unknown_and_cycles_pause_only_one_device(self):
        self.feed(*([View("unknown")] * 7))
        self.assertTrue(self.pause.is_set())
        self.assertTrue(self.notice.call_args.args[1])
        self.assertFalse(tool.is_paused(tool.AutoBot("B", 2)))
        self.pause.clear()
        self.feed(*([View("choi"), View("dauthuong")] * 3))
        self.assertTrue(self.pause.is_set())
        self.assertIn("vòng lặp", self.notice.call_args.args[0])
        self.probe.click.assert_not_called()

    def test_stubborn_modal_does_not_create_endless_taps(self):
        self.feed(*([View("modal_close", (700, 120))] * 16))
        self.assertEqual(self.probe.click.call_count, 2)
        self.assertTrue(self.pause.is_set())

    def test_loading_animation_and_intentional_wait_are_not_missed_actions(self):
        self.feed(*(View("loading", signature=bytes([n])) for n in range(45)))
        self.feed(*([View("game")] * 45))
        self.assertFalse(self.pause.is_set())
        self.feed(*([View("loading", signature=b"stuck")] * 40))
        self.assertTrue(self.pause.is_set())
        self.probe.click.assert_not_called()

    def test_transition_history_changes_missed_tap_decision(self):
        lobby = View("choi", (818, 461))
        for _ in range(4):
            self.agent.record("choi", True)
            self.feed(View("batdau"))
        self.agent.record("choi", True)
        self.feed(lobby, lobby)
        self.probe.click.assert_not_called()
        self.feed(lobby, lobby)
        self.probe.click.assert_called_once_with(818, 461)

    def test_protected_and_stopped_sessions(self):
        self.feed(*([View("protected")] * 16))
        self.agent.read = Mock()
        self.bot._auth_transition = True
        self.agent.tick()
        self.bot._auth_transition = False
        self.stop.set()
        self.agent.tick()
        self.agent.read.assert_not_called()
        self.probe.click.assert_not_called()
        self.assertFalse(self.pause.is_set())

    def test_background_thread_recovers_while_game_worker_is_blocked(self):
        image = cv2.imencode(".png", settings_frame())[1].tobytes()
        inputs, observer_threads = [], set()
        handled = threading.Event()
        def transport(args, **kwargs):
            observer_threads.add(threading.current_thread().name)
            if "screencap" in args:
                return Mock(returncode=0, stdout=image)
            inputs.append(args)
            handled.set()
            return Mock(returncode=0)
        self.adb.side_effect = transport
        original = self.bot.screen_img = np.zeros((10, 10, 3), np.uint8)
        self.bot._restore = Mock()
        def blocked_screen():
            try:
                self.assertTrue(handled.wait(6))
                return "unknown", None
            finally:
                self.stop.set()
        self.bot._screen = blocked_screen
        self.bot.chay_tu_choi()
        self.assertEqual(inputs, [["-s", "A", "shell", "input", "keyevent", "KEYCODE_BACK"]])
        self.assertEqual(observer_threads, {"screen-agent-A"})
        self.assertIs(original, self.bot.screen_img)
        self.assertIsNone(self.bot.agent)
        self.assertFalse(any(t.name == "screen-agent-A" for t in threading.enumerate()))


if __name__ == "__main__":
    unittest.main()
