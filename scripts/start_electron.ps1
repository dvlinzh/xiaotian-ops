# 本地宝小天客服 Ops · Electron 桌面启动器
# 双击桌面快捷方式时只做三件事：检查依赖、检查前端构建、启动 Electron。
# Electron 自己会拉起 Python 后端；这里不另开浏览器，也不跑 Vite。
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
try { $Host.UI.RawUI.WindowTitle = "本地宝小天客服 Ops" } catch {}

$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$Log = Join-Path $LogDir "launcher.log"

function Write-LauncherLog([string]$Text) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Text
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
}

function Stop-WithMessage([string]$Message) {
    Write-LauncherLog "ERROR: $Message"
    Write-Host $Message -ForegroundColor Red
    Read-Host "按回车退出"
    exit 1
}

Write-LauncherLog "launcher start"

$Electron = Join-Path $Root "node_modules\electron\dist\electron.exe"
if (-not (Test-Path -LiteralPath $Electron)) {
    $npm = "C:\Program Files\nodejs\npm.cmd"
    if (-not (Test-Path -LiteralPath $npm)) {
        $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    }
    if (-not $npm) { Stop-WithMessage "没有找到 npm，请先安装 Node.js。" }
    Write-Host "第一次启动，正在安装 Electron 依赖…" -ForegroundColor DarkGray
    & $npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "依赖安装失败，请查看 logs\launcher.log。" }
}

$Index = Join-Path $Root "frontend\dist\index.html"
if (-not (Test-Path -LiteralPath $Index)) {
    $npm = "C:\Program Files\nodejs\npm.cmd"
    if (-not (Test-Path -LiteralPath $npm)) {
        $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    }
    if (-not $npm) { Stop-WithMessage "没有找到 npm，无法构建前端。" }
    Write-Host "前端还没有构建，正在构建…" -ForegroundColor DarkGray
    & $npm run build:web
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "前端构建失败，请查看 logs\launcher.log。" }
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Stop-WithMessage "没有找到 Python 运行时：$Python"
}

Write-LauncherLog "starting electron: $Electron"
Start-Process -FilePath $Electron -ArgumentList "." -WorkingDirectory $Root
Start-Sleep -Milliseconds 800
Write-LauncherLog "launcher exit"
exit 0
