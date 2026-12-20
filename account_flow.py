"""Recognise game screens for account handoff. Authentication stays in Riot."""
import threading
import uuid

import numpy as np
import tool
import tribute
from screen_markers import account_screen, loading_screen, menu_target, reconnect_target, lobby_overlay


def logout_target(bot, actions):
    """Leave the results once, then only open settings and sign out."""
    if "logout" in actions or loading_screen(bot.screen_img):
        return None, None
    action, pos = menu_target(bot.screen_img)
    if action in ("logout", "menu_unknown"):
        return action, pos
    if "settings" in actions:
        return None, None
    if "replay" not in actions:
        replay = bot.tim_vi_tri_anh("choilai.png", .70, re_capture=False)
        if replay:
            return "replay", replay[0]
    # The start button identifies the room. Never tap it during handoff.
    if action == "settings" and any(
            bot.tim_vi_tri_anh(t, .74, re_capture=False) for t in ("batdau.png", "choi.png", "dauthuong.png")):
        return action, pos
    return None, None


def _adb_escape_text(text):
    """Escape text for `adb shell input text` on Android sh."""
    special = set(r'\"\'`$()<>|;&*?[]{}~!#')
    out = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in special:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _adb_input_text(bot, text):
    tool.run_adb(["-s", bot.port, "shell", "input", "text", _adb_escape_text(text)],
                 capture_output=True, timeout=10)


def _scale_pt(bot, x_960, y_540):
    h, w = bot.screen_img.shape[:2]
    return round(x_960 * w / 960), round(y_540 * h / 540)


def _clear_riot_box(bot, x_960, y_540, count=36):
    x, y = _scale_pt(bot, x_960, y_540)
    bot.click(x, y)
    bot.sleep_and_check(.25)
    tool.run_adb(["-s", bot.port, "shell", "input", "keyevent", "123", *(["67"] * count)],
                 capture_output=True, timeout=10)
    bot.sleep_and_check(.2)


def _clear_riot_form(bot):
    _clear_riot_box(bot, 262, 218)
    _clear_riot_box(bot, 680, 218)


def _login_error_visible(img):
    """Detect Riot/VNG invalid-credentials banner above the username/password inputs."""
    if img is None or img.size == 0:
        return False
    h, w = img.shape[:2]
    roi = img[int(h * 0.28):int(h * 0.43), int(w * 0.05):int(w * 0.85)]
    b = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    r = roi[:, :, 2].astype(np.int16)
    purple = (r > 130) & (b > 130) & ((r - g) > 25) & ((b - g) > 25)
    return float(purple.mean()) > 0.004


def _submit_is_red(img):
    """Return True only when the Riot/VNG submit arrow button is enabled (solid red)."""
    if img is None or img.size == 0:
        return False
    h, w = img.shape[:2]
    roi = img[int(h * 0.74):int(h * 0.94), int(w * 0.86):int(w * 0.97)]
    b = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    r = roi[:, :, 2].astype(np.int16)
    red = (r > 160) & ((r - g) > 80) & ((r - b) > 80)
    return float(red.mean()) > 0.20


def _enter_riot_field(bot, x_960, y_540, text):
    x, y = _scale_pt(bot, x_960, y_540)
    bot.click(x, y)
    bot.sleep_and_check(.6)
    tool.run_adb(["-s", bot.port, "shell", "input", "keyevent", "123", *(["67"] * 36)],
                 capture_output=True, timeout=10)
    bot.sleep_and_check(.35)
    for i in range(0, len(text), 8):
        _adb_input_text(bot, text[i:i + 8])
        if i + 8 < len(text):
            bot.sleep_and_check(.06)
    bot.sleep_and_check(.7)


def _fill_riot_form(bot, username, password):
    # Measured on 960x540 Riot/VNG sign-in form:
    # Username box: x=56..469, y=183..254 -> (262, 218)
    # Password box: x=492..905, y=183..254 (avoid eye icon on right) -> (680, 218)
    # Red arrow submit button: x=827..949, y=394..525 -> (888, 458)
    sx, sy = _scale_pt(bot, 888, 458)
    bot.sleep_and_check(.5)
    for attempt in range(3):
        if tool.should_stop(bot) or tool.is_paused(bot):
            return False
        _enter_riot_field(bot, 262, 218, username)
        if tool.should_stop(bot) or tool.is_paused(bot):
            return False
        _enter_riot_field(bot, 680, 218, password)
        bot.sleep_and_check(.5)
        for _ in range(2):
            if bot.chup() and _submit_is_red(bot.screen_img):
                bot.click(sx, sy)
                return True
            bot.sleep_and_check(.5)
        if attempt < 2:
            bot.log("Nút đăng nhập chưa đỏ (có thể thiếu ô do giật lag). Đang nhập lại...")
    return False


