"""Hàng đợi tạo Page + mời via quản trị — lưu SQLite (data/page_factory.db), tắt máy vẫn còn.

Bảng:
  jobs     mỗi dòng = 1 profile Chrome tạo 1 Page. lane 'main' | 'failed' (hàng lỗi bên dưới).
  grants   mỗi (job, via) = 1 lần mời 1 via chính toàn quyền Page.
  events   nhật ký từng job.
  settings cấu hình (JSON).

Hai pha:
  Pha 1 (tạo Page, tự động):   queued → creating → ready_grant         (tạo xong là đóng Chrome)
  Pha 2 (mời via, người dùng ngồi xác nhận): ready_grant → granting ⇄ waiting_confirm → done
  Lỗi: failed / checkpoint → lane 'failed'. "Thử lại": đã có Page → ready_grant, chưa có → queued.
page_created = 1 ngay khi FB báo đã tạo → không bao giờ tạo trùng Page.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "page_factory.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_slug     TEXT NOT NULL,
    profile_name     TEXT NOT NULL,
    page_name        TEXT NOT NULL,
    category         TEXT NOT NULL,
    lane             TEXT NOT NULL DEFAULT 'main',
    status           TEXT NOT NULL DEFAULT 'queued',
    step             TEXT,
    error            TEXT,
    shot             TEXT,
    attempts         INTEGER NOT NULL DEFAULT 0,
    avatar           TEXT,
    page_profile_id  TEXT,
    delegate_page_id TEXT,
    position         REAL NOT NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS grants (
    job_id     INTEGER NOT NULL,
    via_id     TEXT NOT NULL,
    via_name   TEXT,
    status     TEXT NOT NULL DEFAULT 'pending',
    detail     TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (job_id, via_id)
);
CREATE TABLE IF NOT EXISTS events (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    ts     TEXT NOT NULL,
    msg    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Cột thêm sau (tự ALTER TABLE cho DB cũ)
EXTRA_COLS = {
    "page_created": "INTEGER NOT NULL DEFAULT 0",   # 1 = FB đã báo tạo Page → tuyệt đối không tạo lại
    "page_created_at": "TEXT",                       # thời điểm tạo Page
    "used": "INTEGER NOT NULL DEFAULT 0",            # người dùng đánh dấu Page đã dùng (lên camp…)
    "used_at": "TEXT",
    # Chống tạo trùng khi Thử lại: lần đầu ghi ID các Page CÙNG TÊN đã có sẵn (JSON) + cờ đã bấm nút Tạo Trang.
    # Lần chạy sau thấy cờ đã bấm và có Page cùng tên MỚI (ngoài pre_pages) → dùng Page đó, không tạo lại.
    "pre_pages": "TEXT",
    "create_clicked": "INTEGER NOT NULL DEFAULT 0",
}

BIRDS = [
    "Chim sẻ", "Chim chích chòe", "Chim chích bông", "Chim chào mào", "Chim họa mi", "Chim sơn ca", "Chim khướu",
    "Chim vành khuyên", "Chim sáo nâu", "Chim sáo sậu", "Chim yểng", "Chim bìm bịp", "Chim cu gáy", "Chim cu xanh",
    "Chim bồ câu", "Chim ngói", "Chim én", "Chim yến", "Chim cò trắng", "Chim diệc xám", "Chim vạc", "Chim bói cá",
    "Chim cắt", "Chim diều hâu", "Chim đại bàng", "Chim cú mèo", "Chim gõ kiến", "Chim vẹt", "Chim công", "Chim trĩ",
    "Chim gà lôi", "Chim đa đa", "Chim cun cút", "Chim le le", "Chim vịt trời", "Chim ngỗng trời", "Chim sếu đầu đỏ",
    "Chim hồng hoàng", "Chim chèo bẻo", "Chim chìa vôi", "Chim di", "Chim rẻ quạt", "Chim ác là", "Chim quạ",
    "Chim bách thanh", "Chim khách", "Chim phường chèo", "Chim hút mật", "Chim bông lau", "Chim manh manh",
]

# Tên gợi ý cho profile ixBrowser (FB tiếng Anh) — kiểu B "<chim> Bird {en}" → "Robin Bird One"
BIRDS_EN = [b + " Bird" for b in [
    "Robin", "Blue Jay", "Cardinal", "Goldfinch", "Chickadee", "Sparrow", "Bluebird", "Mockingbird", "Hummingbird",
    "Woodpecker", "Oriole", "Warbler", "Wren", "Finch", "Swallow", "Dove", "Hawk", "Falcon", "Eagle", "Owl",
    "Heron", "Egret", "Crane", "Pelican", "Seagull", "Kingfisher", "Sandpiper", "Puffin", "Flamingo", "Parrot",
    "Canary", "Lark", "Nightingale", "Raven", "Magpie", "Swift", "Tanager", "Bunting", "Nuthatch", "Kestrel",
    "Pheasant", "Quail", "Swan", "Albatross", "Cockatoo", "Kiwi", "Parakeet", "Peacock", "Toucan", "Osprey",
]]

# Cặp tên mặc định (Chrome, ixBrowser). Sau khi lưu, hai danh sách sửa độc lập.
FISH = [
    ("Cá chép", "Common Carp"), ("Cá vàng", "Goldfish"),
    ("Cá trắm cỏ", "Grass Carp"), ("Cá trắm đen", "Black Carp"),
    ("Cá mè trắng", "Silver Carp"), ("Cá mè hoa", "Bighead Carp"),
    ("Cá rô đồng", "Climbing Perch"), ("Cá rô phi", "Tilapia"),
    ("Cá lóc", "Snakehead"), ("Cá trê", "Walking Catfish"),
    ("Cá tra", "Striped Catfish"), ("Cá basa", "Basa"),
    ("Cá tai tượng", "Giant Gourami"), ("Cá sặc rằn", "Snakeskin Gourami"),
    ("Cá bảy màu", "Guppy"), ("Cá betta", "Betta"),
    ("Cá đĩa", "Discus"), ("Cá thần tiên", "Angelfish"),
    ("Cá neon", "Neon Tetra"), ("Cá ngựa vằn", "Zebra Danio"),
    ("Cá rồng", "Arowana"), ("Cá tầm", "Sturgeon"),
    ("Cá hồi Đại Tây Dương", "Atlantic Salmon"), ("Cá hồi vân", "Rainbow Trout"),
    ("Cá chình", "Eel"), ("Cá chẽm", "Barramundi"),
    ("Cá mú", "Grouper"), ("Cá hồng", "Snapper"),
    ("Cá thu", "Mackerel"), ("Cá ngừ vây vàng", "Yellowfin Tuna"),
    ("Cá trích", "Herring"), ("Cá mòi", "Sardine"),
    ("Cá cơm", "Anchovy"), ("Cá đối", "Mullet"),
    ("Cá chim trắng", "Silver Pomfret"), ("Cá bơn", "Flounder"),
    ("Cá kiếm", "Swordfish"), ("Cá buồm", "Sailfish"),
    ("Cá chuồn", "Flying Fish"), ("Cá nóc", "Pufferfish"),
    ("Cá hề", "Clownfish"), ("Cá bướm", "Butterflyfish"),
    ("Cá mó", "Parrotfish"), ("Cá sư tử", "Lionfish"),
    ("Cá đuối manta", "Manta Ray"), ("Cá mập voi", "Whale Shark"),
    ("Cá mập đầu búa", "Hammerhead Shark"), ("Cá mập trắng", "Great White Shark"),
    ("Cá mặt trăng", "Ocean Sunfish"), ("Cá ngựa", "Seahorse"),
]

AFRICAN_WILDLIFE = [
    ("Sư tử", "Lion"), ("Báo hoa mai", "Leopard"),
    ("Báo săn", "Cheetah"), ("Linh miêu tai đen", "Caracal"),
    ("Mèo đồng cỏ châu Phi", "Serval"), ("Mèo chân đen", "Black-Footed Cat"),
    ("Chó hoang châu Phi", "African Wild Dog"), ("Chó rừng lưng đen", "Black-Backed Jackal"),
    ("Cáo tai to", "Bat-Eared Fox"), ("Cáo sa mạc", "Fennec Fox"),
    ("Linh cẩu đốm", "Spotted Hyena"), ("Linh cẩu nâu", "Brown Hyena"),
    ("Lửng mật", "Honey Badger"), ("Cầy vằn", "Banded Mongoose"),
    ("Cầy meerkat", "Meerkat"), ("Cầy hương châu Phi", "African Civet"),
    ("Voi đồng cỏ châu Phi", "African Savanna Elephant"), ("Voi rừng châu Phi", "African Forest Elephant"),
    ("Tê giác trắng", "White Rhinoceros"), ("Tê giác đen", "Black Rhinoceros"),
    ("Hà mã", "Hippopotamus"), ("Hà mã lùn", "Pygmy Hippopotamus"),
    ("Hươu cao cổ", "Giraffe"), ("Hươu đùi vằn", "Okapi"),
    ("Ngựa vằn đồng bằng", "Plains Zebra"), ("Ngựa vằn núi", "Mountain Zebra"),
    ("Trâu rừng châu Phi", "African Buffalo"), ("Lợn bướu", "Warthog"),
    ("Linh dương đầu bò xanh", "Blue Wildebeest"), ("Linh dương đầu bò đen", "Black Wildebeest"),
    ("Linh dương impala", "Impala"), ("Linh dương nhảy", "Springbok"),
    ("Linh dương Thomson", "Thomson's Gazelle"), ("Linh dương Grant", "Grant's Gazelle"),
    ("Linh dương kudu lớn", "Greater Kudu"), ("Linh dương sừng kiếm", "Scimitar-Horned Oryx"),
    ("Linh dương cổ dài", "Gerenuk"), ("Linh dương nước", "Waterbuck"),
    ("Khỉ đột núi", "Mountain Gorilla"), ("Tinh tinh", "Chimpanzee"),
    ("Tinh tinh lùn", "Bonobo"), ("Khỉ đầu chó ô liu", "Olive Baboon"),
    ("Khỉ mặt chó", "Mandrill"), ("Vượn cáo đuôi vòng", "Ring-Tailed Lemur"),
    ("Thú ăn kiến đất", "Aardvark"), ("Nhím mào", "Crested Porcupine"),
    ("Cá sấu sông Nile", "Nile Crocodile"), ("Kỳ đà sông Nile", "Nile Monitor"),
    ("Trăn đá châu Phi", "African Rock Python"), ("Rắn mamba đen", "Black Mamba"),
]

NAME_LISTS = {
    "birds": BIRDS, "birds_en": BIRDS_EN,
    "fish": [vi for vi, en in FISH], "fish_en": [en for vi, en in FISH],
    "african_wildlife": [vi for vi, en in AFRICAN_WILDLIFE],
    "african_wildlife_en": [en for vi, en in AFRICAN_WILDLIFE],
}

RANDOM_CATEGORY = "Ngẫu nhiên"   # job mang giá trị này → bốc 1 hạng mục trong `categories` lúc chạy
CATEGORIES = ["Kinh doanh", "Kinh doanh tại nhà", "Dịch vụ kinh doanh", "Trung tâm kinh doanh", "Mua sắm & bán lẻ",
              "Trung tâm mua sắm", "Dịch vụ mua sắm", "Khu vực mua sắm"]   # đã kiểm tra có trong gợi ý FB 2026-11-09

DEFAULT_SETTINGS = {
    "vias": [
        {"url": "https://www.facebook.com/thien.an.ly.bui", "id": "100075786341305", "name": "Thiên Ân Lý Bùi"},
        {"url": "https://www.facebook.com/profile.php?id=100075615348314", "id": "100075615348314",
         "name": "Lý Viết Khánh"},
    ],
    "category": RANDOM_CATEGORY,   # mặc định ở ô Hạng mục: Ngẫu nhiên hoặc 1 hạng mục cố định
    "categories": CATEGORIES,       # danh sách để chọn / bốc ngẫu nhiên
    "avatar_dir": str(Path.home() / "Desktop" / "Thần tài 2026"),
    # Người dùng chốt 2026-11-09: chạy TUẦN TỰ — mỗi lúc chỉ 1 profile, xong/lỗi là đóng rồi sang profile tiếp.
    "concurrency": 1,        # pha 1: số profile tạo Page cùng lúc
    "prefetch": 0,           # pha 2: số nick chuẩn bị sẵn tới hộp mật khẩu, ngoài nick đang chờ bạn
    "max_windows": 1,        # tổng số Chrome tool được mở cùng lúc (cả 2 pha)
    "start_delay": 10,       # (cũ) giữ để tương thích — dùng start_delay_min/max
    "start_delay_min": 10,   # chờ ngẫu nhiên sau khi mở via, trước khi bắt đầu thao tác (giây)
    "start_delay_max": 20,
    "step_delay_min": 3.5,   # nghỉ ngẫu nhiên trước mỗi thao tác chính (giây); thao tác phụ = 60%
    "step_delay_max": 6.5,
    "type_min_ms": 150,      # gõ chữ: độ trễ ngẫu nhiên RIÊNG cho từng ký tự (ms)
    "type_max_ms": 200,
    "min_free_ram": 20,      # % RAM trống tối thiểu để mở thêm Chrome
    "close_chrome": True,    # đóng Chrome của profile khi xong mỗi pha (chỉ khi tool tự mở)
    "auto_next": True,       # xác nhận xong → tự đưa cửa sổ đang chờ kế tiếp lên
    # Tự nhập mật khẩu khi FB đòi xác thực lại (page_factory/auto_pw.py). Mặc định TẮT.
    # Mật khẩu lấy từ Keychain macOS: service "autocampset-fb", account = slug profile.
    "auto_password": False,
    "name_template": "",
    "max_per_name": 15,      # mỗi tên gợi ý tạo tối đa N Page (một → mười lăm)
    "page_cooldown_days": 6, # nick vừa tạo Page chưa đủ N ngày → cảnh báo trước khi cho tạo Page tiếp (0 = tắt)
    # Tên gợi ý (bấm ô Mẫu tên). Tên dùng hết max_per_name số thì tự ẩn khỏi gợi ý.
    **NAME_LISTS,
}

PHASE1 = ("queued", "creating")
PHASE2 = ("ready_grant", "granting", "waiting_confirm")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
    for name, decl in EXTRA_COLS.items():
        if name not in cols:
            c.execute(f"ALTER TABLE jobs ADD COLUMN {name} {decl}")
    return c


@contextmanager
def db():
    c = _conn()
    try:
        with c:
            yield c
    finally:
        c.close()


# ---------------------------------------------------------------- settings

def get_settings() -> dict:
    out = json.loads(json.dumps(DEFAULT_SETTINGS))
    with db() as c:
        for r in c.execute("SELECT key, value FROM settings"):
            out[r["key"]] = json.loads(r["value"])
    return out


def save_settings(data: dict) -> dict:
    cur = get_settings()
    with db() as c:
        for k, v in data.items():
            if k not in DEFAULT_SETTINGS:
                continue
            if k == "vias":
                old = {x.get("url"): x for x in cur.get("vias", [])}
                clean = []
                for x in v:
                    url = str(x.get("url") or "").strip()
                    if not url:
                        continue
                    prev = old.get(url, {})
                    clean.append({"url": url, "id": x.get("id") or prev.get("id") or "",
                                  "name": x.get("name") or prev.get("name") or ""})
                v = clean
            elif k == "concurrency":
                v = max(1, min(6, int(v)))
            elif k == "prefetch":
                v = max(0, min(3, int(v)))
            elif k == "max_windows":
                v = max(1, min(10, int(v)))
            elif k in ("start_delay_min", "start_delay_max"):
                v = max(0, min(120, int(float(v))))
            elif k in ("type_min_ms", "type_max_ms"):
                v = max(20, min(1000, int(float(v))))
            elif k == "start_delay":
                v = max(0, min(120, int(float(v))))
            elif k in ("step_delay_min", "step_delay_max"):
                v = round(max(0.0, min(30.0, float(v))), 1)
            elif k == "min_free_ram":
                v = max(0, min(60, int(v)))
            elif k in ("close_chrome", "auto_next", "auto_password"):
                v = bool(v)
            elif k == "page_cooldown_days":
                v = max(0, min(60, int(float(v))))
            elif k == "max_per_name":
                v = max(1, min(100, int(v)))
            elif k == "categories" or k in NAME_LISTS:
                seen, clean = set(), []
                for x in (v if isinstance(v, list) else str(v).splitlines()):
                    x = " ".join(str(x).split())
                    if x and x.lower() not in seen:
                        seen.add(x.lower())
                        clean.append(x)
                v = clean
            else:
                v = str(v).strip()
            c.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, json.dumps(v, ensure_ascii=False)))
    return get_settings()


def set_via_identity(url: str, via_id: str, name: str) -> None:
    s = get_settings()
    for v in s["vias"]:
        if v["url"] == url:
            v["id"], v["name"] = via_id, name
    save_settings({"vias": s["vias"]})


# ---------------------------------------------------------------- jobs

JOB_FIELDS = ("id", "profile_slug", "profile_name", "page_name", "category", "lane", "status", "step", "error",
              "shot", "attempts", "avatar", "page_profile_id", "delegate_page_id", "page_created",
              "page_created_at", "used", "used_at", "position", "created_at", "updated_at",
              "pre_pages", "create_clicked")


def _job(r: sqlite3.Row) -> dict:
    return {k: r[k] for k in JOB_FIELDS}


def _top(c) -> float:
    return c.execute("SELECT COALESCE(MAX(position), 0) FROM jobs").fetchone()[0]


def add_jobs(items: list, category: str) -> list:
    created = []
    with db() as c:
        top = _top(c)
        for i, it in enumerate(items, 1):
            now = _now()
            cur = c.execute(
                "INSERT INTO jobs (profile_slug, profile_name, page_name, category, position, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (it["slug"], it["profile_name"], it["page_name"], category, top + i, now, now))
            created.append(cur.lastrowid)
            c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)",
                      (cur.lastrowid, now, f"Thêm vào hàng chờ: Page \"{it['page_name']}\""))
    return created


def import_page(slug: str, profile_name: str, page_name: str, category: str, page_profile_id: str,
                delegate_page_id: str, created_at: str, avatar: str | None = None, note: str = "") -> int:
    """Ghi 1 Page đã tạo ngoài tool vào nhật ký (trạng thái chờ mời via)."""
    with db() as c:
        r = c.execute("SELECT id FROM jobs WHERE page_profile_id = ?", (page_profile_id,)).fetchone()
        if r:
            return r["id"]
        now = _now()
        cur = c.execute(
            "INSERT INTO jobs (profile_slug, profile_name, page_name, category, status, page_created,"
            " page_created_at, page_profile_id, delegate_page_id, avatar, position, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'ready_grant', 1, ?, ?, ?, ?, ?, ?, ?)",
            (slug, profile_name, page_name, category, created_at, page_profile_id, delegate_page_id, avatar,
             _top(c) + 1, created_at, now))
        c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)",
                  (cur.lastrowid, now, f"Nhập vào nhật ký: Page tạo ngoài tool lúc {created_at}. {note}".strip()))
    return cur.lastrowid


def get_job(job_id: int) -> dict | None:
    with db() as c:
        r = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job(r) if r else None


def list_jobs() -> list:
    with db() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY position").fetchall()
    return [_job(r) for r in rows]


def update_job(job_id: int, **fields) -> None:
    if not fields:
        return
    fields["updated_at"] = _now()
    keys = ", ".join(f"{k} = ?" for k in fields)
    with db() as c:
        c.execute(f"UPDATE jobs SET {keys} WHERE id = ?", (*fields.values(), job_id))


def log(job_id: int, msg: str) -> None:
    with db() as c:
        c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)", (job_id, _now(), msg))


def has_event(job_id: int, prefix: str) -> bool:
    """Nhật ký job có dòng bắt đầu bằng `prefix` không (đọc lịch sử của DB cũ chưa có cột mới)."""
    with db() as c:
        return c.execute("SELECT 1 FROM events WHERE job_id = ? AND substr(msg, 1, ?) = ? LIMIT 1",
                         (job_id, len(prefix), prefix)).fetchone() is not None


def events(job_id: int, limit: int = 80) -> list:
    with db() as c:
        rows = c.execute("SELECT ts, msg FROM events WHERE job_id = ? ORDER BY id DESC LIMIT ?",
                         (job_id, limit)).fetchall()
    return [dict(r) for r in rows]


def source_of(slug: str) -> str:
    """Nguồn trình duyệt của profile: 'ix' (ixBrowser, slug 'ix-13') hoặc 'chrome'."""
    return "ix" if str(slug).startswith("ix-") else "chrome"


def next_job(status: str, exclude_slugs: set, sources=None) -> dict | None:
    """Job kế tiếp theo thứ tự hàng chờ; `sources` = {'ix','chrome'} để chỉ lấy job của nguồn đó."""
    with db() as c:
        rows = c.execute("SELECT * FROM jobs WHERE lane = 'main' AND status = ? ORDER BY position",
                         (status,)).fetchall()
    for r in rows:
        if r["profile_slug"] in exclude_slugs:
            continue
        if sources is not None and source_of(r["profile_slug"]) not in sources:
            continue
        return _job(r)
    return None


def count_status(*statuses) -> int:
    q = ",".join("?" * len(statuses))
    with db() as c:
        return c.execute(f"SELECT COUNT(*) FROM jobs WHERE lane = 'main' AND status IN ({q})", statuses).fetchone()[0]


def to_failed(job_id: int, status: str, error: str, shot: str | None = None) -> None:
    """Đẩy job xuống hàng lỗi (cuối danh sách)."""
    with db() as c:
        c.execute("UPDATE jobs SET lane = 'failed', status = ?, error = ?, shot = COALESCE(?, shot), step = NULL,"
                  " position = ?, updated_at = ? WHERE id = ?", (status, error, shot, _top(c) + 1, _now(), job_id))
        c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)", (job_id, _now(), f"LỖI: {error}"))


def retry(job_id: int) -> None:
    with db() as c:
        c.execute("UPDATE jobs SET lane = 'main', status = CASE WHEN page_created = 1 THEN 'ready_grant'"
                  " ELSE 'queued' END, error = NULL, step = NULL, position = ?, updated_at = ?"
                  " WHERE id = ? AND status IN ('failed', 'checkpoint', 'done')", (_top(c) + 1, _now(), job_id))
        c.execute("UPDATE grants SET status = 'pending', detail = NULL WHERE job_id = ? AND status != 'sent'",
                  (job_id,))
        c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)", (job_id, _now(), "Đưa lại vào hàng chờ"))


def rename_profile(slug: str, name: str) -> int:
    """Profile đổi tên trong Chrome → đổi tên hiển thị trên mọi job của profile đó (khoá vẫn là slug)."""
    with db() as c:
        return c.execute("UPDATE jobs SET profile_name = ? WHERE profile_slug = ? AND profile_name != ?",
                         (name, slug, name)).rowcount


def skip_grant(job_id: int) -> bool:
    """Bỏ 1 Page khỏi hàng chờ pha 2 (vd. đã mời tay): chuyển 'ready_grant' → 'done', GIỮ Page trong nhật ký.
    Chỉ tác động job đang chờ (ready_grant), không đụng job đang chạy (granting/waiting_confirm)."""
    with db() as c:
        cur = c.execute("UPDATE jobs SET status = 'done', step = 'Đã bỏ khỏi hàng chờ pha 2 (không mời qua tool)',"
                        " updated_at = ? WHERE id = ? AND lane = 'main' AND status = 'ready_grant'", (_now(), job_id))
        if cur.rowcount:
            c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)",
                      (job_id, _now(), "Bỏ khỏi hàng chờ pha 2"))
    return bool(cur.rowcount)


def requeue_grant(job_id: int) -> bool:
    """Đưa 1 Page (đã tạo) VÀO lại hàng chờ pha 2 từ Nhật ký. Chỉ khi chưa đang chạy; grant chưa 'sent' về 'pending'."""
    with db() as c:
        cur = c.execute("UPDATE jobs SET lane = 'main', status = 'ready_grant', error = NULL,"
                        " step = 'Chờ pha 2 — đưa lại từ Nhật ký', position = ?, updated_at = ?"
                        " WHERE id = ? AND page_created = 1 AND status NOT IN ('granting', 'waiting_confirm')",
                        (_top(c) + 1, _now(), job_id))
        if cur.rowcount:
            c.execute("UPDATE grants SET status = 'pending', detail = NULL WHERE job_id = ? AND status != 'sent'",
                      (job_id,))
            c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)",
                      (job_id, _now(), "Đưa lại vào hàng chờ pha 2"))
    return bool(cur.rowcount)


def delete_job(job_id: int) -> bool:
    """Chỉ xoá được job CHƯA tạo Page (Page đã tạo phải giữ trong nhật ký)."""
    with db() as c:
        cur = c.execute("DELETE FROM jobs WHERE id = ? AND page_created = 0 AND status NOT IN ('creating')",
                        (job_id,))
        if cur.rowcount:
            c.execute("DELETE FROM grants WHERE job_id = ?", (job_id,))
            c.execute("DELETE FROM events WHERE job_id = ?", (job_id,))
    return bool(cur.rowcount)


def rename_job(job_id: int, name: str) -> bool:
    name = name.strip()
    if not name:
        return False
    with db() as c:
        cur = c.execute("UPDATE jobs SET page_name = ?, updated_at = ? WHERE id = ? AND page_created = 0"
                        " AND status != 'creating'", (name, _now(), job_id))
    return bool(cur.rowcount)


def set_used(job_id: int, used: bool) -> bool:
    with db() as c:
        cur = c.execute("UPDATE jobs SET used = ?, used_at = ?, updated_at = ? WHERE id = ? AND page_created = 1",
                        (1 if used else 0, _now() if used else None, _now(), job_id))
        if cur.rowcount:
            c.execute("INSERT INTO events(job_id, ts, msg) VALUES(?, ?, ?)",
                      (job_id, _now(), "Đánh dấu ĐÃ DÙNG" if used else "Đánh dấu CHƯA DÙNG"))
    return bool(cur.rowcount)


def move(job_id: int, direction: int) -> None:
    """Đổi chỗ với job cùng trạng thái kề trên/dưới."""
    with db() as c:
        me = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not me or me["lane"] != "main":
            return
        op, order = ("<", "DESC") if direction < 0 else (">", "ASC")
        other = c.execute(f"SELECT * FROM jobs WHERE lane = 'main' AND status = ? AND position {op} ?"
                          f" ORDER BY position {order} LIMIT 1", (me["status"], me["position"])).fetchone()
        if other:
            c.execute("UPDATE jobs SET position = ? WHERE id = ?", (other["position"], me["id"]))
            c.execute("UPDATE jobs SET position = ? WHERE id = ?", (me["position"], other["id"]))


def recover() -> int:
    """Khởi động lại tool: job đang chạy dở quay về đúng pha (đã lưu cờ tạo Page nên không tạo trùng)."""
    with db() as c:
        cur = c.execute(
            "UPDATE jobs SET status = CASE WHEN page_created = 1 THEN 'ready_grant' ELSE 'queued' END,"
            " step = 'Chạy lại sau khi khởi động lại tool', updated_at = ?"
            " WHERE status IN ('running', 'creating', 'granting', 'waiting_confirm')", (_now(),))
        c.execute("UPDATE grants SET status = 'pending' WHERE status IN ('running', 'waiting_confirm')")
    return cur.rowcount


# ---------------------------------------------------------------- grants

def grants_for(job_id: int) -> dict:
    with db() as c:
        rows = c.execute("SELECT * FROM grants WHERE job_id = ?", (job_id,)).fetchall()
    return {r["via_id"]: dict(r) for r in rows}


def all_grants() -> dict:
    out: dict = {}
    with db() as c:
        for r in c.execute("SELECT * FROM grants"):
            out.setdefault(r["job_id"], []).append(dict(r))
    return out


def set_grant(job_id: int, via_id: str, via_name: str, status: str, detail: str | None = None,
              at: str | None = None) -> None:
    with db() as c:
        c.execute("INSERT INTO grants(job_id, via_id, via_name, status, detail, updated_at) VALUES(?, ?, ?, ?, ?, ?)"
                  " ON CONFLICT(job_id, via_id) DO UPDATE SET via_name = excluded.via_name,"
                  " status = excluded.status, detail = excluded.detail, updated_at = excluded.updated_at",
                  (job_id, via_id, via_name, status, detail, at or _now()))


def used_avatars() -> set:
    with db() as c:
        return {r[0] for r in c.execute("SELECT avatar FROM jobs WHERE avatar IS NOT NULL")}


def existing_page_names() -> set:
    with db() as c:
        return {r[0].strip().lower() for r in c.execute("SELECT page_name FROM jobs")}


def page_history_by_slug() -> dict:
    """slug → {'last_at', 'last_name', 'pending': [tên Page đang chờ tạo]} — theo Nhật ký Page (page_created_at)
    và hàng chờ pha 1. Dùng cho bộ giãn cách thời gian tạo Page theo nick."""
    out: dict = {}
    for j in list_jobs():
        h = out.setdefault(j["profile_slug"], {"last_at": None, "last_name": None, "pending": []})
        if j["page_created"] and j["page_created_at"] and (h["last_at"] is None or j["page_created_at"] > h["last_at"]):
            h["last_at"], h["last_name"] = j["page_created_at"], j["page_name"]
        if not j["page_created"] and j["lane"] == "main" and j["status"] in ("queued", "creating"):
            h["pending"].append(j["page_name"])
    return out
