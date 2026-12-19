"""Mini tool Tạo Page hàng loạt + cấp toàn quyền cho via chính.

Chạy:  /Users/mac/Documents/AutoCampSet/.venv/bin/python page_factory/server.py   (hoặc nhấp đúp TaoPage.command)
Chỉ lắng nghe 127.0.0.1. Dữ liệu: data/page_factory.db, ảnh lỗi: data/page_factory_shots/.
"""

from __future__ import annotations

import json
import re
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from autocamp import ix, profiles  # noqa: E402
from page_factory import db  # noqa: E402
from page_factory.runner import RUNNER, SHOTS, KEYCHAIN_SERVICE, IMG_EXT  # noqa: E402

INDEX_HTML = HERE / "static" / "index.html"
HOST = "127.0.0.1"
DEFAULT_PORT = 8791
APP_ID = "autocampset-page-factory"
JOB_ACTION = re.compile(r"^/api/jobs/(\d+)/(retry|delete|up|down|focus|rename|used|skip_grant|requeue)$")
SHOT_RE = re.compile(r"^/api/shots/([\w.-]+\.png)$")
EVENTS_RE = re.compile(r"^/api/jobs/(\d+)/events$")


_NAMES = {"ts": 0.0}


def sync_profile_names(force: bool = False) -> list:
    """Tên profile đổi trong Chrome hằng ngày → sổ profile + bản chép + tên trên các job (tối đa 1 lần / 10 giây)."""
    if not force and time.time() - _NAMES["ts"] < 10:
        return []
    _NAMES["ts"] = time.time()
    try:
        changed = profiles.sync_names()
    except Exception as e:
        print("Không đồng bộ được tên profile:", e, flush=True)
        return []
    for c in changed:
        n = db.rename_profile(c["slug"], c["new"])
        print(f"Đổi tên profile {c['slug']}: {c['old']} → {c['new']} ({n} job)", flush=True)
    return changed


def all_profiles() -> dict:
    """slug → {name, port, source}: profile Chrome (autocamp.profiles) + profile ixBrowser đã capture (autocamp.ix)."""
    sync_profile_names()
    reg = {s: {"name": v["name"], "port": v["port"], "source": "chrome"} for s, v in profiles.load().items()}
    try:
        for p in ix.list_profiles():
            reg[p["slug"]] = {"name": p["name"], "port": p["port"], "source": "ix", "ix_state": p["state"],
                              "kernel_ok": p["kernel_ok"], "captured": p["captured"]}
    except Exception as e:  # sổ ix hỏng/không có → vẫn dùng được Chrome
        print("Không đọc được sổ ixBrowser:", e, flush=True)
    return reg


def profile_list() -> list:
    reg = all_profiles()
    last, pages = {}, {}
    for j in db.list_jobs():
        last[j["profile_slug"]] = j
        if j["page_created"]:
            pages[j["profile_slug"]] = pages.get(j["profile_slug"], 0) + 1
    hist = db.page_history_by_slug()
    days = db.get_settings().get("page_cooldown_days", 6)
    out = []
    for slug, v in reg.items():
        j = last.get(slug)
        la = hist.get(slug, {}).get("last_at")
        age = round((time.time() - time.mktime(time.strptime(la, "%Y-%m-%d %H:%M:%S"))) / 86400, 1) if la else None
        out.append({"slug": slug, "name": v["name"], "port": v["port"], "pages": pages.get(slug, 0),
                    "source": v["source"], "ix_state": v.get("ix_state"), "kernel_ok": v.get("kernel_ok", True),
                    "last_page_days": age, "cooldown": bool(days and age is not None and age < days),
                    "last": {"status": j["status"], "page_name": j["page_name"], "lane": j["lane"]} if j else None})
    out.sort(key=lambda x: (x["source"] != "chrome", x["name"].lower() if x["source"] == "chrome"
                            else int(x["slug"][3:]) if x["slug"][3:].isdigit() else 0))
    return out


