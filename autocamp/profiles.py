"""Quản lý profile Chrome cho AutoCampSet: chép từ Chrome hằng ngày, mở/nối Playwright, đóng.

Vì sao phải chép: Chrome 136+ không mở cổng debug trên thư mục dữ liệu mặc định
(~/Library/Application Support/Google/Chrome). Mỗi profile được chép sang thư mục riêng:

    <ROOT>/<slug>/Default        ← dữ liệu profile (cookie, đăng nhập)
    <ROOT>/<slug>/Local State
    <ROOT>/profiles.json         ← sổ đăng ký: slug → tên hiển thị, profile gốc, cổng CDP cố định

ROOT mặc định /Users/mac/Documents/AutoCampSet/chrome_profiles (đổi bằng AUTOCAMPSET_PROFILES).
Không đặt ROOT trong V2: thư mục chứa cookie đăng nhập.

Dùng trong code (worker / session khác):
    from autocamp.profiles import ensure_running
    cdp = ensure_running("TK 36")          # tên hiển thị, slug hoặc "Profile 11" đều được
    browser = await pw.chromium.connect_over_cdp(cdp)

Dòng lệnh:
    python -m autocamp.profiles list
    python -m autocamp.profiles import --all          # phải thoát Chrome hằng ngày (Cmd+Q) trước
    python -m autocamp.profiles import "TK 37"
    python -m autocamp.profiles open "TK 36" [--url URL]
    python -m autocamp.profiles close "TK 36"
    python -m autocamp.profiles sync                 # dò lại: đồng bộ tên đã đổi ở Chrome hằng ngày + báo cáo cookie
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import sqlite3
import time
import unicodedata
import urllib.request
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SRC = Path.home() / "Library/Application Support/Google/Chrome"
ROOT = Path(os.environ.get("AUTOCAMPSET_PROFILES", "/Users/mac/Documents/AutoCampSet/chrome_profiles"))
REGISTRY = ROOT / "profiles.json"
PORT_BASE = 9301
ADS_URL = "https://adsmanager.facebook.com/adsmanager/manage/campaigns"

# Không chép cache (tự tạo lại) — giảm ~60% dung lượng.
SKIP = {"Cache", "Code Cache", "GPUCache", "CacheStorage", "ScriptCache", "DawnGraphiteCache",
        "DawnWebGPUCache", "GrShaderCache", "ShaderCache", "optimization_guide_model_store"}


class ProfileError(Exception):
    pass


# ---------------------------------------------------------------- sổ đăng ký

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", s.lower())


def make_slug(name: str) -> str:
    """'TK 37  - Đã xm SMS' → 'TK-37'; 'a@gmail.com|matkhau' → 'a'. Bỏ phần sau '|' (có thể là mật khẩu)."""
    s = name.split("|")[0]
    s = s.split("@")[0]
    s = re.split(r"\s+-\s+|\(", s)[0]
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = "-".join(re.findall(r"[A-Za-z0-9]+", s))
    return s or "profile"


def load() -> dict:
    reg = json.loads(REGISTRY.read_text()) if REGISTRY.exists() else {}
    # Nhận các thư mục có sẵn (vd. 'explore') chưa có trong sổ.
    if ROOT.exists():
        for d in sorted(ROOT.iterdir()):
            if d.is_dir() and (d / "Default").is_dir() and d.name not in reg:
                reg[d.name] = {"name": d.name, "source": None, "port": _next_port(reg)}
                save(reg)
    return reg


def save(reg: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2))
    tmp.replace(REGISTRY)


def _next_port(reg: dict) -> int:
    used = {v["port"] for v in reg.values()}
    p = PORT_BASE
    while p in used:
        p += 1
    return p


def resolve(query: str, reg: dict | None = None) -> str:
    """Tìm slug theo slug / tên hiển thị / thư mục gốc ('Profile 11'), không phân biệt hoa thường, dấu, khoảng trắng."""
    reg = load() if reg is None else reg
    q = _norm(query)
    exact = [s for s, v in reg.items()
             if q in (_norm(s), _norm(v["name"]), _norm(v["name"].split("|")[0]), _norm(v.get("source") or "-"))]
    if len(exact) == 1:
        return exact[0]
    if not exact:
        exact = [s for s, v in reg.items() if q and q in _norm(v["name"].split("|")[0])]
        if len(exact) == 1:
            return exact[0]
    if not exact:
        raise ProfileError(f"Không có profile '{query}'. Xem: python -m autocamp.profiles list")
    raise ProfileError(f"'{query}' khớp nhiều profile: {', '.join(exact)} — gõ đúng slug.")


# ---------------------------------------------------------------- tiến trình Chrome

def _ps() -> list[tuple[int, str]]:
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if cmd.startswith(CHROME):
            rows.append((int(pid), cmd))
    return rows


def chrome_pids(slug: str) -> list[int]:
    d = str(ROOT / slug)
    return [pid for pid, cmd in _ps() if f"--user-data-dir={d} " in cmd + " "]


def daily_chrome_running() -> bool:
    """Chrome hằng ngày = tiến trình chính không có --user-data-dir, hoặc trỏ vào thư mục mặc định."""
    for _, cmd in _ps():
        if "--type=" in cmd:
            continue
        if "--user-data-dir=" not in cmd or f"--user-data-dir={SRC}" in cmd:
            return True
    return False


def cdp_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return b"webSocketDebuggerUrl" in r.read()
    except Exception:
        return False


def ensure_window(port: int) -> bool:
    """Chrome trên Mac đóng hết cửa sổ vẫn chạy ngầm (0 tab) → Playwright connect_over_cdp lỗi "Browser context
    management is not supported" (2026-12-19, job #10). Có 0 tab thì mở 1 tab trống. Trả True nếu đã mở."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            if any(t.get("type") == "page" for t in json.loads(r.read().decode())):
                return False
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
        urllib.request.urlopen(req, timeout=5).read()
        time.sleep(1)
        return True
    except Exception:
        return False


