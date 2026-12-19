"""Sao lưu dữ liệu tool Tạo Page + sổ hồ sơ ixBrowser — bản Python chạy được cả Windows (thay backup.sh của macOS).

KHÔNG cần tắt tool: DB chép bằng sqlite backup API (bản sao nhất quán kể cả khi tool đang ghi).
Mỗi lần sao lưu tạo <NƠI_LƯU>/<ngày_giờ>/ gồm:
  du_lieu_tao_page.zip   — data/: page_factory.db, pages.db, ảnh lỗi, log
  so_ix_mahoa.zip        — ix_profiles.json trong file zip mã hoá AES-256 (cần pyzipper; thay ảnh đĩa .dmg của macOS)
  HUONG_DAN_KHOI_PHUC.txt
Nơi lưu mặc định: ~/Documents/SaoLuu_TaoPage (đổi bằng biến môi trường TAOPAGE_BACKUP_DIR).

Chạy:  .venv\\Scripts\\python.exe page_factory\\backup.py [--no-ix] [--password-stdin]
Mật khẩu sổ ix gõ trong cửa sổ dòng lệnh (không hiện chữ); để trống → bỏ qua phần sổ ix.
"""

from __future__ import annotations

import getpass
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autocamp import ix  # noqa: E402

DATA = ROOT / "data"
IXSTORE = ix.STORE
DEST_BASE = Path(__import__("os").environ.get("TAOPAGE_BACKUP_DIR", str(Path.home() / "Documents" / "SaoLuu_TaoPage")))


def fail(msg: str):
    print(f"LỖI: {msg}", file=sys.stderr)
    sys.exit(1)


def backup_db(src: Path, dst: Path) -> None:
    s = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=10)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            fail(f"bản sao {src.name} không toàn vẹn: {ok}")
        d.execute("PRAGMA journal_mode=DELETE")   # gộp về 1 file, không kèm -wal/-shm
    finally:
        d.close()
        s.close()


def count(db: Path, sql: str) -> str:
    try:
        con = sqlite3.connect(db)
        try:
            return str(con.execute(sql).fetchone()[0])
        finally:
            con.close()
    except Exception:
        return "?"


def main():
    no_ix = "--no-ix" in sys.argv
    pw_stdin = "--password-stdin" in sys.argv
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    dest = DEST_BASE / stamp
    dest.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # ------------------------------------------------ 1. dữ liệu tool
        tdata = tmp / "data"
        tdata.mkdir()
        for name in ("page_factory.db", "pages.db"):
            if (DATA / name).is_file():
                backup_db(DATA / name, tdata / name)
        if (DATA / "page_factory_shots").is_dir():
            shutil.copytree(DATA / "page_factory_shots", tdata / "page_factory_shots")
        if (DATA / "page_factory.log").is_file():
            shutil.copy2(DATA / "page_factory.log", tdata)
        pages = count(tdata / "page_factory.db", "SELECT COUNT(*) FROM jobs WHERE page_created=1")
        ql = count(tdata / "pages.db", "SELECT COUNT(*) FROM pages")
        with zipfile.ZipFile(dest / "du_lieu_tao_page.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(tdata.rglob("*")):
                if p.is_file() and not p.name.endswith(("-wal", "-shm")):
                    z.write(p, p.relative_to(tmp).as_posix())
        print(f"✅ Dữ liệu tool: {pages} Page trong Nhật ký, {ql} Page trong Quản lý Page")

    # ------------------------------------------------ 2. sổ hồ sơ ix (mã hoá)
    note = "⏭ Bỏ qua sổ hồ sơ ix"
    if not IXSTORE.is_file():
        note = f"⏭ Không thấy sổ hồ sơ ix ({IXSTORE})"
    elif not no_ix:
        try:
            import pyzipper
        except ImportError:
            pyzipper = None
            note = "⚠️ Chưa cài pyzipper → chưa sao lưu sổ ix (pip install pyzipper)"
        if pyzipper:
            if pw_stdin:
                pw = sys.stdin.readline().rstrip("\r\n")
            else:
                pw = getpass.getpass("Đặt mật khẩu cho bản sao lưu SỔ HỒ SƠ ixBrowser (để trống = bỏ qua): ")
                if pw and getpass.getpass("Gõ lại mật khẩu để xác nhận: ") != pw:
                    pw, note = "", "⚠️ Hai lần gõ mật khẩu không khớp → chưa sao lưu sổ ix (chạy lại)"
            if pw:
                out = dest / "so_ix_mahoa.zip"
                with pyzipper.AESZipFile(out, "w", compression=pyzipper.ZIP_DEFLATED,
                                         encryption=pyzipper.WZ_AES) as z:
                    z.setpassword(pw.encode("utf-8"))
                    z.setencryption(pyzipper.WZ_AES, nbits=256)
                    z.write(IXSTORE, IXSTORE.name)
                with pyzipper.AESZipFile(out) as z:   # mở lại bằng đúng mật khẩu, so khớp bản gốc
                    z.setpassword(pw.encode("utf-8"))
                    same = z.read(IXSTORE.name) == IXSTORE.read_bytes()
                n = len(json.loads(IXSTORE.read_text(encoding="utf-8")))
                note = (f"✅ Sổ hồ sơ ix: {n} hồ sơ, zip mã hoá AES-256 (đã mở thử bằng mật khẩu, khớp bản gốc)"
                        if same else "⚠️ Zip sổ ix tạo xong nhưng nội dung không khớp bản gốc — kiểm tra lại")
            elif note == "⏭ Bỏ qua sổ hồ sơ ix":
                note = "⏭ Bỏ qua sổ hồ sơ ix (không đặt mật khẩu)"
            pw = ""
    print(note)

    # ------------------------------------------------ 3. hướng dẫn khôi phục
    (dest / "HUONG_DAN_KHOI_PHUC.txt").write_text(f"""Bản sao lưu tool Tạo Page — {stamp}

KHÔI PHỤC DỮ LIỆU TOOL (Nhật ký Page, hàng chờ, cài đặt, Quản lý Page)
 1. Bấm biểu tượng "Tắt Tạo Page" trên Desktop.
 2. Giải nén du_lieu_tao_page.zip → thư mục data/.
 3. Trong {DATA} xoá page_factory.db-wal và page_factory.db-shm (nếu có),
    rồi chép page_factory.db và pages.db từ bản giải nén đè vào.
 4. Bấm "Tạo Page" để bật lại tool.

KHÔI PHỤC SỔ HỒ SƠ ixBrowser
 1. Mở so_ix_mahoa.zip bằng 7-Zip / WinRAR (zip AES-256), gõ mật khẩu đã đặt lúc sao lưu.
 2. Chép ix_profiles.json vào {IXSTORE.parent}
 Lưu ý: nếu ixBrowser đã cập nhật nhân trình duyệt sau ngày sao lưu, phải capture lại hồ sơ.
""", encoding="utf-8")
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
    print(f"📁 {dest} ({size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