def password_list() -> dict:
    """Danh sách nick + đã có mật khẩu trong Keychain / Credential Manager chưa. KHÔNG trả về giá trị mật khẩu."""
    try:
        import keyring
    except Exception as e:
        return {"available": False, "reason": f"Chưa cài thư viện keyring ({e})", "items": []}
    out = []
    for slug, v in all_profiles().items():
        try:
            has = keyring.get_password(KEYCHAIN_SERVICE, slug) is not None
        except Exception:
            has = False
        out.append({"slug": slug, "name": str(v["name"]).split("|")[0].strip(),
                    "source": v["source"], "has_pw": has})
    out.sort(key=lambda x: (x["source"] != "chrome", x["name"].lower()))
    return {"available": True, "service": KEYCHAIN_SERVICE, "items": out}


def save_passwords(sets: dict) -> dict:
    """Lưu / xoá mật khẩu nick vào Keychain. sets = {slug: "mật khẩu" | "-" (xoá) | "" (bỏ qua)}.
    KHÔNG ghi mật khẩu ra log / DB / nơi nào khác ngoài Keychain."""
    import keyring
    from keyring.errors import PasswordDeleteError
    reg = all_profiles()
    saved = cleared = 0
    for slug, pw in (sets or {}).items():
        if slug not in reg:
            continue
        pw = "" if pw is None else str(pw)
        if pw == "-":
            try:
                keyring.delete_password(KEYCHAIN_SERVICE, slug)
                cleared += 1
            except PasswordDeleteError:
                pass
        elif pw:
            keyring.set_password(KEYCHAIN_SERVICE, slug, pw)
            saved += 1
    return {"saved": saved, "cleared": cleared}


def cooldown_conflicts(items: list, days: int) -> list:
    """Nick trong lượt thêm mới vi phạm giãn cách tạo Page (theo Nhật ký Page + hàng chờ)."""
    hist = db.page_history_by_slug()
    now = time.time()
    seen, out = {}, []
    for it in items:
        slug = it["slug"]
        h = hist.get(slug, {})
        reasons = []
        age = None
        if h.get("last_at"):
            age = (now - time.mktime(time.strptime(h["last_at"], "%Y-%m-%d %H:%M:%S"))) / 86400
            if age < days:
                reasons.append(f"Page gần nhất \"{h['last_name']}\" tạo {h['last_at'][:16]} ({age:.1f} ngày trước)")
        if h.get("pending"):
            reasons.append("đang có job chờ tạo: " + ", ".join(h["pending"]))
        if slug in seen:
            reasons.append(f"chọn 2 lần trong lượt này (cùng \"{seen[slug]}\")")
        seen.setdefault(slug, it["page_name"])
        if reasons:
            out.append({"slug": slug, "profile_name": it["profile_name"], "page_name": it["page_name"],
                        "days_ago": round(age, 1) if age is not None else None,
                        "next_ok": (time.strftime("%d/%m %H:%M", time.localtime(
                            time.mktime(time.strptime(h["last_at"], "%Y-%m-%d %H:%M:%S")) + days * 86400))
                            if age is not None and age < days else None),
                        "reasons": reasons})
    return out


def _avatar_count(avatar_dir) -> int:
    """Số ảnh avatar tool thật sự đọc được (qua resolve_dir — chịu lệch NFC/NFD của tên thư mục)."""
    try:
        d = profiles.osutil.resolve_dir(avatar_dir or "")
        return len([p for p in d.glob("*") if p.suffix.lower() in IMG_EXT]) if d.is_dir() else 0
    except Exception:
        return 0


def state() -> dict:
    grants = db.all_grants()
    jobs = db.list_jobs()
    for j in jobs:
        j["grants"] = grants.get(j["id"], [])
    st = RUNNER.status()
    waiting_ids = set(st["waiting"])
    for j in jobs:
        j["can_focus"] = j["id"] in waiting_ids
    settings = dict(db.get_settings())
    settings["avatar_count"] = _avatar_count(settings.get("avatar_dir"))
    return {"jobs": jobs, "runner": st, "settings": settings}



