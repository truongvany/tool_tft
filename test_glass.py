"""Regression tests for the installed desktop build. No emulator or account access."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import gui_tool as gui
import tool


class GlassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=self.tmp))
        self.adb = self.enterContext(patch.object(tool, "run_adb", side_effect=AssertionError("ADB")))
        self.devices = ["127.0.0.1:16416", "127.0.0.1:16448"]
        self.scan = self.enterContext(patch.object(tool, "get_active_devices", return_value=self.devices))
        self.enterContext(patch.object(gui.importlib, "reload", side_effect=lambda m: m))
        self.enterContext(patch.object(tool, "STOP_BOT", False))
        self.enterContext(patch.object(tool, "PAUSE_BOT", False))
        self.w = gui.App()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(1120, 705)
        self.b = self.w.bridge
        self.b.account_file = Path(self.tmp) / "test.txt"

    def tearDown(self):
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()
        self.adb.assert_not_called()

    def js(self, expr):
        result = []
        self.w.page().runJavaScript(expr, lambda value: result.append(value))
        self.wait(lambda: bool(result), 25)
        return result[0]

    def wait(self, check, seconds=12):
        end = time.monotonic() + seconds
        while not check():
            self.assertLess(time.monotonic(), end, "UI response timed out")
            QTest.qWait(40)

    def click(self, selector, index=0):
        query = f"document.querySelectorAll({json.dumps(selector)})[{index}]"
        self.wait(lambda: self.js(f"!!{query} && !{query}.disabled"))
        QTest.qWait(250)
        rect = self.js(f"JSON.stringify({query}.getBoundingClientRect())")
        r = json.loads(rect)
        point = QPoint(round(r["x"]+r["width"]/2), round(r["y"]+r["height"]/2))
        QTest.mouseClick(self.w.focusProxy(), Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(400)

    def snap(self, name):
        if os.environ.get("TFT_TEST_PREVIEWS"):
            QTest.qWait(650)
            pixmap = self.w.grab().scaledToWidth(self.w.width(), Qt.SmoothTransformation)
            self.assertTrue(pixmap.save(str(Path(os.environ["TFT_TEST_PREVIEWS"]) / (name+".png"))))

    def test_confirm_controls_logs_and_layout(self):
        self.w.show()
        self.wait(lambda: self.js("!!document.querySelector('.scanRow button:enabled') && document.querySelector('.scene').naturalWidth>0"), 40)
        self.scan.assert_not_called()
        self.assertFalse(self.b.running)
        self.wait(lambda: self.js("document.querySelectorAll('[data-glass-ready]').length >= 2"))
        self.assertTrue(self.js("!!document.createElement('canvas').getContext('webgl2')"))
        self.snap("home")
        self.click("header [role=radio]", 1)
        self.wait(lambda: self.js("!!document.querySelector('.fields')"))
        self.click("header [role=radio]", 2)
        self.wait(lambda: self.js("!!document.querySelector('.history')"))
        self.click("header [role=radio]", 0)
        self.scan.assert_not_called()
        self.click(".scanRow button")
        self.wait(lambda: self.js("document.querySelectorAll('.device').length===2"))
        self.assertFalse(self.b.running)
        self.click(".actions>button:last-child")
        self.wait(lambda: self.js("!!document.querySelector('[role=alertdialog]')"))
        self.assertFalse(self.b.running)
        self.snap("confirm")
        self.click("[role=alertdialog] button")
        self.wait(lambda: self.js("!document.querySelector('[role=alertdialog]')"))
        self.assertFalse(self.b.running)
        release = threading.Event()

        def simulate(bot):
            bot.gioi_han_tran = 3
            bot.config["on_tribute"](bot)
            bot.sotran = bot.tab_index
            bot.log("Đang nhận diện màn hình.")
            bot.log("Đang trong trận")
            bot.log(f"Thời gian còn lại: 0{bot.tab_index}:30")
            release.wait(30)
            if not tool.STOP_BOT:
                bot.sotran = bot.gioi_han_tran
                bot.log("done")

        with patch.object(tool.AutoBot, "chay_tu_choi", simulate):
            try:
                self.click(".actions>button:last-child")
                self.click("[role=alertdialog] button", 1)
                self.wait(lambda: len(self.b.running)==2)
                self.wait(lambda: self.js("document.querySelectorAll('.console .entry').length>=8"))
                for i in range(2):
                    text = self.js(f"document.querySelectorAll('.device')[{i}].innerText")
                    self.assertIn(f"0{i+1}:30", text)
                    self.assertNotIn(f"còn lại: 0{2-i}:30", text)
                    self.assertIn("/ 3 trận", text)
                self.snap("terminals")
                self.click("button[title='Tạm dừng']")
                self.assertTrue(tool.PAUSE_BOT)
                self.click("button[title='Tiếp tục']")
                self.assertFalse(tool.PAUSE_BOT)
                self.click("button[title='Phóng to']")
                self.assertEqual(self.js("document.querySelectorAll('.device').length"), 1)
                self.click("button[title='Thu nhỏ']")
                self.w.resize(780,560)
                self.wait(lambda: self.js("!!document.querySelector('.pages')"))
                self.click("button[title='Sáng']")
                self.assertEqual(self.js("document.documentElement.dataset.theme"), "light")
                self.click("button[aria-label='Trang sau']")
                self.wait(lambda: self.js("document.querySelector('.machine').innerText.includes('02')"))
                self.snap("small")
            finally:
                release.set()
            self.wait(lambda: not self.b.running)
            self.wait(lambda: self.js("document.querySelector('.status').textContent==='done'"))

    def test_stop_and_validation(self):
        with self.assertRaises(ValueError):
            self.b.dispatch({"op":"start","confirmed":False})
        with self.assertRaises(ValueError):
            self.b.dispatch({"op":"scan","adb":"adb","ports":"-1"})
        self.b.running.add("test")
        self.b.dispatch({"op":"stop"})
        self.assertTrue(tool.STOP_BOT)
        self.assertTrue(self.b.running)
        self.b.deliver({"kind":"end","device":"test","status":"Đã dừng"})
        self.assertFalse(self.b.running)

    def test_agent_notice_only_pauses_the_current_device(self):
        self.w.show()
        self.wait(lambda: self.js("document.querySelector('.scanRow button')?.disabled===false"), 40)
        self.b.deliver(dict(kind="devices", devices=self.devices))
        self.wait(lambda: self.js("document.querySelectorAll('.device').length===2"))
        device = self.devices[0]
        self.b.cancel[device] = token = threading.Event()
        self.b.pauses[device] = threading.Event()
        self.b.pauses[device].set()
        self.b.deliver(dict(kind="device_action", device=device, status="Đang chạy"))
        with patch.object(QApplication, "alert") as alert:
            self.b.deliver(dict(kind="agent", device=device, cancel_ref=threading.Event(),
                                time="12:00:01", intervention=True, text="Lượt cũ"))
            alert.assert_not_called()
            self.b.deliver(dict(kind="agent", device=device, cancel_ref=token,
                                time="12:00:02", intervention=True, text="Cần kiểm tra"))
            alert.assert_called_once_with(self.w)
        self.wait(lambda: self.js("document.querySelector('.console').innerText.includes('AI • Cần kiểm tra')"))
        self.assertFalse(self.js("document.body.innerText.includes('Lượt cũ')"))
        self.assertEqual(self.js("document.querySelector('.status').textContent"), "Tạm dừng")
        self.assertNotEqual(self.js("document.querySelectorAll('.status')[1].textContent"), "Tạm dừng")

    def test_direct_run_without_file(self):
        self.b.devices = self.devices
        self.b.account_file.write_bytes(b"\xff")
        with patch.object(tool.AutoBot,"chay_tu_choi",lambda bot: None):
            self.direct_start(self.devices[0], "Nau#VN")
            self.wait(lambda: not self.b.running)
            self.assertEqual(self.b.dispatch({"op":"history"})[0]["status"], "Đã dừng")
            self.assertEqual(self.b.account_file.read_bytes(),b"\xff")

    def direct_start(self,device,name):
        config = dict(gioi_han_tran=2, x_thoat=0, y_thoat=0, threshold_normal=.75, threshold_thoat=.65)
        self.b.dispatch(dict(op="start", device=device, devices=self.devices, config=config,
                             direct=True, label=name, confirmed=True))

    def test_tribute_updates_named_run_and_machine(self):
        self.w.show()
        self.wait(lambda: self.js("!!document.querySelector('.scanRow button:enabled')"), 40)
        self.click(".scanRow button")
        self.wait(lambda: self.js("document.querySelectorAll('.device').length===2"))
        device = self.devices[1]
        def screen(bot):
            if bot.gioi_han_tran == 11:
                bot.stop_event.set()
            return "choi", (774, 467)
        with patch.object(tool.AutoBot, "_screen", screen), \
             patch.object(tool.AutoBot, "_tribute_progress", return_value=9):
            self.direct_start(device, "TestUser")
            self.wait(lambda: not self.b.running)
        row = self.b.dispatch({"op":"history"})[0]
        self.assertEqual((row["games"], row["target"]), (0, 11))
        self.assertEqual(self.b.device_limits, {device: 11})
        self.wait(lambda: self.js("document.querySelectorAll('.progress')[1].innerText.includes('/ 11 trận')"))
        self.assertFalse(self.js("!!document.querySelector('.roomCount')"))
        with patch.object(tool.AutoBot, "_screen", return_value=("choi", (774, 467))), \
             patch.object(tool.AutoBot, "_tribute_progress", return_value=20), \
             patch.object(gui.Handoff, "logout", return_value=True):
            self.direct_start(device, "AlreadyDone")
            self.wait(lambda: not self.b.running)
        row = self.b.dispatch({"op":"history"})[0]
        self.assertEqual((row["games"], row["target"], row["status"]), (0, 0, "done"))
        self.assertEqual(self.b.device_limits, {device: 11})
        self.wait(lambda: self.js("document.querySelectorAll('.progress')[1].innerText.includes('Đã đủ 20/20')"))
        self.assertIn("Sẵn sàng", self.js("document.querySelectorAll('.progress')[0].innerText"))
        self.click("header [role=radio]", 2)
        self.wait(lambda: self.js("document.querySelector('.historyRow')?.innerText.includes('Đã đủ 20/20')"))
        self.assertEqual(self.js("document.querySelector('.historyTotal strong').innerText"), "0")

    def test_named_login_saves_done_after_logout(self):
        self.b.account_file.write_text("OldUser",encoding="utf8")
        self.w.show()
        self.wait(lambda: self.js("!!document.querySelector('.scanRow button:enabled')"),40)
        self.click(".scanRow button")
        release = threading.Event()
        def play(bot):
            bot.sotran = bot.gioi_han_tran
        def logout(*args,**kwargs):
            return release.wait(25)
        with patch.object(tool.AutoBot,"chay_tu_choi",play), patch.object(gui.Handoff,"logout",logout):
            try:
                self.click(".runOne",1)
                self.wait(lambda: self.js("!!document.querySelector('.directName input')"))
                self.js("""(()=>{let e=document.querySelector('.directName input');
                    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'Nau#VN');
                    e.dispatchEvent(new Event('input',{bubbles:true}))})()""")
                self.snap("named_login")
                self.click("[role=alertdialog] button",1)
                self.wait(lambda: self.js("document.querySelector('.assignment b')?.innerText==='Nau#VN'"))
                self.click("header [role=radio]",2)
                self.wait(lambda:self.js("document.querySelector('.historyRow')?.innerText.includes('Nau#VN')"))
                self.assertNotIn("Hoàn tất",self.js("document.querySelector('.historyRow').innerText"))
                release.set()
                self.wait(lambda: not self.b.running)
                self.wait(lambda:self.js("document.querySelector('.historyRow')?.innerText.includes('Hoàn tất')"))
                self.snap("account_history")
                rows=gui.Bridge(None).dispatch({"op":"history"})
                self.assertEqual([(r["name"],r["device"],r["games"],r["status"]) for r in rows],
                                 [("Nau#VN",self.devices[1],20,"done")])
            finally:
                release.set()
                self.b.stop()
                self.wait(lambda: not self.b.running)

    def test_account_roundtrip(self):
        self.assertEqual(self.b.dispatch({"op":"save","text":"MayXanh\nMayVang"}),2)
        self.assertEqual(self.b.dispatch({"op":"read"}),"MayXanh\nMayVang")

    def test_confirm_match_limit_before_launch(self):
        self.w.show()
        self.wait(lambda: self.js("document.querySelector('.scanRow button')?.disabled===false"),40)
        self.click(".scanRow button")
        self.wait(lambda: self.js("document.querySelectorAll('.device').length===2"))
        self.click(".runOne",1)
        self.wait(lambda: self.js("!!document.querySelector('.directName input')"))
        self.assertFalse(self.js("!!document.querySelector('.roomCount input,#match-count')"))
        self.assertFalse(self.b.running)
        self.snap("confirm_single_limit")
        self.click("[role=alertdialog] button",0)
        self.assertFalse(self.b.running)
        self.click(".actions>button:last-child")
        self.wait(lambda: self.js("document.querySelector('[role=alertdialog]')?.innerText.includes('20 trận')"))
        self.assertFalse(self.js("!!document.querySelector('#match-count')"))
        received = {}
        def play(bot):
            received[bot.port]=bot.gioi_han_tran
        with patch.object(tool.AutoBot, "chay_tu_choi", play):
            self.click("[role=alertdialog] button",1)
            self.wait(lambda: len(received)==2 and not self.b.running)
        self.assertEqual(received,dict.fromkeys(self.devices,20))
        self.wait(lambda: self.js("document.querySelector('footer').innerText.includes('Tri Ân')"))

    def test_individual_limit_logs_out_current_account_without_roster(self):
        self.b.devices = self.devices
        def play(bot):
            bot.sotran = bot.gioi_han_tran
        with patch.object(tool.AutoBot, "chay_tu_choi", play), \
                patch.object(gui.Handoff, "logout", autospec=True, return_value=True) as logout:
            self.start_one(self.devices[1])
            self.wait(lambda: not self.b.running)
            logout.assert_called_once()
            self.assertEqual(logout.call_args.args[0].bot.port, self.devices[1])
            self.assertEqual(self.b.device_limits, {self.devices[1]: 2})

    def test_changed_limit_does_not_accept_changed_roster(self):
        self.b.account_file.write_text("MayA",encoding="utf8")
        original = self.b.dispatch(dict(op="plan",limit=20))
        self.b.account_file.write_text("MayB",encoding="utf8")
        with self.assertRaisesRegex(ValueError, "acc.txt"):
            self.b.dispatch(dict(op="plan",limit=4,previousLimit=20,previousSignature=original["signature"]))

    def test_two_individual_limits_stop_after_one_account(self):
        self.b.account_file.write_text("MayXanh\nMayVang\nMayDo",encoding="utf8")
        self.w.show()
        self.wait(lambda:self.js("document.querySelector('.scanRow button')?.disabled===false"),40)
        self.click(".scanRow button")
        first,second=self.devices
        released={d:threading.Event() for d in self.devices}
        games,logouts={},[]
        def play(bot):
            goal = 2 if bot.port==first else 5
            bot.gioi_han_tran = goal
            bot.config["on_tribute"](bot)
            games[bot.port]=goal
            released[bot.port].wait(40)
            bot.sotran=bot.gioi_han_tran
            bot.log("Đủ trận")
        def logout(flow,*args,**kwargs):
            logouts.append(flow.bot.port)
            return True
        def confirm(index,n):
            self.click(".runOne",index)
            self.click("[role=alertdialog] button",1)
            self.wait(lambda:games.get(self.devices[index])==n)
            self.assertFalse(self.js("!!document.querySelector('.roomCount input')"))
        with patch.object(gui.Handoff,"login",return_value=True), \
             patch.object(gui.Handoff,"logout",logout),patch.object(tool.AutoBot,"chay_tu_choi",play):
            try:
                confirm(0,2)
                self.assertEqual(self.b.running,{first})
                self.assertIn("Tri Ân",self.js("document.querySelector('footer').innerText"))
                confirm(1,5)
                self.assertEqual(games,{first:2,second:5})
                self.assertIn("/ 2 trận",self.js("document.querySelectorAll('.progress')[0].innerText"))
                self.assertIn("/ 5 trận",self.js("document.querySelectorAll('.progress')[1].innerText"))
                released[first].set()
                self.wait(lambda:self.b.running=={second})
                self.assertEqual(logouts,[first])
                released[second].set()
                self.wait(lambda:not self.b.running)
                self.assertEqual(logouts,[first,second])
                self.assertFalse(self.b.running)
            finally:
                self.b.stop()
                for gate in released.values():
                    gate.set()
                self.wait(lambda:not self.b.running)

    def start_one(self, device):
        config = dict(gioi_han_tran=2, x_thoat=0, y_thoat=0, threshold_normal=.75, threshold_thoat=.65)
        signature = self.b.dispatch({"op":"plan","limit":2})["signature"]
        self.b.dispatch(dict(op="start", device=device, devices=self.devices, config=config,
                             signature=signature, confirmed=True))

    def test_single_roster_assignment_stop_restart_and_logout(self):
        first, second = self.devices
        self.b.devices = self.devices
        self.b.account_file.write_text("A\nB\nC", encoding="utf8")
        with patch.object(tool.AutoBot,"chup",return_value=False), \
                patch.object(gui.Handoff,"logout",autospec=True,return_value=True) as logout:
            try:
                self.start_one(second)
                self.assertEqual(self.b.running,{second})
                self.wait(lambda: second in self.b.gates)
                self.assertEqual(self.b.roster.current(second)["name"],"A")
                self.assertIsNone(self.b.roster.current(first))
                a = self.b.roster.current(second)
                self.start_one(first)
                self.wait(lambda: first in self.b.gates)
                self.assertEqual(self.b.roster.current(first)["name"],"B")
                gate = self.b.gates[first]
                with self.assertRaises(ValueError):
                    self.start_one(first)
                self.b.dispatch(dict(op="stop",device=second))
                self.wait(lambda: self.b.running=={first})
                self.assertFalse(tool.STOP_BOT)
                self.assertEqual(self.b.gates[first],gate)
                self.start_one(second)
                self.wait(lambda: second in self.b.gates)
                self.assertEqual(self.b.roster.current(second),a)
                with self.assertRaises(ValueError):
                    self.b.dispatch(dict(op="logout",device=second))
                self.b.dispatch(dict(op="logout",device=second,confirmed=True))
                self.wait(lambda: self.b.running=={first})
                self.assertEqual(logout.call_count,1)
                self.assertEqual(logout.call_args.args[0].bot.port,second)
                self.assertEqual(self.b.roster.current(second),a)
                self.assertEqual(self.b.gates[first],gate)
            finally:
                self.b.stop()
                self.wait(lambda: not self.b.running)

    def test_per_machine_buttons(self):
        self.w.show()
        self.wait(lambda: self.js("!!document.querySelector('.scanRow button:enabled')"),40)
        self.click(".scanRow button")
        self.wait(lambda: self.js("document.querySelectorAll('.device').length===2"))
        first,second=self.devices
        def play(bot):
            bot.log("Đang chạy thử")
            while not tool.should_stop(bot):
                bot.sleep_and_check(.2)
        with patch.object(tool.AutoBot,"chay_tu_choi",play), \
                patch.object(gui.Handoff,"logout",autospec=True,return_value=True) as logout:
            try:
                self.click(".runOne",1)
                self.wait(lambda: self.js("!!document.querySelector('[role=alertdialog]')"))
                dialog=self.js("document.querySelector('[role=alertdialog]').innerText")
                self.assertIn(second,dialog)
                self.assertNotIn(first,dialog)
                self.assertFalse(self.b.running)
                self.click("[role=alertdialog] button",1)
                self.wait(lambda: self.b.running=={second})
                self.snap("individual")
                self.click(".runOne",0)
                self.click("[role=alertdialog] button",1)
                self.wait(lambda: len(self.b.running)==2)
                self.click(".endOne",1)
                self.wait(lambda: self.b.running=={first})
                self.click(".logoutOne",1)
                self.click("[role=alertdialog] button",0)
                logout.assert_not_called()
                self.click(".logoutOne",1)
                self.click("[role=alertdialog] button",1)
                self.wait(lambda: logout.called and self.b.running=={first})
                self.assertEqual(logout.call_args.args[0].bot.port,second)
                self.wait(lambda: self.js("document.querySelectorAll('.status')[1].innerText.includes('Đã đăng xuất')"))
                self.click(".endOne")
                self.wait(lambda: not self.b.running)
            finally:
                self.b.stop()
                self.wait(lambda: not self.b.running)

    def test_four_device_layout_and_early_log(self):
        self.w.resize(940,684)
        self.w.show()
        # Wait for the bridge to enable Scan, not the always-available Settings button.
        self.wait(lambda: self.js("document.querySelector('.scanRow button')?.disabled===false"),40)
        ports = [f"127.0.0.1:{16416+32*i}" for i in range(4)]
        self.b.deliver(dict(kind="log",device=ports[0],time="12:01:02",text="Đã kết nối ADB"))
        self.b.deliver(dict(kind="devices",devices=ports))
        for i,device in enumerate(ports):
            self.b.deliver(dict(kind="account", device=device, name=f"May{i+1}", number=i+1, total=4,games=i))
            self.b.deliver(dict(kind="phase",device=device,gate="test",status="Chờ đăng nhập"))
        self.wait(lambda: self.js("document.querySelectorAll('.deviceActions').length===4"))
        self.assertIn("Đã kết nối ADB", self.js("document.querySelector('.console').innerText"))
        self.snap("four")
        self.assertTrue(self.js("""[...document.querySelectorAll('.device')].every(el=>{
            const card=el.getBoundingClientRect(), controls=el.querySelector('.deviceActions').getBoundingClientRect()
            return controls.bottom<=card.bottom && el.querySelector('.logoutOne').getBoundingClientRect().right<=card.right
                && el.querySelector('.console').clientHeight>=40
        })"""))

    def test_scan_tab_file_never_sends_other_columns_or_overwrites(self):
        source = "\ufeff# note\tprivate\r\nA\tprivate\nB\tprivate\tother\n\nC\tprivate\nD\tprivate"
        self.b.account_file.write_bytes(source.encode("utf8"))
        snapshot = self.b.dispatch({"op":"scan_accounts"})
        self.assertEqual(snapshot, {"text":"A\nB\nC\nD", "count":4, "readonly":True})
        self.assertEqual(self.b.dispatch({"op":"read"}), snapshot["text"])
        self.assertEqual(self.b.dispatch({"op":"plan","limit":2}), gui.plan(list("ABCD"),2))
        with self.assertRaisesRegex(ValueError,"nhiều cột"):
            self.b.dispatch({"op":"save","text":"new"})
        self.assertEqual(self.b.account_file.read_bytes(),source.encode("utf8"))
        for bad in ["\tprivate", "A\tprivate\na\tother", "A\tprivate\n \tprivate"]:
            self.b.account_file.write_text(bad, encoding="utf8")
            reply = self.b.request('{"op":"scan_accounts"}')
            self.assertIn("error", json.loads(reply))
            self.assertNotIn("private", reply)

    def test_space_columns_only_expose_names(self):
        data = (b"\xef\xbb\xbfAn  hidden part\r\nBinh hidden\n\n"
                b"Chi\tignored\nDung \t\xff\xfe\n# comment here\n")
        self.b.account_file.write_bytes(data)
        view = self.b.dispatch({"op":"scan_accounts"})
        self.assertEqual(view, {"text":"An\nBinh\nChi\nDung", "count":4, "readonly":True})
        self.assertEqual(self.b.dispatch({"op":"read"}), view["text"])
        self.assertEqual(self.b.dispatch({"op":"plan","limit":1}),
                         gui.plan(["An","Binh","Chi","Dung"],1))
        with self.assertRaisesRegex(ValueError,"nhiều cột"):
            self.b.dispatch({"op":"save","text":"new"})
        self.assertEqual(self.b.account_file.read_bytes(), data)
        self.b.account_file.write_text("An hidden\nan other",encoding="utf8")
        response = self.b.request('{"op":"scan_accounts"}')
        self.assertIn("trùng",response)
        self.assertNotIn("hidden",response)
        self.assertNotIn("other",response)

    def test_plain_list_comments_and_spaces_do_not_lock_editor(self):
        self.b.account_file.write_text("# note here\n An  \nBinh\n",encoding="utf8")
        snapshot = self.b.dispatch({"op":"scan_accounts"})
        self.assertFalse(snapshot["readonly"])
        self.assertEqual(snapshot["count"],2)
        with self.assertRaises(ValueError):
            self.b.dispatch({"op":"save","text":"An hidden"})

    def test_account_history_colors_filters_and_layout(self):
        rows=[dict(id=i+1,key=str(i+1),name=name,device="127.0.0.1:"+str(16416+i%2*32),
                   games=games,target=goal,status=status,updated=1797583000-i*60)
              for i,(name,games,goal,status) in enumerate([
                  ("MayXanh#VN",1,3,"Đang chạy"),("GioMua",3,4,"Đang chạy"),
                  ("NangMai",5,5,"done"),("SongBien",0,0,"Đã dừng"),
                  ("MayXanh#VN",2,2,"done"),("TenTaiKhoan"+"a"*50,0,1,"Đã dừng")])]
        with patch.object(gui,"history",return_value=rows):
            self.w.show()
            self.wait(lambda:self.js("!!document.querySelector('.scanRow button:enabled')"),40)
            self.click("header [role=radio]",2)
            self.wait(lambda:self.js("document.querySelectorAll('.historyRow').length===6"))
            self.assertIn("5 tài khoản",self.js("document.querySelector('.history').innerText"))
            colors=json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll('.historyRow b'),el=>getComputedStyle(el).color))"))
            self.assertEqual(len(set(colors)),5)
            self.assertEqual(colors[0],colors[4])
            self.snap("history_dark")
            self.click(".historyFilters button.state2")
            self.wait(lambda:self.js("document.querySelectorAll('.historyRow').length===2"))
            self.assertTrue(self.js("Array.from(document.querySelectorAll('.historyRow')).every(el=>el.innerText.includes('Hoàn tất'))"))
            self.click(".historyFilters button",0)
            self.w.resize(760,540)
            self.click("button[title='Sáng']")
            self.snap("history_light")
            self.assertTrue(self.js("Array.from(document.querySelectorAll('.history,.historyRow,.historyFilters,.historyList')).every(e=>e.scrollWidth<=e.clientWidth+1)"))
            self.js("""(()=>{let e=document.querySelector('.history input');
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'16448');
                e.dispatchEvent(new Event('input',{bubbles:true}))})()""")
            self.wait(lambda:self.js("document.querySelectorAll('.historyRow').length===3"))

    def test_accounts_tab_ignores_old_file(self):
        self.b.account_file.write_bytes(b"\xff")
        self.w.show()
        self.wait(lambda: self.js("!!document.querySelector('.scanRow button:enabled')"),40)
        self.click("header [role=radio]",2)
        self.wait(lambda: self.js("!!document.querySelector('.history')"))
        self.assertFalse(self.js("!!document.querySelector('textarea')"))
        self.assertNotIn("acc.txt",self.js("document.body.innerText"))

    def test_changed_list_requires_fresh_confirmation(self):
        self.b.devices = self.devices
        self.b.dispatch({"op":"save","text":"MayXanh"})
        checked = self.b.dispatch({"op":"plan","limit":2})
        self.b.account_file.write_text("MayDo", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "acc.txt đã thay đổi"):
            self.b.dispatch({"op":"start", "confirmed":True, "devices":self.devices,
                             "signature":checked["signature"],
                             "config":dict(gioi_han_tran=2, x_thoat=0, y_thoat=0,
                                           threshold_normal=.75, threshold_thoat=.65)})
        self.assertFalse(self.b.running)
        self.assertFalse(self.b.gates)

    def test_distinct_progress_for_named_runs(self):
        self.b.devices=self.devices
        keys=[]
        with patch.object(tool.AutoBot,"chay_tu_choi",lambda bot:keys.append(bot.config["progress_key"])):
            for name in ("Nau","Tim","Nau"):
                self.direct_start(self.devices[0],name)
                self.wait(lambda:not self.b.running)
        self.assertNotEqual(keys[0],keys[1])
        self.assertEqual(keys[0],keys[2])
        self.assertEqual(len(self.b.dispatch({"op":"history"})),2)
        with self.assertRaises(ValueError):
            self.direct_start(self.devices[0],"user password")

    def test_reject_password_pair_without_overwrite(self):
        self.b.dispatch({"op":"save","text":"MayXanh\nMayVang"})
        with self.assertRaises(ValueError):
            self.b.dispatch({"op":"save","text":"sample|demo"})
        self.assertEqual(self.b.dispatch({"op":"read"}),"MayXanh\nMayVang")


if __name__ == "__main__":
    unittest.main()
