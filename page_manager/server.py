"""Mini tool quản lý Page — chạy local, mở trên trình duyệt.

Chạy:  python3 page_manager/server.py      (hoặc nhấp đúp QuanLyPage.command)
Chỉ lắng nghe trên 127.0.0.1, dữ liệu lưu ở data/pages.db.
"""

from __future__ import annotations

import csv
import io
import json
import re
import socket
import sys
import threading
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import extract
import store

HERE = Path(__file__).resolve().parent
INDEX_HTML = HERE / "static" / "index.html"
HOST = "127.0.0.1"
DEFAULT_PORT = 8790
APP_ID = "autocampset-page-manager"
MAX_BODY = 50 * 1024 * 1024  # mã nguồn trang FB có thể vài MB

PAGE_ITEM_RE = re.compile(r"^/api/pages/(\d+)$")


class Handler(BaseHTTPRequestHandler):
    server_version = "PageManager/1.0"

    def log_message(self, fmt, *args):  # giữ terminal gọn
        pass

    # ---------- tiện ích ----------
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        o = urlparse(origin)
        return o.hostname in ("127.0.0.1", "localhost") and o.port == self.server.server_port

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _error(self, status: int, msg: str):
        self._json({"error": msg}, status)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("Dữ liệu quá lớn.")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Dữ liệu không hợp lệ.")
        return data

    def _guard(self, mutating: bool, json_body: bool = True) -> bool:
        if not self._host_ok():
            self._error(403, "Host không hợp lệ.")
            return False
        if mutating:
            if not self._origin_ok():
                self._error(403, "Origin không hợp lệ.")
                return False
            # DELETE không có body; bản thân method DELETE đã buộc trình duyệt kiểm tra CORS
            if json_body and not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._error(415, "Cần Content-Type: application/json.")
                return False
        return True

    # ---------- routes ----------
    def do_GET(self):
        if not self._guard(False):
            return
        path = urlparse(self.path).path
        if path == "/":
            self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/ping":
            self._json({"app": APP_ID})
        elif path == "/api/pages":
            self._json(store.list_pages())
        elif path == "/api/export.csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["name", "delegate_page_id", "link_object_id", "user_id", "note", "created_at"])
            for p in store.list_pages():
                w.writerow([p["name"], p["delegate_page_id"], f"o:{p['delegate_page_id']}",
                            p["user_id"] or "", p["note"] or "", p["created_at"]])
            self._send(200, buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="pages.csv"'})
        else:
            self._error(404, "Không tìm thấy.")

    def do_POST(self):
        if not self._guard(True):
            return
        path = urlparse(self.path).path
        try:
            if path == "/api/pages":
                self._json(store.create_page(self._read_json()), 201)
            elif path == "/api/extract":
                src = str(self._read_json().get("source") or "")
                if not src.strip():
                    return self._error(400, "Mã nguồn trống.")
                self._json(extract.extract_page_info(src))
            elif path == "/api/extract-clipboard":
                src = extract.read_clipboard()
                if not src.strip():
                    keys = "Ctrl+A, Ctrl+C" if sys.platform == "win32" else "Cmd+A, Cmd+C"
                    return self._error(400, f"Clipboard trống. Hãy {keys} trong trang xem nguồn.")
                self._json(extract.extract_page_info(src))
            else:
                self._error(404, "Không tìm thấy.")
        except store.ValidationError as e:
            self._error(400, str(e))
        except store.DuplicateError as e:
            self._error(409, str(e))
        except ValueError as e:
            self._error(400, str(e) or "Dữ liệu không hợp lệ.")

    def do_PUT(self):
        if not self._guard(True):
            return
        m = PAGE_ITEM_RE.match(urlparse(self.path).path)
        if not m:
            return self._error(404, "Không tìm thấy.")
        try:
            self._json(store.update_page(int(m.group(1)), self._read_json()))
        except store.ValidationError as e:
            self._error(400, str(e))
        except store.DuplicateError as e:
            self._error(409, str(e))
        except store.NotFoundError as e:
            self._error(404, str(e))
        except ValueError as e:
            self._error(400, str(e) or "Dữ liệu không hợp lệ.")

    def do_DELETE(self):
        if not self._guard(True, json_body=False):
            return
        m = PAGE_ITEM_RE.match(urlparse(self.path).path)
        if not m:
            return self._error(404, "Không tìm thấy.")
        try:
            store.delete_page(int(m.group(1)))
            self._json({"ok": True})
        except store.NotFoundError as e:
            self._error(404, str(e))


def _free_port(start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((HOST, port)) != 0:
                return port
    raise RuntimeError("Không tìm được cổng trống.")


def _running_instance(start: int) -> int | None:
    """Tìm xem tool đã chạy sẵn chưa (vd. mở 2 lần) → trả về cổng đang chạy."""
    for port in range(start, start + 20):
        try:
            with urllib.request.urlopen(f"http://{HOST}:{port}/api/ping", timeout=0.5) as r:
                if json.loads(r.read().decode("utf-8")).get("app") == APP_ID:
                    return port
        except Exception:
            continue
    return None


def main() -> None:
    nums = [a for a in sys.argv[1:] if a.isdigit()]
    start = int(nums[0]) if nums else DEFAULT_PORT
    open_browser = "--no-browser" not in sys.argv

    existing = _running_instance(start)
    if existing:
        url = f"http://{HOST}:{existing}/"
        print(f"Quản lý Page đã chạy sẵn tại {url} — chỉ mở lại trình duyệt.", flush=True)
        if open_browser:
            webbrowser.open(url)
        return

    port = _free_port(start)
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}/"
    print(f"Quản lý Page đang chạy tại {url}  (Ctrl+C để tắt)", flush=True)
    print(f"Dữ liệu: {store.DB_PATH}", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã tắt.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
