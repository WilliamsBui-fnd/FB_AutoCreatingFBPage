"""Lớp tương thích hệ điều hành (macOS ⇄ Windows) cho AutoCampSet.

Trên macOS giữ đúng cách cũ (ps, SIGTERM, fcntl, osascript, pbpaste, memory_pressure).
Trên Windows thay bằng: psutil (liệt kê tiến trình), CDP `Browser.close` / taskkill (đóng Chrome êm),
msvcrt (khoá file), Win32 API qua ctypes (đưa cửa sổ lên trước, đọc clipboard), psutil (RAM trống).
"""

from __future__ import annotations

import base64
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import time
import unicodedata
import urllib.request
from contextlib import contextmanager
from pathlib import Path

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def resolve_dir(path) -> Path:
    """Trả về thư mục thật trên đĩa dù chuỗi đường dẫn lệch chuẩn hoá Unicode (NFC ⇄ NFD) hoặc khác hoa/thường.
    Thư mục tạo trên macOS thường có tên dạng NFD (ký tự tổ hợp: 'a'+dấu), còn chuỗi trong code/settings
    thường NFC (ký tự dựng sẵn) → Path.is_dir() báo sai dù thư mục có thật (vd. 'Thần tài 2026').
    Dựng lại từ tổ tiên đang tồn tại, so khớp từng phần theo NFC (bỏ qua hoa/thường); không khớp thì trả về path gốc."""
    p = Path(path).expanduser()
    if p.exists():
        return p
    parts = p.parts
    if not parts:
        return p
    cur = Path(parts[0])
    if not cur.exists():
        return p
    for comp in parts[1:]:
        nxt = cur / comp
        if nxt.exists():
            cur = nxt
            continue
        tgt = unicodedata.normalize("NFC", comp).casefold()
        match = None
        try:
            for e in os.listdir(cur):
                if unicodedata.normalize("NFC", e).casefold() == tgt:
                    match = e
                    break
        except OSError:
            pass
        if match is None:
            return p
        cur = cur / match
    return cur


# ---------------------------------------------------------------- tiến trình

def processes(names: set[str] | None = None) -> list[tuple[int, str, list[str]]]:
    """[(pid, dòng lệnh dạng chuỗi, argv)] của mọi tiến trình (Windows: lọc theo tên exe nếu truyền `names`)."""
    if IS_WIN:
        import psutil
        out = []
        want = {n.lower() for n in names} if names else None
        for p in psutil.process_iter(["pid", "name"]):
            try:
                if want and (p.info.get("name") or "").lower() not in want:
                    continue
                argv = p.cmdline()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue
            if argv:
                out.append((p.info["pid"], " ".join(argv), argv))
        return out
    txt = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    rows = []
    for line in txt.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if pid.isdigit():
            rows.append((int(pid), cmd, []))
    return rows


def same_path(a: str, b: str) -> bool:
    if IS_WIN:
        return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))
    return a == b


def arg_value(argv: list[str], cmd: str, flag: str) -> str | None:
    """Giá trị của cờ `--flag=...` (ưu tiên argv; không có argv thì tìm trong chuỗi lệnh)."""
    pre = flag + "="
    for a in argv:
        if a.startswith(pre):
            return a[len(pre):].strip('"')
    if not argv:
        m = re.search(re.escape(pre) + r"(\S+)", cmd)
        return m.group(1) if m else None
    return None


def popen_detached(args: list[str]) -> subprocess.Popen:
    """Mở chương trình chạy độc lập (tắt tool không kéo theo trình duyệt)."""
    kw = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    if IS_WIN:
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        kw["close_fds"] = True
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw)


def pid_alive(pid: int) -> bool:
    if IS_WIN:
        import psutil
        try:
            return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def cdp_browser_close(port: int, timeout: float = 3) -> bool:
    """Gửi lệnh CDP `Browser.close` (Chrome tắt êm, ghi cookie xuống đĩa). Dùng websocket tối giản, không cần thư viện."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as r:
            ws = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]
        m = re.match(r"ws://([^/:]+):(\d+)(/.*)", ws)
        host, wport, path = m.group(1), int(m.group(2)), m.group(3)
        key = base64.b64encode(os.urandom(16)).decode()
        with socket.create_connection((host, wport), timeout=timeout) as s:
            s.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{wport}\r\nUpgrade: websocket\r\n"
                       f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            resp = b""
            while b"\r\n\r\n" not in resp:
                chunk = s.recv(4096)
                if not chunk:
                    return False
                resp += chunk
            if b" 101 " not in resp.split(b"\r\n", 1)[0]:
                return False
            payload = json.dumps({"id": 1, "method": "Browser.close"}).encode()
            mask = os.urandom(4)
            n = len(payload)
            hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
            s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
            try:
                s.recv(4096)
            except OSError:
                pass
        return True
    except Exception:
        return False


def terminate(pids: list[int], cdp_port: int | None = None) -> None:
    """Đóng êm trình duyệt. macOS: SIGTERM. Windows: CDP Browser.close → taskkill (WM_CLOSE)."""
    if not pids:
        return
    if not IS_WIN:
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return
    if cdp_port and cdp_browser_close(cdp_port):
        return
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/T"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)


def force_kill(pids: list[int]) -> None:
    for pid in pids:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


# ---------------------------------------------------------------- khoá file dùng chung giữa các tiến trình

@contextmanager
def file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as f:
        if IS_WIN:
            import msvcrt
            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.2)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


# ---------------------------------------------------------------- cửa sổ / clipboard / RAM

def bring_to_front(pid: int) -> bool:
    """Đưa cửa sổ của tiến trình lên trước."""
    if IS_MAC:
        subprocess.run(["osascript", "-e",
                        f'tell application "System Events" to set frontmost of (first process whose unix id '
                        f'is {pid}) to true'], capture_output=True, timeout=5)
        return True
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 \
                and not user32.GetWindow(hwnd, 4):   # GW_OWNER = 4 → bỏ cửa sổ con/popup
            found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    # Windows chặn tiến trình nền giành focus → giả lập nhấn Alt để được phép SetForegroundWindow
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    return bool(user32.SetForegroundWindow(hwnd))


def read_clipboard() -> str:
    if IS_WIN:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        for _ in range(10):
            if user32.OpenClipboard(None):
                break
            time.sleep(0.05)
        else:
            return ""
        try:
            h = user32.GetClipboardData(13)   # CF_UNICODETEXT
            if not h:
                return ""
            ptr = kernel32.GlobalLock(h)
            try:
                return ctypes.wstring_at(ptr) if ptr else ""
            finally:
                kernel32.GlobalUnlock(h)
        finally:
            user32.CloseClipboard()
    return subprocess.run(["pbpaste"], capture_output=True,
                          env={"LANG": "en_US.UTF-8"}).stdout.decode("utf-8", errors="replace")


def free_ram_pct() -> int | None:
    """% RAM trống. macOS: memory_pressure; Windows: psutil (RAM khả dụng / tổng)."""
    try:
        if IS_WIN:
            import psutil
            vm = psutil.virtual_memory()
            return int(vm.available * 100 / vm.total)
        out = subprocess.run(["memory_pressure"], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"free percentage:\s*(\d+)%", out)
        return int(m.group(1)) if m else None
    except Exception:
        return None


QUIT_CHROME_HINT = ("thoát hẳn Chrome (menu ⋮ → Thoát, và tắt biểu tượng Chrome ở khay hệ thống nếu có)"
                    if IS_WIN else "thoát hẳn (Cmd+Q)")
