"""Thao tác Facebook bằng Playwright (async) cho tool tạo Page + cấp quyền — SONG NGỮ Việt / Anh.

Nick Chrome hiển thị FB tiếng Việt; profile ixBrowser giả lập en-US nên FB tiếng Anh. Mọi chữ trên giao diện
nằm trong bảng `T` (mỗi mục: các biến thể Việt + Anh); thao tác tra qua `rx()` / `has()` nên tự chạy với cả hai.
Chữ đã kiểm chứng tận mắt: tiếng Việt (2026-11-09…10), tiếng Anh (menu tài khoản, form tạo Page, hạng mục —
2026-11-10, ix #13). Chữ tiếng Anh còn lại điền theo cách FB thường ghi, chỉnh lại khi gặp thực tế.

- Cookie `c_user` = ID nick cá nhân; `i_user` = ID trang cá nhân của Page khi đang ở danh nghĩa Page.
- Tạo Page: /pages/create → tên + hạng mục → "Tạo Trang/Create Page" → (màn chọn loại Trang) → trình hướng dẫn.
- Cấp quyền: /settings/?tab=profile_access → Thêm mới/Add New → … → FB đòi mật khẩu → NGƯỜI DÙNG tự xác nhận.
Tool KHÔNG bao giờ nhập/chọn mật khẩu.
"""

from __future__ import annotations

import asyncio
import json
import random
import re

FB = "https://www.facebook.com"
BLOCK_URL = re.compile(r"/checkpoint|/login|/two_step_verification|/recover|/confirmemail", re.I)

# ---------------------------------------------------------------- chữ giao diện (Việt + Anh)
T = {
    "avatar_btn": ["Trang cá nhân của bạn", "Account, your profile", "Your profile"],
    "logout": ["Đăng xuất", "Log out", "Log Out"],
    "see_all": ["Xem tất cả trang cá nhân", "See all profiles"],
    "see_more_pages": ["Xem thêm trang", "See more Pages", "See more pages", "See more"],
    "switch_to": ["Chuyển sang {}", "Switch to {}"],
    "switch_now": ["Chuyển ngay", "Switch now", "Switch Now", "Switch"],
    "welcome": ["Chào mừng bạn đến với Trang mới", "Welcome to your new Page"],
    "use_page": ["Dùng Trang", "Use Page"],
    "add_avatar": ["Thêm ảnh đại diện", "Add profile picture", "Add Profile Picture", "Add a profile picture"],
    "choose_avatar": ["Chọn ảnh đại diện", "Choose profile picture", "Choose Profile Picture"],
    "upload": ["Tải ảnh lên", "Upload photo", "Upload Photo"],
    "crop": ["Cắt ảnh", "Crop"],
    "save": ["Lưu", "Save"],
    "create_title": ["Tạo Trang", "Create a Page", "Create Page"],
    "name_label": ["Tên Trang", "Page name"],
    "category_label": ["Tìm kiếm hạng mục", "Hạng mục", "Category"],
    "create_btn": ["Tạo Trang", "Create Page"],
    "created": ["Thành công! Bạn đã tạo", "Đã tạo xong Trang", "Chọn loại Trang",
                "You've created", "You created", "Your Page has been created", "Page created",
                "Choose a Page type", "Choose your Page type", "Select a Page type"],
    "page_type_screen": ["Chọn loại Trang", "Choose a Page type", "Choose your Page type", "Select a Page type",
                         "Choose Page type"],
    "business": ["Doanh nghiệp", "Business"],
    "creator": ["Người sáng tạo nội dung", "Creator", "Content creator"],
    "hours": ["Giờ mở cửa", "Hours", "Opening hours"],
    "always_open": ["Luôn mở cửa", "Always open", "Always Open"],
    "next": ["Tiếp", "Next"],
    "continue": ["Tiếp tục", "Continue"],
    "skip": ["Bỏ qua", "Skip"],
    "done": ["Xong", "Done"],
    "pin": ["mã PIN", "PIN"],
    # Hộp "chế độ ngủ / giờ yên lặng" (nick bật giờ nghỉ — hiện ban đêm, che toàn trang) → bấm OK
    "sleep_mode": ["Bạn đang ở chế độ ngủ", "chế độ ngủ", "Đã đến lúc đóng Facebook",
                   "You're in sleep mode", "sleep mode", "Quiet mode is on", "quiet mode", "time to close Facebook"],
    "ok": ["OK", "Ok", "Đã hiểu", "Got it"],
    "pin_close": ["Đóng", "Để sau", "Lúc khác", "Không phải bây giờ", "Bỏ qua", "Close", "Not now", "Not Now",
                  "Later", "Skip"],
    "chats": ["Đoạn chat", "Chats"],
    "grant_page": ["Người có quyền truy cập trên Facebook", "People with Facebook access"],
    "add_new": ["Thêm mới", "Add New", "Add new"],
    # Lời mời chưa được chấp nhận vẫn hiện trong danh sách quyền truy cập, kèm dòng này
    "invite_pending": ["Lời mời sẽ hết hạn", "Lời mời đang chờ", "Invitation expires", "Invite expires",
                       "invitation will expire", "Pending invitation", "Invitation pending"],
    "full_control": ["toàn quyền kiểm soát", "full control"],
    "give_access": ["Cấp quyền truy cập", "Give access", "Give Access"],
    "wrong_pw": ["không đúng", "chưa chính xác", "incorrect", "wasn't right", "isn't right"],
    "blocked": ["Tài khoản của bạn đã bị khóa", "Chúng tôi đã đình chỉ", "Tài khoản của bạn đã bị vô hiệu hóa",
                "Xác nhận danh tính", "Bảo mật tài khoản của bạn",
                "Your account has been locked", "We suspended your account", "Your account has been disabled",
                "Confirm your identity", "Secure your account"],
}
STEP_RE = re.compile(r"(?:Bước|Step)\s+(\d+)\s*(?:/|of)\s*(\d+)", re.I)
VALID_RE = re.compile(r"(Giá trị nhập là .* hợp lệ|is a valid|is valid)", re.I)

