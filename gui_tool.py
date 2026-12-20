"""Offline Qt WebEngine host for the React dashboard. All ADB work stays in Python."""
import importlib
import json
import os
from pathlib import Path
from queue import SimpleQueue
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
import tool
from account_excel import WorkbookError, import_workbook, export_workbook
from account_flow import Handoff
from roster import (Roster, account_label, account_password, claim_next_excel_account,
                    delete_runs, history, parse_names, plan, reopen_run, start_run,
                    start_generated_runs, start_imported_run, update_run, roster_id,
                    scan_accounts)

HERE = Path(__file__).resolve().parent
ENTRY = HERE / "web" / "dist" / "index.html"


def match_target(value):
    if type(value) is not int or not 1 <= value <= 999999999:
        raise ValueError("Số trận phải là số nguyên dương, tối đa 9 chữ số.")
    return value


class Bridge(QObject):
    update = Signal(str)
    received = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.devices = []
        self.running = set()
        self.cancel = {}
        self.pauses = {}
        self.logout_pending = set()
        self.logging_out = set()
        self.session_signature = None
        self.device_limits = {}
        self.scanning = False
        self.dirty = False
        self.account_file = None  # Only explicit legacy imports use a file.
        self.active_runs = {}
        self.boot_ids = {}
        self.excel_lock = threading.Lock()
        self.excel_busy = False
        self.limit_requests = {}
        self.gates = {}
        self.roster = None
        self.received.connect(self.deliver, Qt.QueuedConnection)

    @Slot(object)
    def deliver(self, event):
        device = event.get("device")
        if event["kind"] == "excel":
            self.excel_busy = False
        elif event["kind"] == "agent":
            cancel = event.pop("cancel_ref")
            if self.cancel.get(device) is not cancel or cancel.is_set():
                return
            if event["intervention"]:
                QApplication.alert(self.parent())
                event["paused"] = device in self.pauses and self.pauses[device].is_set()
        elif event["kind"] == "devices":
            self.scanning = False
            boot_ids = event.pop("bootIds", {}) or {}
            restarted = []
            for d in list(self.running):
                old_bid = self.boot_ids.get(d)
                new_bid = boot_ids.get(d)
                if old_bid and new_bid and old_bid != new_bid:
                    restarted.append(d)
                    if d in self.cancel:
                        self.cancel[d].set()
                    self.gates.pop(d, None)
                    self.running.discard(d)
                    self.boot_ids.pop(d, None)
                    self.active_runs.pop(d, None)
                    self.limit_requests.pop(d, None)
                    self.cancel.pop(d, None)
                    self.pauses.pop(d, None)
                    self.logging_out.discard(d)
                    self.logout_pending.discard(d)
                    self.update.emit(json.dumps(dict(kind="log", device=d, time=time.strftime("%H:%M:%S"),
                                                     text="Phát hiện máy ảo đã khởi động lại. Đã giải phóng máy để chạy lại."), ensure_ascii=False))
                    self.update.emit(json.dumps(dict(kind="end", device=d, status="Đã dừng"), ensure_ascii=False))
            if restarted and not self.running:
                tool.PAUSE_BOT = False
            scanned = list(dict.fromkeys(event["devices"]))
            if event.get("append"):
                existing = set(self.devices)
                added = [d for d in scanned if d not in existing]
                self.devices = list(self.devices) + added
                event["added"] = added
            else:
                self.devices = scanned
            event["devices"] = self.devices
            if restarted:
                event["restarted"] = restarted
            event["personalLimits"] = {d:self.device_limits[d] for d in self.devices if d in self.device_limits}
        elif event["kind"] == "limit" and event["limit"] > 0:
            self.device_limits[device] = event["limit"]
        elif event["kind"] == "phase":
            wake = event.pop("wake", None)
            if device in self.cancel and self.cancel[device].is_set():
                return
            self.gates.pop(event["device"], None)
            if wake is not None:
                self.gates[event["device"]] = (event["gate"], wake)
        elif event["kind"] == "end":
            cancel_ref = event.pop("cancel_ref", None)
            if cancel_ref is not None and self.cancel.get(device) is not cancel_ref:
                return
            self.gates.pop(device, None)
            self.running.discard(device)
            self.boot_ids.pop(device, None)
            self.active_runs.pop(device, None)
            self.limit_requests.pop(device, None)
            self.cancel.pop(device, None)
            self.pauses.pop(device, None)
            self.logging_out.discard(device)
            if device in self.logout_pending:
                self.logout_pending.remove(device)
                if not tool.STOP_BOT:
                    self.launch_logout(device)
                    return
            if not self.running:
                tool.PAUSE_BOT = False
        self.update.emit(json.dumps(event, ensure_ascii=False))

    def scan(self, adb, ports, append=False):
        try:
            tool.set_adb_path(adb)
            devices = tool.get_active_devices(custom_ports=ports or None)
            event = dict(kind="devices", devices=devices, append=append, bootIds=dict(tool.LAST_BOOT_IDS))
        except Exception as exc:
            event = dict(kind="devices", devices=[], append=append, error=str(exc))
        self.received.emit(event)

    def on_tribute(self, bot):
        task = bot.config.get("progress_key")
        if task:
            update_run(task, bot.sotran, "Đang chạy", bot.gioi_han_tran)
        self.received.emit(dict(kind="limit", device=bot.port, limit=bot.gioi_han_tran,
                                games=bot.sotran, manual=bool(bot.config.get("manual_limit"))))

    def claim_next_excel(self, device):
        with self.excel_lock:
            nxt = claim_next_excel_account(device, set(self.active_runs.values()))
            if nxt:
                self.active_runs[device] = nxt[0]
            return nxt

    def worker(self, device, index, config):
        cancelled = config["stop_event"]
        bid = tool.read_boot_id(device, timeout=2)
        if bid and not cancelled.is_set():
            self.boot_ids[device] = bid
        individual = config.get("individual", False)
        roster = self.roster
        local_cfg = dict(config)
        def agent_notice(message, intervention):
            self.received.emit(dict(kind="agent", device=device, text=message, time=time.strftime("%H:%M:%S"),
                                    intervention=intervention, cancel_ref=cancelled))
        local_cfg.update(screen_agent=True, agent_notice=agent_notice)
        def on_phase(status):
            self.received.emit(dict(kind="phase", device=device, status=status, gate=None))
        local_cfg["on_phase"] = on_phase
        default_limit = local_cfg.get("default_limit", local_cfg.get("gioi_han_tran", 20))
        task = local_cfg.get("progress_key")
        completed_excel = False
        bot = None
        last_count = None
        def log(text):
            nonlocal last_count
            if task and bot.sotran != last_count and bot.sotran <= bot.gioi_han_tran:
                update_run(task, bot.sotran, "Đang chạy")
                last_count = bot.sotran
                self.received.emit(dict(kind="history"))
            self.received.emit(dict(kind="log", device=device, time=time.strftime("%H:%M:%S"),
                                    text=text.removeprefix(f"[TAB {index} - {device}] "), games=bot.sotran))
        def apply_next_excel(nxt):
            nonlocal task, completed_excel, last_count, local_cfg
            next_key, next_name, next_games, next_target, next_secret = nxt
            task = next_key
            completed_excel = False
            last_count = None
            local_cfg = {**local_cfg, "progress_key": next_key, "label": next_name,
                         "saved_games": next_games, "excel_account": True,
                         "gioi_han_tran": next_target or default_limit}
            local_cfg.pop("manual_limit", None)
            if "limit_requests" in local_cfg:
                q = SimpleQueue()
                local_cfg["limit_requests"] = q
                self.limit_requests[device] = (next_name, q)
            self.received.emit(dict(kind="label", device=device, name=next_name))
            self.received.emit(dict(kind="limit", device=device, limit=local_cfg["gioi_han_tran"],
                                    games=next_games, manual=False))
            self.received.emit(dict(kind="history"))
            return (next_name, next_secret)
        try:
            status = "Đã dừng"
            next_creds = None
            while not roster and not tool.STOP_BOT and not cancelled.is_set():
                bot = tool.AutoBot(device, index, log_callback=log, config=local_cfg)
                if task:
                    bot._restore()
                creds = next_creds or local_cfg.pop("excel_credentials", None)
                if creds:
                    flow = Handoff(bot, self.received.emit)
                    if not next_creds and (not flow.logout() or tool.should_stop(bot)):
                        break
                    next_creds = None
                    login_res = flow.login(credentials=creds)
                    if login_res == "invalid":
                        if task:
                            update_run(task, bot.sotran if bot else local_cfg.get("saved_games", 0),
                                       "Lỗi đăng nhập")
                            self.received.emit(dict(kind="history"))
                        nxt = self.claim_next_excel(device) if local_cfg.get("auto_excel_chain") else None
                        if not nxt:
                            self.active_runs.pop(device, None)
                            bot.log("Lỗi đăng nhập · Không còn tài khoản khả dụng.")
                            status = "Lỗi đăng nhập"
                            break
                        next_creds = apply_next_excel(nxt)
                        continue
                    if not login_res or tool.should_stop(bot):
                        break
                    flow.phase("Đang chạy")
                resume_logout = bool(task and bot.sotran >= bot.gioi_han_tran)
                if not resume_logout and not tool.should_stop(bot):
                    bot.chay_tu_choi()
                if bot.sotran < bot.gioi_han_tran or tool.should_stop(bot):
                    break
                completed_excel = bool(local_cfg.get("excel_account"))
                if task:
                    update_run(task, bot.sotran, "done" if completed_excel else "Đang đăng xuất",
                               bot.gioi_han_tran)
                    self.received.emit(dict(kind="history"))
                if not Handoff(bot, self.received.emit).logout(resume_logout) or tool.should_stop(bot):
                    break
                if task:
                    update_run(task, bot.sotran, "done", bot.gioi_han_tran)
                    self.received.emit(dict(kind="history"))
                nxt = self.claim_next_excel(device) if local_cfg.get("auto_excel_chain") else None
                if not nxt:
                    bot.log("done · Đã đăng xuất và dừng máy.")
                    status = "done"
                    break
                next_creds = apply_next_excel(nxt)
            while roster and not tool.STOP_BOT and not cancelled.is_set():
                job = roster.current(device)
                if not job:
                    status = "done"
                    break
                bot = tool.AutoBot(device, index, log_callback=log,
                                   config={**local_cfg, "progress_key": job["progress"]})
                flow = Handoff(bot, self.received.emit)
                bot._restore()
                self.received.emit(dict(kind="account", device=device, name=job["name"],
                                        number=job["number"], total=job["total"], games=bot.sotran))
                bot.log(f"Nhận tài khoản {job['number']}/{job['total']} từ acc.txt.")
                resume_logout = job["logout"] or bot.sotran >= bot.gioi_han_tran
                if not resume_logout:
                    if not flow.login() or tool.should_stop(bot):
                        break
                    flow.phase("Đang chạy")
                    bot.chay_tu_choi()
                    if bot.sotran < bot.gioi_han_tran:
                        break
                roster.played(device)
                if tool.should_stop(bot) or not flow.logout(resume_logout) or tool.should_stop(bot):
                    break
                name = roster.current(device)["name"]
                completed = roster.finish(device, claim_next=not individual)
                bot.log(f"done · {name} · Đã đăng xuất. Hoàn tất {completed}/{job['total']} tài khoản.")
                self.received.emit(dict(kind="completed", device=device, completed=completed,
                                        total=job["total"]))
                if individual:
                    status = "done"
                    break
        except Exception as exc:
            self.received.emit(dict(kind="log", device=device, time=time.strftime("%H:%M:%S"),
                                    text=f"Lỗi: {exc}"))
            status = "Lỗi"
        if task:
            try:
                update_run(task, bot.sotran if bot else config.get("saved_games", 0),
                           "done" if completed_excel else status)
            except Exception as exc:
                status = "Lỗi lưu tiến độ"
                self.received.emit(dict(kind="log", device=device, time=time.strftime("%H:%M:%S"),
                                        text=f"Lỗi lưu tiến độ: {exc}"))
        self.received.emit(dict(kind="end", device=device, status=status, cancel_ref=cancelled))

    def logout_worker(self, device, index, cancel):
        def log(text):
            self.received.emit(dict(kind="log", device=device, time=time.strftime("%H:%M:%S"),
                                    text=text.removeprefix(f"[TAB {index} - {device}] ")))
        try:
            bot = tool.AutoBot(device, index, log_callback=log, config={"stop_event": cancel})
            ok = Handoff(bot, self.received.emit).logout(standalone=True)
            status = "Đã đăng xuất" if ok else "Chưa xác nhận đăng xuất"
            if tool.should_stop(bot):
                status = "Đã dừng"
            log(status)
        except Exception as exc:
            log(f"Lỗi đăng xuất: {exc}")
            status = "Lỗi"
        self.received.emit(dict(kind="end", device=device, status=status, cancel_ref=cancelled))

    def launch_logout(self, device):
        if not self.running:
            tool.STOP_BOT = tool.PAUSE_BOT = False
        self.running.add(device)
        self.logging_out.add(device)
        self.cancel[device] = threading.Event()
        self.deliver(dict(kind="device_action", device=device, status="Đang đăng xuất"))
        threading.Thread(target=self.logout_worker, daemon=True,
                         args=(device, self.devices.index(device)+1, self.cancel[device])).start()

    def stop(self):
        tool.STOP_BOT = True
        tool.PAUSE_BOT = False
        self.logout_pending.clear()
        for cancel in self.cancel.values():
            cancel.set()
        self.gates.clear()

    def account_text(self):
        return scan_accounts(self.account_file)["text"] if self.account_file else ""

    def excel_worker(self, path, rows, include):
        try:
            if rows is None:
                added, skipped = import_workbook(path)
                message = f"Đã lưu {added} tài khoản. Bỏ qua {skipped} dòng trùng, giữ dữ liệu cũ."
            else:
                count = export_workbook(path, rows, include)
                message = f"Đã xuất {count} dòng vào {Path(path).name}."
        except WorkbookError as exc:
            message = str(exc)
        except PermissionError:
            message = "Không ghi được file. Hãy đóng file Excel đang mở hoặc chọn vị trí khác."
        except Exception:
            message = "Không xử lý được file Excel. Kiểm tra định dạng và quyền ghi."
        self.received.emit(dict(kind="excel", message=message))

    def excel_dialog(self, data):
        if self.excel_busy:
            raise ValueError("Đang xử lý một file Excel.")
        rows = None
        include = data.get("includePasswords") is True
        if data["op"] == "import_excel":
            path, _ = QFileDialog.getOpenFileName(self.parent(), "Nhập tài khoản", "", "Excel (*.xlsx)")
        else:
            keys = data.get("keys", [])
            if not keys or len(keys) != len(set(keys)):
                raise ValueError("Không có dữ liệu để xuất.")
            current = {r["key"]: r for r in history(set(self.active_runs.values()))}
            if any(k not in current for k in keys):
                raise ValueError("Danh sách đã thay đổi. Hãy xuất lại.")
            rows = [current[k] for k in keys]
            group = data["group"]
            states = {"Chưa chạy": 6, "Tạm dừng": 5, "Đã dừng": 3, "done": 2}
            for row in rows:
                pause = self.pauses.get(row["device"])
                if row["active"] and row["status"] == "Đang chạy" and (tool.PAUSE_BOT or (pause and pause.is_set())):
                    row["status"] = "Tạm dừng"
                status = row["status"]
                actual = 4 if status.startswith("Lỗi") else states.get(status, 1)
                if group and group != actual:
                    raise ValueError("Trạng thái tài khoản vừa thay đổi. Hãy xuất lại theo bộ lọc mới.")
            names = ("tat-ca", "dang-chay", "hoan-tat", "da-dung", "loi", "tam-dung", "chua-chay")
            filename = "tai-khoan-" + names[group] + time.strftime("-%Y%m%d-%H%M%S.xlsx")
            path, _ = QFileDialog.getSaveFileName(self.parent(), "Xuất tài khoản", filename, "Excel (*.xlsx)")
            if path and not path.lower().endswith(".xlsx"):
                path += ".xlsx"
                if Path(path).exists():
                    raise ValueError("Tên file đã tồn tại. Hãy chọn tên khác.")
        if not path:
            return False
        self.excel_busy = True
        threading.Thread(target=self.excel_worker, args=(path, rows, include), daemon=True).start()
        return True

    @Slot(str, result=str)
    def request(self, raw):
        try:
            payload = json.loads(raw)
            return json.dumps({"value": self.dispatch(payload)}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def dispatch(self, data):
        op = data["op"]
        device = data.get("device")
        if op in ("start","stop","logout") and "device" in data and device not in self.devices:
            raise ValueError("Máy không có trong lần quét hiện tại.")
        if op == "ready":
            return {"adb": tool.ADB, "limit": tool.GIOI_HAN_TRAN}
        if op == "copy":
            QApplication.clipboard().setText(data["text"])
            return
        if self.account_file is None and op in ("read", "save", "dirty", "scan_accounts", "plan"):
            raise ValueError("Hãy nhập tên trên từng máy.")
        if op == "read":
            return self.account_text()
        if op == "history":
            return history(set(self.active_runs.values()))
        if op in ("import_excel", "export_excel"):
            return self.excel_dialog(data)
        if op == "reveal_password":
            return account_password(data["key"])
        if op == "reopen_account":
            if self.excel_busy:
                raise ValueError("Hãy chờ xử lý xong file Excel.")
            next_status = reopen_run(data.get("key"), set(self.active_runs.values()))
            self.deliver(dict(kind="history"))
            return next_status
        if op == "delete_accounts":
            if self.excel_busy:
                raise ValueError("Hãy chờ xử lý xong file Excel trước khi xóa.")
            keys = data.get("keys")
            if data.get("confirmed") is not True or not isinstance(keys, list):
                raise ValueError("Hãy xác nhận trước khi xóa tài khoản.")
            all_rows = data.get("all") is True
            if not all_rows and len(keys) != 1:
                raise ValueError("Chọn một tài khoản hoặc toàn bộ danh sách.")
            count = delete_runs(keys, set(self.active_runs.values()), all_rows=all_rows)
            self.deliver(dict(kind="history"))
            return count
        if op == "scan_accounts":
            return scan_accounts(self.account_file)
        if op == "plan":
            if self.dirty:
                raise ValueError("Hãy lưu acc.txt trước khi bắt đầu.")
            names = parse_names(self.account_text())
            if "previousSignature" in data:
                original = plan(names, int(data["previousLimit"]))
                if original["signature"] != data["previousSignature"]:
                    raise ValueError("acc.txt đã thay đổi. Kiểm tra lại trước khi xác nhận số trận.")
            return plan(names, int(data["limit"]))
        if op == "dirty":
            self.dirty = bool(data["value"])
            return
        if op == "save":
            if self.running:
                raise ValueError("Dừng bot trước khi sửa danh sách.")
            if scan_accounts(self.account_file)["readonly"]:
                raise ValueError("acc.txt có nhiều cột. Hãy sửa trong tệp rồi bấm Quét lại.")
            names = parse_names(data["text"])
            tmp = self.account_file.with_suffix(".txt.tmp")
            tmp.write_text(data["text"], encoding="utf8")
            tmp.replace(self.account_file)
            self.dirty = False
            return len(names)
        if op == "ack":
            device = data["device"]
            gate = self.gates.get(device)
            if (not gate or gate[0] != data["gate"] or tool.PAUSE_BOT or tool.STOP_BOT
                    or (device in self.pauses and self.pauses[device].is_set())):
                raise ValueError("Lượt chờ đã thay đổi hoặc đang tạm dừng.")
            self.gates.pop(device)
            gate[1].set()
            return
        if op == "set_limit":
            request = self.limit_requests.get(device)
            if (not request or request[0] != data.get("label") or tool.STOP_BOT
                    or self.cancel[device].is_set()):
                raise ValueError("Lượt chạy đã thay đổi hoặc máy đã dừng.")
            request[1].put(match_target(data.get("limit")))
            return
        if op == "pause_device":
            event = self.pauses.get(device)
            if (event is None or self.cancel[device].is_set() or tool.STOP_BOT
                    or tool.PAUSE_BOT or type(data.get("paused")) is not bool):
                raise ValueError("Máy đã dừng hoặc cả nhóm đang tạm dừng.")
            if data["paused"]:
                event.set()
            else:
                event.clear()
            self.deliver(dict(kind="pause_device", device=device, paused=event.is_set()))
            return
        if op == "logout" or (op == "stop" and device):
            if not device or self.scanning:
                raise ValueError("Hãy chọn máy đã quét.")
            if op == "logout":
                if data.get("confirmed") is not True:
                    raise ValueError("Cần xác nhận máy đăng xuất.")
                if device in self.logging_out or device in self.logout_pending:
                    raise ValueError("Máy đang đăng xuất.")
                if self.running and (tool.STOP_BOT or tool.PAUSE_BOT):
                    raise ValueError("Hãy chờ dừng xong hoặc tiếp tục trước khi đăng xuất.")
                if device not in self.running:
                    self.launch_logout(device)
                    return
                self.logout_pending.add(device)
            elif device not in self.running:
                raise ValueError("Máy này đã dừng.")
            else:
                self.logout_pending.discard(device)
            self.gates.pop(device, None)
            self.cancel[device].set()
            self.deliver(dict(kind="device_action", device=device,
                              status="Dừng để đăng xuất" if op=="logout" else "Đang dừng"))
            return
        if op == "stop" and self.running:
            self.stop()
            return
        if op == "pause" and self.running and not tool.STOP_BOT:
            tool.PAUSE_BOT = not tool.PAUSE_BOT
            return tool.PAUSE_BOT
        if self.scanning or (self.running and op not in ("scan_more", "start_batch") and not (op=="start" and device)):
            raise ValueError("Hãy chờ tác vụ hiện tại hoàn tất.")
        if op == "browse":
            return QFileDialog.getOpenFileName(self.parent(), "Chọn ADB", "", "ADB (adb.exe)")[0]
        if op in ("scan", "scan_more"):
            ports = [p.strip() for p in data["ports"].split(",") if p.strip()]
            if any(not p.isdecimal() or not 1 <= int(p) <= 65535 for p in ports):
                raise ValueError("Cổng MuMu phải nằm trong khoảng 1–65535.")
            adb = data["adb"].strip() or tool.find_adb_path()
            if Path(adb).name.lower() not in ("adb", "adb.exe", "adb_server.exe"):
                raise ValueError("Hãy chọn đúng tệp adb.exe.")
            self.scanning = True
            threading.Thread(target=self.scan, args=(adb, ports, op == "scan_more"), daemon=True).start()
            return
        if op in ("start", "start_batch") and self.devices and data.get("confirmed") is True:
            if (self.running and (tool.STOP_BOT or tool.PAUSE_BOT)) or (op == "start" and device in self.running):
                raise ValueError("Máy đang bận hoặc phiên đang tạm dừng.")
            if self.devices != data["devices"]:
                raise ValueError("Danh sách máy đã thay đổi. Hãy quét lại.")
            cfg = data["config"]
            try:
                raw_limit = str(cfg["gioi_han_tran"])
                if not raw_limit.isascii() or not raw_limit.isdecimal() or len(raw_limit)>9:
                    raise ValueError
                config = {k: int(cfg[k]) for k in ("gioi_han_tran", "x_thoat", "y_thoat")}
                config["confirm_account"] = cfg.get("confirm_account") is True
                for key in ("threshold_normal", "threshold_thoat"):
                    config[key] = float(cfg[key])
                    if not .1 <= config[key] <= 1:
                        raise ValueError
                if config["gioi_han_tran"] < 1:
                    raise ValueError
            except (TypeError, ValueError, KeyError):
                raise ValueError("Kiểm tra lại số trận, tọa độ và ngưỡng nhận diện.") from None
            limit = config["gioi_han_tran"]
            if op == "start_batch":
                pairs = data.get("assignments")
                if not isinstance(pairs, list) or not pairs:
                    raise ValueError("Hãy chọn ít nhất một máy và tài khoản.")
                batch_devs = [p.get("device") for p in pairs if isinstance(p, dict)]
                batch_keys = [p.get("excelKey") for p in pairs if isinstance(p, dict)]
                if len(batch_devs) != len(pairs) or len(batch_keys) != len(pairs):
                    raise ValueError("Danh sách gán máy không hợp lệ.")
                if len(set(batch_devs)) != len(batch_devs) or len(set(batch_keys)) != len(batch_keys):
                    raise ValueError("Không được chọn trùng máy hoặc trùng tài khoản.")
                if any(d not in self.devices or d in self.running for d in batch_devs):
                    raise ValueError("Có máy không hợp lệ hoặc đang bận.")
                if any(k in self.active_runs.values() for k in batch_keys):
                    raise ValueError("Có tài khoản đang chạy trên máy khác.")
                if not self.running:
                    tool.STOP_BOT = tool.PAUSE_BOT = False
                labels, saved_games, limits_map, per_device_cfg = {}, {}, {}, {}
                with self.excel_lock:
                    active_keys = set(self.active_runs.values())
                    for dev, key in zip(batch_devs, batch_keys):
                        name, games, saved_limit = start_imported_run(key, dev, active_keys, None)
                        secret = account_password(key)
                        active_keys.add(key)
                        self.active_runs[dev] = key
                        dev_limit = saved_limit or limit
                        labels[dev] = name
                        saved_games[dev] = games
                        limits_map[dev] = dev_limit
                        per_device_cfg[dev] = {
                            **config,
                            "label": name,
                            "progress_key": key,
                            "saved_games": games,
                            "excel_account": True,
                            "excel_credentials": (name, secret),
                            "gioi_han_tran": dev_limit,
                            "default_limit": limit,
                            "auto_excel_chain": True,
                            "on_tribute": self.on_tribute,
                        }
                self.running.update(batch_devs)
                self.deliver(dict(kind="start", devices=self.devices, targets=batch_devs, assigned=batch_devs,
                                  individual=False, autoTribute=True, limit=limit,
                                  labels=labels, savedGamesMap=saved_games, limitsMap=limits_map,
                                  manualLimits={}, total=0, completed=0))
                for i, d in enumerate(self.devices, 1):
                    if d in per_device_cfg:
                        self.cancel[d] = threading.Event()
                        self.pauses[d] = threading.Event()
                        q = SimpleQueue()
                        local = {**per_device_cfg[d], "stop_event": self.cancel[d],
                                 "pause_event": self.pauses[d], "individual": False,
                                 "limit_requests": q}
                        self.limit_requests[d] = (local["label"], q)
                        threading.Thread(target=self.worker, args=(d, i, local), daemon=True).start()
                return
            direct = self.account_file is None or data.get("direct") is True
            names = [] if direct else parse_names(self.account_text())
            limit = config["gioi_han_tran"]
            if device and not names and data.get("label"):
                config["label"] = account_label(data["label"])
            if not direct and (self.dirty or data.get("signature") != plan(names, limit)["signature"]):
                raise ValueError("acc.txt đã thay đổi. Kiểm tra danh sách và xác nhận lại.")
            targets = [device] if device else self.devices
            manual = data.get("manualLimits", {})
            if not isinstance(manual, dict) or any(d not in targets for d in manual):
                raise ValueError("Hãy kiểm tra máy cần đặt số trận.")
            manual = {d: match_target(n) for d, n in manual.items()}
            if manual and (not direct or config.get("label")):
                raise ValueError("Chỉ đặt số trận thử nghiệm trước khi bắt đầu lượt mới.")
            if self.running - self.logging_out:
                if self.session_signature != roster_id(names):
                    raise ValueError("Danh sách tài khoản đã thay đổi. Hãy kết thúc phiên trước.")
                assigned = self.roster.claim(targets) if self.roster else targets
            else:
                self.roster = Roster(names, limit, self.devices,
                                     selected=targets if device else None) if names else None
                self.session_signature = roster_id(names)
                assigned = [d for d in targets if not self.roster or self.roster.current(d)]
            if not assigned:
                raise ValueError("Không còn tài khoản chưa giao cho máy này.")
            if not self.running:
                tool.STOP_BOT = tool.PAUSE_BOT = False
            generated = {}
            if data.get("excelKey"):
                if not direct or not device or config.get("label"):
                    raise ValueError("Hãy chọn đúng một máy cho tài khoản Excel.")
                key = data["excelKey"]
                name, games, saved_limit = start_imported_run(
                    key, device, set(self.active_runs.values()), manual.get(device))
                secret = account_password(key)
                config.update(label=name, progress_key=key, saved_games=games,
                              excel_account=True, excel_credentials=(name, secret))
                if saved_limit:
                    config["gioi_han_tran"] = limit = saved_limit
                self.active_runs[device] = key
            elif config.get("label"):
                key, saved_limit = start_run(config["label"], device)
                if saved_limit:
                    config["gioi_han_tran"] = limit = saved_limit
                config["progress_key"] = key
                self.active_runs[device] = key
            elif direct:
                generated = start_generated_runs(
                    {d: i for i, d in enumerate(self.devices, 1) if d in assigned}, manual)
                self.active_runs.update({d: run[0] for d, run in generated.items()})
            if direct:
                config["on_tribute"] = self.on_tribute
            elif device:
                self.device_limits[device] = limit
            self.running.update(assigned)
            self.deliver(dict(kind="start", devices=self.devices, targets=targets, assigned=assigned,
                              individual=bool(device), autoTribute=direct, limit=limit, label=config.get("label"),
                              savedGames=config.get("saved_games", 0),
                              labels={d: run[1] for d, run in generated.items()}, manualLimits=manual,
                              total=len(names), completed=len(self.roster.data["done"]) if names else 0))
            for i, d in enumerate(self.devices, 1):
                if d in assigned:
                    self.cancel[d] = threading.Event()
                    self.pauses[d] = threading.Event()
                    local = {**config, "stop_event": self.cancel[d],
                             "pause_event": self.pauses[d], "individual": bool(device),
                             "default_limit": limit, "auto_excel_chain": direct}
                    if d in generated:
                        local["progress_key"], local["label"] = generated[d]
                    if d in manual:
                        local["manual_limit"] = local["gioi_han_tran"] = manual[d]
                    if direct:
                        local["limit_requests"] = SimpleQueue()
                        self.limit_requests[d] = (local["label"], local["limit_requests"])
                    threading.Thread(target=self.worker, args=(d, i, local), daemon=True).start()
            return
        raise ValueError("Không thể thực hiện thao tác này.")


class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main_frame):
        return main_frame and url == QUrl.fromLocalFile(str(ENTRY))

    def javaScriptConsoleMessage(self, level, message, line, source):
        if sys.stderr and level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            print(f"UI {line}: {message}", file=sys.stderr)


