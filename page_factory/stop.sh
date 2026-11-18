#!/bin/bash
# Tắt tool Tạo Page. Gọi với "status" → in số profile đang làm việc (để biểu tượng hỏi lại trước khi tắt).
# Chỉ tắt đúng tiến trình đang giữ cổng 8791 (không dùng pkill -f: dễ diệt nhầm tiến trình khác có cùng chuỗi lệnh).
PORT=8791
URL="http://127.0.0.1:$PORT/"
UIDIR="/Users/mac/Documents/AutoCampSetV2/data/ui_chrome"

# Đóng cửa sổ Chrome RIÊNG đang hiển thị giao diện tool (do launch.sh mở với --user-data-dir=$UIDIR).
# Chỉ nhắm đúng thư mục ui_chrome nên KHÔNG đụng Chrome hằng ngày hay các bản chép profile.
close_ui() {
  local p
  p=$(pgrep -f -- "--user-data-dir=$UIDIR" 2>/dev/null)
  [ -n "$p" ] && kill $p 2>/dev/null
}

if [ "$1" = "status" ]; then
  curl -s --max-time 2 "${URL}api/state" \
    | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["runner"]["active"])' 2>/dev/null || echo 0
  exit 0
fi

PIDS=$(lsof -nP -t -iTCP:$PORT -sTCP:LISTEN 2>/dev/null)
if [ -z "$PIDS" ]; then
  close_ui
  echo "Tool đang không chạy."
  exit 0
fi
kill $PIDS 2>/dev/null
for i in $(seq 1 20); do
  [ -z "$(lsof -nP -t -iTCP:$PORT -sTCP:LISTEN 2>/dev/null)" ] && { close_ui; echo "Đã tắt tool Tạo Page."; exit 0; }
  sleep 0.5
done
kill -9 $PIDS 2>/dev/null
close_ui
echo "Đã tắt tool Tạo Page."