def ensure_running(query: str, url: str | None = None, timeout: float = 30) -> str:
    """Trả về địa chỉ CDP của profile; mở Chrome nếu chưa chạy (không tự mở trang nào trừ khi truyền url). Dùng cho connect_over_cdp."""
    reg = load()
    slug = resolve(query, reg)
    port = reg[slug]["port"]
    cdp = f"http://127.0.0.1:{port}"
    if cdp_alive(port):
        ensure_window(port)
        return cdp
    if chrome_pids(slug):
        raise ProfileError(f"Profile '{slug}' đang mở nhưng KHÔNG có cổng debug {port} — đóng cửa sổ đó rồi thử lại.")
    args = [CHROME, f"--user-data-dir={ROOT / slug}", f"--remote-debugging-port={port}",
            "--no-first-run", "--no-default-browser-check"]
    if url:
        args.append(url)
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.time() + timeout
    while time.time() < end:
        if cdp_alive(port):
            return cdp
        time.sleep(0.5)
    raise ProfileError(f"Đã mở Chrome cho '{slug}' nhưng cổng {port} không phản hồi sau {timeout:.0f}s.")


def close(query: str, timeout: float = 15) -> bool:
    slug = resolve(query)
    pids = chrome_pids(slug)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)  # Chrome tắt êm, ghi cookie xuống đĩa
        except ProcessLookupError:
            pass
    end = time.time() + timeout
    while time.time() < end and chrome_pids(slug):
        time.sleep(0.5)
    return bool(pids)


def open_visible(query: str, url: str = "https://www.facebook.com/") -> str:
    """Mở bản chép cho NGƯỜI DÙNG xem: luôn có cửa sổ HIỆN và vào `url` (nút "Mở" ở tab Chọn profile).
    Vì sao cần: nếu Chrome của profile ĐÃ chạy (vd. tab Via mở nền ở about:blank để kiểm tra, hoặc lần Mở trước còn
    đó), `ensure_running` return luôn mà KHÔNG điều hướng → người dùng thấy cửa sổ đứng ở about:blank. Ở đây: đang chạy
    thì ĐÓNG rồi mở lại (Popen bình thường, không ẩn) nên chắc chắn có cửa sổ hiện ở đúng trang."""
    reg = load()
    slug = resolve(query, reg)
    if cdp_alive(reg[slug]["port"]) or chrome_pids(slug):
        close(slug)
    return ensure_running(slug, url=url)