# ---------------------------------------------------------------- đồng bộ cookie / chép profile mới từ Chrome hằng ngày
SYNC = {"running": False, "log": [], "done": None}
LOGGED_OUT_HINT = ("đăng xuất", "c_user", "checkpoint", "cần đăng nhập")


def _failed_logged_out(slug: str) -> list:
    """Job ở hàng lỗi của profile mà lỗi là văng / checkpoint (Page chưa tạo hoặc đã tạo đều được)."""
    return [j for j in db.list_jobs() if j["profile_slug"] == slug and j["lane"] == "failed"
            and any(h in (j["error"] or "") for h in LOGGED_OUT_HINT)]


def sync_report() -> dict:
    renamed = sync_profile_names(force=True)
    rep = profiles.cookie_report()
    rep["renamed"] = renamed
    busy = {j["slug"] for j in list(RUNNER.active.values())}
    for key in ("sync", "newer", "both_out", "no_source", "locked", "need_login"):
        for r in rep[key]:
            r["failed_jobs"] = [j["page_name"] for j in _failed_logged_out(r["slug"])]
            r["busy"] = r["slug"] in busy
    # "phiên mới hơn" + tool đang báo nick văng → gần như chắc chắn cần đồng bộ → tick sẵn
    for r in rep["newer"]:
        r["suggest"] = bool(r["failed_jobs"])
    rep["daily_running"] = profiles.daily_chrome_running()
    rep["import_needs_quit"] = profiles.import_needs_quit()
    rep["win"] = bool(getattr(profiles.osutil, "IS_WIN", False))
    rep["ok_count"] = len(rep.get("ok", []))
    rep.pop("ok", None)
    return rep


def _sync_worker(slugs: list, import_sources: list, retry: bool):
    log = lambda m: SYNC["log"].append(time.strftime("%H:%M:%S ") + m)  # noqa: E731
    ok = 0
    try:
        busy = {j["slug"] for j in list(RUNNER.active.values())}
        for slug in slugs:
            if slug in busy:
                log(f"⏭ {slug}: đang chạy job trong tool — bỏ qua, đồng bộ sau")
                continue
            try:
                r = profiles.sync_cookies(slug)
                ok += 1
                extra = f", chuyển {r['made_persistent']} cookie phiên tạm → lưu lâu" if r.get("made_persistent") else ""
                log(f"✅ {slug}: đã chép cookie (phiên đăng nhập từ {r['since']}{extra})")
            except Exception as e:
                log(f"❌ {slug}: {e}")
                continue
            if retry:
                for j in _failed_logged_out(slug):
                    db.retry(j["id"])
                    db.log(j["id"], "Đã đồng bộ cookie từ Chrome chính → đưa lại vào hàng chờ")
                    log(f"   ↩ Thử lại job \"{j['page_name']}\"")
        if import_sources:
            try:
                new = profiles.import_new(only=set(import_sources))
                for n in new:
                    if n.get("locked"):
                        log(f"🔒 Bỏ qua {n['name']} ({n['source']}): đang mở trong Chrome hằng ngày — đóng cửa sổ profile đó rồi chép lại")
                    else:
                        log(f"✅ Chép profile mới: {n['name']} → {n['slug']} (cổng {n['port']})")
                if not new:
                    log("Không có profile mới để chép (những cái đã chọn có thể đã có bản chép)")
            except Exception as e:
                log(f"❌ Chép profile mới: {e}")
        log(f"XONG — đồng bộ {ok}/{len(slugs)} profile")
    finally:
        SYNC["running"] = False
        SYNC["done"] = time.strftime("%H:%M:%S")


# ---------------------------------------------------------------- ĐĂNG NHẬP TUẦN TỰ (tạm thời, cho lần thiết lập đầu trên Windows)
# Mở lần lượt từng bản chép → người đăng nhập đăng nhập Facebook trong cửa sổ → ĐÓNG cửa sổ → tool mở nick kế tiếp.
# Ô mật khẩu mỗi nick: người dùng tự paste → lưu vào Credential Manager (/api/passwords), KHÔNG tự nhập hộ.
LOGIN = {"running": False, "queue": [], "idx": 0, "current": None, "results": {}, "cmd": None, "started_at": None}
_LOGIN_LOCK = threading.Lock()


