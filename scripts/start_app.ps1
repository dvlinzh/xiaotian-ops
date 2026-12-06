# TTZM chatbot one-click dev launcher.
# Double-click the desktop shortcut; this starts the backend (:8000) and
# frontend (:5173), then opens the app in the default browser.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
try { $Host.UI.RawUI.WindowTitle = "TTZM Chatbot - Dev" } catch {}

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync("127.0.0.1", $Port)
        # 500ms 在机器忙/后端刚重载时会误判成“端口没开”，进而重复拉一个后端。
        if (-not $task.Wait(2000)) { return $false }
        return $client.Connected
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

# 5173 上有监听不等于 Vite 正常：旧进程或工作目录不对时，
# 会把 .tsx 原样返回，浏览器直接白屏。这里验证入口确实被编译过。
function Test-ViteHealthy {
    try {
        $stamp = [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5173/src/main.tsx?t=$stamp" -UseBasicParsing -TimeoutSec 3
        if ($resp.StatusCode -ne 200) { return $false }
        $text = [string]$resp.Content
        return (($text -match '__vite__' -or $text -match 'jsxDEV') -and ($text -notmatch 'as HTMLElement'))
    } catch {
        return $false
    }
}

function Stop-ViteOnPort {
    $conn = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $conn) { return }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($conn.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc -and $proc.CommandLine -match 'vite') {
        Write-Host "[WARN] 5173 上是一个异常的 Vite 进程，先结束它再重启 ..." -ForegroundColor Yellow
        & taskkill.exe /PID $proc.ProcessId /T /F *> $null
        Start-Sleep -Seconds 1
    } else {
        Write-Host "[ERROR] 5173 被其他程序占用，请先关掉它：PID $($conn.OwningProcess)" -ForegroundColor Red
        Read-Host "Press Enter to exit"
        exit 1
    }
}

# Prefer the system Node install; the agent shell may have another npm on PATH.
$npm = "C:\Program Files\nodejs\npm.cmd"
if (-not (Test-Path $npm)) {
    $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
}
if (-not $npm) {
    Write-Host "[ERROR] npm not found. Install Node.js first." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}
$env:Path = (Split-Path $npm) + ";" + $env:Path

$py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "[ERROR] .venv not found: $py" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

function Start-BrowserWaiter {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", "`"$Root\scripts\open_when_ready.ps1`""
    ) | Out-Null
}

# Frontend already up: make sure the backend is alive, then let the waiter
# open the workbench only after both /api/health and the Vite page answer.
if (Test-Port 5173) {
    if (-not (Test-ViteHealthy)) {
        Stop-ViteOnPort
    } else {
        if (-not (Test-Port 8000)) {
            Write-Host "[INFO] Frontend is up but backend is down; starting backend :8000 ..." -ForegroundColor DarkGray
            Start-Process -FilePath $py -ArgumentList @(
                "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"
            ) -WorkingDirectory (Join-Path $Root "backend") | Out-Null
        }
        # 这里同步等待并打开浏览器：不要让窗口先闪退，用户会以为启动失败。
        Write-Host "[INFO] Waiting for backend + frontend, then opening the workbench ..." -ForegroundColor Green
        & (Join-Path $Root "scripts\open_when_ready.ps1")
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] 工作台没有在 90 秒内就绪，请查看后端 / 前端窗口。" -ForegroundColor Red
            Read-Host "Press Enter to exit"
            exit 1
        }
        Write-Host "[INFO] 已在浏览器打开工作台，本窗口即将关闭。" -ForegroundColor Green
        Start-Sleep -Seconds 2
        exit 0
    }
}

# Frontend down or unhealthy: start the waiter first, then bring up what is missing.
Start-BrowserWaiter

if (Test-Port 8000) {
    Write-Host "[INFO] Backend already running on :8000; starting frontend only." -ForegroundColor DarkGray
    Set-Location (Join-Path $Root "frontend")
    & $npm run dev -- --host 127.0.0.1 --strictPort
} else {
    Write-Host "[INFO] Starting backend :8000 + frontend :5173 ..." -ForegroundColor DarkGray
    & $py (Join-Path $Root "scripts\dev_product.py")
}
