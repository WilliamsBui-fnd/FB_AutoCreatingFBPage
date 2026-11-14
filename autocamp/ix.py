"""Nguồn profile ixBrowser cho V2 — mở/đóng profile ix kèm cổng CDP, KHÔNG cần Local API (gói trả phí).

Cách làm giống `~/Desktop/AI_01/ix_core.py` (đã chạy thật trên máy này):
  1. Lệnh khởi chạy của mỗi profile được CAPTURE khi profile đang mở tay trong ix (làm ở AI_01:
     `ix_core.capture()`), lưu ở sổ chung `AI_01/logs/ix_profiles.json` (quyền 600 — có proxy).
  2. Mở = chạy lại đúng lệnh đó (giữ nguyên proxy + vân tay `--extended-parameters`) thêm
     `--remote-debugging-port`. Cổng cố định = 9555 + thứ tự key trong sổ (cùng công thức AI_01).
  3. Playwright `connect_over_cdp`. Đóng = SIGTERM (Chromium tắt êm, ghi cookie) rồi chờ tắt hẳn.
Dùng CHUNG sổ + file khoá với AI_01 → hai project không mở trùng một profile.
Không cần psutil: đọc tiến trình bằng `ps`, nhận profile qua `--user-data-dir=<thư mục>` trong dòng lệnh.

    from autocamp import ix
    ix.list_profiles()           # [{'slug': 'ix-13', 'ix_id': '13', ...}]
    cdp = ix.ensure_running("ix-13")
    ix.close("ix-13")
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import socket
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

AI01 = Path(os.environ.get("AUTOCAMPSET_IX_HOME", "/Users/mac/Desktop/AI_01"))
STORE = AI01 / "logs" / "ix_profiles.json"
LAUNCH_LOCK = AI01 / "logs" / "launch.lock"
BIN_MARK = "ixBrowser-Resources"
PORT_BASE = 9555
MAX_PARALLEL = int(os.environ.get("IX_MAX_PARALLEL", "2"))   # tổng profile ix chạy cùng lúc (cả 2 project)
SLUG_PREFIX = "ix-"


class IxError(Exception):
    pass


class ProfileBusy(IxError):
    pass


# ---------------------------------------------------------------- sổ capture

def load_store() -> dict:
    if not STORE.exists():
        return {}
    return json.loads(STORE.read_text())


def _key_of(ref: str, data: dict) -> str:
    """'ix-13' / '13' / key capture '0529e256' → key trong sổ."""
    ref = str(ref)
    if ref.startswith(SLUG_PREFIX):
        ref = ref[len(SLUG_PREFIX):]
    if ref in data:
        return ref
    for key, prof in data.items():
        if prof.get("ix_id") == ref:
            return key
    raise IxError(f"Chưa capture profile ix '{ref}'. Mở profile đó trong ixBrowser rồi capture ở AI_01.")


def slug_of(key: str, prof: dict) -> str:
    return SLUG_PREFIX + (prof.get("ix_id") or key)


def is_ix(slug: str) -> bool:
    return str(slug).startswith(SLUG_PREFIX)


def port_for(key: str, data: dict) -> int:
    return PORT_BASE + sorted(data).index(key)   # cùng công thức với AI_01/ix_core.port_for


def kernel_ok(prof: dict) -> bool:
    return Path(prof["argv"][0]).exists()


def list_profiles() -> list:
    """Profile ix đã capture, kèm trạng thái chạy hiện tại."""
    data = load_store()
    run = running()
    out = []
    for key, prof in data.items():
        st = run.get(prof["user_data_dir"])
        out.append({
            "slug": slug_of(key, prof), "key": key, "ix_id": prof.get("ix_id") or "",
            "name": f"ix #{prof.get('ix_id') or key}", "captured": prof.get("captured"),
            "port": port_for(key, data), "kernel_ok": kernel_ok(prof),
            "state": "off" if st is None else ("manual" if st[1] is None else "cdp"),
        })
    out.sort(key=lambda p: int(p["ix_id"]) if p["ix_id"].isdigit() else 10 ** 6)
    return out


# ---------------------------------------------------------------- tiến trình

def running() -> dict:
    """{user_data_dir: (pid, cổng CDP | None)} của các profile ix đang chạy (tiến trình chính)."""
    data = load_store()
    udds = [p["user_data_dir"] for p in data.values()]
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    res = {}
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if BIN_MARK not in cmd or "--type=" in cmd:
            continue
        for udd in udds:
            if f"--user-data-dir={udd} " in cmd + " ":
                m = re.search(r"--remote-debugging-port=(\d+)", cmd)
                res[udd] = (int(pid), int(m.group(1)) if m else None)
    return res


def _cdp_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return b"webSocketDebuggerUrl" in r.read()
    except Exception:
        return False


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@contextmanager
def launch_lock():
    """Khoá dùng chung với AI_01 khi đếm + mở profile."""
    LAUNCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LAUNCH_LOCK, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def ensure_running(ref: str, timeout: float = 40) -> str:
    """Trả về địa chỉ CDP của profile ix; tự mở nếu đang tắt. Báo lỗi nếu đang mở tay trong ix."""
    data = load_store()
    key = _key_of(ref, data)
    prof = data[key]
    with launch_lock():
        st = running().get(prof["user_data_dir"])
        if st is not None:
            if st[1] is None:
                raise ProfileBusy(f"Profile ix #{prof.get('ix_id')} đang mở tay trong ixBrowser — đóng cửa sổ đó trước.")
            return f"http://127.0.0.1:{st[1]}"
        if not kernel_ok(prof):
            raise IxError(f"Nhân trình duyệt của ix #{prof.get('ix_id')} không còn (ix đã cập nhật?) — capture lại.")
        busy = [p for _, p in running().values() if p]
        if len(busy) >= MAX_PARALLEL:
            raise ProfileBusy(f"Đã có {len(busy)} profile ix đang chạy (tối đa {MAX_PARALLEL}).")
        port = port_for(key, data)
        if not _port_free(port):
            raise ProfileBusy(f"Cổng {port} của ix #{prof.get('ix_id')} đang bị chiếm.")
        # Bỏ trang chào của ix (127.0.0.1:<cổng ix>): cổng đổi mỗi lần mở ix, URL chứa email + mã 2FA.
        argv = [a for a in prof["argv"]
                if not a.startswith(("--remote-debugging-port", "--remote-allow-origins", "http://127.0.0.1:"))]
        argv[1:1] = [f"--remote-debugging-port={port}", "--remote-allow-origins=*"]
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.time() + timeout
        while time.time() < end:   # giữ khoá tới khi cổng lên để tiến trình khác đếm đúng
            if _cdp_alive(port):
                return f"http://127.0.0.1:{port}"
            time.sleep(0.5)
    raise IxError(f"Đã mở ix #{prof.get('ix_id')} nhưng cổng CDP {port} không phản hồi sau {timeout:.0f}s.")


def pid_of(ref: str) -> int | None:
    data = load_store()
    st = running().get(data[_key_of(ref, data)]["user_data_dir"])
    return st[0] if st else None


def close(ref: str, timeout: float = 20) -> bool:
    """Tắt êm profile ix do tool mở (có cổng CDP). Profile đang mở tay trong ix thì không đụng tới."""
    data = load_store()
    st = running().get(data[_key_of(ref, data)]["user_data_dir"])
    if st is None or st[1] is None:
        return False
    try:
        os.kill(st[0], signal.SIGTERM)   # Chromium tắt êm, ghi cookie xuống đĩa
    except ProcessLookupError:
        return True
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(st[0], 0)
        except ProcessLookupError:
            return True
        time.sleep(0.5)
    os.kill(st[0], signal.SIGKILL)
    return True
