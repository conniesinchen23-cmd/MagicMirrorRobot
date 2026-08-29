[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$tunnelExecutable = Join-Path $projectRoot "tools\cloudflared.exe"
$localHealthUrl = "http://127.0.0.1:$Port/health"

if (-not (Test-Path -LiteralPath $tunnelExecutable -PathType Leaf)) {
    throw "找不到 cloudflared.exe。請先依 README 的多人分享說明下載它。"
}

try {
    $health = Invoke-RestMethod -Uri $localHealthUrl -TimeoutSec 4
} catch {
    throw "本機魔鏡尚未啟動。請先啟動 main.py，確認 $localHealthUrl 可開啟後再執行此腳本。"
}

if ($health.status -ne "ok") {
    throw "本機魔鏡健康檢查未通過，暫時不建立分享連結。"
}

Write-Host "正在建立免費 HTTPS 測試連結…" -ForegroundColor Cyan
Write-Host "請只分享輸出的 trycloudflare.com 網址給受信任的人。按 Ctrl+C 可停止分享。" -ForegroundColor Yellow
& $tunnelExecutable tunnel --url "http://127.0.0.1:$Port" --no-autoupdate
