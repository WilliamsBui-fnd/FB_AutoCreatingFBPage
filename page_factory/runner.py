"""Bộ điều phối 2 pha, chạy trong 1 thread riêng với event loop asyncio riêng.

Pha 1 — tạo Page (tự động, `create_on`): tối đa `concurrency` profile; tạo xong lưu ID → ĐÓNG Chrome → ready_grant.
Pha 2 — mời via (`grant_on`, người dùng ngồi xác nhận): cuốn chiếu, chỉ giữ 1 nick đang chờ xác nhận + `prefetch`
        nick chuẩn bị sẵn tới hộp mật khẩu. Xong nick nào đóng Chrome nick đó, đưa cửa sổ chờ kế tiếp lên.
Giới hạn chung: tổng Chrome tool mở ≤ `max_windows`, RAM trống ≥ `min_free_ram`% mới mở thêm (máy 8 GB).
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "page_manager"))

from autocamp import ix, osutil, profiles  # noqa: E402
from page_factory import auto_pw, db, fb  # noqa: E402

SHOTS = ROOT / "data" / "page_factory_shots"
# Kho mật khẩu hệ điều hành (macOS: Keychain; Windows: Credential Manager) — service này, account = slug profile
KEYCHAIN_SERVICE = "autocampset-fb"
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
MIN_FREE_DISK_BYTES = 2 * 1024**3


def free_ram_pct() -> int | None:
    """% RAM trống (macOS: memory_pressure; Windows: RAM khả dụng)."""
    return osutil.free_ram_pct()


class CreateFailed(Exception):
    pass


class Runner:
    @property
    def grant_on(self) -> bool:
        return bool(self.grant_sources)

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._thread_main, name="page-factory-runner", daemon=True)
        self.create_on = False        # pha 1 có lấy job mới không
        self.grant_sources = set()    # pha 2 đang bật cho nguồn nào: {'ix'}, {'chrome'} hoặc cả hai
        self.active = {}              # job_id -> {"slug", "phase", "waiting", "wait_since", "page"}
        self.focused = None           # job đang được đưa lên cho người dùng xác nhận
        self.pw = None
        self.browsers = {}
        self.launched = set()         # slug do tool tự mở Chrome
        self.last_error = None
        self.create_stop = None       # câu lỗi khiến pha 1 TỰ DỪNG (giữ tới khi bấm Chạy pha 1 lại)
        self.hold_reason = None       # vì sao đang không mở thêm Chrome
        self.exclude = {}             # job_id -> ID các Page cùng tên có từ trước khi tạo
        self.cooldown = {}            # slug -> thời điểm được thử mở lại (ix đang đủ profile chạy)
        self._ram = (0.0, None)

    # ------------------------------------------------------------ vòng đời
    def start_thread(self):
        n = db.recover()
        if n:
            print(f"Khôi phục {n} job chạy dở về đúng pha.", flush=True)
        self.thread.start()

    def _thread_main(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._main())

    def call(self, coro, timeout=30):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    async def _main(self):
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        while True:
            try:
                await self._tick()
            except Exception as e:
                self.last_error = str(e)
                traceback.print_exc()
            await asyncio.sleep(1.5)

    async def _ram_pct(self):
        ts, val = self._ram
        if time.time() - ts > 8:
            val = await asyncio.get_event_loop().run_in_executor(None, free_ram_pct)
            self._ram = (time.time(), val)
        return val

    async def _can_open(self, st) -> bool:
        if len(self.active) >= st["max_windows"]:
            self.hold_reason = f"Đã mở đủ {st['max_windows']} Chrome — chờ bớt"
            return False
        free_disk = shutil.disk_usage(ROOT).free
        if free_disk < MIN_FREE_DISK_BYTES:
            free_gb = free_disk / 1024**3
            reason = f"Dừng tự chạy: ổ đĩa còn {free_gb:.2f} GB (cần ≥ 2 GB). Dọn dung lượng rồi bật lại."
            self.create_on = False
            self.grant_sources.clear()
            self.create_stop = self.hold_reason = self.last_error = reason
            return False
        ram = await self._ram_pct()
        if ram is not None and ram < st["min_free_ram"]:
            self.hold_reason = f"Chờ RAM: còn {ram}% (cần ≥ {st['min_free_ram']}%)"
            return False
        self.hold_reason = None
        return True

    async def _tick(self):
        if not (self.create_on or self.grant_on):
            if not self.create_stop:   # giữ câu lỗi "đã dừng pha 1" trên giao diện
                self.hold_reason = None
            return
        st = db.get_settings()
        now = time.time()
        busy = {j["slug"] for j in self.active.values()} | {s for s, t in self.cooldown.items() if t > now}
        # Pha 2 ưu tiên (người dùng đang ngồi chờ)
        if self.grant_sources:
            p2 = [j for j in self.active.values() if j["phase"] == 2]
            if len(p2) < 1 + st["prefetch"]:
                job = db.next_job("ready_grant", busy, self.grant_sources)
                if job and await self._can_open(st):
                    self._launch(job, 2)
                    return
        if self.create_on:
            p1 = [j for j in self.active.values() if j["phase"] == 1]
            if len(p1) < st["concurrency"]:
                job = db.next_job("queued", busy)
                if job and await self._can_open(st):
                    self._launch(job, 1)

    def _launch(self, job, phase):
        self.active[job["id"]] = {"slug": job["profile_slug"], "phase": phase, "waiting": False,
                                  "wait_since": None, "page": None}
        db.update_job(job["id"], status="creating" if phase == 1 else "granting", step="Bắt đầu", error=None,
                      attempts=job["attempts"] + 1)
        asyncio.ensure_future(self._run(job["id"], phase))

    # ------------------------------------------------------------ tiện ích
    def _ensure_chrome(self, slug):
        """Địa chỉ CDP của profile — Chrome (autocamp.profiles) hoặc ixBrowser (autocamp.ix, slug 'ix-13')."""
        if ix.is_ix(slug):
            st = next((p["state"] for p in ix.list_profiles() if p["slug"] == slug), "off")
            if st == "manual":   # mở tay trong ix → báo lỗi để người dùng đóng
                raise ix.ProfileBusy(f"Profile {slug} đang mở tay trong ixBrowser — đóng cửa sổ đó rồi Thử lại")
            if st == "cdp":      # đang được AI_01 điều khiển → không đụng, hoãn
                raise ix.ProfileBusy(f"Profile {slug} đang được AI_01 dùng")
            self.launched.add(slug)
            return ix.ensure_running(slug)
        reg = profiles.load()
        if not profiles.cdp_alive(reg[slug]["port"]):
            self.launched.add(slug)
        return profiles.ensure_running(slug)

    async def _open_tab(self, job_id, slug):
        cdp = await asyncio.get_event_loop().run_in_executor(None, self._ensure_chrome, slug)
        b = self.browsers.get(cdp)
        if b is None or not b.is_connected():
            b = await self.pw.chromium.connect_over_cdp(cdp)
            self.browsers[cdp] = b
        page = await b.contexts[0].new_page()
        self.active[job_id]["page"] = page
        return page

    async def _close_profile(self, slug, job_id):
        """Xong / lỗi → đóng hẳn Chrome của profile (kể cả cửa sổ đã mở sẵn từ trước) rồi mới sang profile tiếp."""
        if db.get_settings()["close_chrome"] and \
                not any(j["slug"] == slug for k, j in self.active.items() if k != job_id):
            closer = ix.close if ix.is_ix(slug) else profiles.close
            closed = await asyncio.get_event_loop().run_in_executor(None, closer, slug)
            self.launched.discard(slug)
            if closed:
                db.log(job_id, "Đã đóng trình duyệt của profile" + (" (ixBrowser)" if ix.is_ix(slug) else ""))
            self.browsers = {k: b for k, b in self.browsers.items() if b.is_connected()}

    def _step(self, job_id, text):
        db.update_job(job_id, step=text)
        db.log(job_id, text)

    async def _shot(self, page, job_id, tag):
        if page is None or page.is_closed():
            return None
        SHOTS.mkdir(parents=True, exist_ok=True)
        path = SHOTS / f"job{job_id}_{tag}_{time.strftime('%H%M%S')}.png"
        try:
            await page.screenshot(path=str(path))
            return path.name
        except Exception:
            return None

    @staticmethod
    def _pre_pages(job, now_ids: set) -> set:
        """ID các Page cùng tên đã có TRƯỚC lần bấm Tạo đầu tiên (ghi 1 lần vào job, các lần Thử lại dùng lại)."""
        if job["pre_pages"] is not None:
            return set(json.loads(job["pre_pages"]))
        jid = job["id"]
        # DB cũ chưa có cột: lần trước đã bấm Tạo mà không ghi "Lưu ý: nick đã có…" → lúc đó chưa có Page cùng tên
        if db.has_event(jid, "Đã bấm Tạo Trang") and not db.has_event(jid, "Lưu ý: nick đã có"):
            ids = set()
        else:
            ids = set(now_ids)
        db.update_job(jid, pre_pages=json.dumps(sorted(ids)))
        return ids

    def _pick_avatar(self, avatar_dir):
        d = osutil.resolve_dir(avatar_dir)   # chịu lệch chuẩn hoá Unicode (NFC/NFD) của tên thư mục tiếng Việt
        imgs = sorted(p for p in d.glob("*") if p.suffix.lower() in IMG_EXT) if d.is_dir() else []
        if not imgs:
            return None
        used = db.used_avatars()
        fresh = [p for p in imgs if str(p) not in used]
        return str(random.choice(fresh or imgs))

    def _halt_create(self, job_id, reason):
        """Gặp lỗi khi TẠO Page → DỪNG pha 1 ngay, không chạy tiếp profile khác (tránh Facebook chặn thêm nick).
        Giữ đúng câu lỗi để hiện lên giao diện tới khi người dùng bấm 'Chạy pha 1' lại."""
        reason = str(reason)[:400]
        self.last_error = reason
        self.create_stop = reason
        if self.create_on:
            self.create_on = False
            db.log(job_id, f"⛔ DỪNG PHA 1 (không tạo Page tiếp): {reason}. Xử lý xong thì bấm 'Chạy pha 1' lại.")
        self.hold_reason = "⛔ Đã dừng pha 1: " + reason

    # ------------------------------------------------------------ chạy 1 job
    async def _run(self, job_id, phase):
        job = db.get_job(job_id)
        slug = job["profile_slug"]
        page = None
        ok = False
        log = lambda m: self._step(job_id, m)  # noqa: E731
        try:
            log(f"{'Pha 1' if phase == 1 else 'Pha 2'}: mở {'ixBrowser' if ix.is_ix(slug) else 'Chrome'} profile"
                f" {job['profile_name']}")
            try:
                page = await self._open_tab(job_id, slug)
            except ix.ProfileBusy as e:
                if "đang mở tay" in str(e):
                    raise
                # ix đang đủ số profile chạy (có thể do AI_01) → trả job về hàng chờ, thử lại sau
                db.update_job(job_id, status="queued" if phase == 1 else "ready_grant", step=f"Chờ: {e}")
                db.log(job_id, f"Tạm hoãn 60 giây: {e}")
                self.cooldown[slug] = time.time() + 60
                return
            st = db.get_settings()
            fb.PACE[:] = [st["step_delay_min"], max(st["step_delay_min"], st["step_delay_max"])]
            fb.ACTIVE_LOG = log   # để bước tự đóng popup (chế độ ngủ…) ghi vào nhật ký job
            await fb.goto(page, fb.FB + "/")
            fb.TYPE_MS[:] = [st["type_min_ms"], max(st["type_min_ms"], st["type_max_ms"])]
            wait = random.uniform(st["start_delay_min"], max(st["start_delay_min"], st["start_delay_max"]))
            if wait:
                log(f"Đã mở via — chờ {wait:.1f} giây rồi mới bắt đầu")
                await asyncio.sleep(wait)
                await fb.check_blocked(page)
            if phase == 1:
                await self._phase_create(job_id, page, log)
            else:
                await self._phase_grant(job_id, page, log)
            ok = True
        except CreateFailed as e:
            db.to_failed(job_id, "failed", f"Không tạo được Page: {e}", await self._shot(page, job_id, "create"))
            if phase == 1:
                self._halt_create(job_id, f"Facebook báo lỗi khi tạo Page: {e}")
        except fb.Blocked as e:
            detail = await fb.blocked_detail(page)   # chờ trang checkpoint tải xong → ảnh + nội dung có ích
            msg = str(e) + (f" — Facebook: {detail}" if detail else "")
            db.to_failed(job_id, "checkpoint", msg, await self._shot(page, job_id, "checkpoint"))
            if phase == 1:
                self._halt_create(job_id, f"Nick bị chặn/checkpoint khi tạo Page: {msg}")
        except Exception as e:
            if fb.is_closed_error(e):
                msg = "Chrome/tab của profile bị đóng giữa chừng (đóng cửa sổ hoặc Chrome tự thoát) — bấm Thử lại"
                j = db.get_job(job_id) or {}
                if phase == 1 and j.get("create_clicked") and not j.get("page_created"):
                    msg += ". Đã bấm Tạo Trang trước khi đóng: khi Thử lại tool sẽ kiểm tra Page đã có chưa, không tạo trùng"
                db.to_failed(job_id, "failed", msg, None)
            else:
                traceback.print_exc()
                msg = str(e).split("\n")[0][:300] or e.__class__.__name__
                db.to_failed(job_id, "failed", msg, await self._shot(page, job_id, "error"))
            if phase == 1:
                self._halt_create(job_id, f"Lỗi khi tạo Page: {msg}")
        finally:
            for v in db.grants_for(job_id).values():
                if v["status"] in ("running", "waiting_confirm"):
                    db.set_grant(job_id, v["via_id"], v["via_name"], "error", "Dừng giữa chừng")
            if self.focused == job_id:
                self.focused = None
            self.active.pop(job_id, None)
            # Luôn dọn tab + đóng Chrome (nếu tool tự mở) để giải phóng RAM; lỗi đã có ảnh chụp trong hàng lỗi.
            try:
                if page and not page.is_closed():
                    await page.close()
                await self._close_profile(slug, job_id)
            except Exception:
                pass
            if phase == 2:
                await self._focus_next()

    async def _phase_create(self, job_id, page, log):
        st = db.get_settings()
        job = db.get_job(job_id)
        if not job["page_created"]:
            await fb.ensure_personal(page, log)
            avatar = job["avatar"] or self._pick_avatar(st["avatar_dir"])
            if avatar:
                db.update_job(job_id, avatar=avatar)
            else:
                log(f"Không có ảnh trong {st['avatar_dir']} — tạo Page không avatar")
            if job["category"] == db.RANDOM_CATEGORY:  # bốc hạng mục cho riêng Page này, ghi lại để xem sau
                cats = st.get("categories") or db.CATEGORIES
                cat = random.choice(cats)
                db.update_job(job_id, category=cat)
                log(f"Hạng mục ngẫu nhiên: bốc \"{cat}\" trong {len(cats)} hạng mục")
                job = db.get_job(job_id)
            # Page cùng tên đã có từ trước → không nhầm là Page mới, và dùng để đối chiếu khi không chắc đã tạo chưa
            same = {pid: dp for pid, nm, dp in await fb.list_my_pages(page)
                    if nm.strip() == job["page_name"].strip()}
            before = self._pre_pages(job, set(same))
            if before:
                log(f"Lưu ý: nick đã có {len(before)} Page cùng tên \"{job['page_name']}\" từ trước")
            self.exclude[job_id] = before
            # Lần trước đã bấm Tạo Trang rồi bị ngắt (Chrome đóng / checkpoint…) → FB có thể ĐÃ tạo Page.
            new = sorted(set(same) - before, key=int)
            clicked = job["create_clicked"] or db.has_event(job_id, "Đã bấm Tạo Trang")
            if clicked and new:
                pid = new[-1]
                db.update_job(job_id, page_created=1, page_created_at=db._now(), page_profile_id=pid,
                              delegate_page_id=same[pid])
                log(f"Lần chạy trước đã bấm Tạo Trang và Facebook ĐÃ tạo Page (ID {pid}) — dùng Page này,"
                    f" không tạo lại")
                self._save_to_page_manager(job_id)
                return await self._phase_create(job_id, page, log)   # page_created=1 → đi tiếp phần bù avatar
            mark = lambda: db.update_job(job_id, create_clicked=1)  # noqa: E731
            try:
                await fb.submit_create_form(page, job["page_name"], job["category"], log, on_submit=mark)
            except fb.StepError as e:
                # Không chắc → đối chiếu danh sách Page: có Page mới cùng tên = FB đã tạo (tránh tạo trùng khi Thử lại)
                await self._shot(page, job_id, "uncertain")
                try:
                    pid, dpid = await fb.find_page_by_name(page, job["page_name"], log, before)
                except fb.StepError:
                    raise CreateFailed(str(e))
                db.update_job(job_id, page_created=1, page_created_at=db._now(), page_profile_id=pid,
                              delegate_page_id=dpid)
                log(f"Màn sau khi Tạo lạ ({str(e)[:120]}) nhưng danh sách Page ĐÃ có Page mới → ID {pid}."
                    f" Bỏ qua trình hướng dẫn")
                self._save_to_page_manager(job_id)
            else:
                db.update_job(job_id, page_created=1, page_created_at=db._now())
                log(f"ĐÃ TẠO Page \"{job['page_name']}\" — đi tiếp trình hướng dẫn")
                try:
                    note = await fb.finish_wizard(page, avatar, log)
                    if note:
                        log(note + " (FB chỉ lưu giờ mở cửa khi Page có địa chỉ)")
                except fb.Blocked:
                    raise
                except Exception as e:  # Page đã có — lỗi trình hướng dẫn không được làm mất Page
                    log(f"Trình hướng dẫn lỗi ({str(e).splitlines()[0][:150]}) — bỏ qua phần còn lại, lấy ID Page")
            job = db.get_job(job_id)
        if not job["page_profile_id"]:
            pid, dpid = await fb.created_page_ids(page, job["page_name"], log, self.exclude.pop(job_id, set()))
            db.update_job(job_id, page_profile_id=pid, delegate_page_id=dpid)
            log(f"ID trang {pid}, delegate {dpid or '?'}")
            self._save_to_page_manager(job_id)
            job = db.get_job(job_id)
        # Bù avatar nếu trình hướng dẫn bị bỏ dở (Page vẫn hiện mục "Thêm ảnh đại diện"); lỗi ở đây không chặn pha 2
        try:
            await fb.ensure_acting_as_page(page, job["page_name"], job["page_profile_id"], log)
            if await fb.set_page_avatar_if_missing(page, job["page_profile_id"],
                                                   job["avatar"] or self._pick_avatar(st["avatar_dir"]), log):
                pass
        except fb.Blocked:
            raise
        except Exception as e:
            log(f"Không bù được avatar ({str(e).splitlines()[0][:150]}) — Page vẫn dùng được, thêm tay sau")
        db.update_job(job_id, status="ready_grant", step="Đã tạo Page — chờ pha 2 mời via")
        log("Pha 1 xong — chờ pha 2 (mời via)")

    async def _phase_grant(self, job_id, page, log):
        st = db.get_settings()
        job = db.get_job(job_id)
        await fb.ensure_acting_as_page(page, job["page_name"], job["page_profile_id"], log)
        done = db.grants_for(job_id)
        for via in st["vias"]:
            if not via.get("id") or not via.get("name"):
                log(f"Đọc ID/tên via từ {via['url']}")
                vid, vname = await fb.profile_identity(page, via["url"])
                db.set_via_identity(via["url"], vid, vname)
                via = {**via, "id": vid, "name": vname}
                await fb.ensure_acting_as_page(page, job["page_name"], job["page_profile_id"], log)
            if done.get(via["id"], {}).get("status") == "sent":
                continue
            log(f"Kiểm tra / mời {via['name']} toàn quyền")
            db.set_grant(job_id, via["id"], via["name"], "running")
            r = await fb.grant_admin(page, via["id"], via["name"], log)
            if r == "need_password":
                if not await self._try_auto_password(job_id, page, job["profile_slug"], via, log):
                    db.set_grant(job_id, via["id"], via["name"], "waiting_confirm")
                    await self._wait_confirm(job_id, page, via)
                r = "sent"
            detail = {"has_access": "Đã có quyền từ trước — không mời lại",
                      "invited": "Đã được mời từ trước (lời mời đang chờ, có thể mời tay) — không mời lại",
                      }.get(r, "Đã gửi lời mời — via cần chấp nhận")
            db.set_grant(job_id, via["id"], via["name"], "sent", detail)
            log(f"{via['name']}: {detail}")
        db.update_job(job_id, status="done", step="Hoàn tất")
        db.log(job_id, "HOÀN TẤT")

    def _save_to_page_manager(self, job_id):
        job = db.get_job(job_id)
        if not job["delegate_page_id"]:
            return
        try:
            import store  # page_manager/store.py
            store.create_page({"name": job["page_name"], "delegate_page_id": job["delegate_page_id"],
                               "user_id": job["page_profile_id"],
                               "note": f"Tạo bởi tool Tạo Page · {job['profile_name']}"})
            db.log(job_id, "Đã lưu Page vào Quản lý Page (data/pages.db)")
        except Exception as e:
            db.log(job_id, f"Không lưu được vào Quản lý Page: {e}")

    # ------------------------------------------------------------ xác nhận mật khẩu
    @staticmethod
    def _password_for(slug):
        """Mật khẩu nick từ Keychain macOS / Windows Credential Manager. Không có / lỗi → None (về xác nhận tay)."""
        try:
            import keyring
            return keyring.get_password(KEYCHAIN_SERVICE, slug) or None
        except Exception:
            return None

    async def _try_auto_password(self, job_id, page, slug, via, log) -> bool:
        """True = đã xử lý xong hộp mật khẩu. False = về chờ xác nhận tay như cũ.
        Nick bị checkpoint → raise fb.Blocked (_run chụp ảnh, đánh dấu checkpoint, dừng nick)."""
        if not db.get_settings().get("auto_password"):
            return False
        password = self._password_for(slug)
        if not password:
            log("Tự nhập mật khẩu: chưa có mật khẩu trong Keychain cho nick này → chờ xác nhận tay")
            return False
        db.update_job(job_id, status="granting", step=f"Tự nhập mật khẩu — mời {via['name']}")
        try:
            r = await auto_pw.confirm_reauth(page, password)
        finally:
            password = None
        if r in ("ok", "no_reauth"):
            log(f"Tự nhập mật khẩu: {r} → coi như đã gửi lời mời")
            return True
        if r == "blocked":
            raise fb.Blocked(f"Sau khi tự nhập mật khẩu bị chuyển tới {page.url.split('?')[0]}")
        log("Tự nhập mật khẩu: Facebook báo sai mật khẩu → chờ xác nhận tay" if r == "wrong_pw"
            else "Tự nhập mật khẩu không thành công → chờ xác nhận tay")
        return False

    async def _wait_confirm(self, job_id, page, via):
        a = self.active[job_id]
        a["waiting"], a["wait_since"] = True, time.time()
        db.update_job(job_id, status="waiting_confirm", step=f"Chờ bạn xác nhận mật khẩu — mời {via['name']}")
        db.log(job_id, "Facebook đòi mật khẩu → chờ xác nhận")
        if self.focused is None or not self.active.get(self.focused, {}).get("waiting"):
            await self.focus(job_id)
        try:
            await fb.wait_password_confirmed(page, on_tick=lambda m: self._step(job_id, m))
        finally:
            a["waiting"], a["wait_since"] = False, None
        db.update_job(job_id, status="granting", step=f"Đã xác nhận — {via['name']}")
        db.log(job_id, "Đã xác nhận mật khẩu")
        if self.focused == job_id:
            self.focused = None
        await self._focus_next()

    async def _focus_next(self):
        if not db.get_settings()["auto_next"]:
            return
        if self.focused is not None and self.active.get(self.focused, {}).get("waiting"):
            return
        nxt = self.next_waiting()
        if nxt:
            await self.focus(nxt)

    def next_waiting(self, exclude=None):
        items = [(k, j) for k, j in list(self.active.items()) if j["waiting"] and k != exclude]
        if not items:
            return None
        return min(items, key=lambda kv: kv[1]["wait_since"] or 0)[0]  # chờ lâu nhất trước

    async def focus(self, job_id):
        """Đưa cửa sổ Chrome của job lên trước, đặt con trỏ vào ô mật khẩu (KHÔNG nhập gì)."""
        j = self.active.get(job_id)
        if not j or not j["page"] or j["page"].is_closed():
            return False
        page = j["page"]
        self.focused = job_id
        await page.bring_to_front()
        try:   # Playwright đã đưa tab lên; đưa cả cửa sổ lên trước là "cố gắng" (macOS: osascript, Windows: Win32)
            pids = ([ix.pid_of(j["slug"])] if ix.pid_of(j["slug"]) else []) if ix.is_ix(j["slug"]) \
                else profiles.chrome_pids(j["slug"], main_only=osutil.IS_WIN)
            if pids:
                osutil.bring_to_front(min(pids))
        except Exception:
            pass
        try:
            await page.locator('input[type="password"]').first.focus()
        except Exception:
            pass
        return True

    # ------------------------------------------------------------ cho server
    def status(self):
        items = list(self.active.items())
        return {"create_on": self.create_on, "grant_on": self.grant_on,
                "grant_sources": sorted(self.grant_sources),
                "active": len(items),
                "phase1": [k for k, j in items if j["phase"] == 1],
                "phase2": [k for k, j in items if j["phase"] == 2],
                "waiting": [k for k, j in items if j["waiting"]],
                "focused": self.focused, "hold_reason": self.hold_reason,
                "create_stop": self.create_stop,
                "ram_free": self._ram[1], "last_error": self.last_error}


RUNNER = Runner()
