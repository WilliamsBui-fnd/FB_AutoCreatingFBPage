# FBPage Auto Creating V2

Tool **tạo Page Facebook hàng loạt** + mời quản trị viên (via) toàn quyền, qua Playwright (CDP) trên profile Chrome / ixBrowser.

Tách từ hệ thống AutoCampSet V2 (phần tạo Page; phần lên camp quảng cáo ở repo riêng).

## Thành phần
- `page_factory/` — tool Tạo Page hàng loạt, web `http://127.0.0.1:8791` (2 pha: tạo Page → mời via). Chạy bằng venv có Playwright.
- `page_manager/` — tool Quản lý Page (lưu Page + delegate ID).
- `autocamp/profiles.py`, `autocamp/ix.py` — mở/đồng bộ profile Chrome (bản chép, cổng CDP cố định) và hồ sơ ixBrowser.
- `devtools/fb_explore.py` — đọc/thao tác giao diện Facebook qua CDP (khi phát triển).
- `TaoPage.command`, `QuanLyPage.command` — icon mở tool trên Desktop.
- `CLAUDE.md` — tài liệu đầy đủ (hướng dẫn, bẫy giao diện, quyết định đã chốt).

## KHÔNG nằm trong repo (xem `.gitignore`)
- `data/` — DB nick/Page/job (`page_factory.db`, `pages.db`), ảnh chụp lỗi, log. **Đây là dữ liệu chạy thật — sao lưu riêng** (`page_factory/backup.sh` → `~/Documents/SaoLuu_TaoPage/`).
- Video, token, khoá, `.venv`, `__pycache__`.

## Bảo mật
- Mật khẩu nick và token bot ở **Keychain macOS**, không nằm trong file.
- Các đường dẫn tuyệt đối trong code trỏ tới máy đang chạy (`/Users/mac/Documents/...`).