# Hạng mục: tên Việt → tên trên FB tiếng Anh (đã gõ thử trên ix #13, 2026-11-10)
CATEGORY_EN = {
    "Kinh doanh": "Business", "Kinh doanh tại nhà": "Home Businesses", "Dịch vụ kinh doanh": "Business service",
    "Trung tâm kinh doanh": "Business Center", "Mua sắm & bán lẻ": "Shopping & retail",
    "Trung tâm mua sắm": "Shopping Mall", "Dịch vụ mua sắm": "Shopping Service", "Khu vực mua sắm": "Shopping District",
}


def rx(key: str, fill: str | None = None, exact: bool = True) -> re.Pattern:
    """Regex khớp bất kỳ biến thể nào của T[key] (exact = cả chuỗi, ngược lại = bắt đầu bằng)."""
    alts = [re.escape(v.format(fill) if fill is not None else v) for v in T[key]]
    return re.compile("^(?:" + "|".join(alts) + (")$" if exact else ")"), re.I)


def has(txt: str, key: str) -> bool:
    return any(v.lower() in txt.lower() for v in T[key])


def text_loc(scope, key: str):
    """Locator phần tử có chữ đúng bằng 1 biến thể của T[key]."""
    return scope.get_by_text(rx(key))


def btn_loc(scope, key: str, fill: str | None = None):
    return scope.get_by_role("button", name=rx(key, fill))


def menu_ctrl(scope, key: str, fill: str | None = None):
    """Phần tử BẤM ĐƯỢC trong menu tài khoản. FB đổi vai các mục menu theo thời gian: lúc role="button",
    lúc "menuitem"/"link" → chỉ bắt đúng button sẽ trượt (vd. 13/4 Via Cổ 2, job #173: menu mở sẵn, có "Đăng xuất"
    nhưng btn_loc(logout)=0 → timeout 15s). Khớp cả ba vai để bền với mọi phiên bản."""
    r = rx(key, fill)
    return (scope.get_by_role("button", name=r)
            .or_(scope.get_by_role("menuitem", name=r))
            .or_(scope.get_by_role("link", name=r)))


def dialog_with(page, key: str):
    return page.locator('div[role="dialog"]').filter(has_text=re.compile("|".join(map(re.escape, T[key])), re.I))


# Nhật ký của job đang chạy (runner gán) — để các bước tự đóng popup ghi lại được
ACTIVE_LOG = None


async def dismiss_blocking_popups(page, log=None) -> bool:
    """Đóng các hộp che toàn trang không cần quyết định gì: "Bạn đang ở chế độ ngủ" (giờ yên lặng, ban đêm) → OK.
    Gọi sau mỗi lần mở trang và trước thao tác chính (hộp có thể bật giữa chừng khi tới giờ ngủ)."""
    log = log or ACTIVE_LOG
    closed = False
    for _ in range(3):
        dlg = dialog_with(page, "sleep_mode")
        hit = None
        for i in range(await dlg.count()):
            if await dlg.nth(i).is_visible():
                hit = dlg.nth(i)
                break
        if hit is None:
            return closed
        btn = btn_loc(hit, "ok")
        if not await btn.count():
            return closed
        try:
            await btn.first.click(timeout=5000)
        except Exception:
            await btn.first.evaluate("e => e.click()")
        closed = True
        if log:
            log("Đóng hộp \"Bạn đang ở chế độ ngủ\" (OK)")
        await page.wait_for_timeout(1200)
    return closed


# Kiểm soát tốc độ: nghỉ ngẫu nhiên PACE[0]–PACE[1] giây trước mỗi thao tác chính (runner đặt từ Cài đặt).
PACE = [1.5, 3.5]


async def pause(page, factor: float = 1.0) -> None:
    lo, hi = PACE
    if hi > 0:
        await page.wait_for_timeout(int(random.uniform(lo, max(lo, hi)) * factor * 1000))


TYPE_MS = [150, 200]   # runner gán từ Cài đặt


async def type_human(page, locator, text: str) -> None:
    """Gõ như người: mỗi ký tự một độ trễ ngẫu nhiên riêng TYPE_MS[0]–TYPE_MS[1] ms (ô phải đang được focus)."""
    await locator.focus()
    lo, hi = TYPE_MS
    for ch in text:
        await page.keyboard.type(ch)
        await page.wait_for_timeout(random.randint(lo, max(lo, hi)))


