"""Recognise game screens for account handoff. Authentication stays in Riot."""
import threading
import uuid

import tool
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


def _fill_riot_form(bot, username, password):
    # Measured on 960x540 Riot/VNG sign-in form:
    # Username box: x=56..469, y=183..254 -> (262, 218)
    # Password box: x=492..905, y=183..254 (avoid eye icon on right) -> (680, 218)
    # Red arrow submit button: x=827..949, y=394..525 -> (888, 458)
    ux, uy = _scale_pt(bot, 262, 218)
    px, py = _scale_pt(bot, 680, 218)
    sx, sy = _scale_pt(bot, 888, 458)
    bot.click(ux, uy)
    bot.sleep_and_check(.4)
    _adb_input_text(bot, username)
    bot.sleep_and_check(.4)
    bot.click(px, py)
    bot.sleep_and_check(.4)
    _adb_input_text(bot, password)
    bot.sleep_and_check(.6)
    bot.click(sx, sy)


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
        ready_frames = 0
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
                if screen == "form" and not saw_form:
                    saw_form = True
                    if credentials and not filled:
                        filled = True
                        _fill_riot_form(bot, credentials[0], credentials[1])
                        bot.log("Đã điền tài khoản và mật khẩu. Đang chờ đăng nhập Riot...")
                    else:
                        bot.log("Đang chờ bạn hoàn tất đăng nhập Riot.")
                ready = not manual and saw_form and not screen and not loading_screen(bot.screen_img) and (
                    reconnect_target(bot.screen_img) or lobby_overlay(bot.screen_img)[0] or any(
                        bot.tim_vi_tri_anh(t, .78, re_capture=False) for t in ("choi.png", "batdau.png")))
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