# ---------------------------------------------------------------- chép profile

def source_profiles() -> dict[str, dict]:
    """Các profile trong Chrome hằng ngày: {'Profile 11': {'name': 'TK 36', ...}}."""
    ls = json.loads((SRC / "Local State").read_text())
    cache = ls.get("profile", {}).get("info_cache", {})
    return {k: v for k, v in cache.items() if (SRC / k).is_dir()}


def _write_local_state(dest: Path, src_dir: str) -> None:
    ls = json.loads((SRC / "Local State").read_text())
    prof = ls.setdefault("profile", {})
    entry = prof.get("info_cache", {}).get(src_dir, {})
    prof["info_cache"] = {"Default": entry}
    prof["last_used"] = "Default"
    prof["last_active_profiles"] = ["Default"]
    prof["profiles_order"] = ["Default"]
    prof.pop("profiles_created", None)
    (dest / "Local State").write_text(json.dumps(ls))


def import_profile(src_dir: str, reg: dict, name: str) -> str:
    for s, v in reg.items():
        if v.get("source") == src_dir:
            return s  # đã chép rồi
    slug, n = make_slug(name), 2
    base = slug
    while slug in reg or (ROOT / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    dest = ROOT / slug
    tmp = ROOT / f".{slug}.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    shutil.copytree(SRC / src_dir, tmp / "Default", symlinks=True,
                    ignore=lambda d, names: [x for x in names if x in SKIP or x.startswith("Singleton")])
    _write_local_state(tmp, src_dir)
    tmp.rename(dest)
    reg[slug] = {"name": name, "source": src_dir, "port": _next_port(reg),
                 "imported_at": time.strftime("%Y-%m-%d %H:%M")}
    save(reg)
    return slug


# ---------------------------------------------------------------- đồng bộ tên hiển thị
# Đổi tên profile ở Chrome hằng ngày → bản chép vẫn mang tên lúc chép. `sync_names` (gọi khi dò lại) lấy tên mới của
# bản chính ghi vào sổ + Local State của bản chép. GIỮ NGUYÊN slug/cổng (Keychain, job, cổng CDP đều gắn với slug).

def _copy_local_state_name(slug: str, name: str) -> bool:
    """Ghi tên vào Local State của bản chép (tên hiện trên cửa sổ Chrome). Bản chép đang mở → bỏ qua (Chrome ghi đè
    Local State khi thoát); lần dò lại sau sẽ sửa. Trả về True nếu đã ghi."""
    f = ROOT / slug / "Local State"
    if not f.exists() or chrome_pids(slug):
        return False
    ls = json.loads(f.read_text())
    entry = ls.setdefault("profile", {}).setdefault("info_cache", {}).setdefault("Default", {})
    if entry.get("name") == name:
        return False
    entry["name"] = name
    entry["is_using_default_name"] = False
    tmp = f.with_name("Local State.rename-tmp")
    tmp.write_text(json.dumps(ls))
    tmp.replace(f)
    return True


def sync_names() -> list:
    """So tên hiển thị bản chính (Chrome hằng ngày) với sổ; khác → đổi tên bản chép (giữ slug + cổng).
    Trả về [{slug, old, new}] (tên đã bỏ phần sau '|'). Bản chính đã bị xoá → giữ tên cũ."""
    reg = load()
    try:
        src = source_profiles()
    except (OSError, ValueError):
        return []
    renamed = []
    for slug, v in reg.items():
        s = v.get("source")
        if not s or s not in src:
            continue
        new = src[s].get("name") or s
        if new != v["name"]:
            renamed.append({"slug": slug, "old": v["name"].split("|")[0].strip(), "new": new.split("|")[0].strip()})
            v["name"] = new
        try:
            _copy_local_state_name(slug, v["name"])
        except (OSError, ValueError):
            pass
    if renamed:
        save(reg)
    return renamed


