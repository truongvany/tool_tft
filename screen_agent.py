"""Independent, per-device visual observer for active gameplay sessions."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from threading import Event, RLock, Thread

import cv2

import tribute
from screen_markers import account_screen, menu_target


@dataclass(frozen=True)
class View:
    stage: str
    point: tuple | None = None
    signature: bytes = b""


# Only reversible navigation and already-requested gameplay transitions.
# Never infer a new permission from a learned transition.
ROUTES = {
    "settings_open": ("đóng Cài đặt mở nhầm", {"choi", "batdau", "dauthuong"}),
    "mission_open": ("trở về từ trang nhiệm vụ", {"choi"}),
    "wrong_room": ("trở về sảnh để đọc nhiệm vụ", {"choi", "dauthuong", "mission_open"}),
    "news_close": ("đóng bảng tin", {"choi", "batdau", "dauthuong", "game"}),
    "modal_close": ("đóng hộp thoại che sảnh", {"choi", "batdau", "dauthuong"}),
    "reconnect": ("kết nối lại", {"game", "loading", "choi", "result"}),
    "choi": ("mở chọn chế độ", {"dauthuong", "batdau"}),
    "dauthuong": ("chọn Đấu thường", {"batdau", "accept"}),
    "batdau": ("bắt đầu tìm trận", {"accept", "loading", "game"}),
    "accept": ("chấp nhận trận", {"loading", "game"}),
    "result": ("trở về phòng chờ", {"choi", "batdau", "dauthuong"}),
}
INTERRUPTIONS = {"settings_open", "mission_open", "news_close", "modal_close", "reconnect"}
UNCLEAR = {"unknown", "modal_wait", "capture_failed", "menu_unknown"}


class ScreenAgent:
    """Owns a separate frame buffer. The game worker is the sole progress writer."""

    def __init__(self, owner, observer, stopped, paused):
        self.owner, self.observer = owner, observer
        self.stopped, self.paused = stopped, paused
        self.lock = RLock()
        self.closed = Event()
        self.thread = Thread(target=self.run, name=f"screen-agent-{owner.port}", daemon=True)
        self.revision = 0
        self.last = None
        self.sent = None
        self.repairs = Counter()
        self.transitions = defaultdict(Counter)
        self.stable = self.unchanged = self.misses = 0
        self.blocked = False
        self.recent = []
        self.last_scan = None
        self.idle_scans = 0

    def start(self):
        self.thread.start()

    def close(self):
        self.closed.set()
        self.thread.join()

    def inactive(self):
        return self.closed.is_set() or self.stopped() or self.paused()

    def report(self, message, *, intervention=False):
        callback = self.owner.config.get("agent_notice")
        if callback:
            callback(message, intervention)
        else:
            self.owner.log("AI • " + message)

    def request_help(self, reason):
        self.revision += 1
        self.blocked = True
        if self.owner.pause_event is not None:
            self.owner.pause_event.set()
            self.report(reason + " Đã tạm dừng máy. Kiểm tra rồi bấm Tiếp tục.", intervention=True)
        else:
            self.owner.stop_event.set()
            self.report(reason + " Đã dừng máy và giữ tiến độ.", intervention=True)

    def record(self, stage, success, *, repair=False):
        """Called under the input lock, including failed foreground actions."""
        self.revision += 1
        if self.sent and self.sent[0] == stage:
            self.misses += 1
        else:
            self.misses = 0
        self.sent = stage, success, repair

    def read(self):
        probe = self.observer
        if not probe.chup():
            return View("capture_failed")
        image = probe.screen_img
        if image.shape[0] >= image.shape[1]:
            return View("unknown")
        if account_screen(image)[0]:
            return View("protected")
        # Recognize the full out-of-match menu before background buttons.
        # Never touch the actual logout row.
        menu, _ = menu_target(image)
        if menu == "logout":
            return View("settings_open")
        if menu == "menu_unknown":
            return View("menu_unknown")
        back = tribute.back_position(image)
        if back and tribute.read_progress(image) is not None:
            return View("mission_open", back)
        for key in ("action", "surrender_sent", "pengu_step", "journey_done", "checking_tribute"):
            setattr(probe, key, getattr(self.owner, key, None))
        stage, point = probe._classify_frame()
        if stage in ("batdau", "dauthuong") and self.owner.checking_tribute:
            stage, point = "wrong_room", tribute.back_position(image, require_title=False)
        thumb = cv2.resize(image, (40, 24), interpolation=cv2.INTER_AREA)
        return View(stage, point, cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY).tobytes())

    def allowed(self, view):
        bot, stage = self.owner, view.stage
        if bot.sotran >= bot.gioi_han_tran or bot._auth_transition:
            return False
        if stage not in ROUTES or (not view.point and stage != "settings_open"):
            return False
        if stage == "mission_open":
            return not bot.checking_tribute
        if stage == "wrong_room":
            return bot.checking_tribute and bot.started is None
        if stage in INTERRUPTIONS:
            return True
        if bot.checking_tribute or bot.pengu_step:
            return False
        if stage == "result":
            return bot.result_seen and bot.sotran < bot.gioi_han_tran
        return bot.started is None and not bot.surrender_sent and not bot.result_seen

    def evaluate(self, view):
        """Compare consecutive independent observations to the command history."""
        stage = view.stage
        same = self.last and self.last.stage == stage
        self.stable = self.stable + 1 if same and self.last.point == view.point else 1
        self.unchanged = self.unchanged + 1 if view == self.last else 1
        self.last = view
        if stage in ("protected", "login_entry", "login_form"):
            self.sent = None
            self.repairs.clear()
            self.recent.clear()
            return False
        # Detect a stalled game worker even if the emulator continues animating.
        if self.last_scan == self.owner._scan_id:
            self.idle_scans += 1
        else:
            self.last_scan = self.owner._scan_id
            self.idle_scans = 0
        if self.idle_scans == 10:
            self.report("Luồng chơi chưa đọc ảnh mới. AI vẫn đang giám sát máy.")
        if self.idle_scans >= 20:
            self.request_help("Luồng chơi ngừng cập nhật dù AI vẫn nhận ảnh.")
            return False
        if stage in UNCLEAR:
            if self.stable == 3:
                self.report("Không nhận ra bước tiếp theo. Đang đối chiếu các ảnh mới.")
            if self.stable >= 12 or self.unchanged >= 7:
                reason = "Không lấy được ảnh ADB." if stage == "capture_failed" else "Thiếu dấu hiệu để thao tác an toàn."
                self.request_help(reason)
            return False
        if not same:
            self.recent = (self.recent + [stage])[-6:]
            if len(self.recent) == 6 and self.recent[:2] * 3 == self.recent:
                self.request_help("Phát hiện vòng lặp giữa hai màn hình.")
                return False
        if self.sent and self.sent[0] != stage:
            source, success, repair = self.sent
            if source in ROUTES:
                counts = self.transitions[source]
                if stage in ROUTES[source][1]:
                    if success:
                        counts[stage] += 1
                    self.repairs.clear()
                    if repair or self.misses:
                        self.report("Đã xác nhận màn hình chuyển đúng sau khi xử lý.")
                elif sum(counts.values()) >= 3 and not counts[stage]:
                    self.report("Màn hình sau thao tác khác các lượt trước. Đang xác định lại đường đi.")
            self.sent = None
            self.misses = 0
        if self.unchanged >= 12 and stage == "game" and self.owner.action > 0:
            self.request_help("Ảnh bàn đấu không thay đổi sau chuỗi thao tác.")
            return False
        if self.unchanged >= 40 and stage in ("loading", "pengu_loading"):
            self.request_help("Ảnh tải game đứng yên qua nhiều lần quét.")
            return False
        if not self.allowed(view):
            if self.stable >= 12 and (stage in ("pengu_wait", "mission_open", "wrong_room")
                                      or (stage == "choi" and self.owner.checking_tribute)
                                      or (stage.startswith("pengu_") and self.misses >= 3)):
                self.request_help("Chưa tìm được đường trở lại từ màn hình phụ.")
            return False
        # A single capture can be an animation. Allow normal foreground
        # transitions first, then take over on missed or interrupted actions.
        if self.stable < 2:
            return False
        if self.sent and self.sent[2] and self.stable < 4:
            return False
        # When a button reliably changes the view after one tap, seeing that
        # same button repeatedly is stronger evidence of a missed action.
        history = self.transitions[stage]
        reliable = (sum(history.values()) >= 4 and self.sent and self.sent[0] == stage
                    and not self.sent[2] and max(history.values()) / sum(history.values()) >= .8)
        if stage not in INTERRUPTIONS and self.misses < 1 and self.stable < (3 if reliable else 5):
            return False
        if self.repairs[stage] >= 2:
            self.request_help("Đã thử hai lần nhưng chưa thể " + ROUTES[stage][0] + ".")
            return False
        return True

    def tick(self):
        with self.lock:
            if self.inactive() or self.owner._auth_transition:
                return
            if self.blocked:
                self.blocked = False
                self.last = self.sent = None
                self.repairs.clear()
                self.recent.clear()
                self.idle_scans = self.misses = 0
            revision = self.revision
        view = self.read()
        with self.lock:
            if self.inactive() or self.owner._auth_transition or revision != self.revision or not self.evaluate(view):
                return
        # Never dispatch a coordinate computed before another tap or screen change.
        fresh = self.read()
        with self.lock:
            if (self.inactive() or revision != self.revision or not self.allowed(fresh)
                    or (fresh.stage, fresh.point) != (view.stage, view.point)):
                return
            self.report("Đang tự xử lý • " + ROUTES[fresh.stage][0] + ".")
            if fresh.stage == "settings_open":
                sent = self.observer._send_input("keyevent", "KEYCODE_BACK")
            else:
                sent = self.observer.click(*fresh.point)
            self.record(fresh.stage, sent, repair=True)
            self.repairs[fresh.stage] += 1
            self.stable = 0

    def run(self):
        failures = 0
        while not self.closed.is_set() and not self.stopped():
            try:
                if self.paused():
                    self.last = None
                else:
                    self.tick()
                    failures = 0
            except Exception as exc:
                failures += 1
                self.report(f"Lỗi giám sát ({type(exc).__name__}). Đang đọc lại màn hình.")
                if failures >= 3 and not self.inactive():
                    with self.lock:
                        self.request_help("Bộ giám sát gặp lỗi liên tiếp.")
            self.closed.wait(1.2)
