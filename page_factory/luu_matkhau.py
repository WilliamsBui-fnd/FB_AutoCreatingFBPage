"""Lưu mật khẩu nick vào Keychain macOS cho tính năng tự nhập mật khẩu (auto_password).

Chạy:  /Users/mac/Documents/AutoCampSet/.venv/bin/python page_factory/luu_matkhau.py [--chi-thieu] [slug ...]
  - Không có slug → đi lần lượt mọi profile Chrome + ixBrowser.
  - --chi-thieu  → bỏ qua nick đã có mật khẩu trong Keychain.
  - Mỗi nick: gõ mật khẩu (không hiện chữ) rồi Enter. Để trống + Enter = bỏ qua. Gõ "-" = xoá mục đã lưu.
Lưu ở Keychain "login": service "autocampset-fb", account = slug. Script không in / ghi mật khẩu ra đâu.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

import keyring
from keyring.errors import PasswordDeleteError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from autocamp import ix, profiles  # noqa: E402

SERVICE = "autocampset-fb"   # phải trùng KEYCHAIN_SERVICE trong runner.py


def all_slugs() -> list:
    out = [(s, str(p.get("name", s)).split("|")[0].strip()) for s, p in profiles.load().items() if s != "explore"]
    try:
        out += [(p["slug"], p["name"]) for p in ix.list_profiles()]
    except Exception as e:  # sổ ix không đọc được → chỉ làm Chrome
        print(f"(Bỏ qua ixBrowser: {type(e).__name__})")
    return out


def main(argv: list) -> None:
    only_missing = "--chi-thieu" in argv
    wanted = [a for a in argv if not a.startswith("--")]
    items = all_slugs()
    if wanted:
        items = [(s, n) for s, n in items if s in wanted] + [(s, s) for s in wanted if s not in {x for x, _ in items}]
    saved = skipped = 0
    print(f"{len(items)} nick. Để trống + Enter = bỏ qua, '-' = xoá, Ctrl+C = dừng.\n")
    try:
        for i, (slug, name) in enumerate(items, 1):
            has = keyring.get_password(SERVICE, slug) is not None
            if has and only_missing:
                continue
            tag = " [đã có — nhập để thay]" if has else ""
            pw = getpass.getpass(f"[{i}/{len(items)}] {slug} ({name}){tag}: ")
            if pw == "-":
                try:
                    keyring.delete_password(SERVICE, slug)
                    print("   đã xoá")
                except PasswordDeleteError:
                    print("   không có mục để xoá")
            elif pw:
                if getpass.getpass("   nhập lại: ") != pw:
                    print("   ✗ hai lần không khớp — bỏ qua")
                    skipped += 1
                    continue
                keyring.set_password(SERVICE, slug, pw)
                saved += 1
                print("   ✓ đã lưu")
            else:
                skipped += 1
            pw = None
    except KeyboardInterrupt:
        print("\nĐã dừng.")
    print(f"\nĐã lưu {saved}, bỏ qua {skipped}.")


if __name__ == "__main__":
    main(sys.argv[1:])
