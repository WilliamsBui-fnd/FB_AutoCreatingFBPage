# AutoCampSet V2 — hệ thống tự lên camp quảng cáo Facebook (Ads Manager)

Người dùng nói tiếng Việt → luôn trả lời bằng tiếng Việt.
Project cũ (khảo sát, công cụ thử, profile Chrome đã đăng nhập): `/Users/mac/Documents/AutoCampSet`.
Thư mục này (`/Users/mac/Documents/AutoCampSetV2`) là bản mới — nơi xây hệ thống hoàn chỉnh.

## Đọc trước khi làm việc với Ads Manager
1. **`docs/quy_trinh_len_camp.md`** — quy trình lên camp ĐÃ ĐĂNG THÀNH CÔNG, từng bước + selector + code. Làm theo đúng thứ tự.
2. `docs/ui_map_ads_manager.md` — nhật ký khảo sát giao diện (nhiều thử nghiệm thất bại, đọc khi cần chi tiết/xử lý lỗi).

## Kiến trúc mục tiêu (người dùng đã duyệt)
```
Web UI (localhost:8000)      Bot Telegram (thông báo xong/lỗi/checkpoint, Bật/Dừng, /jobs, /nicks)
          └──────────┬───────────┘
              Service layer
                     │
              HÀNG ĐỢI SQLite (job lưu ổ đĩa, tắt máy vẫn còn)
                     │
              Supervisor (tạo/giám sát worker, giới hạn số chạy song song, khôi phục job dở)
          ┌──────────┼──────────┐
       Worker      Worker      Worker   ← mỗi nick 1 worker (Playwright async)
       Chrome/ixBrowser profile riêng   ← ixBrowser: Local API 127.0.0.1:53200 → connect_over_cdp
```
Yêu cầu thiết kế đã thống nhất: job chia bước (`job_steps`) để chạy lại không tạo trùng; lưu ID camp/nhóm/QC ngay sau khi tạo;
trạng thái nick riêng (`active/checkpoint/logged_out/disabled`); gặp checkpoint/reauth → dừng nick + chụp ảnh + báo Telegram;
"Dừng" là dừng mềm (xong bước hiện tại); bot Telegram chỉ nhận lệnh từ chat_id trong whitelist.

## Hiện trạng
- `page_manager/` + `QuanLyPage.command` + `data/pages.db`: tool Quản lý Page (chép từ project cũ, chạy được).
  Bảng `pages(name, delegate_page_id, user_id, note)`. **delegate_page_id = Page ID dùng cho quảng cáo** (= cột `Link Object ID` khi xuất file).
  Cùng APP_ID với bản cũ → đừng chạy cả hai cùng lúc (bản V2 sẽ mở nhầm cửa sổ bản cũ ở cổng 8790).
