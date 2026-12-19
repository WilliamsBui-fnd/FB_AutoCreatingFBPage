"""Xác nhận hộp hỏi mật khẩu (re-auth) sau khi fb.grant_admin trả về "need_password".

Chỉ xử lý hộp mật khẩu đang mở, không tự mở lại hộp mời. Thử đúng 1 lần.
Kết quả: "ok" | "no_reauth" | "wrong_pw" | "blocked" | "fail".
"""

from __future__ import annotations

import re

from playwright.async_api import Page, TimeoutError as PWTimeout

from page_factory import fb

PWD_SEL = 'div[role="dialog"] input[type="password"]'
CONTINUE = re.compile(
    r"^\s*(Tiếp tục|Tiếp|Xác nhận|Gửi|Lưu|Đăng nhập|Hoàn tất|Xong|"
    r"Continue|Confirm|Submit|Save|Log in|Log In|Done|Next)\s*$",
    re.I,
)


async def confirm_reauth(page: Page, password: str) -> str:
    try:
        pwd = page.locator(PWD_SEL).last
        try:
            await pwd.wait_for(state="visible", timeout=15000)
        except PWTimeout:
            return "no_reauth"

        if await page.locator(PWD_SEL).count() == 0:
            return "no_reauth"

        # Fill the input in one operation. Key-by-key typing can be lost or
        # throttled by Facebook's re-auth dialog, leaving it looking untouched.
        await pwd.fill(password)
        if await pwd.input_value() != password:
            return "fail"

        dialog = page.locator('div[role="dialog"]').filter(
            has=page.locator('input[type="password"]')
        ).last
        btn = dialog.get_by_role("button", name=CONTINUE).last
        if await btn.count() > 0 and await btn.is_visible():
            await btn.click()
        else:
            await pwd.press("Enter")

        try:
            await page.locator(PWD_SEL).last.wait_for(state="hidden", timeout=15000)
        except PWTimeout:
            if fb.BLOCK_URL.search(page.url):
                return "blocked"
            if fb.has(await dialog.inner_text(), "wrong_pw"):
                return "wrong_pw"
            return "fail"

        if fb.BLOCK_URL.search(page.url):
            return "blocked"
        return "ok"
    except Exception:
        return "fail"
