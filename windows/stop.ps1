# Tắt tool Tạo Page — bản Windows của page_factory/stop.sh.
# Chỉ tắt đúng tiến trình đang giữ cổng 8791. Đang có profile làm việc → hỏi lại trước khi tắt.
$Port = 8791
Add-Type -AssemblyName System.Windows.Forms

$active = 0
try { $active = [int](Invoke-RestMethod "http://127.0.0.1:$Port/api/state" -TimeoutSec 3).runner.active } catch {}
if ($active -gt 0) {
  $r = [System.Windows.Forms.MessageBox]::Show("Tool đang có $active profile làm việc. Vẫn tắt?", 'Tắt Tạo Page', 'YesNo', 'Warning')
  if ($r -ne 'Yes') { exit 0 }
}

$procIds = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
  Select-Object -ExpandProperty OwningProcess -Unique)
if ($procIds.Count -eq 0) {
  [System.Windows.Forms.MessageBox]::Show('Tool đang không chạy.', 'Tắt Tạo Page') | Out-Null
  exit 0
}
Stop-Process -Id $procIds -Force -ErrorAction SilentlyContinue
for ($i = 0; $i -lt 20; $i++) {
  if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) { break }
  Start-Sleep -Milliseconds 500
}
[System.Windows.Forms.MessageBox]::Show('Đã tắt tool Tạo Page.', 'Tắt Tạo Page') | Out-Null