class App(QWebEngineView):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TFT Auto Bot")
        self.setMinimumSize(760, 540)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1200, screen.width()-40), min(780, screen.height()-60))
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setAcceptDrops(False)
        self.setPage(LocalPage(self))
        self.page().setBackgroundColor(QColor("#102935"))
        self.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        self.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows, False)
        self.settings().setAttribute(QWebEngineSettings.WebGLEnabled, True)
        self.channel = QWebChannel(self)
        self.bridge = Bridge(self)
        self.channel.registerObject("bot", self.bridge)
        self.page().setWebChannel(self.channel)
        self.load(QUrl.fromLocalFile(str(ENTRY)))

    def closeEvent(self, event):
        if self.bridge.excel_busy:
            QMessageBox.information(self, "TFT Auto Bot", "Hãy chờ xử lý xong file Excel trước khi đóng.")
            event.ignore()
            return
        messages = []
        if self.bridge.running:
            messages.append("Dừng tất cả máy đang chạy?")
        if self.bridge.dirty:
            messages.append("Bỏ thay đổi tài khoản chưa lưu?")
        if messages and QMessageBox.question(self, "Đóng TFT Auto Bot", "\n".join(messages),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            event.ignore()
            return
        if self.bridge.running:
            self.bridge.stop()
        event.accept()


def main():
    os.chdir(HERE)
    app = QApplication(sys.argv)
    if not ENTRY.is_file():
        QMessageBox.critical(None, "TFT Auto Bot", "Thiếu web/dist. Chạy npm ci và npm run build trong thư mục web.")
        return 1
    window = App()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
