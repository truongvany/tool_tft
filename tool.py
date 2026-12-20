import json
import math
from functools import lru_cache
from queue import Empty
from pathlib import Path
import subprocess
import time
import threading
import os
import socket
import cv2
import numpy as np
import pytesseract
import tribute
import match_exit
from flow_supervisor import FlowSupervisor
from screen_agent import ScreenAgent
from pytesseract import Output
from screen_markers import account_screen, loading_screen, reconnect_target, lobby_overlay, lobby_dialog, menu_target

# Đường dẫn Tesseract
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# Danh sách đường dẫn ADB phổ biến (MuMu Player & LDPlayer)
COMMON_ADB_PATHS = [
    r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMu Player 12\shell\adb.exe",
    r"D:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu Player 12\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
    r"D:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
    r"C:\Program Files (x86)\MuMu\emulator\nemu\vmonitor\bin\adb_server.exe",
    r"C:\Program Files\MuMu\emulator\nemu\vmonitor\bin\adb_server.exe",
    r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"D:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\LDPlayer\LDPlayer4.0\adb.exe",
]


def find_adb_path():
    """Tự động tìm file adb.exe (ưu tiên trong thư mục tool, sau đó tới MuMu/LDPlayer)."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    local_adb_paths = [
        os.path.join(base_dir, "adb", "adb.exe"),
        os.path.join(base_dir, "adb.exe"),
    ]
    for path in local_adb_paths + COMMON_ADB_PATHS:
        if os.path.exists(path):
            return path
    return "adb"


def run_adb(args, **kwargs):
    """Run ADB without opening a Windows console for each command."""
    if args[2:4] == ["shell", "input"]:
        kwargs.setdefault("timeout", 8)
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run([ADB, *args], **kwargs)


def set_adb_path(path):
    """Cập nhật đường dẫn ADB đang sử dụng."""
    global ADB
    if path and path.strip():
        ADB = path.strip()


# Đường dẫn ADB (tự động nhận diện MuMu / LDPlayer)
ADB = find_adb_path()

# Cờ điều khiển Bot
STOP_BOT = False
PAUSE_BOT = False
GIOI_HAN_TRAN = 20


def should_stop(bot):
    event = getattr(bot, "stop_event", None)
    return STOP_BOT or (isinstance(event, threading.Event) and event.is_set())


_TFT_PACKAGES = {}


def _find_tft_package(port):
    pkg = _TFT_PACKAGES.get(port)
    if pkg:
        return pkg
    try:
        res = run_adb(["-s", port, "shell", "pm", "list", "packages", "teamfighttactics"],
                      capture_output=True, text=True, timeout=4)
        for line in res.stdout.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                pkg = line.split(":", 1)[1].strip()
                if pkg:
                    _TFT_PACKAGES[port] = pkg
                    return pkg
    except Exception:
        pass
    return None


def ensure_tft_running(port):
    """If TFT Mobile crashed or exited to Android home, relaunch it. Returns True if relaunched."""
    pkg = _find_tft_package(port)
    if not pkg:
        return False
    try:
        pid = run_adb(["-s", port, "shell", "pidof", pkg], capture_output=True, text=True, timeout=3)
        alive = bool(pid.stdout.strip())
        if alive:
            win = run_adb(["-s", port, "shell", "dumpsys", "window", "windows"],
                          capture_output=True, text=True, timeout=3)
            focus_lines = [l for l in win.stdout.splitlines() if "mCurrentFocus" in l or "mFocusedApp" in l]
            if not focus_lines or any(pkg in l for l in focus_lines):
                return False
        run_adb(["-s", port, "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"],
                capture_output=True, text=True, timeout=5)
        return True
    except Exception:
        return False


def is_paused(bot):
    event = getattr(bot, "pause_event", None)
    return PAUSE_BOT or (isinstance(event, threading.Event) and event.is_set())


class AutoBot:
    def __init__(self, port, tab_index, log_callback=None, config=None):
        self.stop_event = (config or {}).get('stop_event')
        self.pause_event = (config or {}).get('pause_event')
        self.agent = None
        self._agent_stage = None
        self._frame_revision = -1
        self._auth_transition = False
        self._scan_id = 0
        self.port = port
        self.pengu_step = None
        self.journey_done = False
        self.sotran = 0
        self.action = 0
        self.surrender_sent = False
        self.exit_retry_at = 0.
        self.exit_log_at = 0.
        self.exit_candidate = None
        self.tab_index = tab_index
        self.log_callback = log_callback
        self.config = {
            "threshold_thoat": 0.65,
            "threshold_normal": 0.75,
            "x_thoat": 1072,
            "y_thoat": 536
        }
        if config:
            self.config.update(config)
        self.gioi_han_tran = self.config.get("gioi_han_tran", GIOI_HAN_TRAN)
        if type(self.gioi_han_tran) is not int or self.gioi_han_tran < 1:
            raise ValueError("Số trận mỗi máy phải là số nguyên dương.")
    
    def log(self, text):
        full_text = f"[TAB {self.tab_index} - {self.port}] {text}"
        try:
            print(full_text)
        except UnicodeEncodeError:
            print(full_text.encode("ascii", errors="backslashreplace").decode("ascii"))
        if self.log_callback:
            self.log_callback(full_text)

    def chup(self):
        # Never reuse a previous frame after a capture failure.
        if self.agent:
            self._frame_revision = self.agent.revision
            self._scan_id += 1
        self.screen_img = None
        self._screen_gray_cache = None
        try:
            result = run_adb(["-s", self.port, "exec-out", "screencap", "-p"],
                             capture_output=True, timeout=8)
            if result.returncode or not result.stdout:
                return False
            image_array = np.frombuffer(result.stdout, dtype=np.uint8)
            self.screen_img = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
        except (subprocess.TimeoutExpired, OSError, cv2.error):
            return False
        if self.screen_img is None:
            return False
        h, w = self.screen_img.shape[:2]
        self._screen_size = (w, h)
        return True

    def _get_scale(self):
        """Tính tỷ lệ màn hình thực tế so với độ phân giải gốc 1280x720."""
        if not hasattr(self, '_screen_size') or self._screen_size is None:
            self.chup()
        if hasattr(self, '_screen_size') and self._screen_size is not None:
            w, h = self._screen_size
            if w > 0 and h > 0:
                return w / 1280.0, h / 720.0
        return 1.0, 1.0

    def _resize_template(self, img_mau):
        """Scale ảnh mẫu (chụp ở 1280x720) về đúng độ phân giải hiện tại của giả lập."""
        sx, sy = self._get_scale()
        if abs(sx - 1.0) < 0.01 and abs(sy - 1.0) < 0.01:
            return img_mau
        interp = cv2.INTER_AREA if sx < 1.0 else cv2.INTER_LINEAR
        new_w = max(1, int(round(img_mau.shape[1] * sx)))
        new_h = max(1, int(round(img_mau.shape[0] * sy)))
        return cv2.resize(img_mau, (new_w, new_h), interpolation=interp)

    def _scale_xy(self, x, y):
        sx, sy = self._get_scale()
        return int(round(x * sx)), int(round(y * sy))

    def click_base(self, x, y, duration=150):
        """Click tọa độ quy chuẩn 1280x720 (tự scale theo độ phân giải máy)."""
        tx, ty = self._scale_xy(x, y)
        self.click(tx, ty, duration=duration)

    def vuot_base(self, start_x, start_y, end_x, end_y, duration=500):
        """Vuốt tọa độ quy chuẩn 1280x720 (tự scale theo độ phân giải máy)."""
        sx, sy = self._scale_xy(start_x, start_y)
        ex, ey = self._scale_xy(end_x, end_y)
        self.vuot(sx, sy, ex, ey, duration=duration)

    def tim_va_click_anh(self, ten_anh_mau, threshold=None, re_capture=True, double_click=False):
        if threshold is None:
            threshold = self.config.get("threshold_normal", 0.75)
            
        if re_capture or not hasattr(self, 'screen_img') or self.screen_img is None:
            if not self.chup() or self.screen_img is None: 
                return False
            
        tpl = _load_template(ten_anh_mau, grayscale=False)
        if tpl is None:
            if not os.path.exists(ten_anh_mau):
                self.log(f"Không tìm thấy file ảnh mẫu: {ten_anh_mau}")
            return False
        sx, sy = self._get_scale()
        if abs(sx - 1.0) >= 0.01 or abs(sy - 1.0) >= 0.01:
            nw = max(1, int(round(tpl.shape[1] * sx)))
            nh = max(1, int(round(tpl.shape[0] * sy)))
            img_mau = _resized_template(ten_anh_mau, nw, nh, grayscale=False)
        else:
            img_mau = tpl
            
        result = cv2.matchTemplate(self.screen_img, img_mau, cv2.TM_CCOEFF_NORMED)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
        
        if max_val >= threshold:
            h, w = img_mau.shape[:2]
            center_x = max_loc[0] + w // 2
            center_y = max_loc[1] + h // 2
            self.log(f"Nhận diện được ảnh '{ten_anh_mau}' (Độ khớp: {max_val:.2f}), click toạ độ: ({center_x}, {center_y})")
            self.click(center_x, center_y)
            if double_click:
                self.sleep_and_check(0.1)
                self.log(f"Click đúp lần 2 vào tọa độ: ({center_x}, {center_y})")
                self.click(center_x, center_y)
            return True
        return False

    def tim_vi_tri_anh(self, ten_anh_mau, threshold=None, re_capture=True):
        """Tìm vị trí tâm ảnh mẫu trên màn hình, trả về (center_x, center_y) hoặc None."""
        if threshold is None:
            threshold = self.config.get("threshold_normal", 0.75)

        if re_capture or not hasattr(self, 'screen_img') or self.screen_img is None:
            if not self.chup() or self.screen_img is None:
                return None

        tpl = _load_template(ten_anh_mau, grayscale=False)
        if tpl is None:
            return None
        sx, sy = self._get_scale()
        if abs(sx - 1.0) >= 0.01 or abs(sy - 1.0) >= 0.01:
            nw = max(1, int(round(tpl.shape[1] * sx)))
            nh = max(1, int(round(tpl.shape[0] * sy)))
            img_mau = _resized_template(ten_anh_mau, nw, nh, grayscale=False)
        else:
            img_mau = tpl

        result = cv2.matchTemplate(self.screen_img, img_mau, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        if max_val >= threshold:
            h, w = img_mau.shape[:2]
            return (max_loc[0] + w // 2, max_loc[1] + h // 2), max_val
        return None

    def tim_anh_xam_da_ty_le(self, ten_anh_mau, threshold=0.60, re_capture=False, scales=(0.92, 1.0, 1.08)):
        """Tìm ảnh mẫu bằng ảnh xám + đa tỷ lệ để tránh sai màu/DPI giữa các máy."""
        if re_capture or not hasattr(self, 'screen_img') or self.screen_img is None:
            if not self.chup() or self.screen_img is None:
                return None, 0.0

        tpl_gray = _load_template(ten_anh_mau, grayscale=True)
        if tpl_gray is None:
            return None, 0.0

        cached = getattr(self, "_screen_gray_cache", None)
        if cached is not None and cached[0] is self.screen_img:
            scr_gray = cached[1]
        else:
            scr_gray = cv2.cvtColor(self.screen_img, cv2.COLOR_BGR2GRAY)
            self._screen_gray_cache = (self.screen_img, scr_gray)
        sx, sy = self._get_scale()

        best_val = 0.0
        best_center = None
        for ratio in scales:
            nw = max(1, int(round(tpl_gray.shape[1] * sx * ratio)))
            nh = max(1, int(round(tpl_gray.shape[0] * sy * ratio)))
            if nw >= scr_gray.shape[1] or nh >= scr_gray.shape[0]:
                continue
            tpl_resized = _resized_template(ten_anh_mau, nw, nh, grayscale=True)
            res = cv2.matchTemplate(scr_gray, tpl_resized, cv2.TM_CCOEFF_NORMED)
            _, mv, _, ml = cv2.minMaxLoc(res)
            if mv > best_val:
                best_val = mv
                best_center = (ml[0] + nw // 2, ml[1] + nh // 2)

        if best_val >= threshold and best_center is not None:
            return best_center, best_val

        return None, best_val

    def tim_va_click_chapnhan(self, threshold=0.58, re_capture=False):
        """Tìm nút CHẤP NHẬN bằng ảnh xám + đa tỷ lệ để tránh sai màu/độ sáng giữa các máy."""
        center, best_val = self.tim_anh_xam_da_ty_le("chapnhan.png", threshold=threshold, re_capture=re_capture)
        if center is not None:
            self.log(f"Nhận diện được 'chapnhan.png' (gray khớp: {best_val:.2f}), click toạ độ: {center}")
            self.click(center[0], center[1])
            return True, best_val
        return False, best_val

    def kiem_tra_vung_mau_do(self, x1, y1, x2, y2):
        """Tính tỷ lệ pixel màu đỏ trong vùng [y1:y2, x1:x2] của ảnh màn hình hiện tại."""
        if not hasattr(self, 'screen_img') or self.screen_img is None:
            return 0.0

        img_h, img_w = self.screen_img.shape[:2]
        x1 = max(0, int(x1))
        y1 = max(0, int(y1))
        x2 = min(img_w, int(x2))
        y2 = min(img_h, int(y2))
        if x2 <= x1 or y2 <= y1:
            return 0.0

        roi = self.screen_img[y1:y2, x1:x2]
        if roi.size == 0:
            return 0.0

        b = roi[:, :, 0].astype(np.int16)
        g = roi[:, :, 1].astype(np.int16)
        r = roi[:, :, 2].astype(np.int16)
        bgr_red = (r > 90) & ((r - g) > 30) & ((r - b) > 30)

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        hsv_red = ((hsv[:, :, 0] <= 15) | (hsv[:, :, 0] >= 165)) & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 60)

        return float(np.mean(bgr_red & hsv_red))

    def kiem_tra_dau_hang_do(self, threshold=0.70, min_red_ratio=0.35, re_capture=True):
        """Kiểm tra nút ĐẦU HÀNG có xuất hiện và đang sáng màu đỏ không.

        Trả về (status, center_pos, match_score, red_ratio), với status thuộc:
        - 'red': thấy nút ĐẦU HÀNG và vùng nút có màu đỏ đạt ngưỡng
        - 'not_red': thấy nút ĐẦU HÀNG nhưng bị mờ/xám (chưa sáng đỏ)
        - 'not_found': không thấy nút ĐẦU HÀNG trên màn hình
        """
        if re_capture or not hasattr(self, 'screen_img') or self.screen_img is None:
            if not self.chup() or self.screen_img is None:
                return "not_found", None, 0.0, 0.0

        if not os.path.exists("dauhang.png"):
            self.log("Không tìm thấy file ảnh mẫu: dauhang.png")
            return "not_found", None, 0.0, 0.0

        img_mau = cv2.imread("dauhang.png")
        if img_mau is None:
            return "not_found", None, 0.0, 0.0
        img_mau = self._resize_template(img_mau)

        result = cv2.matchTemplate(self.screen_img, img_mau, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        if max_val < threshold:
            return "not_found", None, float(max_val), 0.0

        h, w = img_mau.shape[:2]
        x1, y1 = max_loc[0], max_loc[1]
        center = (x1 + w // 2, y1 + h // 2)
        red_ratio = self.kiem_tra_vung_mau_do(x1, y1, x1 + w, y1 + h)
        status = "red" if red_ratio >= min_red_ratio else "not_red"
        return status, center, float(max_val), red_ratio

    def tim_hoac_click(self, ten_anh_mau, base_x, base_y, threshold=None, retries=5, wait_between=1.0):
        """Tìm ảnh để click; nếu quá số lần thử vẫn mờ/không khớp thì click theo tọa độ dự phòng."""
        for _ in range(retries):
            if should_stop(self):
                return False
            if self.tim_va_click_anh(ten_anh_mau, threshold=threshold):
                return True
            self.sleep_and_check(wait_between)

        if should_stop(self):
            return False
        tx, ty = self._scale_xy(base_x, base_y)
        self.log(f"Không nhận diện được '{ten_anh_mau}' sau {retries} lần, click tọa độ dự phòng: ({tx}, {ty})")
        self.click(tx, ty)
        return True

    def tim_va_click_chu_ocr(self, tu_khoa_list):
        if not self.chup() or self.screen_img is None: 
            return False
            
        self.log(f"Đang dùng OCR quét tìm {tu_khoa_list}...")
        # Đổi qua ảnh xám để nhận chữ chuẩn hơn
        gray = cv2.cvtColor(self.screen_img, cv2.COLOR_BGR2GRAY)
        
        try:
            d = pytesseract.image_to_data(gray, output_type=Output.DICT)
            for i in range(len(d['text'])):
                text_found = d['text'][i].strip().upper()
                if len(text_found) < 3: continue
                
                # So sánh với thư viện từ khoá
                for tu_khoa in tu_khoa_list:
                    if tu_khoa in text_found or text_found in tu_khoa:
                        (x, y, w, h) = (d['left'][i], d['top'][i], d['width'][i], d['height'][i])
                        center_x = x + w // 2
                        center_y = y + h // 2
                        self.log(f"Phát hiện chữ '{text_found}', click toạ độ: ({center_x}, {center_y})")
                        self.click(center_x, center_y)
                        return True
        except Exception as e:
            self.log(f"Lỗi Tesseract (Kiểm tra lại đường dẫn cài Tesseract): {e}")
        return False

    def sleep_and_check(self, seconds):
        deadline = time.monotonic() + seconds
        while not should_stop(self):
            if is_paused(self):
                time.sleep(.1)
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(.2, remaining))

    def _send_input(self, *args):
        agent = self.agent
        if agent is None:
            return self._dispatch_input(*args)
        with agent.lock:
            if (agent.inactive() or self._frame_revision != agent.revision or
                    (agent.sent and agent.sent[2] and agent.sent[0] == self._agent_stage)):
                return False
            sent = self._dispatch_input(*args)
            agent.record(self._agent_stage, sent)
            return sent

    def _dispatch_input(self, *args):
        if should_stop(self) or is_paused(self):
            return False
        try:
            return run_adb(["-s", self.port, "shell", "input", *args]).returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            self.log("ADB chưa xác nhận thao tác. Chờ khung hình mới.")
            return False

    def click(self, x, y, duration=150):
        # Click dạng vuốt tại chỗ giúp an toàn và ít bị miss thao tác hơn
        sent = self._send_input("swipe", str(x), str(y), str(x), str(y), str(duration))
        # Finish the in-flight tap before pausing so the caller can save its step.
        time.sleep(.2)
        return sent

    def vuot(self, start_x, start_y, end_x, end_y, duration=500):
        if should_stop(self) or is_paused(self):
            return
        # Vuốt/kéo từ tọa độ (start_x, start_y) sang (end_x, end_y) trong thời gian duration (ms)
        self.log(f"Thực hiện vuốt: ({start_x}, {start_y}) -> ({end_x}, {end_y}) trong {duration}ms")
        self._send_input("swipe", str(start_x), str(start_y), str(end_x), str(end_y), str(duration))
        self.sleep_and_check(0.3)

    def _state_path(self):
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TFTAutoBot"
        if self.config.get("progress_key"):
            return root / "accounts" / (self.config["progress_key"] + ".json")
        return root / (self.port.encode().hex() + ".json")

    def _restore(self):
        self.started = None
        self.action = 0
        self.surrender_sent = False
        self.exit_retry_at = 0.
        self.exit_log_at = 0.
        self.exit_candidate = None
        self.result_seen = False
        self.sotran = self.config.get("saved_games", 0)
        try:
            data = json.loads(self._state_path().read_text(encoding="utf-8"))
            if data["device"] != self.port:
                return
            now = time.time()
            started = data["started"]
            count, action = data["count"], data["action"]
            if not (type(count) is int and count >= 0 and type(action) is int and 0 <= action <= 30):
                return
            self.result_seen = data["result"] is True
            roster = bool(self.config.get("progress_key"))
            if data["limit"] == self.gioi_han_tran and (roster or 0 <= now - data["saved"] < 86400):
                if count < self.gioi_han_tran or (roster and count == self.gioi_han_tran):
                    self.sotran = count
            # Không dùng đồng hồ cũ sau một khoảng nghỉ dài hoặc khi đồng hồ hệ thống lùi.
            if started is not None and not self.result_seen and 0 <= now - started < 3600:
                self.started, self.action = started, action
            elif started is None and action >= 29 and 0 <= now - data["saved"] < 600:
                self.action = action
            if self.action >= 29 and 0 <= now - data["saved"] < 600:
                self.surrender_sent = data.get("surrender_sent") is True
                if self.action == 30:
                    self.exit_retry_at = time.monotonic() + max(0, 8 - (now - data["saved"]))
        except FileNotFoundError:
            pass
        except (KeyError, ValueError, TypeError, OverflowError):
            self.log("Không đọc được tiến độ cũ. Sẽ xác định lại màn hình.")

    def _save(self):
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = dict(device=self.port, started=self.started, action=self.action,
                    result=self.result_seen, count=self.sotran, limit=self.gioi_han_tran,
                    surrender_sent=self.surrender_sent, saved=time.time())
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)

    def _screen(self):
        """Chỉ đọc một khung hình. Không gửi thao tác nếu không xác định được bước."""
        self.screen_img = None
        if not self.chup():
            return "unknown", None
        return self._classify_frame()

    def _classify_frame(self):
        w, h = self._screen_size
        if w <= h:
            return "unknown", None
        if self.config.get("label") or self.agent:
            screen, pos = account_screen(self.screen_img)
            if screen == "form":
                return "login_form", None
            if screen == "entry":
                return "login_entry", pos
        if self.agent and menu_target(self.screen_img)[0] in ("logout", "menu_unknown"):
            return "unknown", None
        if self.pengu_step == "pengu_jump":
            tick = match_exit.dialog_button(self.screen_img, "xacnhan")
            if tick:
                return "pengu_jump_ok", tick[1]
        stage, target = lobby_overlay(self.screen_img, self.pengu_step, journey_done=self.journey_done)
        if stage:
            return stage, target
        if loading_screen(self.screen_img):
            return "loading", None
        reconnect = reconnect_target(self.screen_img)
        if reconnect:
            return "reconnect", reconnect

        def lobby_button(stage, button):
            popup, close = lobby_dialog(self.screen_img)
            return (popup, close) if popup else (stage, button)

        if self.pengu_step:
            # Ignore board, result and mission controls until the real lobby returns.
            play = self.tim_vi_tri_anh("choi.png", .78, re_capture=False)
            button = play[0] if play else None
            if not button and tribute.icon_position(self.screen_img):
                button = tribute.play_position(self.screen_img)
            if button and button[0] > .6*w and button[1] > .65*h:
                if self.pengu_step == "pengu_skip_ok":
                    self.journey_done = True
                self.pengu_step = None
                return lobby_button("choi", button)
            return "pengu_wait", None

        # The event shortcut is the landmark for the lobby. It can load before
        # either of the two similar blue button templates matches.
        checking = getattr(self, "checking_tribute", False)
        shortcut = tribute.icon_position(self.screen_img) if checking else None
        if shortcut:
            button = tribute.play_position(self.screen_img)
            if button:
                return lobby_button("choi", button)

        def locate(name, threshold):
            match = self.tim_vi_tri_anh(name + ".png", threshold, re_capture=False)
            return match[0] if match else None

        pos = locate("choilai", .70)
        if not pos:
            cand, _ = self.tim_anh_xam_da_ty_le("choilai.png", .62)
            if cand and cand[0] > .60 * w and cand[1] > .72 * h:
                pos = cand
        if pos:
            return "result", pos
        if self.action >= 29:
            if self.surrender_sent:
                confirm = match_exit.dialog_button(self.screen_img, "xacnhan")
                if confirm:
                    return "confirm", confirm[1]
            button = match_exit.dialog_button(self.screen_img, "dauhang")
            if button:
                _, (x, y), bw, bh = button
                red = self.kiem_tra_vung_mau_do(x-bw//2, y-bh//2, x+bw//2, y+bh//2)
                return ("surrender" if red >= .35 else "locked"), (x, y)
        else:
            # Also recognize a menu already opened by the player.
            status, pos, _, _ = self.kiem_tra_dau_hang_do(re_capture=False)
            if status != "not_found":
                return ("surrender" if status == "red" else "locked"), pos

        xp, _ = self.tim_anh_xam_da_ty_le("muaxp.png", .65)
        if xp and (xp[0] > .22*w or xp[1] < .68*h):
            xp = None
        marker = None
        if not xp:
            marker, _ = self.tim_anh_xam_da_ty_le("nhandien.png", .62)
        if xp or (marker and marker[0] < .25*w and marker[1] < .18*h):
            return "game", xp

        pos, _ = self.tim_anh_xam_da_ty_le("chapnhan.png", .58)
        if pos and .25*w < pos[0] < .75*w and pos[1] > .4*h:
            return "accept", pos
        # CHƠI and BẮT ĐẦU share a blue border. Compare both matches instead
        # of taking the first button to cross the threshold.
        play = self.tim_vi_tri_anh("choi.png", .75, re_capture=False)
        start = self.tim_vi_tri_anh("batdau.png", .75, re_capture=False)
        if shortcut or (not checking and tribute.icon_position(self.screen_img)):
            pos = play[0] if play else self.tim_anh_xam_da_ty_le("choi.png", .65)[0]
            if not pos or pos[0] <= .6*w or pos[1] <= .74*h:
                pos = tribute.play_position(self.screen_img)
            return lobby_button("choi", pos)
        if play and (not start or play[1] > start[1]):
            return lobby_button("choi", play[0])
        if start:
            return lobby_button("batdau", start[0])
        pos = locate("dauthuong", .65)
        if pos:
            return "dauthuong", pos
        return "unknown", None

    def _open_match_settings(self, xp, supervisor):
        now = time.monotonic()
        if now < self.exit_retry_at:
            return min(.4, self.exit_retry_at - now)
        if self.action == 30:
            # The board is still visible after the result grace period.
            self.log("Vẫn thấy bàn đấu sau xác nhận. Kiểm tra lại Cài đặt.")
            self.action = 29
            self.surrender_sent = False
            self._save()

        pos, confidence = match_exit.settings_target(self.screen_img)
        close_shop = pos is None and xp is not None
        if close_shop:
            pos = match_exit.shop_target(self.screen_img)
        if pos is None:
            self.exit_candidate = None
            if now >= self.exit_log_at:
                self.log(f"Đang tìm bánh răng Cài đặt (độ khớp {confidence:.0%}). Quét lại trên bàn đấu.")
                self.exit_log_at = now + 6
            return .35

        # Require the same control on two consecutive live board frames.
        prior = self.exit_candidate
        if (not prior or prior[0] != close_shop or now - prior[2] > 3 or
                math.dist(prior[1], pos) > max(4, self._screen_size[1]*.012)):
            self.exit_candidate = close_shop, pos, now
            return .12
        self.exit_candidate = None
        if should_stop(self) or is_paused(self):
            return .2
        sent = self.click(*pos) is not False
        supervisor.record_tap(.65 if close_shop else 1.8, sent)
        if not sent:
            self.log("Chưa gửi được thao tác. Sẽ kiểm tra lại màn hình.")
            return .5
        self.surrender_sent = False
        self.exit_retry_at = time.monotonic() + (.65 if close_shop else 1.8)
        kind = "Thu gọn cửa hàng để tìm Cài đặt" if close_shop else "Mở Cài đặt"
        self.log(f"{kind} tại {pos}.")
        return .3

    def _play_step(self, xp, supervisor):
        if not supervisor.ready():
            return .4
        if self.action >= 29:
            return self._open_match_settings(xp, supervisor)
        if self.started is None:
            self.started = time.time()
            self.result_seen = False
            self.action = 0
            self._save()
            self.log("Đã lưu thời điểm đầu tiên nhận diện trận này.")
        remaining = max(0, math.ceil(self.started + 450 - time.time()))
        if remaining:
            bucket = (remaining - 1) // 30
            if self.last_bucket != bucket:
                self.log(f"Thời gian còn lại: {remaining//60:02d}:{remaining%60:02d}")
                self.last_bucket = bucket
            return min(5, remaining)

        # Mỗi bước chỉ tiếp tục khi khung hình mới vẫn là bàn đấu.
        i = self.action
        if i < 6:
            point = [(373, 143), (577, 139), (784, 149)][i // 2]
            pos = self._scale_xy(*point)
            note = f"Chọn vị trí trước Mua XP ({i+1}/6)"
        elif i < 26:
            if not xp:
                return 1
            pos = xp
            note = f"Mua XP ({i-5}/20)"
        else:
            pos = self._scale_xy(*[(589, 480), (696, 480), (647, 453)][i-26])
            note = f"Chọn vị trí sau Mua XP ({i-25}/3)"
        if should_stop(self) or is_paused(self):
            return .2
        if self.click(*pos) is False:
            supervisor.record_tap(1., False)
            return .5
        if isinstance(getattr(self, "screen_img", None), np.ndarray):
            supervisor.remember_board(self.screen_img)
        self.action += 1
        self._save()
        self.log(note)
        return .2

    def _return_to_lobby(self, stage):
        # Recheck after the transition animation before leaving a room.
        self.sleep_and_check(.75)
        if should_stop(self) or self._screen()[0] != stage:
            return None
        if should_stop(self) or is_paused(self):
            return None
        back = tribute.back_position(self.screen_img, require_title=False)
        if back:
            self.log("Bấm TRỞ VỀ để kiểm tra Nhiệm Vụ Tri Ân.")
            if self.click(*back) is False:
                self.sleep_and_check(1)
                return False
        else:
            self.log("Gửi nút Quay lại của Android để về sảnh kiểm tra nhiệm vụ.")
            if should_stop(self) or is_paused(self):
                return None
            if not self._send_input("keyevent", "KEYCODE_BACK"):
                self.sleep_and_check(1)
                return False
        self.sleep_and_check(2)
        return True

    def _tribute_progress(self):
        icon = tribute.icon_position(self.screen_img)
        # The event shortcut sometimes appears a moment after the lobby buttons.
        for _ in range(3):
            if icon or should_stop(self):
                break
            self.sleep_and_check(.7)
            if should_stop(self) or self._screen()[0] != "choi":
                break
            icon = tribute.icon_position(self.screen_img)
        if should_stop(self) or is_paused(self):
            return None
        if not icon:
            self.log("Chưa thấy biểu tượng Nhiệm Vụ Tri Ân phía trên nút CHƠI.")
            return None
        self.log(f"Mở Nhiệm Vụ Tri Ân tại {icon} để kiểm tra dòng 20 trận.")
        if self.click(*icon) is False:
            return None
        return self._read_tribute_page()

    def _read_tribute_page(self):
        previous = progress = back = None
        for _ in range(8):
            self.sleep_and_check(.75)
            if should_stop(self):
                return None
            if not self.chup():
                previous = back = None
                continue
            value = tribute.read_progress(self.screen_img)
            back = tribute.back_position(self.screen_img, require_title=value is None)
            if value is not None and value == previous:
                progress = value
                self.log(f"Nhiệm Vụ Tri Ân: {progress}/20. Còn {20 - progress} trận.")
                break
            previous = value
        while not should_stop(self):
            if is_paused(self):
                # The mission may have been closed by hand during the pause.
                self.sleep_and_check(0)
                if should_stop(self):
                    return None
                if self._screen()[0] == "choi":
                    return progress
                if progress is None or self.screen_img is None or tribute.read_progress(self.screen_img) != progress:
                    return None
                back = tribute.back_position(self.screen_img, require_title=False)
            if not back:
                if progress is None:
                    self.log("Chưa nhận diện được trang nhiệm vụ và nút TRỞ VỀ.")
                    return None
                self.log("Đã đọc nhiệm vụ. Dùng phím Quay lại của Android để về sảnh.")
                if should_stop(self) or is_paused(self):
                    return None
                if not self._send_input("keyevent", "KEYCODE_BACK"):
                    return None
                break
            if progress is None:
                self.log("Chưa đọc được hai kết quả trùng nhau ở dòng 20 trận.")
            self.log("Trở về sảnh.")
            if self.click(*back) is not False:
                break
            if not is_paused(self):
                return None
        else:
            return None
        for _ in range(10):
            self.sleep_and_check(.6)
            if should_stop(self):
                return None
            if self._screen()[0] == "choi":
                return progress
        self.log("Đã bấm TRỞ VỀ nhưng chưa thấy lại nút CHƠI.")
        return None

    def _apply_limit_request(self):
        """Only the device worker may change its own in-flight game target."""
        requests = self.config.get("limit_requests")
        if requests is None:
            return False
        try:
            target = requests.get_nowait()
        except Empty:
            return False
        if target <= self.sotran:
            self.log(f"Đã chơi {self.sotran} trận. Mục tiêu mới phải lớn hơn số đã chơi.")
            return False
        self.checking_tribute = False
        self.config["manual_limit"] = self.gioi_han_tran = target
        self._save()
        self.config["on_tribute"](self)
        self.log(f"Đặt thủ công {target} trận cho lượt này. Còn {target - self.sotran} trận.")
        return True

    def _finish_target_log(self):
        text = f"Đã hoàn thành {self.sotran}/{self.gioi_han_tran} trận."
        if self.config.get("individual") or (self.config.get("progress_key") and not self.config.get("on_tribute")):
            self.log(text + " Chuẩn bị đăng xuất.")
        else:
            self.log("done - " + text + " Dừng bot trên máy này.")

    def _complete_match(self, *, mark_result):
        """Record a finished match once and return True when the target is reached."""
        self.sotran += 1
        self.started, self.action, self.last_bucket, self.surrender_sent = None, 0, None, False
        self.result_seen = mark_result
        self._save()
        if self.sotran >= self.gioi_han_tran:
            self._finish_target_log()
            return True
        self.log(f"Đã hoàn thành {self.sotran}/{self.gioi_han_tran} trận.")
        return False

    def chay_tu_choi(self, username="Guest"):
        if not self.config.get("screen_agent"):
            return self._play_session()
        if self.stop_event is None:
            self.stop_event = threading.Event()
        observer = AutoBot(self.port, self.tab_index, log_callback=self.log_callback,
                           config={"stop_event": self.stop_event, "pause_event": self.pause_event})
        self.agent = ScreenAgent(self, observer, lambda: should_stop(self), lambda: is_paused(self))
        try:
            return self._play_session()
        finally:
            if self.agent.thread.ident is not None:
                self.agent.close()
            self.agent = None

    def _play_session(self):
        self._restore()
        if self.sotran >= self.gioi_han_tran:
            return
        self.last_bucket = None
        on_tribute = self.config.get("on_tribute")
        manual = self.config.get("manual_limit")
        self.checking_tribute = not manual and bool(on_tribute or self.config.get("auto_tribute"))
        if self.agent:
            self.agent.start()
            self.log("AI • Đã bật giám sát màn hình độc lập cho máy này.")
        if manual:
            self.log(f"Chạy thử {manual} trận. Bỏ qua Tri Ân cho lượt này.")
        elif self.checking_tribute:
            self.log("Đang tìm sảnh để đọc Nhiệm Vụ Tri Ân trước khi bấm CHƠI.")
        else:
            self.log(f"Đang nhận diện màn hình. Đã hoàn thành {self.sotran}/{self.gioi_han_tran} trận.")
        names = {"unknown": "Chưa rõ màn hình hoặc đang tải. Chờ và quét lại.",
                 "modal_close": "Có hộp thoại ở sảnh. Kiểm tra lại nút × trước khi đóng.",
                 "modal_wait": "Hộp thoại chưa rõ chức năng. Chờ bạn xử lý trên giả lập.",
                 "news_close": "Đóng bảng tin bằng nút × rồi tìm lại CHƠI.",
                 "pengu_loading": "Đang tải hướng dẫn Pengu. Không tính trận này.",
                 "pengu_clear": "Pengu • Chạm chỗ trống để đóng thẻ.",
                 "pengu_shop": "Pengu • Đã thấy thẻ tướng. Chạm vùng trống dưới lời nhắc.",
                 "pengu_settings": "Pengu • Mở Cài đặt.",
                 "pengu_jump": "Pengu • NHẢY TRẬN.",
                 "pengu_jump_ok": "Pengu • Xác nhận nhảy trận.",
                 "pengu_continue": "Pengu • TIẾP TỤC.",
                 "pengu_open": "Mở Hành trình Pengu từ sảnh để bỏ qua hướng dẫn.",
                 "pengu_map": "Pengu • Bấm bỏ qua dưới thanh pin.",
                 "pengu_skip": "Pengu • BỎ QUA.",
                 "pengu_skip_ok": "Pengu • Xác nhận bỏ qua hành trình.",
                 "pengu_wait": "Đang chờ Pengu chuyển màn hình.",
                 "login_form": "Chờ bạn đăng nhập trực tiếp trong Riot.",
                 "login_entry": "Mở màn hình đăng nhập.",
                 "loading": "TFT đang tải. Chờ tải xong.",
                 "reconnect": "Mất kết nối • KẾT NỐI LẠI trận đang dở",
                 "choi": "Sảnh • CHƠI", "dauthuong": "Chọn ĐẤU THƯỜNG",
                 "batdau": "Phòng chờ • BẮT ĐẦU", "accept": "CHẤP NHẬN trận",
                 "game": "Đang trong trận", "locked": "Chờ nút ĐẦU HÀNG sáng đỏ",
                 "surrender": "ĐẦU HÀNG", "confirm": "Xác nhận đầu hàng",
                 "result": "Kết quả • CHƠI LẠI"}
        previous = None
        supervisor = FlowSupervisor(self.log)
        login_click_at = -math.inf
        shop_taps = 0
        back_attempts = {}
        login_stage = None
        on_phase = self.config.get("on_phase")
        last_phase = None
        unknown_since = None
        last_relaunch_at = 0.0
        phase_map = {
            "game": "Trong trận",
            "choi": "Ở sảnh",
            "dauthuong": "Ở sảnh",
            "batdau": "Ở sảnh",
            "accept": "Tìm trận",
            "surrender": "Đang đầu hàng",
            "confirm": "Đang đầu hàng",
            "result": "Xong trận",
            "loading": "Đang tải",
            "reconnect": "Mất kết nối game",
            "modal_wait": "Cần kiểm tra hộp thoại",
            "modal_close": "Đang đóng hộp thoại",
            "news_close": "Đang đóng bảng tin",
            "locked": "Chờ đầu hàng",
            "unknown": "Đang nhận diện",
        }
        while not should_stop(self):
            if is_paused(self):
                supervisor.reset()
                self.sleep_and_check(.2)
                continue
            self._apply_limit_request()
            scan_start = time.monotonic()
            stage, pos = self._screen()
            self._agent_stage = stage
            scan_seconds = time.monotonic() - scan_start
            if should_stop(self) or is_paused(self):
                supervisor.reset()
                continue
            self._apply_limit_request()
            # Riot's transition frames can resemble the mode picker. Never send
            # Android Back or count a result until a lobby landmark is visible.
            if stage in ("login_entry", "login_form"):
                self._auth_transition = True
                supervisor.reset()
                if stage != login_stage:
                    login_stage = stage
                    last_phase = None
                    if on_phase:
                        on_phase("Chờ đăng nhập Riot" if stage == "login_form"
                                 else "Đang mở đăng nhập Riot")
                    if stage == "login_form":
                        self.log("Lượt trực tiếp chỉ tự đọc Tri Ân. Đăng nhập trên Riot để tiếp tục.")
                if stage == "login_entry" and pos and time.monotonic() - login_click_at >= 3:
                    if self.click(*pos) is not False:
                        login_click_at = time.monotonic()
                self.sleep_and_check(.8)
                continue
            elif login_stage:
                if stage not in ("choi", "news_close", "reconnect") and not stage.startswith("pengu_"):
                    self.sleep_and_check(.8)
                    continue
                login_stage = None
                self._auth_transition = False
                if on_phase:
                    on_phase("Đang kiểm tra nhiệm vụ" if self.checking_tribute else "Đang chạy")
            if stage != "game":
                self.exit_candidate = None
            if stage in ("result", "choi", "dauthuong", "batdau", "accept"):
                self.surrender_sent = False
                self.exit_retry_at = 0.
            changed = stage != previous
            img = getattr(self, "screen_img", None)
            step = stage
            if stage == "unknown" and img is None:
                step = "capture_failed"
            elif stage == "unknown" and isinstance(img, np.ndarray) and img.size and img.mean() < 4:
                step = "black"
            elif stage == "game":
                step = "missing_xp" if 6 <= self.action < 26 and not pos else f"game_{self.action}"
                if isinstance(img, np.ndarray) and supervisor.board_unchanged(img):
                    step = "frozen"
            elif self.checking_tribute and stage in ("choi", "batdau", "dauthuong"):
                step = "tribute_" + stage
            elapsed = supervisor.observe(step, pos, scan_seconds)
            phase = phase_map.get(stage)
            if stage.startswith("pengu_"):
                phase = "Hành trình Pengu"
            if step == "capture_failed":
                phase = None
                if supervisor.frames >= 5:
                    phase = "Mất kết nối"
                    supervisor.warn("Không lấy được ảnh từ ADB. Kiểm tra giả lập và kết nối thiết bị.")
            elif step == "frozen" and elapsed >= 5:
                phase = "Chờ máy phản hồi"
                supervisor.warn("Ảnh bàn đấu chưa thay đổi sau khi chạm. Tạm ngừng gửi thao tác.")
            elif step == "black" and elapsed >= 20:
                phase = "Màn hình đen"
                supervisor.warn("Màn hình đen quá 20 giây. Đang chờ hình ảnh trở lại.")
            elif step == "missing_xp" and elapsed >= 15 and supervisor.frames >= 3:
                # The board landmark is still present. XP is optional, never
                # replay its last coordinates or tap a hidden shop control.
                self.log("Không thấy Mua XP sau 15 giây. Bỏ qua thao tác phụ và tìm Cài đặt.")
                self.action = 29
                self.exit_candidate = None
                self._save()
                self.sleep_and_check(.4)
                continue
            elif supervisor.attempts >= 3:
                phase = "Đang thử lại"
                supervisor.warn("Màn hình chưa đổi sau 3 lần thao tác. Giãn thời gian thử lại.")
            elif elapsed >= (120 if stage in ("loading", "pengu_loading") else 25) and (
                    stage in ("unknown", "loading", "pengu_wait", "pengu_loading")
                    or stage.startswith("pengu_") and not pos
                    or step.startswith("tribute_") or step == "game_29"
                    or stage == "choi" and not pos):
                phase = "Cần kiểm tra máy"
                supervisor.warn("Chưa thấy bước tiếp theo. Kiểm tra hộp thoại trên giả lập. Bot vẫn quét.")
            if on_phase and phase and (img is not None or step == "capture_failed") and last_phase != phase:
                last_phase = phase
                on_phase(phase)
            if step in ("capture_failed", "frozen"):
                self.sleep_and_check(min(5., .8 * supervisor.frames) if step == "capture_failed" else .5)
                continue
            if changed:
                self.log(names[stage])
                previous = stage
            if stage == "modal_wait" or (stage == "modal_close" and supervisor.frames < 2):
                self.sleep_and_check(.6)
                continue
            if stage.startswith("pengu_") or stage in ("news_close", "modal_close"):
                if stage == "pengu_loading":
                    self.pengu_step = stage
                elif pos and supervisor.ready():
                    if not should_stop(self) and not is_paused(self):
                        if stage == "pengu_shop":
                            if shop_taps % 2:
                                w, h = self._screen_size
                                pos = (round(.64*w), round(.72*h))
                            # A short Android tap avoids dragging on the board.
                            sent = self._send_input("tap", str(pos[0]), str(pos[1]))
                            if sent:
                                shop_taps += 1
                                self.log(f"Pengu • Đã chạm {pos}. Kiểm tra lại nút Cài đặt.")
                        else:
                            sent = self.click(*pos)
                        cooldown = 1.5 if stage == "news_close" else 2 if stage == "pengu_shop" else 4
                        supervisor.record_tap(cooldown, sent is not False)
                        if sent is False:
                            if not should_stop(self) and not is_paused(self):
                                self.log("Chạm không thành công. Đang quét lại màn hình.")
                            self.sleep_and_check(1)
                            continue
                        if stage.startswith("pengu_"):
                            self.pengu_step = stage
                self.sleep_and_check(1)
                continue
            if self.action >= 29 and stage in ("unknown", "locked") and (changed or time.monotonic() >= self.exit_log_at):
                if not changed:
                    self.log("ĐẦU HÀNG chưa sáng đỏ. Đang chờ nút mở." if stage == "locked" else
                             "Chưa nhận diện được bàn đấu hoặc nút đầu hàng. Đang quét lại.")
                self.exit_log_at = time.monotonic() + 8
            if self.checking_tribute and stage in ("batdau", "dauthuong"):
                # Do not repeatedly send Back if Android shows an exit dialog.
                attempts = back_attempts.get(stage, 0)
                if attempts < 2:
                    # A timed-out Back may still have reached Android.
                    if self._return_to_lobby(stage) is not None:
                        back_attempts[stage] = attempts + 1
                else:
                    if attempts == 2:
                        self.log("Chưa về được sảnh. Vẫn quét tự động, chưa bắt đầu trận.")
                        back_attempts[stage] += 1
                    self.sleep_and_check(2)
                continue
            if self.checking_tribute and stage == "accept":
                self.sleep_and_check(1)
                continue
            if self.checking_tribute and stage in ("choi", "unknown"):
                if stage == "choi":
                    back_attempts.clear()
                    played = self._tribute_progress()
                elif (getattr(self, "screen_img", None) is not None
                      and tribute.read_progress(self.screen_img) is not None):
                    # Also handle a restart while the mission page is already open.
                    played = self._read_tribute_page()
                else:
                    self.sleep_and_check(.8)
                    continue
                if should_stop(self):
                    return
                if self._apply_limit_request():
                    continue
                if played is None:
                    self.log("Chưa xác nhận được nhiệm vụ. Tự kiểm tra lại sau 3 giây.")
                    self.sleep_and_check(3)
                    continue
                played = min(20, max(0, played))
                remaining = 20 - played
                self.sotran = played
                self.gioi_han_tran = 20
                self.started, self.action, self.result_seen = None, 0, False
                self._save()
                if on_tribute:
                    on_tribute(self)
                self.checking_tribute = False
                if not remaining:
                    self.log("Đã đủ 20/20. Không cần chơi thêm.")
                    return
                self.log(f"Đã về sảnh. Sẽ chơi thêm {remaining} trận.")
                continue
            if stage == "unknown" and getattr(self, "screen_img", None) is not None:
                if unknown_since is None:
                    unknown_since = time.monotonic()
                elif time.monotonic() - unknown_since >= 10 and time.monotonic() - last_relaunch_at >= 20:
                    last_relaunch_at = time.monotonic()
                    if ensure_tft_running(self.port):
                        self.log("Phát hiện game bị thoát/văng. Đang mở lại Đấu Trường Chân Lý...")
                        unknown_since = None
                        self.sleep_and_check(4)
                        continue
            else:
                unknown_since = None
            if stage in ("unknown", "locked", "loading", "login_form") or (stage == "choi" and not pos):
                self.sleep_and_check(.8)
                continue
            if stage == "game":
                self.sleep_and_check(self._play_step(pos, supervisor))
                continue

            if stage == "result":
                if not self.result_seen:
                    if self._complete_match(mark_result=True):
                        return
                elif self.sotran >= self.gioi_han_tran:
                    self._finish_target_log()
                    return
            elif stage in ("choi", "dauthuong", "batdau", "accept"):
                if not self.result_seen and (self.action == 30 or self.started is not None):
                    if self._complete_match(mark_result=False):
                        return
                elif self.sotran >= self.gioi_han_tran:
                    self._finish_target_log()
                    return
                elif self.started is not None or self.result_seen or self.action or self.surrender_sent:
                    self.started, self.action, self.last_bucket, self.surrender_sent = None, 0, None, False
                    self.result_seen = False
                    self._save()
            elif stage in ("surrender", "confirm") and self.action < 29:
                self.result_seen = False
                self.action = 29
                self._save()

            exiting = stage in ("surrender", "confirm")
            cooldown = 15 if stage == "reconnect" else 1.6 if exiting else 3
            if pos and supervisor.ready() and not should_stop(self) and not is_paused(self):
                sent = self.click(*pos) is not False
                supervisor.record_tap(cooldown, sent)
                if not sent:
                    self.sleep_and_check(.5)
                    continue
                if stage == "surrender":
                    self.surrender_sent = True
                    self.exit_retry_at = time.monotonic() + 2
                    self._save()
                    self.log(f"Đã bấm ĐẦU HÀNG tại {pos}. Chờ xác nhận.")
                elif stage == "confirm":
                    self.action = 30
                    self.exit_retry_at = time.monotonic() + 8
                    self._save()
                    self.log("Đã gửi xác nhận đầu hàng. Chờ kết quả trước khi cộng trận.")
            self.sleep_and_check(.3 if exiting else .8)

@lru_cache(maxsize=64)
def _load_template(path, grayscale=False):
    if not os.path.exists(path):
        return None
    flag = cv2.IMREAD_GRAYSCALE if grayscale else cv2.IMREAD_COLOR
    return cv2.imread(path, flag)


@lru_cache(maxsize=256)
def _resized_template(path, nw, nh, grayscale=False):
    tpl = _load_template(path, grayscale=grayscale)
    if tpl is None:
        return None
    if tpl.shape[1] == nw and tpl.shape[0] == nh:
        return tpl
    interp = cv2.INTER_AREA if nw < tpl.shape[1] else cv2.INTER_LINEAR
    return cv2.resize(tpl, (nw, nh), interpolation=interp)


def _is_port_open(host, port, timeout=0.05):
    """Kiểm tra nhanh xem cổng TCP local có đang lắng nghe không."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((host, port)) == 0
    except OSError:
        return False