class Handoff:
    def __init__(self, bot, emit):
        self.bot = bot
        self.emit = emit

    def phase(self, status, gate=None):
        self.emit(dict(kind="phase", device=self.bot.port, status=status,
                       gate=uuid.uuid4().hex if gate else None, wake=gate))

    def login(self, credentials=None):
        bot = self.bot
        wake = threading.Event()
        self.phase("Chờ đăng nhập", wake)
        manual = bot.config.get("confirm_account", False)
        if credentials:
            bot.log(f"Chuẩn bị đăng nhập tự động tài khoản {credentials[0]}.")
        elif manual:
            bot.log("Kiểm tra tên trong game rồi bấm Đúng tài khoản trên ô máy này.")
        else:
            bot.log("Đăng nhập đúng tài khoản trên MuMu. Nếu đã ở trong game, xác nhận trên ô máy này.")
        opened = saw_form = filled = False
        ready_frames = error_frames = 0
        while not tool.should_stop(bot):
            if tool.is_paused(bot):
                bot.sleep_and_check(.2)
                continue
            if bot.chup():
                screen, pos = account_screen(bot.screen_img)
                if tool.should_stop(bot) or tool.is_paused(bot):
                    continue
                if wake.is_set():
                    if not screen:
                        return True
                    wake = threading.Event()
                    self.phase("Chờ đăng nhập", wake)
                    bot.log("Vẫn ở màn hình đăng nhập. Hãy đăng nhập Riot trước khi xác nhận.")
                if screen == "entry" and not opened and not tool.is_paused(bot) and not tool.should_stop(bot):
                    if bot.click(*pos) is False:
                        bot.sleep_and_check(.5)
                        continue
                    opened = True
                    bot.log("Đã mở Đăng nhập." if credentials else "Đã mở Đăng nhập. Bạn nhập thông tin trực tiếp trong Riot.")
                if screen == "form" and (not saw_form or (credentials and not filled)):
                    saw_form = True
                    if credentials and not filled:
                        if _fill_riot_form(bot, credentials[0], credentials[1]):
                            filled = True
                            bot.log("Đã điền đủ tài khoản, mật khẩu và bấm nút đăng nhập đỏ. Đang chờ Riot...")
                        else:
                            bot.log("Chưa gửi được đăng nhập vì nút chưa đỏ. Sẽ thử lại...")
                    else:
                        bot.log("Đang chờ bạn hoàn tất đăng nhập Riot.")
                if credentials and (filled or saw_form) and _login_error_visible(bot.screen_img):
                    error_frames += 1
                    if error_frames >= 2 and not tool.is_paused(bot):
                        _clear_riot_form(bot)
                        bot.log(f"Lỗi đăng nhập tài khoản {credentials[0]} (sai thông tin). Đã chuyển sang tab Lỗi và đổi tài khoản.")
                        return "invalid"
                else:
                    error_frames = 0
                ready = not manual and not screen and not loading_screen(bot.screen_img) and (
                    reconnect_target(bot.screen_img) or lobby_overlay(bot.screen_img)[0]
                    or tribute.icon_position(bot.screen_img)
                    or any(bot.tim_vi_tri_anh(t, .78, re_capture=False) for t in ("choi.png", "batdau.png"))
                    or (hasattr(bot, "tim_anh_xam_da_ty_le") and bot.tim_anh_xam_da_ty_le("muaxp.png", .65)[0] is not None))
                ready_frames = ready_frames + 1 if ready else 0
                if ready_frames >= 2 and not tool.is_paused(bot):
                    bot.log("Đã nhận diện TFT sau đăng nhập.")
                    return not tool.should_stop(bot)
            else:
                ready_frames = 0
            bot.sleep_and_check(1.3)
        return False

    def logout(self, resume=False, *, standalone=False):
        bot = self.bot
        self.phase("Đang đăng xuất")
        actions = set()
        # On restart the visible account could have changed. Never sign it out blindly.
        for _ in range(0 if resume else 9):
            if tool.should_stop(bot):
                return False
            if tool.is_paused(bot):
                bot.sleep_and_check(.2)
                continue
            if bot.chup():
                if account_screen(bot.screen_img)[0]:
                    return True
                action, pos = logout_target(bot, actions)
                if pos and action not in actions and not tool.should_stop(bot) and not tool.is_paused(bot):
                    if bot.click(*pos) is False:
                        bot.sleep_and_check(.5)
                        continue
                    actions.add(action)
                    bot.log({"replay": "CHƠI LẠI để về phòng chờ", "settings": "Mở Cài đặt",
                             "logout": "Đăng xuất"}[action])
            bot.sleep_and_check(1.2)
        if standalone:
            if "logout" in actions:
                bot.log("Đã bấm Đăng xuất. Đang chờ Riot tải màn hình đăng nhập.")
                for _ in range(20):
                    if tool.should_stop(bot):
                        return False
                    bot.sleep_and_check(1)
                    if not tool.should_stop(bot) and not tool.is_paused(bot) and bot.chup():
                        if account_screen(bot.screen_img)[0]:
                            return True
                bot.log("Chưa xác nhận được đăng xuất. Kiểm tra màn hình trên giả lập.")
            else:
                bot.log("Chưa thấy màn hình đăng nhập. Hãy về sảnh và thử Đăng xuất lại.")
            return False
        wake = threading.Event()
        self.phase("Chờ đăng xuất", wake)
        bot.log("Hãy đăng xuất trên giả lập. Tool sẽ chờ màn hình đăng nhập hoặc xác nhận của bạn.")
        while not tool.should_stop(bot):
            if not tool.is_paused(bot) and (wake.is_set() or (bot.chup() and account_screen(bot.screen_img)[0])):
                return True
            bot.sleep_and_check(1.5)
        return False
