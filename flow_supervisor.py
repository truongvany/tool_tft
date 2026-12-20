"""Per-device feedback for gameplay. No ADB, screenshots or account data here."""
from collections import defaultdict, deque
from statistics import median
import time

import numpy as np


class FlowSupervisor:
    """Learn transition latency and limit repeated input on an unchanged screen."""

    def __init__(self, log):
        self.log = log
        self.samples = defaultdict(lambda: deque(maxlen=32))
        self.next_tap = {}
        self.board = None
        self.reset()

    def remember_board(self, image):
        self.board = image[::6, ::6].copy()

    def board_unchanged(self, image):
        if self.board is None:
            return False
        if np.array_equal(self.board, image[::6, ::6]):
            return True
        self.board = None
        return False

    def reset(self):
        self.step = None
        self.pending = None
        self.attempts = 0
        self.warning = None
        self.position = None
        self.frames = 0

    def observe(self, step, pos, scan_seconds):
        now = time.monotonic()
        if step != self.step:
            if self.pending and self.attempts == 1 and step not in (
                    "unknown", "capture_failed", "black", "modal_wait"):
                sent_at, scan = self.pending
                elapsed = now - sent_at
                if 0 < elapsed <= 15:
                    self.samples[self.step].append((scan, elapsed))
            if self.warning:
                self.log("Đã thấy thay đổi trên màn hình. Đang kiểm tra lại luồng.")
            self.reset()
            self.step = step
            self.since = now
        self.scan = scan_seconds
        self.frames = self.frames + 1 if pos == self.position else 1
        self.position = pos
        return now - self.since

    def predicted_delay(self, minimum):
        # Local k-nearest-neighbour regression on scan duration. Use a robust
        # median so one slow transition cannot hold up subsequent matches.
        samples = self.samples[self.step]
        if len(samples) < 3:
            return minimum
        nearest = sorted(samples, key=lambda pair: abs(pair[0] - self.scan))[:5]
        estimate = median(duration for _, duration in nearest)
        return max(minimum, min(10., 1.4 * estimate))

    def ready(self):
        return time.monotonic() >= self.next_tap.get(self.step, 0.)

    def record_tap(self, minimum, sent):
        now = time.monotonic()
        self.attempts += 1
        self.pending = (now, self.scan) if sent else None
        delay = self.predicted_delay(minimum) if sent else 1.
        delay = min(30., delay * 2 ** min(5, self.attempts - 1))
        self.next_tap[self.step] = now + delay
        if self.attempts == 2:
            self.log(f"Chưa chuyển màn hình. Quét lại và chờ ít nhất {delay:.1f} giây trước lần thử tiếp.")

    def warn(self, message):
        if self.warning != message:
            self.warning = message
            self.log(message)
