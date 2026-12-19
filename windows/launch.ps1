# Bật tool Tạo Page chạy nền (không cửa sổ dòng lệnh) rồi mở trình duyệt — bản Windows của page_factory/launch.sh.
# Biểu tượng "Tạo Page" trên Desktop gọi script này. Đang chạy sẵn → chỉ mở lại trình duyệt.
$Root = Split-Path -Parent $PSScriptRoot
$Py   = Join-Path $Root '.venv\Scripts\pythonw.exe'
$Url  = 'http://127.0.0.1:8791/'
$Log  = Join-Path $Root 'data\page_factory.log'
Add-Type -AssemblyName System.Windows.Forms

function Test-Tool {
  try { return (Invoke-WebRequest "$($Url)api/ping" -UseBasicParsing -TimeoutSec 2).Content -match 'autocampset-page-factory' }
  catch { return $false }
}

if (Test-Tool) { Start-Process $Url; exit 0 }
if (-not (Test-Path $Py)) {
  [System.Windows.Forms.MessageBox]::Show("Chưa cài đặt môi trường chạy (.venv).`nChạy CaiDat_Windows.bat trong thư mục tool trước.", 'Tạo Page') | Out-Null
  exit 1
}
New-Item -ItemType Directory -Force (Join-Path $Root 'data') | Out-Null
$env:PYTHONUTF8 = '1'
Start-Process -FilePath $Py -WorkingDirectory $Root -WindowStyle Hidden `
  -ArgumentList @('page_factory\server.py', '--no-browser', '--log', "`"$Log`"")

for ($i = 0; $i -lt 40; $i++) {   # chờ server sẵn sàng (tối đa ~20 giây)
  if (Test-Tool) { Start-Process $Url; exit 0 }
  Start-Sleep -Milliseconds 500
}
[System.Windows.Forms.MessageBox]::Show("Không bật được tool — xem nhật ký:`n$Log", 'Tạo Page') | Out-Null
exit 1