- `autocamp/profiles.py`: quản lý profile Chrome. Chrome 136+ chặn cổng debug trên thư mục Chrome mặc định → mỗi profile
  được chép sang `/Users/mac/Documents/AutoCampSet/chrome_profiles/<slug>/Default` (bỏ cache), sổ `profiles.json` ghi
  slug → tên hiển thị, profile gốc, **cổng CDP cố định** (từ 9301). Worker/session khác: `ensure_running("TK 36")` → URL CDP
  → `connect_over_cdp` (tự mở Chrome nếu chưa chạy; nhận tên hiển thị, slug hoặc "Profile 11").
  Lệnh: `python -m autocamp.profiles list | import --all | import "<tên>" | open <tên> | close <tên> | delete <tên>`.
  `import` đòi thoát hẳn Chrome hằng ngày. Bản chép tách khỏi bản gốc (đăng nhập lại ở bên này không ảnh hưởng bên kia).
  MỖI dòng Chrome ở tab Chọn profile có nút **Mở** (mở bản chép profile BẤT KỲ để đăng nhập/kiểm tra, `openCopy` →
  `/api/profile/open` → `ensure_running`; ix mở trong app ixBrowser nên không có nút này, 2026-12-26) và nút ✕ xoá.
  XOÁ profile (`profiles.delete` / nút ✕ đỏ trên mỗi dòng Chrome ở tab Chọn profile / `POST /api/profile/delete`, 2026-11-18):
  bỏ khỏi sổ + xoá thư mục bản chép trong ROOT, KHÔNG đụng Chrome hằng ngày; đang mở cửa sổ Chrome hoặc đang chạy job →
  từ chối; hồ sơ ixBrowser KHÔNG xoá ở đây (xoá trong app ix). Job cũ vẫn ở Nhật ký nhưng không mở lại được profile.
  Đồng bộ: `python -m autocamp.profiles sync ["<tên>"]` / nút **🔄 Đồng bộ từ Chrome chính** trong tool Tạo Page — chép file
  `Cookies` bản chính → bản chép (sqlite backup chỉ đọc, KHÔNG cần thoát Chrome hằng ngày; giữ 3 bản `Cookies.bak-*`), kiểm tra
  c_user+xs; tự Thử lại job lỗi "đăng xuất/checkpoint". CHÉP PROFILE MỚI theo LỰA CHỌN (2026-11-18): hộp Đồng bộ liệt kê
  từng profile mới trong Chrome hằng ngày, TICK cái nào chép cái đó (nút Chọn tất cả/Bỏ chọn), không bắt buộc chép hết;
  `import_new(only=set(khoá nguồn))` / API `import_sources` (vẫn nhận `import_new=True` = chép tất cả). Vẫn cần thoát hẳn
  Chrome hằng ngày để chép (file copy nguyên profile). ĐỒNG BỘ TÊN (2026-12-15): mỗi lần dò lại (mở hộp Đồng bộ / nút
  Dò lại / `profiles sync` không tên) → `profiles.sync_names()` so tên hiển thị bản chính với sổ, khác thì đổi tên trong sổ
  + `Local State` bản chép (bản chép đang mở → để lần dò sau), GIỮ slug/cổng/mật khẩu Keychain; `db.rename_profile` đổi
  `profile_name` các job CHƯA `done` (Nhật ký Page đã tạo giữ tên cũ); hộp Đồng bộ hiện mục "✏️ Đã đổi tên". FB làm mới cookie `xs`
  thường xuyên → "bản chính mới hơn" không có nghĩa bản chép văng (chỉ tick sẵn khi tool đang báo nick văng).
  BẪY: đăng nhập FB không "ghi nhớ" → `c_user`/`xs` là cookie PHIÊN (is_persistent=0) → Chrome bản chép xoá ngay khi khởi
  động → chép xong vẫn đăng xuất (vd. 31/8 Via Cổ, 2026-11-11). `sync_cookies` tự đổi cookie phiên *.facebook.com sang lưu
  lâu 90 ngày trên bản chép (chỉ đổi cột hạn, giá trị mã hoá giữ nguyên) và coi phiên tạm là chưa đạt khi kiểm tra.