def connect_mumu_devices(max_tabs=30, custom_ports=None):
    """Tự động dò và kết nối ADB tới các tab MuMu Player (16384, 16416,... hoặc 7555)."""
    if custom_ports:
        ports_to_check = []
        for item in custom_ports:
            try:
                ports_to_check.append(int(str(item).strip()))
            except ValueError:
                continue
    else:
        # MuMu 12 dùng port bắt đầu từ 16384, mỗi tab tăng 32
        ports_to_check = [16384 + 32 * i for i in range(max_tabs)]

    connected = []
    for port in ports_to_check:
        if _is_port_open("127.0.0.1", port):
            target = f"127.0.0.1:{port}"
            try:
                run_adb(
                    ["connect", target],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                connected.append(target)
            except Exception:
                pass

    # Chỉ thử cổng 7555 (MuMu 6/9) nếu không tìm thấy cổng MuMu 12 nào để tránh trùng 1 tab thành 2
    if not custom_ports and not connected and _is_port_open("127.0.0.1", 7555):
        target = "127.0.0.1:7555"
        try:
            run_adb(["connect", target], capture_output=True, text=True, timeout=3)
            connected.append(target)
        except Exception:
            pass

    return connected


def _read_adb_devices():
    result = run_adb(["devices"], capture_output=True, text=True)
    devices = []
    for line in result.stdout.strip().split('\n')[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == 'device':
            devices.append(parts[0])
    return devices


def read_boot_id(device, timeout=2):
    try:
        result = run_adb(
            ["-s", device, "shell", "cat", "/proc/sys/kernel/random/boot_id"],
            capture_output=True, text=True, timeout=timeout,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


LAST_BOOT_IDS = {}


def get_active_devices(auto_connect_mumu=True, custom_ports=None, max_tabs=30):
    if custom_ports:
        connect_mumu_devices(max_tabs=max_tabs, custom_ports=custom_ports)
    elif auto_connect_mumu:
        connect_mumu_devices(max_tabs=max_tabs)

    devices = _read_adb_devices()
    # Nếu MuMu 12 đã kết nối qua 127.0.0.1:16384+ thì loại bỏ bản trùng emulator-5554+ của chính tab đó
    duplicates = set()
    for i in range(max_tabs):
        mumu_port = f"127.0.0.1:{16384 + 32 * i}"
        emu_id = f"emulator-{5554 + 2 * i}"
        if mumu_port in devices and emu_id in devices:
            duplicates.add(emu_id)

    # Một máy MuMu có thể xuất hiện qua nhiều cổng ADB. Chỉ tạo một bộ đếm cho mỗi máy.
    active = []
    seen = set()
    boot_ids = {}
    for device in devices:
        boot_id = read_boot_id(device, timeout=2)
        if boot_id:
            if boot_id in seen:
                continue
            seen.add(boot_id)
            boot_ids[device] = boot_id
        elif device in duplicates:
            continue
        active.append(device)
    LAST_BOOT_IDS.clear()
    LAST_BOOT_IDS.update(boot_ids)
    return active

def worker(device, index, account_queue=None):
    bot = AutoBot(device, index, config={"auto_tribute": True, "screen_agent": True})
    bot.chay_tu_choi()

if __name__ == "__main__":
    # Bỏ qua đăng nhập, chạy thẳng từ bước quét CHƠI trên tất cả các tab đang bật
    devices = get_active_devices()
    if not devices:
        print("[-] Không tìm thấy thiết bị / giả lập nào đang bật ADB.")
    else:
        print(f"[*] Tìm thấy {len(devices)} thiết bị: {devices}")
        threads = []

        for index, device in enumerate(devices):
            t = threading.Thread(target=worker, args=(device, index + 1))
            t.start()
            threads.append(t)

        for t in threads:
            t.join()

        print("[*] Đã hoàn thành gửi lệnh trên tất cả các tab.")
