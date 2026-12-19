"""Run history, imported account records and legacy display-name queues."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
import uuid
from collections import deque
from contextlib import closing
from pathlib import Path


def scan_accounts(path):
    """Import labels only. Ignore everything after the first space or tab."""
    lines = []
    readonly = False
    try:
        source = path.open("rb")
    except FileNotFoundError:
        return {"text": "", "count": 0, "readonly": False}
    with source:
        for line_no, raw in enumerate(source, 1):
            row = raw.removeprefix(b"\xef\xbb\xbf").strip(b" \r\n")
            # Keep normal comment lines editable, even when they contain spaces.
            sep = re.search(rb"\t" if row.startswith(b"#") else rb"[ \t]", row)
            first = row[:sep.start()] if sep else row
            try:
                label = first.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError(f"acc.txt dòng {line_no} cần được lưu dạng UTF-8.") from None
            if sep:
                readonly = True
                if not label.strip():
                    raise ValueError(f"acc.txt dòng {line_no} thiếu tên ở cột đầu.")
            lines.append(label)
    text = "\n".join(lines)
    names = parse_names(text)
    return {"text": "\n".join(names) if readonly else text,
            "count": len(names), "readonly": readonly}


def parse_names(text):
    names, seen = [], {}
    for line_no, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        name = unicodedata.normalize("NFC", raw.strip())
        if not name or name.startswith("#"):
            continue
        if (len(name) > 64 or not name.isprintable() or
                any(c.isspace() or c in "|:;," for c in name)):
            raise ValueError(f"acc.txt dòng {line_no}: chỉ nhập một tên viết liền, không nhập mật khẩu.")
        key = name.casefold()
        if key in seen:
            raise ValueError(f"acc.txt có tên trùng ở dòng {seen[key]} và {line_no}.")
        seen[key] = line_no
        names.append(name)
    return names


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan(names, limit):
    # The confirmation dialog is bound to this exact list in this order.
    signature = digest(json.dumps([limit, [n.casefold() for n in names]]))
    return {"count": len(names), "signature": signature}


def roster_id(names):
    # Sharing a queue depends on the ordered names, never on a machine's match limit.
    return plan(names, None)["signature"]


def account_label(value):
    value = unicodedata.normalize("NFC", value.strip())
    if not value or value.startswith("#") or parse_names(value) != [value]:
        raise ValueError("Nhập một tên tài khoản viết liền, không kèm mật khẩu.")
    return value


def history_db():
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TFTAutoBot"
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "runs.sqlite3")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("""CREATE TABLE IF NOT EXISTS runs (
        task TEXT PRIMARY KEY, name TEXT, device TEXT, target INTEGER,
        games INTEGER, updated INTEGER, status TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS excel_accounts (
        task TEXT PRIMARY KEY REFERENCES runs(task) ON DELETE CASCADE,
        name_key TEXT UNIQUE NOT NULL, secret TEXT)""")
    return db


def start_run(name, device):
    with closing(history_db()) as db, db:
        row = db.execute("""SELECT task,target FROM runs WHERE name=? AND device=?
            AND status!='done' AND task NOT IN (SELECT task FROM excel_accounts)
            ORDER BY updated DESC, rowid DESC LIMIT 1""", (name, device)).fetchone()
        key = row[0] if row else uuid.uuid4().hex
        db.execute("""INSERT INTO runs VALUES (?,?,?,?,0,?, 'Đang chạy')
            ON CONFLICT(task) DO UPDATE SET status='Đang chạy', updated=excluded.updated""",
            (key, name, device, 0, int(time.time())))
        return key, row[1] if row else 0


def start_generated_runs(numbers, limits):
    """Allocate a fresh name and progress key per device in one transaction."""
    runs = {}
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for device, number in numbers.items():
            while True:
                key = uuid.uuid4().hex
                name = f"May{number:02d}-{key[:10]}"
                if not db.execute("SELECT 1 FROM runs WHERE name=? COLLATE NOCASE LIMIT 1",
                                  (name,)).fetchone():
                    break
            db.execute("""INSERT INTO runs (task,name,device,target,games,updated,status)
                          VALUES (?,?,?,?,0,?, 'Đang chạy')""",
                       (key, name, device, limits.get(device, 0), int(time.time())))
            runs[device] = (key, name)
    return runs


def import_accounts(accounts):
    """Keep the existing row, credentials and progress when a file is imported twice."""
    added = duplicates = 0
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        seen = {row[0] for row in db.execute("SELECT name_key FROM excel_accounts")}
        now = int(time.time())
        for name, password in accounts:
            normalized = unicodedata.normalize("NFC", name).casefold()
            if normalized in seen:
                duplicates += 1
                continue
            task = uuid.uuid4().hex
            db.execute("INSERT INTO runs VALUES (?,?, '',0,0,?, 'Chưa chạy')", (task, name, now))
            db.execute("INSERT INTO excel_accounts VALUES (?,?,?)", (task, normalized, password))
            seen.add(normalized)
            added += 1
    return added, duplicates


def start_imported_run(task, device, active, manual=None):
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT name, status, games, target FROM runs
                            JOIN excel_accounts USING(task) WHERE task=?""", (task,)).fetchone()
        if not row or task in active or row[1] == "done":
            raise ValueError("Tài khoản không còn sẵn sàng. Hãy xem lại bảng.")
        name, _, games, target = row
        if manual is not None and manual <= games:
            raise ValueError(f"Tổng số trận phải lớn hơn {games} trận đã chơi.")
        target = manual or target
        db.execute("UPDATE runs SET device=?,status='Đang chạy',updated=?,target=? WHERE task=?",
                   (device, int(time.time()), target, task))
        return name, games, target


