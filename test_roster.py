import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import tool
from account_flow import Handoff
from screen_markers import MARKERS, account_screen, menu_target
from roster import Roster, parse_names


class ListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=self.tmp))
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("unexpected ADB")))

    def test_validated_list(self):
        self.assertEqual(parse_names("\ufeff# test\n\n Alice#123 \r\nAn"), ["Alice#123","An"])
        for text in ["alias|secret", "alias:secret", "Tài\ntài"]:
            with self.assertRaises(ValueError):
                parse_names(text)

    def test_named_run_waits_at_riot_form(self):
        bot = tool.AutoBot("P", 1, config={"label": "Nau"})
        bot._screen_size = (960,540)
        def capture():
            bot.screen_img = self.frame(heading=(48,111),brand=(49,31))
            return True
        bot.chup = capture
        bot.click = Mock()
        self.assertEqual(bot._screen(), ("login_form",None))
        bot.click.assert_not_called()

    def test_direct_login_transition_ignores_spurious_game_controls(self):
        phase = Mock()
        bot = tool.AutoBot("P", 1, config={"label":"May01-test", "auto_tribute":True,
                                          "on_phase":phase})
        bot._restore, bot._save = Mock(), Mock()
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        bot._return_to_lobby = Mock()
        bot._tribute_progress = Mock(return_value=20)
        bot._screen = Mock(side_effect=[
            ("login_entry",(482,388)), ("dauthuong",(300,160)), ("unknown",None),
            ("login_form",None), ("login_form",None), ("batdau",(740,440)),
            ("choi",(760,450))])
        bot.chay_tu_choi()
        bot.click.assert_called_once_with(482,388)
        bot._return_to_lobby.assert_not_called()
        bot._tribute_progress.assert_called_once()
        self.assertEqual([c.args[0] for c in phase.call_args_list],
                         ["Đang mở đăng nhập Riot", "Chờ đăng nhập Riot", "Đang kiểm tra nhiệm vụ"])

    def test_resume_after_stop(self):
        names = ["A","B","C"]
        r = Roster(names, 2, ["P","Q"])
        r.played("P")
        r.finish("P")
        self.assertEqual(r.current("P")["name"],"C")
        r.played("Q")
        resumed = Roster(names, 2, ["Q","P","Z"])
        self.assertIsNone(resumed.current("Z"))
        self.assertTrue(resumed.current("Q")["logout"])
        self.assertEqual(resumed.current("P"), r.current("P"))
        self.assertEqual(resumed.finish("Q"),2)
        resumed.played("P")
        self.assertEqual(resumed.finish("P"),3)
        self.assertIsNone(resumed.current("P"))
        fresh = Roster(names, 2, ["P","Q"])
        self.assertNotEqual(fresh.current("P")["progress"],r.current("P")["progress"])

    def test_parallel_claims_and_progress(self):
        r = Roster([str(i) for i in range(20)], 1, ["P","Q","R"])
        jobs = []
        def worker(device):
            while job := r.current(device):
                jobs.append(job["name"])
                r.played(device)
                r.finish(device)
        threads = [threading.Thread(target=worker,args=(d,)) for d in r.devices]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(jobs,r.names)
        self.assertEqual(len(r.data["done"]), 20)

    def test_new_limit_does_not_reset_roster(self):
        r = Roster(["A","B","C"],2,["P","Q"],selected=["P"])
        r.played("P")
        r.finish("P", claim_next=False)
        self.assertIsNone(r.current("P"))
        r = Roster(["A","B","C"],5,["P","Q"],selected=["Q"])
        self.assertEqual(r.current("Q")["name"],"B")
        self.assertEqual(r.current("Q")["completed"],1)
        self.assertIsNone(r.current("P"))

    def test_progress_not_shared_on_same_machine(self):
        a=tool.AutoBot("P",1,config={"progress_key":"one"})
        b=tool.AutoBot("P",1,config={"progress_key":"two"})
        a._restore()
        a.sotran=7
        a._save()
        b._restore()
        self.assertEqual(b.sotran,0)
        a._restore()
        self.assertEqual(a.sotran,7)

    @staticmethod
    def frame(**regions):
        image = np.zeros((540,960),dtype=np.uint8)
        for k,(x,y) in regions.items():
            tpl = MARKERS[k]
            h,w = tpl.shape
            image[y:y+h,x:x+w] = tpl
        return cv2.cvtColor(image,cv2.COLOR_GRAY2BGR)

    def test_login_and_logout_960(self):
        entry = self.frame(entry=(332,355))
        form = self.frame(heading=(48,111),brand=(49,31))
        menu = self.frame(settings_title=(90,61),general=(86,124),logout=(270,182))
        self.assertEqual(account_screen(entry), ("entry",(482,388)))
        self.assertEqual(account_screen(form), ("form",None))
        self.assertEqual(menu_target(menu),("logout",(364,197)))
        wrong=self.frame(settings_title=(90,61),general=(86,124),logout=(270,323))
        self.assertIsNone(menu_target(wrong)[1])
        bot=tool.AutoBot("P",1)
        bot.click=Mock()
        bot.log=Mock()
        bot.sleep_and_check=Mock()
        lobby=self.frame()
        frames=iter([entry,form,form,lobby,lobby,menu,menu,entry])
        def capture():
            bot.screen_img=next(frames)
            return True
        bot.chup=capture
        bot.tim_vi_tri_anh=lambda *args,**kwargs: bot.screen_img is lobby
        flow=Handoff(bot,Mock())
        self.assertTrue(flow.login())
        bot.click.assert_called_once_with(482,388)
        self.assertTrue(flow.logout())
        self.assertEqual([c.args for c in bot.click.call_args_list],[(482,388),(364,197)])

    def test_final_result_returns_to_room_then_signs_out(self):
        bot = tool.AutoBot("P", 1, config={"gioi_han_tran": 1, "progress_key": "test"})
        bot._screen_size = (960, 540)
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()

        def add_button(frame, name, x, y):
            tpl = bot._resize_template(cv2.imread(name + ".png"))
            h, w = tpl.shape[:2]
            frame[y:y+h, x:x+w] = tpl
            return (x+w//2, y+h//2)

        result = self.frame()
        replay = add_button(result, "choilai", 400, 375)
        room = self.frame(lobby_gear=(859, 15))
        start = add_button(room, "batdau", 645, 419)
        menu = self.frame(settings_title=(90,61),general=(86,124),logout=(270,182))
        entry = self.frame(entry=(332,355))
        # Repeated loading frames must never trigger a second tap.
        frames = iter([result, result, result, room, room, menu, menu, entry])
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        bot.chay_tu_choi()
        bot.click.assert_not_called()
        self.assertEqual(bot.sotran, 1)
        self.assertTrue(Handoff(bot, Mock()).logout())
        clicks = [call.args for call in bot.click.call_args_list]
        self.assertNotIn(start, clicks)
        self.assertEqual(clicks, [replay, (874, 30), (364, 197)])
        bot._restore()
        self.assertEqual(bot.sotran, 1)

    def test_stop_while_waiting(self):
        bot=Mock()
        bot.chup.return_value=False
        bot.sleep_and_check.side_effect=lambda _:setattr(tool,"STOP_BOT",True)
        self.assertFalse(Handoff(bot,Mock()).login())
        bot.click.assert_not_called()

    def test_standalone_logout_needs_real_sign_out_screen(self):
        bot = tool.AutoBot("P", 1)
        bot._screen_size = (960,540)
        bot.screen_img = self.frame(settings_title=(90,61),general=(86,124),logout=(270,182))
        bot.chup = Mock(return_value=True)
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        flow = Handoff(bot, Mock())
        self.assertFalse(flow.logout(standalone=True))
        bot.click.assert_called_once_with(364,197)
        bot.screen_img = self.frame(entry=(332,355))
        self.assertTrue(flow.logout(standalone=True))
        bot.click.assert_called_once_with(364,197)

    def test_slow_logout_only_waits_after_first_tap(self):
        bot = tool.AutoBot("P", 1)
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        menu = self.frame(settings_title=(90,61), general=(86,124), logout=(270,182))
        frames = iter([menu]*12 + [self.frame(entry=(332,355))])
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        self.assertTrue(Handoff(bot, Mock()).logout(standalone=True))
        bot.click.assert_called_once_with(364,197)

    def test_cancel_one_during_capture_blocks_tap(self):
        stop = threading.Event()
        bot = tool.AutoBot("P", 1, config={"stop_event":stop})
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        def capture():
            bot.screen_img = self.frame(settings_title=(90,61),general=(86,124),logout=(270,182))
            stop.set()
            return True
        bot.chup = capture
        self.assertFalse(Handoff(bot, Mock()).logout(standalone=True))
        bot.click.assert_not_called()
        self.assertFalse(tool.should_stop(tool.AutoBot("Q",2)))

    def test_early_ack_does_not_skip_riot_form(self):
        bot = Mock(port="P", screen_img=self.frame(heading=(48,111), brand=(49,31)))
        bot.chup.return_value = True
        bot.sleep_and_check.side_effect = lambda _: setattr(tool, "STOP_BOT", True)
        def confirm(event):
            if event.get("wake"):
                event["wake"].set()
        self.assertFalse(Handoff(bot, confirm).login())
        bot.click.assert_not_called()

    def test_resumed_logout_never_taps_an_unknown_account(self):
        bot = Mock(port="P")
        frames = iter([self.frame(settings_title=(90,61),general=(86,124),logout=(270,182)),
                       self.frame(entry=(332,355))])
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        self.assertTrue(Handoff(bot, Mock()).logout(resume=True))
        bot.click.assert_not_called()

    def test_reconnect_requires_both_labels_and_continues_after_riot(self):
        bot = tool.AutoBot("P", 1)
        bot._screen_size = (960, 540)
        bot.click, bot.log, bot.sleep_and_check = Mock(), Mock(), Mock()
        disconnected = self.frame(disconnected=(387,145), reconnect=(423,259))
        form = self.frame(heading=(48,111),brand=(49,31))
        frames = iter([self.frame(reconnect=(423,259)), disconnected, form, disconnected, disconnected])
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        self.assertEqual(bot._screen(), ("unknown", None))
        self.assertEqual(bot._screen(), ("reconnect", (480, 270)))
        self.assertTrue(Handoff(bot, Mock()).login())
        bot.click.assert_not_called()

    def test_optional_identity_check_waits_even_after_lobby_appears(self):
        bot = tool.AutoBot("P", 1, config={"confirm_account": True})
        bot.click, bot.log = Mock(), Mock()
        form = self.frame(heading=(48,111), brand=(49,31))
        lobby = self.frame()
        frames = iter([form, lobby, lobby, lobby])
        def capture():
            bot.screen_img = next(frames)
            return True
        bot.chup = capture
        bot.tim_vi_tri_anh = lambda *args, **kwargs: bot.screen_img is lobby
        gates = []
        def tick(seconds):
            if bot.sleep_and_check.call_count == 3:
                gates[-1].set()
        bot.sleep_and_check = Mock(side_effect=tick)
        self.assertTrue(Handoff(bot, lambda event: gates.append(event["wake"])).login())
        self.assertTrue(gates[-1].is_set())
        bot.click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
