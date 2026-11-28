# 管理ウィンドウと管理サーバーを、正規の終了・起動の手順で再起動する（画面の「アプリ再起動」から呼ばれる。Mac 版の restart-manager-window.command と同じ流れ）。
# 1. 管理サーバーに終了を頼む（待機中のモデル・API の口・llama-server を止めてから、管理サーバーが Electron を終わらせる）
# 2. 管理サーバーと Electron が居なくなるのを待つ（居なくならなければ起動し直さない）
# 3. start-manager-window.ps1 で開き直す
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path          # <作業場>\_internal
$Run = Join-Path $Here 'run'
$UiDir = Join-Path $Here 'manager-ui'
$LogFile = Join-Path $Here 'logs\manager-restart.log'
function Say($m) { $line = "{0} {1}" -f (Get-Date -Format s), $m; Write-Output $line; Add-Content $LogFile $line -Encoding UTF8 }
function Alive($procId, $pathPrefix) {
    if (-not $procId) { return $false }
    try { $p = Get-Process -Id $procId -ErrorAction Stop; return (-not $pathPrefix) -or ($p.Path -and $p.Path.ToLower().StartsWith($pathPrefix.ToLower())) } catch { return $false }
}
try {
    $port = [int](Get-Content (Join-Path $Run 'manager-port') -TotalCount 1)
    $token = (Get-Content (Join-Path $Run 'manager-ui-token') -TotalCount 1).Trim()
} catch { Say "管理サーバーの接続情報がありません"; exit 1 }
$mgrPid = 0; $elPid = 0
try { $mgrPid = [int](Get-Content (Join-Path $Run 'manager.pid') -TotalCount 1) } catch { }
try { $elPid = [int](Get-Content (Join-Path $Run 'electron.pid') -TotalCount 1) } catch { }

Say "管理ウィンドウを終了しています…"
Invoke-RestMethod -Method Post "http://127.0.0.1:$port/api/close" -Headers @{ 'X-Manager-Token' = $token } -ContentType 'application/json' -Body '{}' -TimeoutSec 5 | Out-Null
for ($i = 0; $i -lt 360 -and (Alive $mgrPid ''); $i++) { Start-Sleep 1 }
if (Alive $mgrPid '') { Say "管理サーバーの終了待ちがタイムアウトしました。起動し直しません。"; exit 1 }
for ($i = 0; $i -lt 60 -and (Alive $elPid $UiDir); $i++) { Start-Sleep 1 }
if (Alive $elPid $UiDir) {
    Say "管理サーバー停止後も残った管理ウィンドウを終了しています…"
    Stop-Process -Id $elPid -Force -ErrorAction SilentlyContinue
    Start-Sleep 1
    if (Alive $elPid $UiDir) { Say "管理ウィンドウを安全に終了できません。起動し直しません。"; exit 1 }
}
Remove-Item (Join-Path $Run 'manager-shutdown-requested') -Force -ErrorAction SilentlyContinue
Say "管理ウィンドウを起動しています…"
& (Join-Path $Here 'start-manager-window.ps1')