def _login_candidates() -> list:
    """Các bản chép Chrome chưa đăng nhập (need_login), theo thứ tự sổ đăng ký."""
    rep = profiles.cookie_report()
    return [r["slug"] for r in rep.get("need_login", [])]


def _login_names() -> dict:
    return {s: str(v["name"]).split("|")[0].strip() for s, v in all_profiles().items()}


def _login_worker():
    names = _login_names()
    try:
        while True:
            with _LOGIN_LOCK:
                if LOGIN["cmd"] == "stop" or LOGIN["idx"] >= len(LOGIN["queue"]):
                    break
                slug = LOGIN["queue"][LOGIN["idx"]]
                LOGIN["current"] = slug
                LOGIN["cmd"] = None
            # bỏ qua nick đang chạy job trong tool
            if any(j["slug"] == slug for j in list(RUNNER.active.values())):
                LOGIN["results"][slug] = "busy"
                with _LOGIN_LOCK:
                    LOGIN["idx"] += 1
                continue
            try:
                profiles.ensure_running(slug, url="https://www.facebook.com/")
            except Exception as e:
                LOGIN["results"][slug] = f"lỗi mở: {e}"
                with _LOGIN_LOCK:
                    LOGIN["idx"] += 1
                continue
            # chờ người đăng nhập đóng cửa sổ (hoặc bấm nút điều khiển)
            disposition = "closed"
            while True:
                cmd = LOGIN["cmd"]
                if cmd in ("next", "skip", "stop"):
                    with _LOGIN_LOCK:
                        LOGIN["cmd"] = None if cmd != "stop" else "stop"
                    try:
                        profiles.close(slug)
                    except Exception:
                        pass
                    disposition = cmd
                    break
                if not profiles.chrome_pids(slug):     # người đăng nhập đã đóng cửa sổ
                    break
                time.sleep(1)
            time.sleep(1.2)   # chờ Chrome ghi cookie xuống đĩa
            if disposition == "skip":
                LOGIN["results"][slug] = "skipped"
            else:
                try:
                    s = profiles.fb_session(profiles.ROOT / slug / "Default", is_copy=True)
                    LOGIN["results"][slug] = "logged" if (s and s["logged"]) else "not_logged"
                except Exception:
                    LOGIN["results"][slug] = "not_logged"
            with _LOGIN_LOCK:
                LOGIN["idx"] += 1
                if LOGIN["cmd"] == "stop":
                    break
    finally:
        LOGIN["running"] = False
        LOGIN["current"] = None


def login_seq_state() -> dict:
    names = _login_names()
    try:
        import keyring
        has = lambda s: bool(keyring.get_password(KEYCHAIN_SERVICE, s))  # noqa: E731
    except Exception:
        has = lambda s: False  # noqa: E731
    q = LOGIN["queue"]
    items = [{"slug": s, "name": names.get(s, s), "status": LOGIN["results"].get(s, "pending"),
              "has_pw": has(s)} for s in q]
    cur = LOGIN["current"]
    done = sum(1 for s in q if LOGIN["results"].get(s) in ("logged", "skipped", "not_logged", "busy") or s in LOGIN["results"])
    return {"running": LOGIN["running"], "total": len(q), "idx": LOGIN["idx"], "done": done,
            "current": {"slug": cur, "name": names.get(cur, cur), "has_pw": has(cur)} if cur else None,
            "items": items, "win": bool(getattr(profiles.osutil, "IS_WIN", False))}


