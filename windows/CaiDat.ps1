# Cài đặt tool trên Windows: tạo .venv, cài thư viện, tạo biểu tượng trên Desktop.
# Chạy lại bao nhiêu lần cũng được (cập nhật thư viện + tạo lại biểu tượng).
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# ---------------------------------------------------------------- 1. tìm Python 3.10+
$py = $null
foreach ($c in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
                 "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
                 "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
                 "$env:ProgramFiles\Python312\python.exe")) {
  if (Test-Path $c) { $py = $c; break }
}
if (-not $py -and (Get-Command py -ErrorAction SilentlyContinue)) { $py = (& py -3 -c "import sys; print(sys.executable)") }
if (-not $py) {
  Write-Host 'Chưa có Python. Cài bằng lệnh:  winget install -e --id Python.Python.3.12 --scope user' -ForegroundColor Red
  exit 1
}
Write-Host "Python: $py"

# ---------------------------------------------------------------- 2. môi trường ảo + thư viện
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
  Write-Host 'Tạo môi trường ảo .venv ...'
  & $py -m venv "$Root\.venv"
}
$vpy = "$Root\.venv\Scripts\python.exe"
& $vpy -m pip install --disable-pip-version-check -q --upgrade pip
& $vpy -m pip install --disable-pip-version-check -r "$Root\requirements.txt"
if ($LASTEXITCODE -ne 0) { Write-Host 'Cài thư viện thất bại.' -ForegroundColor Red; exit 1 }
New-Item -ItemType Directory -Force "$Root\data" | Out-Null

# ---------------------------------------------------------------- 3. kiểm tra Chrome
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($chrome) { Write-Host "Chrome: $chrome" } else { Write-Host 'CẢNH BÁO: chưa thấy Google Chrome — cài Chrome trước khi chạy tool.' -ForegroundColor Yellow }

# ---------------------------------------------------------------- 4. biểu tượng Desktop
$ws   = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$ps   = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
function New-Lnk($name, $target, $arguments, $icon) {
  # WScript.Shell không lưu được tên file có dấu → lưu tên ASCII tạm rồi đổi tên
  $tmp = Join-Path $desk ("_autocamp_tmp_{0}.lnk" -f [guid]::NewGuid().ToString('N'))
  $l = $ws.CreateShortcut($tmp)
  $l.TargetPath = $target
  $l.Arguments = $arguments
  $l.WorkingDirectory = $Root
  if ($icon) { $l.IconLocation = $icon }
  $l.Save()
  Move-Item -LiteralPath $tmp -Destination (Join-Path $desk "$name.lnk") -Force
}
$hidden = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File'
New-Lnk 'Tạo Page'          $ps "$hidden `"$Root\windows\launch.ps1`"" $(if ($chrome) { "$chrome,0" } else { $null })
New-Lnk 'Tắt Tạo Page'      $ps "$hidden `"$Root\windows\stop.ps1`""   "$env:SystemRoot\System32\shell32.dll,27"
New-Lnk 'Quản lý Page'      "$Root\QuanLyPage.bat" ''                   "$env:SystemRoot\System32\shell32.dll,3"
New-Lnk 'Sao lưu Tạo Page'  "$Root\SaoLuu.bat" ''                       "$env:SystemRoot\System32\shell32.dll,7"
Write-Host "Đã tạo 4 biểu tượng trên Desktop: Tạo Page, Tắt Tạo Page, Quản lý Page, Sao lưu Tạo Page" -ForegroundColor Green
Write-Host 'XONG.' -ForegroundColor Green