def type_delay() -> int:
    """Gõ chữ như người: 70–160 ms mỗi ký tự."""
    return random.randint(70, 160)


class Blocked(Exception):
    """Nick bị checkpoint / đăng xuất — dừng nick, không tự xử lý."""


class StepError(Exception):
    pass


# ---------------------------------------------------------------- tiện ích

async def cookies(page) -> dict:
    return {c["name"]: c["value"] for c in await page.context.cookies(FB)}


async def check_blocked(page) -> None:
    if BLOCK_URL.search(page.url):
        raise Blocked(f"Nick bị chặn / cần đăng nhập ({page.url.split('?')[0]})")
    ck = await cookies(page)
    if not ck.get("c_user"):
        raise Blocked("Nick đã đăng xuất (không có cookie c_user)")
    try:
        body = await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return
    for t in T["blocked"]:
        if t in body[:3000]:
            raise Blocked(f"Facebook báo: {t}")


async def goto(page, url: str, wait_ms: int = 4000) -> None:
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(wait_ms)
    await check_blocked(page)
    await dismiss_blocking_popups(page)


async def click_center(page, locator) -> None:
    """Bấm chuột vào giữa phần tử (dùng khi lớp bọc chặn cú bấm thường)."""
    await pause(page, 0.6)
    await locator.evaluate("e => e.scrollIntoView({block: 'center'})")
    await page.wait_for_timeout(400)
    bb = await locator.bounding_box()
    if not bb:
        raise StepError("Không thấy phần tử để bấm")
    await page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)