# ---------------------------------------------------------------- đồng bộ cookie từ Chrome hằng ngày
# Bản chép tách khỏi bản chính: đăng nhập lại ở Chrome hằng ngày KHÔNG tự sang bản chép. `sync_cookies` chép file
# Cookies của bản chính sang bản chép (đọc bằng sqlite backup chế độ chỉ đọc → chạy được khi Chrome hằng ngày đang mở;
# cookie mã hoá bằng khoá "Chrome Safe Storage" chung trong Keychain nên bản chép giải mã được).

_CHROME_EPOCH = 11644473600  # giây giữa 1601-01-01 và 1970-01-01


def _cookie_file(base: Path) -> Path:
    for p in (base / "Network" / "Cookies", base / "Cookies"):
        if p.exists():
            return p
    return base / "Cookies"


def fb_session(base: Path) -> dict | None:
    """Phiên Facebook trong 1 thư mục profile: {'logged', 'since'} (since = lúc tạo cookie xs). None = không có file."""
    f = _cookie_file(base)
    if not f.exists():
        return None
    con = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=5)
    try:
        rows = con.execute("SELECT name, creation_utc, expires_utc, is_persistent FROM cookies"
                           " WHERE host_key = '.facebook.com' AND name IN ('c_user', 'xs')").fetchall()
    finally:
        con.close()
    now = int((time.time() + _CHROME_EPOCH) * 1_000_000)
    d = {n: (cr, ex, per) for n, cr, ex, per in rows}
    logged = all(k in d and (d[k][1] == 0 or d[k][1] > now) for k in ("c_user", "xs"))
    # Cookie PHIÊN (không hạn, is_persistent=0): Chrome xoá khi khởi động mới (bản chép không khôi phục phiên) →
    # chép nguyên sang bản chép là mất đăng nhập ngay lúc mở. Gặp khi đăng nhập FB không "ghi nhớ".
    session_only = logged and any(not d[k][2] for k in ("c_user", "xs"))
    xs = d.get("xs", (0, 0, 0))[0]
    since = time.strftime("%Y-%m-%d %H:%M", time.localtime(xs / 1_000_000 - _CHROME_EPOCH)) if xs else None
    return {"logged": logged, "xs": xs, "since": since, "session_only": session_only}


def cookie_report() -> dict:
    """Phân loại mọi profile đã chép theo trạng thái đăng nhập Facebook của bản chính / bản chép."""
    reg = load()
    out = {"sync": [], "newer": [], "both_out": [], "no_source": [], "ok": [], "new": []}
    for slug, v in reg.items():
        src = v.get("source")
        name = v["name"].split("|")[0].strip()
        if not src:
            continue
        try:
            main = fb_session(SRC / src) if (SRC / src).is_dir() else None
            copy = fb_session(ROOT / slug / "Default")
        except sqlite3.Error as e:
            out["ok"].append({"slug": slug, "name": name, "note": f"không đọc được cookie: {e}"})
            continue
        row = {"slug": slug, "name": name, "source": src,
               "main": main["since"] if main and main["logged"] else None,
               "copy": copy["since"] if copy and copy["logged"] and not copy["session_only"] else None,
               "main_session_only": bool(main and main.get("session_only"))}
        if main is None:
            out["no_source"].append(row)            # bản chính đã bị xoá khỏi Chrome hằng ngày
        elif not main["logged"]:
            (out["both_out"] if not (copy and copy["logged"]) else out["ok"]).append(row)
        elif not (copy and copy["logged"]) or copy["session_only"]:
            row["why"] = "bản chép đã đăng xuất"
            out["sync"].append(row)
        elif main["xs"] > copy["xs"]:
            # FB làm mới cookie xs thường xuyên → "mới hơn" chưa chắc là bản chép văng; để người dùng tự chọn
            row["why"] = "bản chính có phiên mới hơn"
            out["newer"].append(row)
        else:
            out["ok"].append(row)
    out["new"] = [{"source": k, "name": v.get("name", k).split("|")[0].strip()}
                  for k, v in source_profiles().items() if not any(r.get("source") == k for r in reg.values())]
    return out