def start_login_seq(slugs: list) -> dict:
    with _LOGIN_LOCK:
        if LOGIN["running"]:
            raise ValueError("Đang chạy đăng nhập tuần tự.")
        reg = profiles.load()
        q = [s for s in (slugs or _login_candidates()) if s in reg]
        if not q:
            raise ValueError("Không có nick nào cần đăng nhập.")
        LOGIN.update(running=True, queue=q, idx=0, current=None, results={}, cmd=None,
                     started_at=time.strftime("%H:%M:%S"))
    threading.Thread(target=_login_worker, daemon=True).start()
    return login_seq_state()


class Handler(BaseHTTPRequestHandler):
    server_version = "PageFactory/1.0"

    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        o = urlparse(origin)
        return o.hostname in ("127.0.0.1", "localhost") and o.port == self.server.server_port

    def _send(self, status, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status, msg):
        self._json({"error": msg}, status)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if not isinstance(data, dict):
            raise ValueError("Dữ liệu không hợp lệ.")
        return data

    def do_GET(self):
        if not self._host_ok():
            return self._error(403, "Host không hợp lệ.")
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/ping":
            return self._json({"app": APP_ID})
        if path == "/api/profiles":
            return self._json(profile_list())
        if path == "/api/passwords":
            return self._json(password_list())
        if path == "/api/state":
            return self._json(state())
        if path == "/api/sync/report":
            return self._json(sync_report())
        if path == "/api/sync/progress":
            return self._json(SYNC)
        if path == "/api/login_seq/state":
            return self._json(login_seq_state())
        m = EVENTS_RE.match(path)
        if m:
            return self._json(db.events(int(m.group(1))))
        m = SHOT_RE.match(path)
        if m and (SHOTS / m.group(1)).is_file():
            return self._send(200, (SHOTS / m.group(1)).read_bytes(), "image/png")
        self._error(404, "Không tìm thấy.")

    def do_POST(self):
        if not self._host_ok() or not self._origin_ok():
            return self._error(403, "Không hợp lệ.")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._error(415, "Cần Content-Type: application/json.")
        path = urlparse(self.path).path
        try:
            data = self._body()
            if path == "/api/jobs":
                items = []
                reg = all_profiles()
                for it in data.get("items") or []:
                    slug, name = str(it.get("slug") or ""), str(it.get("page_name") or "").strip()
                    if slug not in reg:
                        return self._error(400, f"Không có profile {slug}")
                    if not name:
                        return self._error(400, f"Thiếu tên Page cho {reg[slug]['name']}")
                    items.append({"slug": slug, "profile_name": reg[slug]["name"], "page_name": name})
                if not items:
                    return self._error(400, "Chưa chọn profile nào.")
                have, seen, dup = db.existing_page_names(), set(), []
                for it in items:
                    k = it["page_name"].strip().lower()
                    if k in have or k in seen:
                        dup.append(it["page_name"])
                    seen.add(k)
                if dup:
                    return self._error(409, "Tên Page đã dùng (trong tool hoặc lặp trong lượt này): " + ", ".join(dup))
                # Bộ giãn cách: nick tạo Page gần nhất chưa đủ N ngày / đang có job chờ tạo / chọn 2 lần trong lượt
                days = db.get_settings().get("page_cooldown_days", 6)
                if days and not data.get("force"):
                    conflicts = cooldown_conflicts(items, days)
                    if conflicts:
                        return self._json({"error": "cooldown", "days": days, "conflicts": conflicts}, 409)
                cat = str(data.get("category") or db.get_settings()["category"]).strip()
                return self._json({"created": db.add_jobs(items, cat)}, 201)
            if path in ("/api/create/start", "/api/create/stop"):
                RUNNER.create_on = path.endswith("start")
                if path.endswith("start"):   # bấm Chạy pha 1 lại → xoá trạng thái "đã dừng vì lỗi"
                    RUNNER.create_stop = None
                    RUNNER.hold_reason = None
                return self._json(RUNNER.status())
            if path in ("/api/grant/start", "/api/grant/stop"):
                src = str(data.get("source") or "all")
                srcs = {"ix", "chrome"} if src == "all" else {src} & {"ix", "chrome"}
                if path.endswith("start"):
                    RUNNER.grant_sources |= srcs
                else:
                    RUNNER.grant_sources -= srcs
                return self._json(RUNNER.status())
            if path == "/api/profile/open":
                slug = str(data.get("slug") or "")
                if ix.is_ix(slug):
                    return self._error(400, "Hồ sơ ix mở/đăng nhập trong ixBrowser.")
                if any(j["slug"] == slug for j in list(RUNNER.active.values())):
                    return self._error(409, "Profile đang chạy job trong tool.")
                profiles.ensure_running(slug, url="https://www.facebook.com/")
                return self._json({"ok": True})
            if path == "/api/profile/close":
                slug = str(data.get("slug") or "")
                if ix.is_ix(slug):
                    return self._error(400, "Hồ sơ ix đóng trong ixBrowser.")
                if any(j["slug"] == slug for j in list(RUNNER.active.values())):
                    return self._error(409, "Profile đang chạy job trong tool.")
                try:
                    profiles.close(slug)
                except profiles.ProfileError as e:
                    return self._error(400, str(e))
                return self._json({"ok": True})
            if path == "/api/sync/run":
                if SYNC["running"]:
                    return self._error(409, "Đang đồng bộ, chờ lượt trước xong.")
                slugs = [str(x) for x in (data.get("slugs") or [])]
                # import_sources = danh sách khoá nguồn profile mới được tick (chép chọn lọc).
                # Vẫn nhận import_new=True (cũ) = chép tất cả profile mới.
                imp = [str(x) for x in (data.get("import_sources") or [])]
                if not imp and data.get("import_new"):
                    imp = sorted(r["source"] for r in sync_report().get("new", []))
                if not slugs and not imp:
                    return self._error(400, "Chưa chọn mục nào.")
                SYNC.update(running=True, log=[], done=None)
                threading.Thread(target=_sync_worker, daemon=True,
                                 args=(slugs, imp, bool(data.get("retry", True)))).start()
                return self._json({"ok": True})
            if path == "/api/login_seq/start":
                try:
                    return self._json(start_login_seq([str(x) for x in (data.get("slugs") or [])]))
                except ValueError as e:
                    return self._error(409, str(e))
            if path in ("/api/login_seq/next", "/api/login_seq/skip", "/api/login_seq/stop"):
                if not LOGIN["running"]:
                    return self._error(409, "Chưa chạy đăng nhập tuần tự.")
                LOGIN["cmd"] = path.rsplit("/", 1)[1]   # next | skip | stop
                return self._json(login_seq_state())
            if path == "/api/profile/delete":
                slug = str(data.get("slug") or "")
                if ix.is_ix(slug):
                    return self._error(400, "Hồ sơ ixBrowser — xoá trong ứng dụng ixBrowser, không xoá ở đây.")
                if any(j["slug"] == slug for j in list(RUNNER.active.values())):
                    return self._error(409, "Profile đang chạy job trong tool — dừng job rồi xoá.")
                try:
                    return self._json(profiles.delete(slug))
                except profiles.ProfileError as e:
                    return self._error(409, str(e))
            if path == "/api/settings":
                return self._json(db.save_settings(data))
            if path == "/api/passwords":
                try:
                    import keyring  # noqa: F401
                except Exception:
                    return self._error(400, "Chưa cài thư viện keyring trong môi trường chạy tool "
                                            "(cài: pip install keyring).")
                return self._json(save_passwords(data.get("set") or {}))
            if path == "/api/confirm/next":
                nxt = RUNNER.next_waiting()
                ok = bool(nxt) and RUNNER.call(RUNNER.focus(nxt), timeout=15)
                return self._json({"job_id": nxt, "ok": ok})
            m = JOB_ACTION.match(path)
            if m:
                jid, act = int(m.group(1)), m.group(2)
                if act == "retry":
                    db.retry(jid)
                elif act == "delete":
                    if jid in RUNNER.active or not db.delete_job(jid):
                        return self._error(409, "Không xoá được: job đang chạy hoặc đã tạo Page (Page phải giữ trong nhật ký).")
                elif act == "used":
                    if not db.set_used(jid, bool(data.get("used"))):
                        return self._error(409, "Job này chưa tạo Page.")
                elif act in ("up", "down"):
                    db.move(jid, -1 if act == "up" else 1)
                elif act == "rename":
                    if not db.rename_job(jid, str(data.get("page_name") or "")):
                        return self._error(409, "Chỉ đổi tên được job chưa tạo Page và không đang chạy.")
                elif act == "focus":
                    ok = RUNNER.call(RUNNER.focus(jid), timeout=15)
                    if not ok:
                        return self._error(409, "Job này không còn chờ xác nhận.")
                elif act == "skip_grant":
                    if jid in RUNNER.active or not db.skip_grant(jid):
                        return self._error(409, "Không bỏ được: job đang chạy hoặc không ở hàng chờ pha 2.")
                elif act == "requeue":
                    if jid in RUNNER.active or not db.requeue_grant(jid):
                        return self._error(409, "Không đưa lại được: job đang chạy hoặc chưa tạo Page.")
                return self._json({"ok": True})
            self._error(404, "Không tìm thấy.")
        except (ValueError, json.JSONDecodeError) as e:
            self._error(400, str(e) or "Dữ liệu không hợp lệ.")
        except Exception as e:
            self._error(500, f"Lỗi: {e}")