async def profile_identity(page, url: str) -> tuple:
    """(id, tên) của 1 trang cá nhân. FB đổi cấu trúc JSON theo thời gian (vd. 2026-12-26 job #172/#174:
    trang tải xong nhưng regex `profile_owner` cũ trượt → 'Không đọc được ID/tên'). Dùng nhiều nguồn bền:
    tên từ og:title / <title>, ID từ ?id= / fb://profile/<id> / userID — chạy cho cả URL dạng id lẫn username."""
    import html as _html
    await goto(page, url)
    try:
        await page.bring_to_front()   # tab nền không dựng layout → getBoundingClientRect rỗng → đọc tên trượt
    except Exception:
        pass
    doc = await page.content()
    m = re.search(r'"profile_owner":\{"id":"(\d+)","name":"((?:[^"\\]|\\.)*)"', doc)
    if m:
        return m.group(1), json.loads(f'"{m.group(2)}"')
    # ID: ưu tiên ?id= trong URL, rồi deep-link fb://profile/<id>, rồi các khoá JSON hay gặp
    pid = None
    mu = re.search(r'[?&]id=(\d+)', url)
    if mu:
        pid = mu.group(1)
    if not pid:
        for pat in (r'"profile_owner":\{"id":"(\d+)"', r'fb://profile/(\d+)',
                    r'"__isActor":"User","id":"(\d+)"', r'"profile_id":"(\d+)"', r'"userID":"(\d+)"'):
            mm = re.search(pat, doc)
            if mm:
                pid = mm.group(1); break
    # Tên: og:title (cả 2 thứ tự thuộc tính) → tên hiển thị TO NHẤT ở đầu trang hồ sơ (bền nhất; FB thường
    # KHÔNG đặt tên vào og:title/<title> khi tab chạy nền — tiêu đề giữ nguyên "(n) Facebook").
    name = None
    for pat in (r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']*)',
                r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+property=["\']og:title["\']'):
        mo = re.search(pat, doc)
        if mo and mo.group(1).strip().lower() != "facebook":
            name = _html.unescape(mo.group(1)).strip(); break
    if not name:
        for _ in range(4):   # ngay sau khi tải thường có ngay; tab nguội thì thử lại vài lần (KHÔNG cuộn — cuộn làm FB ảo hoá header)
            try:
                # Tên = phần tử font TO NHẤT trong vùng hồ sơ, ở TRÊN cùng (tie-break theo top nhỏ nhất). KHÔNG giới
                # hạn top: nick không có ảnh bìa thì tên bị đẩy xuống thấp (vd. Sidibé Aïchatou, job #184) — ngưỡng
                # top<500 cũ làm trượt. Bài viết chỉ ~15px nên không nhầm với tên (~28-34px).
                name = await page.evaluate(r"""() => {
                  const main = document.querySelector('[role=main]') || document.body;
                  let best = null, size = 0, bestTop = 1e9;
                  for (const e of main.querySelectorAll('h1,h2,span,div')) {
                    const t = e.innerText && e.innerText.trim();
                    if (!t || t.length < 2 || t.length > 60 || t.includes('\n')) continue;
                    const r = e.getBoundingClientRect();
                    if (r.width < 40 || r.top < -200) continue;
                    const fs = parseFloat(getComputedStyle(e).fontSize) || 0;
                    if (fs > size || (fs === size && r.top < bestTop)) { size = fs; best = t; bestTop = r.top; }
                  }
                  return best;
                }""")
            except Exception:
                name = None
            if name and name.strip():
                name = name.strip(); break
            await page.wait_for_timeout(700)
        else:
            name = (name or "").strip() or None
    if name:
        # FB gắn tên phụ/biệt danh trong ngoặc cạnh tên (vd. "Mi Undestrois (batman)", job #186) — menu chuyển trang
        # chỉ có "Mi Undestrois" → bỏ "(...)" ở cuối + gộp khoảng trắng để khớp đúng danh sách chuyển trang.
        name = re.sub(r'\s*\([^()]*\)\s*$', '', name)
        name = re.sub(r'\s+', ' ', name).strip() or None
    if pid and name:
        return pid, name
    raise StepError(f"Không đọc được ID/tên từ {url} (id={pid!r}, tên={name!r})")


def _account_menu(page):
    # Menu tài khoản = hộp thoại có nút "Đăng xuất/Log out" (KHÔNG lấy .last: khung Messenger cũng là role=dialog)
    return dialog_with(page, "logout").last


async def open_account_menu(page):
    """Mở menu ảnh đại diện và CHỜ nó tải xong (lúc đầu menu chỉ là khung xám)."""
    sel = ", ".join(f'div[role="banner"] [aria-label="{a}"]' for a in T["avatar_btn"])
    await page.locator(sel).first.click(timeout=15000)
    for _ in range(30):
        await page.wait_for_timeout(500)
        dlg = _account_menu(page)
        if await dlg.count() and (await menu_ctrl(dlg, "logout").count() or await text_loc(dlg, "logout").count()):
            await page.wait_for_timeout(500)
            return dlg
    raise StepError("Menu ảnh đại diện không tải xong sau 15s")


ANY_PAGE = "any-page"


def _acting_as(ck: dict):
    return ck.get("i_user") if ck.get("i_user") and ck.get("i_user") != ck.get("c_user") else None


async def switch_to(page, name: str, expect_i_user) -> str | None:
    """Chuyển sang trang cá nhân / Page có tên `name` qua menu ảnh đại diện. Trả về i_user sau khi chuyển.
    expect_i_user: ID Page mong đợi | None = về nick cá nhân | ANY_PAGE = Page bất kỳ."""
    if not page.url.startswith(FB) or "/pages/create" in page.url or "/settings" in page.url:
        await goto(page, FB + "/")
    before = _acting_as(await cookies(page))
    dlg = await open_account_menu(page)
    btn = menu_ctrl(dlg, "switch_to", name)
    if not await btn.count():
        await menu_ctrl(dlg, "see_all").first.click(timeout=8000)
        btn = None
        for i in range(24):
            await page.wait_for_timeout(500)
            lst = page.locator('div[role="dialog"]').filter(has_text=name).last
            cand = lst.get_by_text(name, exact=True)
            if not await cand.count():   # nới: khớp mục BẮT ĐẦU bằng tên (phòng còn tên phụ/hậu tố trong danh sách)
                cand = lst.get_by_text(re.compile("^" + re.escape(name)))
            if await cand.count():
                btn = cand
                break
            more = text_loc(lst, "see_more_pages")
            if i % 4 == 3 and await more.count():  # danh sách chỉ hiện ~10 trang đầu
                await more.first.click()
        if btn is None:
            await page.keyboard.press("Escape")
            raise StepError(f"Không thấy \"{name}\" trong danh sách chuyển trang cá nhân")
    await pause(page, 0.6)
    await btn.first.click(timeout=10000)
    for _ in range(20):
        await page.wait_for_timeout(1000)
        cur = _acting_as(await cookies(page))
        ok = (cur is not None and cur != before) if expect_i_user == ANY_PAGE else cur == expect_i_user
        if ok:
            await page.wait_for_timeout(2000)
            return cur
    raise StepError(f"Đã bấm chuyển sang \"{name}\" nhưng Facebook chưa chuyển")


async def list_my_pages(page, log=None) -> list:
    """Mọi Page nick đang quản lý: [(id trang, tên, delegate ID)], đọc từ /pages/?category=your_pages
    (dữ liệu JSON — không phụ thuộc ngôn ngữ). Phải ở nick cá nhân → tự chuyển về nếu cần."""
    if _acting_as(await cookies(page)):
        await ensure_personal(page, log or (lambda m: None))
    await goto(page, FB + "/pages/?category=your_pages", 6000)
    html = await page.content()
    out = []
    for seg in html.split('{"profile":{"is_profile_plus":true,"id":"')[1:]:
        m = re.match(r'(\d+)","name":"((?:[^"\\]|\\.)*)"', seg)
        if not m:
            continue
        dp = re.search(r'"delegate_page_id":"(\d+)"', seg.split('{"profile":', 1)[0])
        out.append((m.group(1), json.loads(f'"{m.group(2)}"'), dp.group(1) if dp else None))
    return out


async def find_page_by_name(page, name: str, log, exclude_ids=()) -> tuple:
    """(ID trang, delegate ID) của Page tên `name` (mới nhất, bỏ qua exclude_ids). Không thấy → StepError."""
    log(f"Tìm Page \"{name}\" trong danh sách Page của nick để lấy ID")
    found = [(pid, dp) for pid, nm, dp in await list_my_pages(page, log)
             if nm.strip() == name.strip() and pid not in exclude_ids]
    if not found:
        raise StepError(f"Không thấy Page \"{name}\" trong danh sách Page của nick")
    pid, dp = max(found, key=lambda x: int(x[0]))  # ID trang tăng dần theo thời gian tạo
    return pid, dp


async def ensure_personal(page, log) -> str:
    """Đảm bảo đang dùng nick cá nhân (không phải danh nghĩa Page). Trả về tên nick."""
    ck = await cookies(page)
    me = ck.get("c_user")
    my_id, my_name = await profile_identity(page, f"{FB}/profile.php?id={me}")
    i_user = _acting_as(ck)
    if i_user:
        log(f"Đang ở danh nghĩa Page (i_user {i_user}) → chuyển về nick cá nhân {my_name}")
        await switch_to(page, my_name, None)
    return my_name


async def ensure_acting_as_page(page, page_name: str, page_profile_id: str, log) -> None:
    ck = await cookies(page)
    if ck.get("i_user") != page_profile_id:
        log(f"Chuyển sang danh nghĩa Page \"{page_name}\"")
        try:
            await switch_to(page, page_name, page_profile_id)
        except StepError as e:  # Page bỏ dở thiết lập thường không có trong menu → mở trang Page, bấm "Chuyển ngay"
            log(f"{e} → mở trang Page và bấm \"Chuyển ngay / Switch now\"")
            await switch_via_page_profile(page, page_profile_id)
    await dismiss_page_popups(page, log)


async def switch_via_page_profile(page, page_profile_id: str) -> None:
    await goto(page, f"{FB}/profile.php?id={page_profile_id}", 5000)
    btn = btn_loc(page.locator('div[role="main"]').last, "switch_now")
    if not await btn.count():
        raise StepError("Trang Page không có nút \"Chuyển ngay / Switch now\" (nick không quản lý Page này?)")
    await pause(page, 0.6)
    try:
        await btn.first.click(timeout=8000)
    except Exception:
        await btn.first.evaluate("e => e.click()")
    for _ in range(20):
        await page.wait_for_timeout(1000)
        if _acting_as(await cookies(page)) == page_profile_id:
            await page.wait_for_timeout(2000)
            return
    raise StepError("Đã bấm \"Chuyển ngay\" nhưng Facebook chưa chuyển sang Page")


async def dismiss_page_popups(page, log=None) -> None:
    """Hộp "Chào mừng bạn đến với Trang mới / Welcome to your new Page" che các nút → bấm "Dùng Trang / Use Page"
    (giữ mặc định: bật thông báo Trang, tắt email marketing)."""
    for _ in range(3):
        w = dialog_with(page, "welcome")
        if not await w.count():
            return
        await btn_loc(w.last, "use_page").click(timeout=10000)
        if log:
            log("Đóng hộp \"Chào mừng Trang mới\" (Dùng Trang)")
        await page.wait_for_timeout(2000)


async def set_page_avatar_if_missing(page, page_profile_id: str, avatar: str | None, log) -> bool:
    """Bù avatar khi trình hướng dẫn bị bỏ dở: trang Page còn mục "Thêm ảnh đại diện" → Tải ảnh lên → Lưu.
    Phải đang ở danh nghĩa Page. Trả về True nếu đã tải avatar."""
    await goto(page, f"{FB}/profile.php?id={page_profile_id}", 5000)
    await dismiss_page_popups(page, log)
    main = page.locator('div[role="main"]').last
    item = text_loc(main, "add_avatar")
    if not await item.count():
        return False
    if not avatar:
        log("Page chưa có avatar nhưng thư mục ảnh trống — bỏ qua")
        return False
    log(f"Page chưa có avatar → tải {avatar.rsplit('/', 1)[-1]}")
    await item.first.click(timeout=10000)
    dlg = dialog_with(page, "choose_avatar").last
    await btn_loc(dlg, "upload").wait_for(timeout=15000)
    async with page.expect_file_chooser(timeout=15000) as fc:
        await btn_loc(dlg, "upload").click()
    await (await fc.value).set_files(avatar)
    crop = dialog_with(page, "crop").last
    await btn_loc(crop, "save").wait_for(timeout=30000)
    await btn_loc(crop, "save").click()
    for _ in range(40):
        await page.wait_for_timeout(1000)
        if not await dialog_with(page, "crop").count():
            log("Đã lưu avatar Page")
            return True
    raise StepError("Bấm Lưu avatar nhưng hộp cắt ảnh không đóng sau 40s")


# ---------------------------------------------------------------- tạo Page

def _step_no(text: str):
    m = STEP_RE.search(text)
    return (int(m.group(1)), int(m.group(2))) if m else None


async def _panel_text(page) -> str:
    return await page.locator("body").inner_text()


async def _click_button(page, key: str) -> bool:
    btn = btn_loc(page, key)
    if not await btn.count():
        return False
    b = btn.first
    for _ in range(60):  # nút có thể đang quay (đang lưu ảnh…)
        if await b.is_enabled() and await b.get_attribute("aria-disabled") != "true":
            break
        await page.wait_for_timeout(1000)
    await pause(page)
    await dismiss_blocking_popups(page)
    await b.click(timeout=15000)
    return True


async def _wait_step_change(page, old) -> str:
    for _ in range(60):
        await page.wait_for_timeout(1000)
        txt = await _panel_text(page)
        if _step_no(txt) != old or "/pages/create" not in page.url:
            return txt
    raise StepError(f"Kẹt ở bước {old[0]}/{old[1]} của trình tạo Page")


async def _error_text(page) -> str:
    parts = []
    for sel in ('[role="alert"]', 'div[role="dialog"]'):
        loc = page.locator(sel)
        for i in range(min(await loc.count(), 3)):
            t = (await loc.nth(i).inner_text()).strip()
            if not t or any(c in t[:20] for c in T["chats"]) or VALID_RE.search(t):
                continue  # khung Messenger / thông báo hợp lệ cho trình đọc màn hình — không phải lỗi
            parts.append(t[:300])
    return " | ".join(parts)


async def _pick_option(page, wanted: list) -> object | None:
    """Option trong danh sách gợi ý có chữ đúng bằng 1 trong `wanted` (không phân biệt hoa thường)."""
    low = [w.lower() for w in wanted]
    for _ in range(15):
        await page.wait_for_timeout(700)
        opts = page.locator('[role="option"]')
        for i in range(await opts.count()):
            if (await opts.nth(i).inner_text()).strip().lower() in low:
                return opts.nth(i)
    return None


async def submit_create_form(page, name: str, category: str, log) -> None:
    """Điền form Tạo Trang và bấm Tạo. Trả về khi FB báo đã tạo (trình hướng dẫn hiện ra).
    Lỗi → StepError (Page CHƯA được tạo)."""
    await goto(page, FB + "/pages/create", 6000)
    txt = await _panel_text(page)
    if not has(txt, "create_title"):
        raise StepError("Không mở được trang Tạo Trang: " + txt[:200].replace("\n", " "))
    english = await page.get_by_label(rx("name_label", exact=False)).count() and \
        not await page.get_by_label(re.compile(r"^Tên Trang")).count()
    cat_ui = CATEGORY_EN.get(category, category) if english else category
    log(f"Điền tên \"{name}\", hạng mục \"{cat_ui}\"" + (" (giao diện tiếng Anh)" if english else ""))
    name_box = page.get_by_label(rx("name_label", exact=False)).first
    await pause(page)
    await dismiss_blocking_popups(page)
    await name_box.click(timeout=15000)
    await name_box.fill("")
    await type_human(page, name_box, name)
    await page.wait_for_timeout(1500)
    cat = page.get_by_label(rx("category_label", exact=False)).first
    await pause(page)
    await cat.click(timeout=15000)
    await type_human(page, cat, cat_ui)
    opt = await _pick_option(page, [cat_ui, category])
    if not opt:
        raise StepError(f"Không có hạng mục \"{cat_ui}\" trong gợi ý")
    await pause(page, 0.6)
    await opt.click()
    await page.wait_for_timeout(1500)

    create = btn_loc(page, "create_btn").last
    if await create.get_attribute("aria-disabled") == "true":
        raise StepError("Nút Tạo Trang bị khoá (tên Page không hợp lệ?) " + await _error_text(page))
    await pause(page)
    await dismiss_blocking_popups(page)
    await create.click(timeout=15000)
    log("Đã bấm Tạo Trang, chờ Facebook xử lý")
    for _ in range(45):
        await page.wait_for_timeout(1000)
        await check_blocked(page)
        txt = await _panel_text(page)
        if created_marker(txt) or await _page_type_radios(page):
            return
    err = await _error_text(page)
    raise StepError("Không tạo được Page" + (f": {err}" if err else " (không thấy trình hướng dẫn sau 45s)"))


def created_marker(txt: str) -> bool:
    """FB đã tạo Page chưa: trình hướng dẫn "Bước/Step N/5" hoặc màn chọn loại Trang."""
    return bool(_step_no(txt)) or has(txt, "created")


async def _page_type_radios(page) -> bool:
    """Màn chọn loại Trang nhận theo 2 nút radio Doanh nghiệp/Business + Người sáng tạo/Creator."""
    return bool(await page.get_by_role("radio", name=rx("business", exact=False)).count()
                and await page.get_by_role("radio", name=rx("creator", exact=False)).count())


async def close_covering_popups(page, log=None) -> None:
    """Đóng popup hay che nút (hộp "Tạo mã PIN" Messenger, "Chào mừng Trang mới"…). Không bấm Escape."""
    await dismiss_page_popups(page, log)
    await dismiss_blocking_popups(page, log)
    for d in await dialog_with(page, "pin").all():
        if not await d.is_visible():
            continue
        btn = btn_loc(d, "pin_close")
        if await btn.count() and await btn.first.is_visible():
            await btn.first.click(timeout=5000)
            if log:
                log("Đóng popup mã PIN Messenger")
            await page.wait_for_timeout(1000)


async def press_next(page, log) -> bool:
    """Bấm Tiếp/Next hoặc Tiếp tục/Continue. Bị popup che → bấm thẳng vào nút bằng lệnh."""
    for key in ("next", "continue"):
        btn = btn_loc(page, key)
        if not await btn.count():
            continue
        b = btn.last
        await pause(page)
        try:
            await b.click(timeout=5000)
        except Exception:
            log("Nút Tiếp bị che — bấm trực tiếp")
            await b.evaluate("e => e.click()")
        return True
    return False


async def choose_business_type(page, log) -> None:
    """Màn "Chọn loại Trang" (chỉ một số tài khoản có): tick Doanh nghiệp/Business → chờ 5 giây
    (popup có thể che) → đóng popup che → bấm Tiếp/Next/Continue."""
    radio = page.get_by_role("radio", name=rx("business", exact=False))
    if await radio.count():
        r = radio.first
        if await r.get_attribute("aria-checked") != "true" and not await r.is_checked():
            try:
                await click_center(page, r)
            except Exception:
                await r.evaluate("e => e.click()")
    else:  # không thấy radio → bấm vào chữ
        await text_loc(page, "business").first.evaluate("e => e.click()")
    log("Chọn loại Trang: Doanh nghiệp — chờ 5 giây")
    await page.wait_for_timeout(5000)
    await close_covering_popups(page, log)
    if await radio.count() and await radio.first.get_attribute("aria-checked") == "false":
        await radio.first.evaluate("e => e.click()")  # popup làm mất lựa chọn → chọn lại
        await page.wait_for_timeout(800)
    if not await press_next(page, log):
        raise StepError("Màn Chọn loại Trang không có nút Tiếp / Next")
    for i in range(30):
        await page.wait_for_timeout(1000)
        if not await _page_type_radios(page) or "/pages/create" not in page.url:
            log("Qua màn Chọn loại Trang")
            return
        if i in (8, 18):  # vẫn kẹt → đóng popup + bấm lại
            await close_covering_popups(page, log)
            await press_next(page, log)
    raise StepError("Kẹt ở màn Chọn loại Trang sau khi bấm Tiếp " + (await _error_text(page))[:150])


async def finish_wizard(page, avatar: str | None, log) -> str | None:
    """Đi hết trình hướng dẫn "Bước/Step N/5" sau khi tạo Page. Trả về ghi chú giờ mở cửa."""
    hours_note = None
    avatar_done = avatar is None
    for _ in range(12):
        txt = await _panel_text(page)
        if "/pages/create" not in page.url:
            break
        if has(txt, "page_type_screen") or await _page_type_radios(page):
            await choose_business_type(page, log)
            continue
        st = _step_no(txt)
        if not st:
            if await _click_button(page, "done"):
                await page.wait_for_timeout(3000)
                continue
            break
        always = page.get_by_role("radio", name=rx("always_open"))
        if await always.count():
            await click_center(page, always.first)
            await page.wait_for_timeout(800)
            ok = await always.first.get_attribute("aria-checked") == "true" or await always.first.is_checked()
            hours_note = "Đã chọn Luôn mở cửa" if ok else "Không chọn được Luôn mở cửa"
            log(hours_note)
            await _click_button(page, "next")
        elif not avatar_done and await text_loc(page, "add_avatar").count():
            log(f"Tải ảnh đại diện {avatar.rsplit('/', 1)[-1]}")
            async with page.expect_file_chooser(timeout=15000) as fc:
                await text_loc(page, "add_avatar").first.click(timeout=10000)
            await (await fc.value).set_files(avatar)
            await page.wait_for_timeout(5000)
            avatar_done = True
            await _click_button(page, "next")
        elif "WhatsApp" in txt and await btn_loc(page, "skip").count():
            log("Bỏ qua kết nối WhatsApp")
            await _click_button(page, "skip")
        elif await btn_loc(page, "done").count():
            log("Bước cuối: giữ cài đặt thông báo mặc định → Xong")
            await _click_button(page, "done")
            for _ in range(30):
                await page.wait_for_timeout(1000)
                if "/pages/create" not in page.url:
                    break
            break
        else:  # mời bạn bè / bước khác: không làm gì, sang bước sau
            if not await _click_button(page, "next"):
                await _click_button(page, "skip")
        await _wait_step_change(page, st)
    await page.wait_for_timeout(4000)
    return hours_note


async def created_page_ids(page, name: str, log, exclude_ids=()) -> tuple:
    """(ID trang, delegate ID) của Page vừa tạo: từ URL/cookie sau trình hướng dẫn, nếu không thì tìm theo tên
    trong danh sách Page của nick (bỏ các Page cùng tên đã có từ trước = exclude_ids)."""
    m = re.search(r"profile\.php\?id=(\d+)", page.url)
    pid = m.group(1) if m else _acting_as(await cookies(page))
    if pid and pid not in exclude_ids:
        dp = await read_delegate_id(page, pid, name)
        if dp:
            return pid, dp
    return await find_page_by_name(page, name, log, exclude_ids)


async def read_delegate_id(page, pid: str, name: str) -> str | None:
    for attempt in range(2):
        if attempt:
            await goto(page, f"{FB}/profile.php?id={pid}", 5000)
        html = await page.content()
        for m in re.finditer(r'"delegate_page_id":"(\d+)"', html):
            if f'"id":"{pid}"' in html[max(0, m.start() - 400):m.start()]:
                return m.group(1)
        esc = json.dumps(name, ensure_ascii=True)[1:-1].replace("\\", "\\\\")
        m = re.search(r'"delegate_page":\{"id":"(\d+)","name":"' + esc + '"', html)
        if m:
            return m.group(1)
    return None


# ---------------------------------------------------------------- cấp quyền

async def access_state(page, via_name: str) -> str:
    """Trạng thái của via trên trang Quyền truy cập (phải đang mở trang đó, ở danh nghĩa Page):
    'has_access' (đã có quyền) | 'invited' (đã mời — lời mời đang chờ, kể cả mời tay ngoài tool) | 'none'.
    Chờ danh sách tải xong (ít nhất thấy chủ Page "(Bạn)/(You)") rồi mới kết luận để không mời trùng."""
    main = page.locator('div[role="main"]').last
    txt = ""
    for _ in range(10):
        txt = await main.inner_text()
        if has(txt, "grant_page") and re.search(r"\((Bạn|You)\)", txt):
            break
        await page.wait_for_timeout(1000)
    if not has(txt, "grant_page"):
        raise StepError("Không mở được trang Quyền truy cập Trang (có đang ở danh nghĩa Page không?)")
    if not via_name or via_name not in txt:
        return "none"
    # đoạn chữ của via: từ tên via tới tên người kế tiếp (lấy ~250 ký tự sau tên là đủ chứa dòng "Lời mời sẽ hết hạn…")
    seg = txt[txt.index(via_name): txt.index(via_name) + 250]
    return "invited" if has(seg, "invite_pending") else "has_access"


async def grant_admin(page, via_id: str, via_name: str, log) -> str:
    """Mời via toàn quyền. Trả về 'sent' | 'has_access' | 'invited' | 'need_password'. Phải ở danh nghĩa Page.
    Via đã có quyền / đã được mời (kể cả mời tay) → không mời lại."""
    await goto(page, FB + "/settings/?tab=profile_access", 6000)
    await dismiss_page_popups(page, log)
    state = await access_state(page, via_name)
    if state in ("has_access", "invited"):
        return state

    await pause(page)
    await dismiss_blocking_popups(page, log)
    main = page.locator('div[role="main"]').last
    await text_loc(main, "add_new").first.click(timeout=10000)
    await page.wait_for_timeout(2500)
    dlg = page.locator('div[role="dialog"]').last
    if await btn_loc(dlg, "next").count():
        await pause(page, 0.6)
        await btn_loc(dlg, "next").click(timeout=10000)
        await page.wait_for_timeout(2500)
    dlg = page.locator('div[role="dialog"]').last
    box = dlg.locator("input").first
    await pause(page, 0.6)
    await box.click()
    await type_human(page, box, via_name)
    target = None
    for _ in range(12):
        await page.wait_for_timeout(800)
        opts = page.locator('[role="option"]')
        for i in range(await opts.count()):
            if via_id in await opts.nth(i).evaluate("e => e.outerHTML"):
                target = opts.nth(i)
                break
        if target:
            break
    if not target:
        raise StepError(f"Ô tìm không có {via_name} (ID {via_id}) — via chưa kết bạn / chặn tìm kiếm?")
    await pause(page, 0.6)
    await target.click(timeout=10000)
    await page.wait_for_timeout(2500)

    dlg = page.locator('div[role="dialog"]').last
    dtxt = await dlg.inner_text()
    if not has(dtxt, "full_control"):
        raise StepError("Không thấy lựa chọn toàn quyền: " + dtxt[:200].replace("\n", " "))
    sw = dlg.get_by_role("switch").first
    if await sw.get_attribute("aria-checked") != "true":
        await click_center(page, sw)
        await page.wait_for_timeout(1200)
    if await sw.get_attribute("aria-checked") != "true":
        raise StepError("Không bật được nút toàn quyền kiểm soát")
    await pause(page)
    await dlg.get_by_role("button", name=rx("give_access", exact=False)).click(timeout=10000)
    log(f"Đã bấm Cấp quyền truy cập cho {via_name}")
    for _ in range(10):
        await page.wait_for_timeout(1000)
        if await password_prompt_open(page):
            return "need_password"
        if not await dialog_with(page, "give_access").count():
            return "sent"
    err = await _error_text(page)
    raise StepError("Sau khi bấm Cấp quyền không thấy kết quả: " + err[:200])


async def password_prompt_open(page) -> bool:
    pw = page.locator('input[type="password"]')
    return await pw.count() > 0 and await pw.first.is_visible()


async def wait_password_confirmed(page, on_tick=None) -> str:
    """Chờ NGƯỜI DÙNG nhập/chọn mật khẩu và bấm Xác nhận. Không giới hạn thời gian.
    Trả về 'sent' khi hộp mật khẩu đóng."""
    wrong_reported = False
    while True:
        await asyncio.sleep(2)
        if page.is_closed():
            raise StepError("Cửa sổ/tab đang chờ xác nhận đã bị đóng")
        if not await password_prompt_open(page):
            await page.wait_for_timeout(2500)
            if await password_prompt_open(page):
                continue
            if BLOCK_URL.search(page.url):
                raise Blocked(f"Sau khi xác nhận mật khẩu bị chuyển tới {page.url.split('?')[0]}")
            return "sent"
        if on_tick:
            body = await page.locator('div[role="dialog"]').last.inner_text()
            if has(body, "wrong_pw") and not wrong_reported:
                wrong_reported = True
                on_tick("Facebook báo mật khẩu sai — chọn lại mật khẩu và Xác nhận")
