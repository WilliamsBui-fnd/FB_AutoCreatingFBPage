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

## Chạy trên Windows
1. Cài Python 3.12 (`winget install -e --id Python.Python.3.12 --scope user`) và Google Chrome.
2. Nhấp đúp **`CaiDat_Windows.bat`** → tạo `.venv`, cài thư viện (`requirements.txt`), tạo 4 biểu tượng Desktop:
   **Tạo Page** (chạy nền, log `data/page_factory.log`), **Tắt Tạo Page**, **Quản lý Page**, **Sao lưu Tạo Page**.
   Không cần `playwright install`: tool nối vào Chrome có sẵn qua CDP.
3. Chép profile: bấm **"🔄 Đồng bộ từ Chrome chính"** → "Chép N profile mới" trong tool
   (hoặc `.venv\Scripts\python -m autocamp.profiles import --all`). Không cần thoát Chrome hằng ngày —
   profile nào đang mở thì bị bỏ qua (đóng cửa sổ của riêng profile đó rồi Dò lại). Chép 1 lần ~1–2 phút cho ~40 profile.
4. **Đăng nhập Facebook cho từng bản chép** (Windows bắt buộc làm bước này — xem lưu ý bên dưới):
   trong cùng hộp "Đồng bộ từ Chrome chính", bấm **"▶ Đăng nhập tuần tự N nick"** → tool mở lần lượt từng nick;
   đăng nhập Facebook trong cửa sổ Chrome rồi **đóng cửa sổ** là tool tự mở nick kế tiếp (hoặc bấm "Nick kế tiếp").
   Mỗi nick có ô **paste mật khẩu** (tuỳ chọn) lưu vào Credential Manager để dùng khi FB đòi nhập lại.
   (Hoặc làm lẻ: mục "🔑 Bản chép CHƯA đăng nhập" → "Mở để đăng nhập" → "Đóng & kiểm tra".)
   Nick đã đăng nhập chuyển sang "✅ Bản chép đã đăng nhập" và sẵn sàng tạo Page.

Khác biệt so với macOS (lớp tương thích ở `autocamp/osutil.py`, Mac vẫn chạy như cũ):
| | macOS | Windows |
|---|---|---|
| Chrome / dữ liệu Chrome | `/Applications/Google Chrome.app`, `~/Library/Application Support/Google/Chrome` | `chrome.exe` tự tìm (hoặc biến `AUTOCAMPSET_CHROME`), `%LOCALAPPDATA%\Google\Chrome\User Data` |
| Bản chép profile | `/Users/mac/Documents/AutoCampSet/chrome_profiles` | `%USERPROFILE%\Documents\AutoCampSet\chrome_profiles` (đổi bằng `AUTOCAMPSET_PROFILES`) |
| Liệt kê / đóng Chrome | `ps`, SIGTERM | psutil, lệnh CDP `Browser.close` → `taskkill` |
| Đưa cửa sổ lên trước | osascript | Win32 `SetForegroundWindow` |
| RAM trống | `memory_pressure` | psutil (RAM khả dụng) |
| Mật khẩu nick (keyring) | Keychain | Windows Credential Manager |
| Clipboard (Quản lý Page) | `pbpaste` | Win32 API |
| Sao lưu | `backup.sh` (zip + .dmg mã hoá) | `SaoLuu.bat` → `page_factory/backup.py` (zip + zip AES-256) |
| Khoá chung với AI_01 (ix) | fcntl | msvcrt |
| Đưa phiên đăng nhập vào bản chép | chép cookie từ Chrome chính (nút "Đồng bộ") | App-Bound chặn chép → đăng nhập thẳng trong bản chép ("Mở để đăng nhập") |

**Lưu ý Windows — phiên đăng nhập không chép được từ Chrome hằng ngày:** Chrome trên Windows 10/11 mã hoá cookie
kiểu **App-Bound Encryption** (`v20`), khoá gắn chặt với bản Chrome gốc + thư mục dữ liệu gốc nên bản chép **không giải mã
được** cookie chép sang → đăng nhập ở Chrome hằng ngày KHÔNG tự sang bản chép (khác macOS: khoá Keychain dùng chung nên chép
cookie được). Vì vậy trên Windows mỗi nick phải **đăng nhập thẳng một lần trong bản chép** (bước 4 ở trên); cookie do chính
bản chép ghi là `v10` (gắn với user Windows) nên **được lưu bền qua các lần chạy sau** — đã kiểm chứng. Nút/CLI "đồng bộ
cookie" của macOS bị tắt trên Windows (báo rõ cần "Mở để đăng nhập").

Sổ ixBrowser mặc định `%USERPROFILE%\Desktop\AI_01\logs\ix_profiles.json`
(đổi bằng `AUTOCAMPSET_IX_HOME`) — chưa có công cụ capture hồ sơ ix trên Windows.

## Bảo mật
- Mật khẩu nick và token bot ở **Keychain macOS** / **Windows Credential Manager**, không nằm trong file.
- Các đường dẫn tuyệt đối trong code trỏ tới máy đang chạy (`/Users/mac/Documents/...`).
