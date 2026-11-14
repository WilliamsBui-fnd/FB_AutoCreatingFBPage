#!/bin/bash
# Bật tool Tạo Page chạy nền (không cần cửa sổ Terminal) rồi mở trình duyệt.
# Biểu tượng "Tạo Page" trên Desktop gọi script này. Đang chạy sẵn → chỉ mở lại trình duyệt.
ROOT="/Users/mac/Documents/AutoCampSetV2"
PY="/Users/mac/Documents/AutoCampSet/.venv/bin/python"
URL="http://127.0.0.1:8791/"
LOG="$ROOT/data/page_factory.log"

if curl -s --max-time 2 "${URL}api/ping" | grep -q autocampset-page-factory; then
  open "$URL"
  exit 0
fi

cd "$ROOT" || exit 1
echo "===== $(date '+%Y-%m-%d %H:%M:%S') bật tool =====" >> "$LOG"
nohup "$PY" page_factory/server.py --no-browser >> "$LOG" 2>&1 &

for i in $(seq 1 30); do            # chờ server sẵn sàng (tối đa ~15 giây)
  if curl -s --max-time 1 "${URL}api/ping" | grep -q autocampset-page-factory; then
    open "$URL"
    exit 0
  fi
  sleep 0.5
done
echo "Không bật được tool — xem nhật ký: $LOG" >&2
exit 1