def account_password(key):
    with closing(history_db()) as db:
        row = db.execute("SELECT secret FROM excel_accounts WHERE task=?", (key,)).fetchone()
        if not row:
            raise ValueError("Tài khoản không còn trong danh sách.")
        return row[0]


def claim_next_excel_account(device, active):
    """Atomically claim the next unfinished Excel account not active on another device."""
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("""SELECT r.task, r.name, r.games, r.target, a.secret
                             FROM runs r JOIN excel_accounts a USING(task)
                             WHERE r.status!='done' AND r.status NOT LIKE 'Lỗi%'
                             ORDER BY CASE WHEN r.status='Chưa chạy' THEN 0 ELSE 1 END, r.rowid ASC""").fetchall()
        for task, name, games, target, secret in rows:
            if task in active:
                continue
            db.execute("UPDATE runs SET device=?, status='Đang chạy', updated=? WHERE task=?",
                       (device, int(time.time()), task))
            return task, name, games, target, secret
    return None


def reopen_run(key, active):
    """Reopen a completed Excel account so it can be selected or auto-claimed again."""
    if not isinstance(key, str) or not key:
        raise ValueError("Tài khoản không hợp lệ.")
    if key in active:
        raise ValueError("Hãy dừng máy trước khi mở lại tài khoản đang chạy.")
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT r.status, r.games, r.target, a.task IS NOT NULL
                            FROM runs r LEFT JOIN excel_accounts a ON a.task=r.task
                            WHERE r.task=?""", (key,)).fetchone()
        if not row or not row[3]:
            raise ValueError("Không tìm thấy tài khoản Excel.")
        status, games, target, _ = row
        if status != "done":
            raise ValueError("Tài khoản này chưa ở trạng thái hoàn tất.")
        next_status = "Đã dừng" if games > 0 else "Chưa chạy"
        next_target = 0 if (target and games >= target) else target
        db.execute("UPDATE runs SET status=?, target=?, device='', updated=? WHERE task=?",
                   (next_status, next_target, int(time.time()), key))
        return next_status


def update_run(key, games, status, target=None):
    with closing(history_db()) as db, db:
        db.execute("UPDATE runs SET status=?, games=?, updated=?, target=COALESCE(?,target) WHERE task=?",
                   (status, games, int(time.time()), target, key))


def history(active):
    with closing(history_db()) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute("""
            SELECT r.rowid AS id, r.*, a.task IS NOT NULL AS imported,
                   a.secret IS NOT NULL AS hasSecret
            FROM runs r LEFT JOIN excel_accounts a ON a.task=r.task
            ORDER BY r.updated DESC, CASE WHEN r.status='Chưa chạy' THEN r.rowid ELSE -r.rowid END""")]
    for row in rows:
        row["key"] = row.pop("task")
        row["active"] = row["key"] in active
        if not row["active"] and row["status"] in ("Đang chạy", "Đang đăng xuất"):
            row["status"] = "Đã dừng"
    return rows


def delete_runs(keys, active, *, all_rows=False):
    if not keys or not all(isinstance(k, str) for k in keys):
        raise ValueError("Chưa chọn tài khoản.")
    selected = set(keys)
    if selected.intersection(active):
        raise ValueError("Hãy dừng máy trước khi xóa tài khoản đang chạy.")
    with closing(history_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = {r[0] for r in db.execute("SELECT task FROM runs")}
        if not selected <= existing or (all_rows and existing != selected):
            raise ValueError("Danh sách đã thay đổi. Hãy xem lại trước khi xóa.")
        db.executemany("DELETE FROM runs WHERE task=?", ((key,) for key in selected))
    # State files contain only the numeric steps for a particular run.
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TFTAutoBot" / "accounts"
    for key in selected:
        if re.fullmatch(r"[0-9a-f]{32}", key):
            try:
                (root / (key + ".json")).unlink(missing_ok=True)
            except OSError:
                pass
    return len(selected)


class Roster:
    """One claim per device. Retain unfinished assignments when restarting."""
    def __init__(self, names, limit, devices, root=None, *, selected=None):
        self.lock = threading.Lock()
        self.names = names
        self.devices = devices
        if root is None:
            root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TFTAutoBot" / "lists"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / (roster_id(names) + ".json")
        # Import the previous per-limit file once, keeping the old file intact.
        source = self.path if self.path.exists() else root / (plan(names, limit)["signature"] + ".json")
        self.data = {"cycle": uuid.uuid4().hex, "done": [], "owners": {}, "logout": []}
        if source.exists():
            saved = json.loads(source.read_text(encoding="utf8"))
            if len(saved["done"]) < len(names):
                self.data = saved
        self.owners = self.data["owners"]
        # Keep the same devices on resume. Don't sign out an unrelated device.
        missing = set(self.owners) - set(devices)
        if missing and selected is None:
            raise ValueError("Cần kết nối lại máy đang giữ lượt: " + ", ".join(sorted(missing)))
        claimed = set(self.owners.values()) | set(self.data["done"])
        self.pending = deque(i for i in range(len(names)) if i not in claimed)
        self.claim(devices if selected is None else selected)

    def claim(self, devices):
        """Join an existing run without taking an idle machine's saved turn."""
        with self.lock:
            for device in devices:
                if device not in self.owners and self.pending:
                    self.owners[device] = self.pending.popleft()
            self._save()
            return [d for d in devices if d in self.owners]

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf8")
        tmp.replace(self.path)

    def current(self, device):
        with self.lock:
            if device not in self.owners:
                return None
            i = self.owners[device]
            return dict(name=self.names[i],
                        number=i+1, total=len(self.names),
                        completed=len(self.data["done"]), logout=i in self.data["logout"],
                        progress=digest(f"{self.data['cycle']}:{i}"))

    def played(self, device):
        with self.lock:
            i = self.owners[device]
            if i not in self.data["logout"]:
                self.data["logout"].append(i)
                self._save()

    def finish(self, device, *, claim_next=True):
        with self.lock:
            i = self.owners[device]
            if i not in self.data["logout"]:
                raise RuntimeError("Tài khoản chưa đủ số trận.")
            self.data["logout"].remove(i)
            self.data["done"].append(i)
            del self.owners[device]
            if claim_next and self.pending:
                self.owners[device] = self.pending.popleft()
            self._save()
            return len(self.data["done"])
