#!/bin/bash
# Sao lưu dữ liệu tool Tạo Page + sổ hồ sơ ixBrowser. Biểu tượng "Sao lưu Tạo Page" trên Desktop gọi script này.
# KHÔNG cần tắt tool: cơ sở dữ liệu được chép bằng `sqlite3 .backup` (bản sao nhất quán kể cả khi tool đang ghi).
#
# Mỗi lần sao lưu tạo thư mục <NƠI_LƯU>/<ngày_giờ>/ gồm:
#   du_lieu_tao_page.zip  — data/: page_factory.db (Nhật ký Page, hàng chờ, cài đặt), pages.db (Quản lý Page),
#                            ảnh lỗi, log
#   so_ix_mahoa.dmg       — ix_profiles.json của AI_01 trong ảnh đĩa mã hoá AES-256 (có proxy + mã 2FA ix)
#   HUONG_DAN_KHOI_PHUC.txt
# Nơi lưu mặc định: ~/Documents/SaoLuu_TaoPage (đổi bằng biến môi trường TAOPAGE_BACKUP_DIR, vd. thư mục Google Drive).
#
# Mật khẩu ảnh đĩa: hỏi bằng hộp thoại (gõ 2 lần); chỉ nằm trong biến của script và được đưa cho hdiutil qua stdin —
# không có trong dòng lệnh, không ghi ra file. Bấm Huỷ / để trống → bỏ qua phần sổ ix.
# Tuỳ chọn: --no-ix (bỏ qua sổ ix) · --password-stdin (đọc mật khẩu từ stdin thay vì hộp thoại — dùng khi kiểm thử).
set -u
ROOT="/Users/mac/Documents/AutoCampSetV2"
IXSTORE="/Users/mac/Desktop/AI_01/logs/ix_profiles.json"
DEST_BASE="${TAOPAGE_BACKUP_DIR:-$HOME/Documents/SaoLuu_TaoPage}"
STAMP=$(date +%Y-%m-%d_%H%M%S)
DEST="$DEST_BASE/$STAMP"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
NO_IX=0; PW_STDIN=0
for a in "$@"; do
  [ "$a" = "--no-ix" ] && NO_IX=1
  [ "$a" = "--password-stdin" ] && PW_STDIN=1
done
fail() { echo "LỖI: $*" >&2; exit 1; }

mkdir -p "$DEST" || fail "không tạo được thư mục $DEST"
chmod 700 "$DEST_BASE" "$DEST"

# ---------------------------------------------------------------- 1. dữ liệu tool
mkdir -p "$TMP/data"
for db in page_factory.db pages.db; do
  [ -f "$ROOT/data/$db" ] || continue
  sqlite3 "$ROOT/data/$db" ".backup '$TMP/data/$db'" || fail "sao lưu $db thất bại"
  ok=$(sqlite3 "$TMP/data/$db" "PRAGMA integrity_check;")
  [ "$ok" = "ok" ] || fail "bản sao $db không toàn vẹn: $ok"
  sqlite3 "$TMP/data/$db" "PRAGMA journal_mode=DELETE;" >/dev/null   # gộp về 1 file, không kèm -wal/-shm
