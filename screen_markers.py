"""Read-only detection of public TFT controls on a 960 x 540 reference grid."""
from pathlib import Path

import cv2
import numpy as np


HERE = Path(__file__).resolve().parent
with np.load(HERE / "account_markers.npz", allow_pickle=False) as _file:
    MARKERS = dict(_file)
with np.load(HERE / "pengu_markers.npz", allow_pickle=False) as _file:
    PENGU = dict(_file)


def lobby_overlay(frame, previous=None, *, journey_done=False):
    """Check modal controls before the CHƠI button visible behind them."""
    h, w = frame.shape[:2]
    if not 1.6 < w/h < 1.9:
        return None, None
    gray = cv2.cvtColor(cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA),
                        cv2.COLOR_BGR2GRAY)

    def find(key, box, threshold=.80, scales=(1, .96, 1.04)):
        x, y, right, bottom = box
        for scale in scales:
            tile = PENGU[key]
            if scale != 1:
                tile = cv2.resize(tile, None, fx=scale, fy=scale)
            scores = cv2.matchTemplate(gray[y:bottom, x:right], tile, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (dx, dy) = cv2.minMaxLoc(scores)
            if peak >= threshold:
                return (round((x+dx+tile.shape[1]//2)*w/960),
                        round((y+dy+tile.shape[0]//2)*h/540))

    close = find("news_close", (810,20,945,125), .84)
    if close and find("news_details", (65,425,365,535), .76):
        return "news_close", close
    if find("confirm_title", (305,155,660,250), .74):
        tick = find("confirm_tick", (493,274,630,380))
        return ("pengu_skip_ok", tick) if tick else ("pengu_wait", None)
    modal_close = find("news_close", (320,315,475,435), .80)
    if modal_close and find("confirm_tick", (480,315,645,435), .85):
        return "news_close", modal_close
    if find("skip_title", (390,78,860,182), .75):
        return "pengu_skip", find("skip", (415,330,635,456))
    if find("journey", (25,0,315,90), .76):
        return "pengu_map", find("skip_icon", (854,32,960,134))
    # The lobby shortcut and the map both show CHƠI. Only the shortcut
    # has a book immediately to the left of the label in the second row.
    if not journey_done and previous != "pengu_skip_ok":
        label = find("journey_label", (55,82,285,183), .78)
        if label and find("journey_book", (30,86,114,179), .78):
            return "pengu_open", label
    if find("win", (305,75,662,204), .77) and find("points", (285,300,665,418), .74):
        return "pengu_continue", find("resume", (363,412,605,538))
    if find("choncc", (472,277,635,369)) and find("card", (458,122,655,298)):
        return "pengu_loading", None
    # The open shop hides Choncc and the gear. Odds alone also occur in real games.
    if find("shop_hint", (340,177,663,330), .75) and (
            find("shop_guide", (265,180,445,333), .78)
            or find("shop_odds", (640,175,858,289), .78)):
        return "pengu_shop", (round(.50*w), round(.70*h))
    # The inset settings panel is about 78% of the full-panel reference.
    # Its dimmed background still matches the gear and the Choncc board.
    scales = (1, .78, .76, .80, .74, .82, .86, .90, .94, .96, 1.04, 1.09, 1.14, 1.20, 1.27)
    jump = find("jump", (156,343,460,531), .82, scales)
    if jump or previous in ("pengu_settings", "pengu_jump"):
        if find("audio", (8,52,390,216), .72, scales):
            return ("pengu_jump", jump) if jump else ("pengu_wait", None)
    if previous == "pengu_shop":
        gear = find("gear", (753,0,877,86))
        if gear:
            return "pengu_settings", gear
        # No tutorial landmark remains. Let the caller check reconnect and
        # the lobby before falling back to pengu_wait.
        return None, None
    if (previous in ("pengu_loading", "pengu_clear") or find("opponent", (823,68,960,201), .76)) and (
            find("fight", (826,303,960,460), .75) or find("tip", (505,425,836,540), .74)):
        gear = find("gear", (753,0,877,86))
        if previous not in ("pengu_clear", "pengu_settings") or not gear:
            return "pengu_clear", (round(.47*w), round(.57*h))
        return "pengu_settings", gear
    return None, None


def lobby_dialog(frame):
    """Look for a centred panel above a known lobby, never a lone X."""
    h, w = frame.shape[:2]
    if abs(w/h - 16/9) > .045:
        return None, None
    gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (960, 540),
                      interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(gray, 45, 120)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, width, height = cv2.boundingRect(contour)
        if not (320 <= width <= 890 and 150 <= height <= 490
                and abs(x + width/2 - 480) < 55 and abs(y + height/2 - 270) < 55
                and cv2.contourArea(contour) >= .92 * width * height):
            continue
        # Only the familiar close glyph in the upper right is actionable.
        # A panel without it blocks taps on the dimmed lobby underneath.
        right = x + width
        left, top = right - 80, max(0, y - 12)
        corner = gray[top:y+80, left:right+12]
        for scale in (1., .9, 1.1):
            tile = cv2.resize(PENGU["news_close"], None, fx=scale, fy=scale)
            scores = cv2.matchTemplate(corner, tile, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (dx, dy) = cv2.minMaxLoc(scores)
            if peak >= .91:
                cx, cy = left + dx + tile.shape[1]//2, top + dy + tile.shape[0]//2
                return "modal_close", (round(cx*w/960), round(cy*h/540))
        return "modal_wait", None
    return None, None


def loading_screen(frame):
    """The blue rails of the TFT progress bar are visible at all percentages."""
    h, w = frame.shape[:2]
    if abs(w/h - 16/9) > .045:
        return False
    grid = frame if (w, h) == (960, 540) else cv2.resize(frame, (960, 540))
    strip = grid[500:522, 220:645:5].astype(np.int16)
    blue = np.mean(np.all(np.abs(strip - [164, 118, 49]) < 34, axis=2), axis=1) > .88
    dark = np.mean(np.all(np.abs(strip - [41, 28, 22]) < 22, axis=2), axis=1) > .88
    return bool(np.any(blue[:-9] & dark[1:-8] & dark[7:-2] & blue[9:]))


def account_screen(frame):
    """Only compare the public title and sign-in button, never the input fields."""
    h, w = frame.shape[:2]
    if h >= w:
        return None, None
    gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (960, 540))

    def match(key, region, threshold):
        left, top, right, bottom = region
        source = gray[top:bottom, left:right]
        for scale in (1, 1.015, .98, 1.04, .95):
            tpl = cv2.resize(MARKERS[key], None, fx=scale, fy=scale)
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(source, tpl, cv2.TM_CCOEFF_NORMED))
            if score >= threshold:
                return (round((left+x+tpl.shape[1]/2)*w/960), round((top+y+tpl.shape[0]/2)*h/540))
        return None

    if match("heading", (0, 65, 366, 181), .76) and match("brand", (0, 0, 280, 108), .75):
        return "form", None
    button = match("entry", (210, 296, 749, 443), .84)
    return ("entry", button) if button else (None, None)


def menu_target(frame):
    """Map the 960×540 reference to the current frame. Only the first row is eligible."""
    h, w = frame.shape[:2]
    if abs(w/h - 16/9) > .045:
        return None, None
    gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (960, 540))

    def locate(key, x, y, right, bottom, threshold):
        template = MARKERS[key]
        scores = cv2.matchTemplate(gray[y:bottom, x:right], template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        if score >= threshold:
            return (round((x + dx + template.shape[1]/2)*w/960),
                    round((y + dy + template.shape[0]/2)*h/540))

    if locate("settings_title", 65, 40, 228, 113, .82):
        if locate("general", 69, 111, 229, 177, .78):
            pos = locate("logout", 245, 168, 489, 225, .80)
            if pos:
                return "logout", pos
        return "menu_unknown", None
    gear = locate("lobby_gear", 830, 3, 912, 61, .78)
    return ("settings", gear) if gear else (None, None)


def reconnect_target(frame):
    """Require the disconnect heading as well as the button before rejoining."""
    h, w = frame.shape[:2]
    if abs(w/h - 16/9) > .045:
        return None
    gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (960, 540))
    title = cv2.matchTemplate(gray[128:189, 350:610], MARKERS["disconnected"], cv2.TM_CCOEFF_NORMED)
    if cv2.minMaxLoc(title)[1] < .84:
        return None
    button = MARKERS["reconnect"]
    score = cv2.matchTemplate(gray[235:305, 370:590], button, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x, y) = cv2.minMaxLoc(score)
    if peak >= .88:
        return (round((370 + x + button.shape[1]/2)*w/960),
                round((235 + y + button.shape[0]/2)*h/540))
    return None
