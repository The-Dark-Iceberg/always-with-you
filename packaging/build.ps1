# 打包：生成 dist\AlwaysWithYou\AlwaysWithYou.exe，再（如果装了 Inno Setup）生成安装包。
# 用法（在项目根目录）：powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$version = (uv run python -c "import awy; print(awy.__version__)").Trim()
Write-Host "== 版本 $version"

Write-Host "== 运行测试"
uv run pytest -q
if ($LASTEXITCODE -ne 0) { throw "测试没通过，停止打包" }

Write-Host "== 生成图标"
uv run python packaging\make_icon.py packaging\output\app.ico

Write-Host "== PyInstaller 打包"
uv run pyinstaller --noconfirm --clean --distpath dist --workpath build packaging\awy.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败" }

# Windows 安全中心的机器学习偶尔会把打包出来的程序误判成木马（2026-12-05 遇到 Trojan:Win32/Bearfoos.B!ml，
# 起因是代码注释里的几句话，改了措辞就好了）。打完先扫一遍：报了就停下，不把会被隔离的安装包交出去。
$mpcmd = "$env:ProgramFiles\Windows Defender\MpCmdRun.exe"
if (Test-Path $mpcmd) {
  Write-Host "== Windows 安全中心扫描"
  & $mpcmd -Scan -ScanType 3 -File "$root\dist\AlwaysWithYou" -DisableRemediation | Select-Object -Last 8
  if ($LASTEXITCODE -eq 2) { throw "Windows 安全中心报了威胁（多半是误判），先别发这个版本：看上面的名字，找出最近改动里哪段代码 / 注释引起的" }
}

$iscc = @(
  "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
  "C:\Program Files\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
  Write-Host "== 没找到 Inno Setup，只生成了 dist\AlwaysWithYou\ 文件夹（可直接运行里面的 AlwaysWithYou.exe）"
  exit 0
}
Write-Host "== Inno Setup 生成安装包"
& $iscc "/DAppVersion=$version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 失败" }
Write-Host "== 完成：packaging\output\AlwaysWithYou-Setup-$version.exe"