done
[ -d "$ROOT/data/page_factory_shots" ] && cp -R "$ROOT/data/page_factory_shots" "$TMP/data/"
[ -f "$ROOT/data/page_factory.log" ] && cp "$ROOT/data/page_factory.log" "$TMP/data/"
PAGES=$(sqlite3 "$TMP/data/page_factory.db" "SELECT COUNT(*) FROM jobs WHERE page_created=1;" 2>/dev/null || echo "?")
QL=$(sqlite3 "$TMP/data/pages.db" "SELECT COUNT(*) FROM pages;" 2>/dev/null || echo "?")
rm -f "$TMP"/data/*.db-wal "$TMP"/data/*.db-shm        # bản sao đã gộp về 1 file — bỏ file phụ
(cd "$TMP" && zip -qr "$DEST/du_lieu_tao_page.zip" data) || fail "nén dữ liệu thất bại"
echo "✅ Dữ liệu tool: $PAGES Page trong Nhật ký, $QL Page trong Quản lý Page"

# ---------------------------------------------------------------- 2. sổ hồ sơ ix (mã hoá)
IX_NOTE="⏭ Bỏ qua sổ hồ sơ ix"
if [ $NO_IX -eq 0 ] && [ -f "$IXSTORE" ]; then
  PW=""
  if [ $PW_STDIN -eq 1 ]; then
    IFS= read -r PW
  else
    ask() { osascript -e "text returned of (display dialog \"$1\" default answer \"\" with hidden answer with title \"Sao lưu Tạo Page\" buttons {\"Bỏ qua sổ ix\", \"OK\"} default button \"OK\" cancel button \"Bỏ qua sổ ix\")" 2>/dev/null; }
    PW=$(ask "Đặt mật khẩu cho bản sao lưu SỔ HỒ SƠ ixBrowser (có proxy + mã 2FA). Ghi nhớ mật khẩu này — mất là không mở được bản sao lưu.")
    if [ -n "$PW" ]; then
      PW2=$(ask "Gõ lại mật khẩu để xác nhận")
      [ "$PW" = "$PW2" ] || { PW=""; IX_NOTE="⚠️ Hai lần gõ mật khẩu không khớp → chưa sao lưu sổ ix (chạy lại)"; }
      PW2=""
    fi
  fi
  if [ -n "$PW" ]; then
    mkdir -p "$TMP/ix" && cp "$IXSTORE" "$TMP/ix/" && chmod 600 "$TMP/ix/ix_profiles.json"
    printf '%s' "$PW" | hdiutil create -quiet -srcfolder "$TMP/ix" -volname "SoHoSoIx_$STAMP" \
        -encryption AES-256 -stdinpass -format UDZO "$DEST/so_ix_mahoa.dmg" || fail "tạo ảnh đĩa mã hoá thất bại"
    # Kiểm tra mở lại được bằng đúng mật khẩu và nội dung khớp bản gốc
    mkdir -p "$TMP/mnt"
    printf '%s' "$PW" | hdiutil attach -quiet -stdinpass -nobrowse -readonly -mountpoint "$TMP/mnt" \
        "$DEST/so_ix_mahoa.dmg" || fail "không mở lại được ảnh đĩa vừa tạo"
    if cmp -s "$TMP/mnt/ix_profiles.json" "$IXSTORE"; then
      N=$(/usr/bin/python3 -c "import json,sys; print(len(json.load(open(sys.argv[1]))))" "$TMP/mnt/ix_profiles.json")
      IX_NOTE="✅ Sổ hồ sơ ix: $N hồ sơ, ảnh đĩa mã hoá AES-256 (đã mở thử bằng mật khẩu, khớp bản gốc)"
    else
      IX_NOTE="⚠️ Ảnh đĩa sổ ix tạo xong nhưng nội dung không khớp bản gốc — kiểm tra lại"
    fi
    hdiutil detach -quiet "$TMP/mnt" || hdiutil detach -quiet -force "$TMP/mnt"
    PW=""
  elif [ "$IX_NOTE" = "⏭ Bỏ qua sổ hồ sơ ix" ] && [ $PW_STDIN -eq 0 ]; then
    IX_NOTE="⏭ Bỏ qua sổ hồ sơ ix (không đặt mật khẩu)"
  fi
elif [ ! -f "$IXSTORE" ]; then
  IX_NOTE="⏭ Không thấy sổ hồ sơ ix ($IXSTORE)"
fi
echo "$IX_NOTE"

# ---------------------------------------------------------------- 3. hướng dẫn khôi phục
cat > "$DEST/HUONG_DAN_KHOI_PHUC.txt" <<EOF
Bản sao lưu tool Tạo Page — $STAMP

KHÔI PHỤC DỮ LIỆU TOOL (Nhật ký Page, hàng chờ, cài đặt, Quản lý Page)
 1. Bấm biểu tượng "Tắt Tạo Page" trên Desktop.
 2. Giải nén du_lieu_tao_page.zip → thư mục data/.
 3. Trong $ROOT/data/ xoá page_factory.db-wal và page_factory.db-shm (nếu có),
    rồi chép page_factory.db và pages.db từ bản giải nén đè vào.
 4. Bấm "Tạo Page" để bật lại tool.

KHÔI PHỤC SỔ HỒ SƠ ixBrowser
 1. Nhấp đúp so_ix_mahoa.dmg, gõ mật khẩu đã đặt lúc sao lưu.
 2. Chép ix_profiles.json vào $(dirname "$IXSTORE")/
 3. Trong Terminal: chmod 600 "$IXSTORE"
 4. Tháo ảnh đĩa (Eject).
 Lưu ý: nếu ixBrowser đã cập nhật nhân trình duyệt sau ngày sao lưu, phải capture lại hồ sơ ở AI_01.
EOF

SIZE=$(du -sh "$DEST" | cut -f1)
echo "📁 $DEST ($SIZE)"
