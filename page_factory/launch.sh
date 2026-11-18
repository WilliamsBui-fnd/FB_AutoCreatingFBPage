#!/bin/bash
# Bật tool Tạo Page chạy nền (không cần cửa sổ Terminal) rồi mở trình duyệt.
# Biểu tượng "Tạo Page" trên Desktop gọi script này. Đang chạy sẵn → chỉ mở lại trình duyệt.
ROOT="/Users/mac/Documents/AutoCampSetV2"
PY="/Users/mac/Documents/AutoCampSet/.venv/bin/python"
URL="http://127.0.0.1:8791/"
LOG="$ROOT/data/page_factory.log"

# Mở giao diện bằng một cửa sổ Chrome RIÊNG (user-data-dir riêng, chế độ --app) thay vì Chrome hằng ngày.
# Lý do: `open "$URL"` sẽ mở trong trình duyệt mặc định (= Chrome hằng ngày) → Chrome hằng ngày luôn chạy →
# chức năng "Chép profile mới" (đòi thoát hẳn Chrome hằng ngày) không bao giờ tick được. Cửa sổ riêng này có
# --user-data-dir khác thư mục mặc định nên daily_chrome_running() KHÔNG tính nó là Chrome hằng ngày.
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
UIDIR="$ROOT/data/ui_chrome"
open_ui() {
  if [ -x "$CHROME" ]; then
    "$CHROME" --user-data-dir="$UIDIR" --app="$URL" \
      --no-first-run --no-default-browser-check >/dev/null 2>&1 &
  else
    open "$URL"   # dự phòng: máy không có Chrome thì dùng trình duyệt mặc định
  fi
}

if curl -s --max-time 2 "${URL}api/ping" | grep -q autocampset-page-factory; then
  open_ui
  exit 0
fi

cd "$ROOT" || exit 1
echo "===== $(date '+%Y-%m-%d %H:%M:%S') bật tool =====" >> "$LOG"
nohup "$PY" page_factory/server.py --no-browser >> "$LOG" 2>&1 &

for i in $(seq 1 30); do            # chờ server sẵn sàng (tối đa ~15 giây)
  if curl -s --max-time 1 "${URL}api/ping" | grep -q autocampset-page-factory; then
    open_ui
    exit 0
  fi
  sleep 0.5
done
echo "Không bật được tool — xem nhật ký: $LOG" >&2
exit 1