- `page_factory/` + `TaoPage.command` (http://127.0.0.1:8791, chạy bằng venv có Playwright): tool **Tạo Page hàng loạt**, 2 pha.
  Desktop có 2 biểu tượng (AppleScript app, ký ad-hoc): **Tạo Page.app** → `page_factory/launch.sh` (chạy nền, log
  `data/page_factory.log`, đang chạy thì chỉ mở trình duyệt) và **Tắt Tạo Page.app** → `page_factory/stop.sh` (tắt tiến trình
  giữ cổng 8791, hỏi lại nếu đang có profile chạy). Sửa hành vi bật/tắt = sửa 2 script này, không cần tạo lại app.
  GIAO DIỆN mở bằng CỬA SỔ CHROME RIÊNG (`--user-data-dir=data/ui_chrome --app`), KHÔNG mở trong Chrome hằng ngày
  (2026-11-18, người dùng chốt): trước đây `open "$URL"` mở trong trình duyệt mặc định = Chrome hằng ngày → Chrome
  hằng ngày luôn chạy → `daily_chrome_running()` luôn True → ô "Chép profile mới" (đòi thoát hẳn Chrome hằng ngày)
  không bao giờ tick được. Cửa sổ riêng có `--user-data-dir` khác thư mục mặc định nên không bị tính là Chrome hằng
  ngày; stop.sh đóng luôn cửa sổ này (chỉ nhắm đúng `ui_chrome`). Quy tắc cũ giữ nguyên: muốn chép profile mới mà bạn
  ĐANG thật sự dùng Chrome hằng ngày thì vẫn phải thoát hẳn (file copy nguyên profile cần Chrome đóng).
  **Sao lưu Tạo Page.app** → `page_factory/backup.sh`: không cần tắt tool (sqlite `.backup`), lưu vào
  `~/Documents/SaoLuu_TaoPage/<ngày_giờ>/` (đổi bằng TAOPAGE_BACKUP_DIR): du_lieu_tao_page.zip (data/) +
  so_ix_mahoa.dmg (sổ ix AI_01, AES-256, mật khẩu người dùng gõ qua hộp thoại → hdiutil stdin) + hướng dẫn khôi phục.
  Pha 1 (tự động): tick profile + tên Page → tạo Page (avatar ngẫu nhiên, Luôn mở cửa) → lưu ID → ĐÓNG Chrome → "chờ mời via".
  Pha 2 (tab Mời via, người dùng ngồi xác nhận): danh sách chờ mời tách 2 nhóm ixBrowser / Chrome, mỗi nhóm có nút chạy riêng
  (`grant_sources`); cuốn chiếu 1 nick chờ + N nick chuẩn bị sẵn, mời các via chính toàn quyền;
  FB đòi mật khẩu MỖI lần mời → người dùng tự chọn mật khẩu tự điền (tool KHÔNG nhập/chọn mật khẩu).
  Trước khi mời, đọc trang Quyền truy cập: via đã có quyền / đã được mời (dòng "Lời mời sẽ hết hạn sau N ngày" — kể cả
  mời tay ngoài tool) → ghi nhận, KHÔNG mời lại; đủ 2 via thì job xong, đóng nick, sang nick kế tiếp (`fb.access_state`).
  Chạy TUẦN TỰ (người dùng chốt): mỗi lúc 1 profile, xong/lỗi → đóng Chrome profile đó (kể cả cửa sổ mở sẵn) rồi mới
  sang profile tiếp; mở via xong chờ ngẫu nhiên 10–20 giây; trước mỗi thao tác chính nghỉ ngẫu nhiên 3,5–6,5 giây (thao tác phụ: chọn gợi ý, bật công tắc, chuyển trang… = 60%), gõ TỪNG ký tự với độ trễ ngẫu nhiên riêng 150–200 ms (`fb.type_human`; tất cả ở Cài đặt). Ước tính (chưa tính FB tải trang): pha 1 ≈ 1 phút 35 – 2 phút 21/Page; pha 2 ≈ 1 phút 19 – 1 phút 55/nick (2 via, chưa tính lúc bạn xác nhận mật khẩu). Lỗi/checkpoint → hàng lỗi (+ ảnh). LỖI KHI TẠO PAGE (FB báo tạo quá nhiều / lỗi chung / checkpoint) → pha 1 TỰ DỪNG ngay (`runner._halt_create`: tắt `create_on`, giữ `create_stop` = ĐÚNG câu lỗi FB → banner đỏ ⛔ trên web + ghi nhật ký), KHÔNG chạy tiếp profile khác; bấm "Chạy pha 1" lại để xoá trạng thái và tiếp tục (người dùng chốt 2026-11-17). Hàng chờ pha 2 có TICK CHỌN + nút "Bỏ khỏi hàng chờ" (ready_grant→done, GIỮ Page trong nhật ký; vd. đã mời tay — `db.skip_grant`, bỏ nhiều cùng lúc). Tab **Nhật ký Page**: popup tên/ID/delegate/via/thời gian tạo + đánh dấu đã dùng; Page chưa mời đủ 2 via có nút "Chạy pha 2" (`db.requeue_grant` → ready_grant, rồi bấm chạy ở tab Mời via). DB `data/page_factory.db`; Page tạo xong tự vào `data/pages.db`.
  Cờ `page_created` → không bao giờ tạo trùng. FB có 2 mẫu form tạo Trang ("Tên Trang" / "Tên Trang (bắt buộc)");
  một số via (không phải tất cả) có thêm màn "Chọn loại Trang" sau khi tạo → tick **Doanh nghiệp**, chờ 5 giây, đóng popup che
  (hộp "Tạo mã PIN" Messenger…), bấm Tiếp/Tiếp tục (bị che → bấm bằng lệnh). Page bỏ dở thường không có trong menu chuyển
  trang → mở trang Page, bấm "Chuyển ngay". Page bỏ dở trình hướng dẫn: đóng hộp
  "Chào mừng bạn đến với Trang mới" (Dùng Trang) + bù avatar. ID Page dự phòng: `/pages/?category=your_pages` (ở nick cá nhân).
  Menu tài khoản = `role=dialog` có nút "Đăng xuất" (khung Messenger cũng là dialog).
  Hộp "Bạn đang ở chế độ ngủ" (nick bật giờ nghỉ, hiện ban đêm, che toàn trang) → tự bấm OK (`dismiss_blocking_popups`, gọi trong goto + trước thao tác chính).
  Tên Page: ô Mẫu tên gợi ý 50 tên chim ("Chim chào mào {chu}" → một…mười lăm), mỗi tên tối đa 15 Page (Cài đặt);
  profile ixBrowser gợi ý 50 tên chim tiếng Anh kiểu B ("Robin Bird {en}" → One…Fifteen); mẫu {en} chỉ điền dòng ix, {chu}
  chỉ điền dòng Chrome; tự bỏ số đã dùng + cảnh báo nên bắt đầu từ số nào; thiếu số → ô mẫu tên thứ hai; server chặn tên trùng.
  GIÃN CÁCH tạo Page theo nick (Cài đặt `page_cooldown_days`, mặc định 6): thêm job mà nick có Page gần nhất trong Nhật ký
  < N ngày / đang có job chờ tạo / chọn 2 lần trong lượt → server trả 409 `cooldown` + danh sách → popup: tick bỏ nick hoặc
  "Vẫn tạo tất cả" (gửi lại với `force`). Danh sách profile có nhãn 🕒 số ngày từ Page gần nhất.
  Hạng mục: chọn cố định hoặc "🎲 Ngẫu nhiên" (bốc cho từng Page lúc tạo, ghi lại vào job) trong 8 hạng mục đã kiểm tra
  có trong gợi ý FB: Kinh doanh, Kinh doanh tại nhà, Dịch vụ kinh doanh, Trung tâm kinh doanh, Mua sắm & bán lẻ,
  Trung tâm mua sắm, Dịch vụ mua sắm, Khu vực mua sắm (sửa ở Cài đặt).
  SONG NGỮ: FB trên Chrome = tiếng Việt, trên ixBrowser = tiếng Anh (giả lập en-US). Mọi chữ giao diện ở bảng `T` trong
  `page_factory/fb.py` (Việt + Anh); hạng mục tự đổi tên Anh qua `CATEGORY_EN` (Home Businesses, Business service,
  Shopping & retail…). Đã chạy thật tạo Page tiếng Anh trên ix #13 (2026-11-10). Gặp chữ mới → thêm biến thể vào `T`.
  Nhận diện nick: cookie `c_user` = nick cá nhân, `i_user` = đang ở danh nghĩa Page.
  TỰ NHẬP MẬT KHẨU (người dùng tự viết & tự quản lý, 2026-11-11): `page_factory/auto_pw.py` (`confirm_reauth`) + `Runner._try_auto_password`, sau công tắc Cài đặt `auto_password` (MẶC ĐỊNH TẮT); mật khẩu ở Keychain macOS (service `autocampset-fb`, account = slug profile, cần `keyring` trong venv). Kết quả khác ok → quay về chờ xác nhận tay; `blocked` → checkpoint. Claude KHÔNG sửa/chạy thử phần này; khi Claude test pha 2 thì để công tắc TẮT. Ô NHẬP MẬT KHẨU ở tab Cài đặt (danh sách nick + ô mật khẩu, nút "Lưu mật khẩu vào Keychain") lưu thẳng vào Keychain qua `/api/passwords` (GET chỉ trả has_pw, KHÔNG trả mật khẩu; POST {set:{slug:pw}} → keyring; `-`=xoá); server không ghi mật khẩu ra log/DB/settings. CLI thay thế: `page_factory/luu_matkhau.py`.
- **Tab Via (hub theo dõi via)** trong tool Tạo Page (2026-12-15, `page_factory/hub.py`, CHỈ ĐỌC, KHÔNG extension, KHÔNG
  Graph API — người dùng chọn hướng CDP thay cho kiểu extension của AdsCheck Control Hub): luồng nền KIỂM TRA NHẸ mỗi
  `hub_interval` giây (mặc định 60) cho mọi profile Chrome + ix, không mở Chrome: cookie trên đĩa (`profiles.fb_session`)
  + Chrome đang mở có cổng debug → `/json/list` (tab ở /checkpoint… = Checkpoint) + `Storage.getCookies` qua WebSocket
  tự viết (thư viện chuẩn) → UID c_user. Chrome chạy nền 0 cửa sổ → CDP không đọc được cookie, dùng cookie đĩa.
  QUÉT SÂU (nút Quét / Quét đã chọn) = `autocamp.scan` lần lượt từng via, hub tự mở thì tự đóng; chỉ bắt đầu khi RUNNER
  không chạy job; RUNNER coi via đang quét là bận (`external_busy`, tính vào max_windows). Bảng DB (page_factory.db):
  `via_status`, `via_meta` (thư mục + tag), `via_folders`, `via_events` (đổi trạng thái FB + quét). Đổi sang Văng/
  Checkpoint → báo Telegram qua bot Lên camp (`hub.notify`, chỉ sendMessage; công tắc `hub_alert` + nút Gửi thử ở Cài đặt).
  Giao diện kiểu Control Hub: thẻ thống kê (bấm để lọc), cột Thư mục, tab VIA / TK QC / Page (TK QC + Page lấy từ
  kết quả quét `scan:<slug>` trong camp.db), tag, Mở / Quét / Đồng bộ / lịch sử. Chưa có: ngưỡng/limit/nợ TK QC.
  Cookie còn ≠ nick còn sống (FB huỷ phiên/checkpoint phía máy chủ, cookie trên máy không đổi) → nhãn "Còn phiên (chưa xác
  minh)"; chỉ "Văng" là chắc. KIỂM TRA THẬT (`hub.verify_profile`, nút + tự động theo lịch, 2026-12-15): Chrome bản chép mở
  bằng `open -g -j -n -a "Google Chrome" --args …` (ẨN app, đã đo: KHÔNG giành màn hình; chỉ `-g` thì vẫn giành ~5 giây),
  thu nhỏ cửa sổ, `Target.createTarget` tab nền → tải facebook.com → URL /checkpoint|/login, chữ `fb.T["blocked"]`, cookie
  c_user → ok/logged_out/checkpoint → đóng (nick đang mở sẵn: chỉ mở/đóng tab nền). ~10–13 giây/nick. KHÔNG headless.
  Lịch: `verify_auto` (mặc định BẬT), giờ ngẫu nhiên trong [`verify_from`, `verify_to`) = 8–23h, mỗi via ~`verify_every_h`
  = 24 giờ, mỗi lần xếp 1 via, chỉ khi RUNNER rảnh, bỏ qua via đã văng/checkpoint; lỗi kỹ thuật → thử lại sau 1–2 giờ.
  Kết quả xấu được giữ tới khi cookie (thời điểm tạo xs) đổi. Kiểm tra thật + Quét sâu chung 1 hàng việc (bấm tay chen trước
  việc tự động). Đã thử thật: TK-36 → còn sống (UID 61554090722340), Gmail → văng. ix: chưa thử (máy chưa có sổ ix).
