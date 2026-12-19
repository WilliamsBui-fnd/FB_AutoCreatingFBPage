"""Trích xuất NAME, USER_ID, delegatePageID từ mã nguồn trang Facebook.

Facebook nhúng dữ liệu dạng JSON trong mã nguồn; chữ có dấu được viết dạng
\\uXXXX (Unicode escape, không phải mã hóa) → giải bằng json.loads.

Lưu ý: USER_ID / NAME nằm trong khối dữ liệu của tài khoản ĐANG DÙNG Facebook.
Nếu đang chuyển sang dùng với tư cách Page thì đó là của Page; nếu đang dùng nick
cá nhân thì đó là của nick. Vì vậy có đối chiếu với tiêu đề trang để cảnh báo.

Dùng thử từ dòng lệnh:  python3 page_manager/extract.py [file.html]   (mặc định đọc clipboard)
"""

from __future__ import annotations

import html
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

_JSTR = r'"((?:[^"\\]|\\.)*)"'

DELEGATE_RE = re.compile(r'"delegatePageID"\s*:\s*"(\d+)"')
USER_ID_RE = re.compile(r'"USER_ID"\s*:\s*"(\d+)"')
NAME_RE = re.compile(r'"NAME"\s*:\s*' + _JSTR)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
OG_TITLE_RE = re.compile(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', re.I)
PROFILE_URL_RES = [
    re.compile(r'<meta[^>]+property="og:url"[^>]+content="[^"]*profile\.php\?id=(\d+)', re.I),
    re.compile(r'<link[^>]+rel="canonical"[^>]+href="[^"]*profile\.php\?id=(\d+)', re.I),
    re.compile(r'fb://profile/(\d+)'),
]


def decode_json_string(s: str) -> str:
    """'H\\u1ed7 tr\\u1ee3' → 'Hỗ trợ'."""
    try:
        return json.loads(f'"{s}"')
    except json.JSONDecodeError:
        return s


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.replace("đ", "d").replace("Đ", "D")).strip().casefold()


def _page_title(src: str) -> str | None:
    m = OG_TITLE_RE.search(src)
    if m and m.group(1).strip():
        return html.unescape(m.group(1)).strip()
    m = TITLE_RE.search(src)
    if m:
        title = html.unescape(m.group(1)).strip()
        title = re.sub(r"\s*\|\s*Facebook\s*$", "", title)
        title = re.sub(r"^\(\d+\+?\)\s*", "", title)  # bỏ "(3) " số thông báo
        if title and title.casefold() != "facebook":
            return title
    return None


def _name_near_user_id(src: str) -> str | None:
    m = USER_ID_RE.search(src)
    if not m:
        nm = NAME_RE.search(src)
        return decode_json_string(nm.group(1)) if nm else None
    nm = NAME_RE.search(src, m.end(), m.end() + 1000) or NAME_RE.search(
        src, max(0, m.start() - 1000), m.start()
    )
    return decode_json_string(nm.group(1)) if nm else None


def extract_page_info(src: str) -> dict:
    warnings: list[str] = []

    delegates = _unique(DELEGATE_RE.findall(src))
    user_ids = _unique(USER_ID_RE.findall(src))
    name = _name_near_user_id(src)
    title = _page_title(src)
    url_profile_id = None
    for rx in PROFILE_URL_RES:
        m = rx.search(src)
        if m:
            url_profile_id = m.group(1)
            break

    # delegatePageID
    delegate = delegates[0] if len(delegates) == 1 else None
    if not delegates:
        warnings.append(
            "Không tìm thấy delegatePageID. Có thể là Page kiểu cũ (khi đó USER_ID của Page "
            "cũng chính là Page ID), hoặc mã nguồn chưa đầy đủ (chưa đăng nhập / bị checkpoint)."
        )
    elif len(delegates) > 1:
        warnings.append(
            f"Có nhiều delegatePageID khác nhau: {', '.join(delegates)}. Hãy chọn đúng ID và nhập tay."
        )

    # USER_ID
    user_id = user_ids[0] if user_ids else url_profile_id
    if not user_ids:
        warnings.append("Không tìm thấy USER_ID trong mã nguồn.")
    elif len(user_ids) > 1:
        warnings.append(f"Có nhiều USER_ID khác nhau: {', '.join(user_ids)}. Đang lấy cái đầu tiên.")

    # Đối chiếu: USER_ID/NAME là của tài khoản đang dùng FB, có thể là nick cá nhân
    mismatch = False
    if name and title and _norm(name) != _norm(title):
        mismatch = True
    if user_ids and url_profile_id and user_ids[0] != url_profile_id:
        mismatch = True
    if mismatch:
        warnings.append(
            f"NAME/USER_ID ({name or '?'} / {user_ids[0] if user_ids else '?'}) không khớp với Page đang xem "
            f"({title or '?'}{' / ' + url_profile_id if url_profile_id else ''}). "
            "USER_ID và NAME là của tài khoản ĐANG DÙNG Facebook: có thể bạn chưa chuyển sang dùng "
            "với tư cách Page, nên đây là nick cá nhân. Đã điền theo thông tin của Page đang xem, hãy kiểm tra lại."
        )
        name = title or name
        user_id = url_profile_id or user_id

    if not name:
        name = title
    if not name:
        warnings.append("Không tìm thấy tên Page (NAME).")

    return {
        "name": name,
        "user_id": user_id,
        "delegate_page_id": delegate,
        "delegate_candidates": delegates,
        "user_id_candidates": user_ids,
        "page_title": title,
        "warnings": warnings,
        "source_size": len(src),
    }


def read_clipboard() -> str:
    """Đọc clipboard (macOS: pbpaste; Windows: Win32 API)."""
    if sys.platform == "win32":
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from autocamp.osutil import read_clipboard as _read
        return _read()
    return subprocess.run(
        ["pbpaste"], capture_output=True, env={"LANG": "en_US.UTF-8"}
    ).stdout.decode("utf-8", errors="replace")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8", errors="replace") as f:
            text = f.read()
    else:
        text = read_clipboard()
    print(json.dumps(extract_page_info(text), ensure_ascii=False, indent=2))
