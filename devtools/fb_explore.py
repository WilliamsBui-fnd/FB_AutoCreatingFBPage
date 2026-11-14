"""Công cụ khám phá giao diện Ads Manager bằng Playwright (dùng khi phát triển worker M4).

Profile Chrome quản lý bởi autocamp/profiles.py (mỗi profile 1 cổng CDP cố định).
Trình duyệt vẫn mở giữa các lệnh. Lệnh sau dùng profile vừa `launch`, hoặc chỉ định bằng -p.

  .venv/bin/python devtools/fb_explore.py launch "TK 36"      # mở / nối profile (tên, slug, "Profile 11")
  .venv/bin/python devtools/fb_explore.py -p TK-37 snap       # thao tác trên profile khác
  .venv/bin/python devtools/fb_explore.py snap                # URL + cây giao diện (aria)
  .venv/bin/python devtools/fb_explore.py snap --dialog       # chỉ hộp thoại / menu đang mở
  .venv/bin/python devtools/fb_explore.py goto <url>
  .venv/bin/python devtools/fb_explore.py click --role button --name "Xuất"
  .venv/bin/python devtools/fb_explore.py press Escape
  .venv/bin/python devtools/fb_explore.py shot <file.png>

An toàn: lệnh click TỪ CHỐI các nút có thể tạo/đăng/xóa/tốn tiền (xem BLOCKED),
trừ khi thêm --force (chỉ dùng khi người dùng đồng ý rõ ràng).
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autocamp import profiles  # noqa: E402

CURRENT = profiles.ROOT / ".current"   # profile dùng gần nhất (ghi bởi `launch`)

# Nút có thể gây thay đổi thật: tạo nháp, đăng, xóa, thanh toán, nhập file...
BLOCKED = re.compile(
    r"(đăng|publish|xác nhận|confirm|xóa|xoá|delete|thanh toán|payment|"
    r"^tạo$|^create$|^tiếp$|^next$|tải lên|upload|^nhập$|^import$|gửi|submit|lưu|save|"
    r"bật|turn on|tắt|turn off|nhân bản|duplicate)",
    re.I,
)


def _cdp(a) -> str:
    name = a.profile or (CURRENT.read_text().strip() if CURRENT.exists() else None)
    if not name:
        sys.exit("Chưa chọn profile: chạy `launch <tên>` hoặc thêm -p <tên>.")
    try:
        return profiles.ensure_running(name)
    except profiles.ProfileError as e:
        sys.exit(str(e))


def _page(pw, a):
    browser = pw.chromium.connect_over_cdp(_cdp(a))
    pages = [p for ctx in browser.contexts for p in ctx.pages]
    fb = [p for p in pages if "facebook.com" in p.url]
    if not (fb or pages):
        sys.exit("Không có tab nào đang mở.")
    return browser, (fb or pages)[-1]


def cmd_launch(a):
    try:
        slug = profiles.resolve(a.name)
        cdp = profiles.ensure_running(slug)
    except profiles.ProfileError as e:
        sys.exit(str(e))
    CURRENT.write_text(slug)
    print(f"Profile {slug} sẵn sàng tại {cdp}")


def cmd_snap(a):
    with sync_playwright() as pw:
        _, page = _page(pw, a)
        print("URL  :", page.url)
        print("Title:", page.title())
        print("-" * 60)
        if a.dialog:
            loc = page.locator('[role="dialog"], [role="menu"], [role="listbox"]')
            n = loc.count()
            if n == 0:
                print("(không có hộp thoại/menu nào đang mở)")
            for i in range(n):
                if loc.nth(i).is_visible():
                    print(f"### {i}")
                    print(loc.nth(i).aria_snapshot()[: a.max])
        else:
            target = page.locator(a.selector) if a.selector else page.locator("body")
            print(target.first.aria_snapshot()[: a.max])


def cmd_goto(a):
    with sync_playwright() as pw:
        _, page = _page(pw, a)
        page.goto(a.url, wait_until="domcontentloaded")
        time.sleep(a.wait)
        print("URL:", page.url)


def cmd_click(a):
    label = a.name or a.text or ""
    if BLOCKED.search(label.strip()) and not a.force:
        sys.exit(f"TỪ CHỐI: '{label}' có thể tạo/đăng/xóa/tốn tiền. Cần người dùng đồng ý (--force).")
    with sync_playwright() as pw:
        _, page = _page(pw, a)
        if a.role:
            loc = page.get_by_role(a.role, name=a.name, exact=a.exact)
        else:
            loc = page.get_by_text(a.text, exact=a.exact)
        n = loc.count()
        if n == 0:
            sys.exit("Không tìm thấy phần tử.")
        if n > 1 and a.nth is None:
            sys.exit(f"Có {n} phần tử khớp — thêm --nth <số>.")
        loc.nth(a.nth or 0).click(timeout=10_000)
        time.sleep(a.wait)
        print("Đã bấm. URL:", page.url)


def cmd_press(a):
    with sync_playwright() as pw:
        _, page = _page(pw, a)
        page.keyboard.press(a.key)
        time.sleep(0.5)
        print("Đã nhấn", a.key)


def cmd_shot(a):
    with sync_playwright() as pw:
        _, page = _page(pw, a)
        page.screenshot(path=a.path)
        print("Đã lưu", a.path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--profile", help="tên/slug profile (mặc định: profile vừa launch)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("launch"); p.add_argument("name"); p.set_defaults(f=cmd_launch)
    p = sub.add_parser("snap"); p.add_argument("--dialog", action="store_true")
    p.add_argument("--selector"); p.add_argument("--max", type=int, default=20000); p.set_defaults(f=cmd_snap)
    p = sub.add_parser("goto"); p.add_argument("url"); p.add_argument("--wait", type=float, default=4)
    p.set_defaults(f=cmd_goto)
    p = sub.add_parser("click"); p.add_argument("--role"); p.add_argument("--name"); p.add_argument("--text")
    p.add_argument("--exact", action="store_true"); p.add_argument("--nth", type=int)
    p.add_argument("--wait", type=float, default=2); p.add_argument("--force", action="store_true")
    p.set_defaults(f=cmd_click)
    p = sub.add_parser("press"); p.add_argument("key"); p.set_defaults(f=cmd_press)
    p = sub.add_parser("shot"); p.add_argument("path"); p.set_defaults(f=cmd_shot)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