- `autocamp/ix.py`: nguồn profile **ixBrowser không cần Local API** (gói Miễn phí không có API). Dùng CHUNG sổ capture
  `~/Desktop/AI_01/logs/ix_profiles.json` + khoá `AI_01/logs/launch.lock` với project AI_01 (`ix_core.py`): chạy lại lệnh gốc
  của ix (giữ proxy + vân tay `--extended-parameters`) thêm `--remote-debugging-port` = 9555 + thứ tự key trong sổ; đóng = SIGTERM.
  Slug `ix-13`… Capture hồ sơ mới làm ở AI_01. Hồ sơ đang mở tay trong ix → từ chối; AI_01 đang dùng → hoãn 60s.
  ix cập nhật nhân (`ixBrowser-Resources/chrome/151-xxxx`) → phải capture lại. Tool Tạo Page hiện cả [Chrome] và [ix].
- `devtools/fb_explore.py`: đọc/thao tác giao diện qua CDP — `launch "<profile>"` rồi `snap/goto/click/shot`, hoặc `-p <profile>`.
- `devtools/fb_pin.py`: thả ghim theo toạ độ trên bản đồ — **chưa ổn định, không dùng trong worker**.
- `video chạy quảng cảo/` (chú ý chữ "cảo"): video1–4.mp4 — worker phải **tự tải lên** thư viện của từng tài khoản QC.
- **Worker lên camp** `autocamp/camp_worker.py` + `autocamp/camp_db.py` (DB `data/camp.db`, ảnh lỗi `data/camp_shots/`):
  1 job = 1 chiến dịch/1 nhóm/1 quảng cáo, chạy 15 bước theo `docs/quy_trinh_len_camp.md`, lưu bước xong + ID ngay → chạy lại
  tiếp từ bước dở, không tạo trùng. MẶC ĐỊNH chỉ bản nháp (dừng trước "Đăng" → `draft_ready`); Đăng khi job có `--publish`
  hoặc `allow-publish <id>` rồi `run`. Lệnh: `$PY -m autocamp.camp_worker add --profile --act --name --delegate --audience
  --video --budget [--start HH:MM] [--publish] | run <id> | list | show <id> | allow-publish <id>`.
  NGÀY BẮT ĐẦU LUÔN = HÔM SAU của ngày đăng (GMT+7), giờ mặc định 04:30 (người dùng chốt 2026-11-14); worker đặt lại
  ngày này + kiểm tra điểm cải thiện AI ngay trước khi bấm Đăng.
  ĐÃ CHẠY THẬT 2026-11-14: job #1 "15/11 Lagi BT (thu worker)" và #2 "16/11 Lagi BT (thu worker 2)" (TK-36, Hana 2)
  → draft_ready, rà 3 cấp không lỗi (~7 phút/job). Job #2 ĐÃ ĐĂNG bằng worker (2026-11-14, người dùng cho phép) →
  "Đã lên lịch" từ 15/11/2026 04:30. Job #1 vẫn là bản nháp.
  LỖI → GIỮ NGUYÊN TAB (người dùng chốt 2026-11-16): job lỗi/checkpoint KHÔNG đóng tab Ads Manager đang làm (gắn
  `window.name = autocamp-job-<id>`). Quy trình sửa: người dùng nhờ Claude sửa code → nạp lại web (stop.sh + chạy lại server,
  tab Chrome không mất) → bấm Chạy lại → worker tìm lại tab đó, làm "về nick cá nhân/kiểm tra TK" trong TAB TẠM, rồi chạy tiếp
  NGAY bước lỗi trên màn đang mở (không tải lại nếu đúng màn; làm không được thì tải lại trong cùng tab và làm lại 1 lần).
  Job xong (nháp đủ/đã đăng) hoặc dừng mềm → đóng tab như cũ. Tab giữ lại tốn RAM: xoá job lỗi thì tự đóng tab đó bằng tay.
  2 KIỂU CAMP (2026-11-16): bài viết MỚI (video + văn bản theo tên Trang; sau khi gắn video BỎ "File phương tiện liên quan"
  đề xuất) hoặc bài viết CÓ SẴN (cột `ad_kind`; web nút "+ Bài viết có sẵn" → chọn bài mới nhất tự động / bài đã quét /
  nhập ID tay; worker đọc ID TỪ HỘP "Chọn bài viết", KHÔNG từ feed). Ngày+giờ bắt đầu nay TUỲ Ý (bỏ cơ chế +1).
  Chi tiết cuối docs/quy_trinh_len_camp.md.
  ĐÃ ĐĂNG THẬT qua "Xem lại và đăng" 2026-11-17: job #9 (Hana 2) → bỏ tích QC lỗi, đăng đúng 1 QC của job (các nháp
  lỗi/khác KHÔNG bị đăng). Đăng = thoát ra danh sách → "Xem lại và đăng" → hộp "Xem lại mục nháp": bỏ tích dòng lỗi, chốt
  còn đúng 1 QC hợp lệ của job + Chiến dịch ≤ 1 rồi Đăng.
  Bài học: `--delegate` phải là delegate ID (pages.db), KHÔNG phải ID trang/URL Page; worker tự đóng tab nó mở (tab Ads Manager
  ngốn RAM, máy 8 GB); thư viện đã có video trùng tên → chọn lại, không tải thêm.