def _running_instance(start):
    for port in range(start, start + 10):
        try:
            with urllib.request.urlopen(f"http://{HOST}:{port}/api/ping", timeout=0.5) as r:
                if json.loads(r.read().decode()).get("app") == APP_ID:
                    return port
        except Exception:
            continue
    return None


def _free_port(start):
    for port in range(start, start + 10):
        with socket.socket() as s:
            if s.connect_ex((HOST, port)) != 0:
                return port
    raise RuntimeError("Không tìm được cổng trống.")


def _redirect_log():
    """--log <file>: ghi stdout/stderr vào file UTF-8 (chạy nền bằng pythonw trên Windows không có cửa sổ)."""
    if "--log" not in sys.argv:
        return
    i = sys.argv.index("--log")
    if i + 1 >= len(sys.argv):
        return
    path = Path(sys.argv[i + 1])
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f
    print(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} bật tool =====", flush=True)


def _instance_lock():
    """Khoá file giữ suốt đời tiến trình: chỉ 1 bản tool chạy trên cùng thư mục data/.
    (Nhấp đúp biểu tượng 2 lần liền → trước đây bật 2 bản ở 8791 + 8792, cả 2 cùng lấy job từ 1 DB.)
    Trả về file đang khoá (giữ tham chiếu để không bị đóng), hoặc None nếu bản khác đang giữ."""
    path = db.DB_PATH.parent / "page_factory.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        f.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _open_existing(open_browser, wait_s=0.0) -> bool:
    deadline = time.time() + wait_s
    while True:
        existing = _running_instance(DEFAULT_PORT)
        if existing or time.time() >= deadline:
            break
        time.sleep(0.5)
    if not existing:
        return False
    url = f"http://{HOST}:{existing}/"
    print(f"Tool Tạo Page đã chạy sẵn tại {url}", flush=True)
    if open_browser:
        webbrowser.open(url)
    return True


def main():
    _redirect_log()
    open_browser = "--no-browser" not in sys.argv
    if _open_existing(open_browser):
        return
    lock = _instance_lock()
    if lock is None:   # bản khác đang khởi động → chờ nó mở cổng rồi chỉ mở trình duyệt
        if not _open_existing(open_browser, wait_s=20):
            print("Một bản tool khác đang giữ khoá data/page_factory.lock — không bật thêm.", flush=True)
        return
    main.lock = lock   # giữ khoá tới khi tiến trình thoát
    port = _free_port(DEFAULT_PORT)
    RUNNER.start_thread()
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}/"
    print(f"Tool Tạo Page đang chạy tại {url}  (Ctrl+C để tắt)", flush=True)
    print(f"Dữ liệu: {db.DB_PATH}", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã tắt.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
