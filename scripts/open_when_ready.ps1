# Wait for the backend health check and Vite, then open the workbench.
$health = "http://127.0.0.1:8000/api/health"
$front = "http://127.0.0.1:5173"
$app = "http://localhost:5173/admin/workbench"

function Test-Url([string]$Url) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    } catch {
        return $false
    }
}

function Test-Vite {
    try {
        $stamp = [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5173/src/main.tsx?t=$stamp" -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -ne 200) { return $false }
        $text = [string]$resp.Content
        return (($text -match '__vite__' -or $text -match 'jsxDEV') -and ($text -notmatch 'as HTMLElement'))
    } catch {
        return $false
    }
}

for ($i = 0; $i -lt 180; $i++) {
    if ((Test-Url $health) -and (Test-Url $front) -and (Test-Vite)) {
        Write-Host "[INFO] 后端和前端已就绪，正在打开工作台 ..." -ForegroundColor Green
        Start-Process $app
        exit 0
    }
    if ($i -gt 0 -and $i % 10 -eq 0) {
        Write-Host "[INFO] 仍在等待后端 / 前端就绪（$([int]($i / 2)) 秒）..." -ForegroundColor DarkGray
    }
    Start-Sleep -Milliseconds 500
}

Write-Host "[ERROR] 等待超时：后端 http://127.0.0.1:8000 或前端 http://127.0.0.1:5173 未就绪。" -ForegroundColor Red
exit 1