- **Web lên camp + hàng đợi + bot Telegram** (2026-11-14) — `camp_web/server.py` (http://127.0.0.1:8000, biểu tượng Desktop **Lên camp.app** → `camp_web/launch.sh` chạy nền, log `data/camp_web.log`; **Tắt Lên camp.app** → `camp_web/stop.sh`, hỏi lại nếu đang có job; hoặc `LenCamp.command`):
  1 tiến trình chạy cả web, hàng đợi `autocamp/camp_runner.py` (RUNNER: lấy job 'pending', chạy LẦN LƯỢT từng job bằng
  CampWorker; Bật/Dừng — Dừng = dừng MỀM trước bước kế tiếp, job về 'pending'; khởi động lại: 'running' → 'pending')
  và bot `autocamp/camp_bot.py` (bot RIÊNG, KHÔNG dùng chung bot AI_01; gọi Bot API bằng urllib long polling).
  Nhập job QUA WEB (người dùng chốt): bảng nhiều dòng — nick, TK QC, Trang (từ data/pages.db), đối tượng đã lưu, video
  (thư mục video), ngân sách, GIỜ, tên camp (tự gợi ý "dd/mm <đối tượng>" theo ngày mai), tick **Đăng** = cho phép worker
  tự bấm Đăng. Token bot ở Keychain (service `autocampset-camp-bot`, account `token`), nhập ở tab Bot của web; ghép chat
  bằng `/start <mã 6 số>` (mã 1 lần) → chỉ chat đó điều khiển (setting `bot_chat_id`). Bot: báo bắt đầu/nháp xong/đã đăng/
  lỗi (kèm ảnh)/checkpoint; lệnh /menu /jobs /job N /run N /publish N (LUÔN hỏi lại [✅ Đăng][Huỷ]) /on /off /nicks.
  Đã thử: API web, chặn dữ liệu sai/Origin lạ, lệnh bot + ghép chat (giả lập, chưa có token thật). CHƯA chạy hàng đợi với job thật.
- **Quét nick** `autocamp/scan.py` (2026-11-16, CHỈ ĐỌC): nút 🔍 Quét cạnh ô Nick trên web (hoặc `$PY -m autocamp.scan TK-36`)
  → mở 1 tab, đọc Page nick quản lý + delegate ID (`fb.list_my_pages`, thiếu thì `read_delegate_id`), danh sách TK QC ở ô chọn
  tài khoản (trang Đối tượng), rồi nhóm "Đối tượng đã lưu" của từng TK (bấm mũi tên đầu dòng nhóm) → lưu setting `scan:<slug>`
  trong camp.db. Web: chọn nick đã quét → TK QC/đối tượng thành danh sách chọn, ô Trang gõ tìm theo tên → tự lấy delegate ID.
  KHÔNG lấy access token để gọi Graph API (bị chặn, và không nên) — chỉ đọc giao diện. Chưa mở các BM trong ô chọn tài khoản.
- **Lên camp qua connector MCP Meta Ads** (thử thật Hana 1, 2026-12-18, nháp chưa đăng): chi tiết + bẫy ở cuối
  `docs/quy_trinh_len_camp.md`. Đối tượng đã lưu phải HỌC 1 lần (`autocamp/audience_learn.py`, bảng `audience_specs`
  trong camp.db) vì connector không bung `saved_audience_id`; nút Cuộc trò chuyện dựng bằng JSON `page_welcome_message`.
  Đăng qua connector (`ads_activate_entity`) CHƯA được duyệt thay "Xem lại và đăng (1)".
  HÀNG ĐỢI PROMPT (2026-12-18): tab "💬 Prompt (connector)" trên web Lên camp → `autocamp/prompt_runner.py` chạy
  `claude -p` lần lượt từng prompt (thêm/sửa/xoá/giữ/dừng/chạy lại), chỉ tạo NHÁP (tool đăng/xoá bị chặn), dữ liệu qua
  `autocamp/mcp_ctx.py`. Cần Claude dòng lệnh đăng nhập + thấy connector (nút Kiểm tra kết nối). Chi tiết cuối quy_trinh_len_camp.md.
  Video: thư viện TK chưa có → Claude nền TỰ TẢI từ `video chạy quảng cảo/` (`mcp_ctx upload`), ảnh bìa = `picture` của
  video. HÀNG ĐỢI TRÌNH DUYỆT (Playwright) ĐÃ TẮT 2026-12-19 — chỉ lên camp qua hàng đợi prompt (người dùng chốt).
  File phương tiện liên quan: tắt bằng `related_media_user_opted_out=true` trên QC (quy tắc 9). Web mở thẳng tab
  "💬 Hàng đợi prompt" (bảng chọn TK/đối tượng đã học/Trang/video/ngân sách/giờ → prompt chuẩn); tab trình duyệt ở `/#worker`.
- Chưa có: chạy song song nhiều nick (Supervisor) — hiện mỗi lúc 1 job. V2 chưa có venv; tạm dùng `/Users/mac/Documents/AutoCampSet/.venv/bin/python` (có Playwright 1.60).

## Quyết định đã chốt (không bàn lại trừ khi người dùng yêu cầu)
- Tạo camp bằng nút **Tạo** trên giao diện. KHÔNG nhập file CSV (bị chặn đăng #3738001; nhân bản không gỡ được cờ).
- Vị trí (ghim) lấy từ **đối tượng đã lưu chế độ thường**, mỗi tài khoản QC có sẵn 10 đối tượng (10 tỉnh) do người dùng tạo.
- Trang chọn theo **delegate ID** lấy từ `data/pages.db` (việc còn phải thử: ô tìm Trang có tìm được bằng ID không).
- **Không dùng bất kỳ Advantage+ nào** (ngân sách, đối tượng, vị trí QC, điểm cải thiện AI, "Áp dụng đề xuất").
- Cố định: Lượt tương tác · Đấu giá · ngân sách cấp nhóm QC · Đích đến tin nhắn · Tăng tối đa số cuộc trò chuyện · chỉ Facebook · chỉ di động.

## Phần người dùng tự làm (không tự động)
Đăng nhập nick; xác thực lại từng tài khoản QC (FB đòi reauth riêng mỗi tài khoản); tạo 10 đối tượng đã lưu/tài khoản;
cấp quyền Page cho nick; nhập Page + delegate ID vào tool Quản lý Page; để video vào thư mục video.

## Quy tắc an toàn khi thao tác Ads Manager
- **Mặc định chỉ tạo bản nháp.** Chỉ bấm **Đăng** khi người dùng cho phép rõ ràng trong lần yêu cầu đó (đăng = tiêu tiền).
- Đăng bằng **"Xem lại và đăng (1)"** trên DANH SÁCH đã LỌC đúng 1 QC (URL `manage/ads?...&selected_ad_ids=...`),
  KHÔNG bấm "Đăng" ở màn chỉnh sửa (người dùng chốt 2026-11-17). Worker chốt nút phải là **(1)**, hộp "Xem lại mục
  nháp" đúng 1 QC + cột Lỗi trống mới Đăng; nút không phải (1) hoặc có lỗi → DỪNG. Không dùng "Xem lại và đăng (N)"
  ở danh sách CHƯA lọc (sẽ đăng mọi bản nháp).
- Không tự nhập mật khẩu / vượt checkpoint / reauth — dừng và nhờ người dùng.
- Không nhấn Escape trong màn chỉnh sửa; không bấm "Áp dụng ngay"/đề xuất; không xoá camp/đối tượng của người dùng khi chưa được phép.
- Tài khoản thử nghiệm (nick TK-36): Hana 1 `1295213575052102` (đối tượng "Đà Lạt") và Hana 2 `1049373589722426` ("Thanh Hoá - Nam Nữ", "Thanh Hoá - Nữ", "lagi BT") (có camp thật "23/9 Đình Đạt Huế", "22/9 HT2" — không sửa camp thật).

## Cách người dùng ra lệnh (ví dụ)
- "Lên camp: tài khoản 1049373589722426, tỉnh lagi BT, Page delegate 1320151624514817, video1.mp4, 280.000đ/ngày, bắt đầu 4:30 ngày mai — chỉ tạo nháp" / "… — đăng luôn".
- "Dựng khung V2 theo kiến trúc trong CLAUDE.md."