def sync_cookies(query: str, keep_backups: int = 3) -> dict:
    """Chép cookie bản chính → bản chép (đóng Chrome của bản chép trước). Giữ `keep_backups` bản cookie cũ dự phòng."""
    reg = load()
    slug = resolve(query, reg)
    src = reg[slug].get("source")
    if not src or not (SRC / src).is_dir():
        raise ProfileError(f"'{slug}' không còn bản chính trong Chrome hằng ngày — đăng nhập thẳng trên bản chép.")
    main = fb_session(SRC / src)
    if not main or not main["logged"]:
        raise ProfileError(f"Bản chính của '{slug}' cũng đang đăng xuất — đăng nhập ở Chrome hằng ngày trước.")
    close(slug)
    base = ROOT / slug / "Default"
    dst = _cookie_file(base)
    if dst.exists():
        shutil.copy2(dst, dst.with_name(f"Cookies.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
        for old in sorted(dst.parent.glob("Cookies.bak-*"))[:-keep_backups]:
            old.unlink()
    tmp = dst.with_name("Cookies.sync-tmp")
    if tmp.exists():
        tmp.unlink()
    s_con = sqlite3.connect(f"file:{_cookie_file(SRC / src)}?mode=ro", uri=True, timeout=10)
    d_con = sqlite3.connect(tmp)
    try:
        s_con.backup(d_con)
        # Cookie phiên của Facebook → lưu lâu 90 ngày, để Chrome bản chép không xoá khi khởi động.
        # Chỉ đổi cột hạn dùng; giá trị mã hoá giữ nguyên (khoá mã hoá không phụ thuộc hạn dùng).
        exp = int((time.time() + _CHROME_EPOCH + 90 * 86400) * 1_000_000)
        made = d_con.execute("UPDATE cookies SET expires_utc = ?, has_expires = 1, is_persistent = 1"
                             " WHERE is_persistent = 0 AND (host_key = 'facebook.com' OR host_key LIKE '%.facebook.com')",
                             (exp,)).rowcount
        d_con.commit()
    finally:
        d_con.close()
        s_con.close()
    os.replace(tmp, dst)
    os.chmod(dst, 0o600)   # cookie đăng nhập: chỉ chủ máy đọc (giống Chrome)
    for j in (dst.with_name("Cookies-journal"), dst.with_name("Cookies-wal"), dst.with_name("Cookies-shm")):
        if j.exists():
            j.unlink()
    after = fb_session(base)
    if not after or not after["logged"] or after["session_only"]:
        raise ProfileError(f"Đã chép cookie cho '{slug}' nhưng bản chép vẫn chưa có phiên đăng nhập lưu lâu.")
    return {"slug": slug, "since": after["since"], "made_persistent": made}


def import_new(only=None) -> list:
    """Chép profile mới trong Chrome hằng ngày mà chưa có bản chép. Đòi thoát hẳn Chrome hằng ngày.
    only=None → chép TẤT CẢ profile mới; only=set(khoá nguồn, vd {'Profile 11'}) → chỉ chép những cái được chọn."""
    if daily_chrome_running():
        raise ProfileError("Chrome hằng ngày đang chạy — thoát hẳn (Cmd+Q) rồi bấm lại để chép profile mới.")
    reg = load()
    done = []
    for k, v in source_profiles().items():
        if only is not None and k not in only:
            continue
        if not any(r.get("source") == k for r in reg.values()):
            slug = import_profile(k, reg, v.get("name", k))
            done.append({"slug": slug, "name": v.get("name", k).split("|")[0].strip(), "port": reg[slug]["port"]})
    return done


def delete(query: str) -> dict:
    """Xoá hẳn 1 bản chép profile: bỏ khỏi sổ + xoá thư mục Chrome của bản chép trên đĩa.
    KHÔNG đụng Chrome hằng ngày (chỉ xoá trong ROOT). Đang mở cửa sổ Chrome → từ chối. Trả về {slug, name}."""
    reg = load()
    slug = resolve(query, reg)
    if chrome_pids(slug):
        raise ProfileError(f"'{slug}' đang mở cửa sổ Chrome — đóng cửa sổ đó rồi xoá.")
    name = reg.get(slug, {}).get("name", slug).split("|")[0].strip()
    d = ROOT / slug
    if d.resolve().parent != ROOT.resolve():   # chặn slug lạ trỏ ra ngoài ROOT
        raise ProfileError("Đường dẫn profile không hợp lệ — không xoá.")
    shutil.rmtree(d, ignore_errors=True)
    if slug in reg:
        reg.pop(slug)
        save(reg)
    return {"slug": slug, "name": name}


# ---------------------------------------------------------------- CLI

def _cmd_list(a):
    reg = load()
    print(f"Thư mục: {ROOT}\n")
    print(f"{'slug':24} {'cổng':>5}  {'trạng thái':10}  tên hiển thị (gốc)")
    for slug, v in sorted(reg.items(), key=lambda kv: kv[1]["port"]):
        st = "đang mở" if cdp_alive(v["port"]) else ("mở-ko-cổng" if chrome_pids(slug) else "-")
        print(f"{slug:24} {v['port']:>5}  {st:10}  {v['name'].split('|')[0]} ({v.get('source') or 'có sẵn'})")


def _cmd_import(a):
    if daily_chrome_running():
        sys.exit("Chrome hằng ngày đang chạy — thoát hẳn (Cmd+Q) rồi chạy lại để không chép file cookie dở dang.")
    reg = load()
    src = source_profiles()
    if a.all:
        todo = list(src)
    else:
        q = _norm(a.name)
        todo = [k for k, v in src.items() if q in (_norm(k), _norm(v.get("name", "")), _norm(v.get("name", "").split("|")[0]))]
        if not todo:
            sys.exit(f"Không thấy profile '{a.name}' trong Chrome hằng ngày.")
    for i, k in enumerate(todo, 1):
        name = src[k].get("name", k)
        done = any(v.get("source") == k for v in reg.values())
        slug = import_profile(k, reg, name)
        print(f"[{i}/{len(todo)}] {'đã có ' if done else 'chép  '} {k:12} → {slug:24} cổng {reg[slug]['port']}  ({name.split('|')[0]})")


def _cmd_open(a):
    try:
        print(ensure_running(a.name, url=a.url))
    except ProfileError as e:
        sys.exit(str(e))


def _cmd_close(a):
    try:
        print("Đã đóng." if close(a.name) else "Profile không đang mở.")
    except ProfileError as e:
        sys.exit(str(e))


def _cmd_delete(a):
    try:
        r = delete(a.name)
        print(f"Đã xoá bản chép profile: {r['name']} ({r['slug']})")
    except ProfileError as e:
        sys.exit(str(e))


def _cmd_sync(a):
    """sync "<tên>" → chép cookie 1 profile; sync (không tên) → chỉ in báo cáo."""
    if a.name:
        r = sync_cookies(a.name)
        print(f"Đã đồng bộ cookie {r['slug']} — phiên đăng nhập từ {r['since']}")
        return
    for r in sync_names():
        print(f"Đổi tên: {r['old']} → {r['new']} ({r['slug']})")
    rep = cookie_report()
    for k, title in (("sync", "Cần đồng bộ"), ("newer", "Bản chính có phiên mới hơn"),
                     ("both_out", "Cả hai bản đều đăng xuất"),
                     ("no_source", "Bản chính không còn"), ("new", "Profile mới chưa chép")):
        print(f"{title} ({len(rep[k])}):", ", ".join(r["name"] for r in rep[k]) or "—")


def main():
    ap = argparse.ArgumentParser(prog="python -m autocamp.profiles")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(f=_cmd_list)
    p = sub.add_parser("import"); p.add_argument("name", nargs="?"); p.add_argument("--all", action="store_true")
    p.set_defaults(f=_cmd_import)
    p = sub.add_parser("open"); p.add_argument("name"); p.add_argument("--url", default=None); p.set_defaults(f=_cmd_open)
    p = sub.add_parser("close"); p.add_argument("name"); p.set_defaults(f=_cmd_close)
    p = sub.add_parser("delete"); p.add_argument("name"); p.set_defaults(f=_cmd_delete)
    p = sub.add_parser("sync"); p.add_argument("name", nargs="?"); p.set_defaults(f=_cmd_sync)
    a = ap.parse_args()
    if a.cmd == "import" and not (a.all or a.name):
        ap.error("import cần tên profile hoặc --all")
    a.f(a)


if __name__ == "__main__":
    main()
