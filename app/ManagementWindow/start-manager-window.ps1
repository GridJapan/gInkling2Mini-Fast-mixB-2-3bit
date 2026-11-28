# Inkling 2 Mini Fast mixB 管理ウィンドウを開く。黒い窓は出さない（.bat が conhost --headless で呼ぶ）。
# 0. 作業場がリポジトリから作られていれば、管理サーバーが止まっている間に、リポジトリの新しい版を写す（自動の更新）
# 1. Python（3.8 以上）と、画面用の Electron を確かめる（Electron が無ければ、初回だけ npm で取る。約 250MB）
# 2. 管理サーバー（manager-ui\manager.py）を窓なしで起動する。モデル（llama-server）は管理サーバーが起動・停止する
# 3. Electron の管理ウィンドウを開く。× →「メモリを解放して終了」で、モデル・管理サーバー・Electron が全部止まる
# チャットのアプリ（OpenCode など）は開かない。その終了とも連動しない（結合ランチャーを作らない方針）。
# 場所は決め打ちしない。この .ps1 の場所（<作業場>\_internal）から求める。
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
function Show-Msg($text) { [void][System.Windows.Forms.MessageBox]::Show($text, 'Inkling 2 Mini Fast mixB 管理ウィンドウ') }

$Here  = Split-Path -Parent $MyInvocation.MyCommand.Path          # <作業場>\_internal
$UiDir = Join-Path $Here 'manager-ui'
$ElDir = Join-Path $UiDir 'electron'
$Run   = Join-Path $Here 'run'
$Log   = Join-Path $Here 'logs'
New-Item -ItemType Directory -Force $Run, $Log | Out-Null
function Write-LaunchLog($msg) { Add-Content (Join-Path $Log 'launcher.log') ("{0} {1}" -f (Get-Date -Format s), $msg) -Encoding UTF8 }

# 起動処理は 1 つだけ（ダブルクリックが重なっても、2 つ目は何もしない）
$script:mutex = New-Object System.Threading.Mutex($false, 'Local\InklingMixBManagerLauncher')
if (-not $script:mutex.WaitOne(0)) { exit 0 }

function Get-ManagerUrl {
    try {
        $port = [int](Get-Content (Join-Path $Run 'manager-port') -ErrorAction Stop -TotalCount 1)
        $r = Invoke-RestMethod "http://127.0.0.1:$port/api/health" -TimeoutSec 2
        if ($r.ok) { return @{ Url = "http://127.0.0.1:$port/"; Health = $r } }
    } catch { }
    return $null
}

# --- 0. リポジトリの新しい版を写す（管理サーバーが止まっているときだけ。設定・ログ・llama.cpp・Electron 本体は触らない）
$mgr = Get-ManagerUrl
$srcFile = Join-Path $Here 'source-dir.txt'
if (-not $mgr -and (Test-Path $srcFile)) {
    $src = (Get-Content $srcFile -TotalCount 1 -Encoding UTF8).Trim()
    $setup = Join-Path $src 'setup-workspace.ps1'
    if ($src -and (Test-Path $setup)) {
        try {
            $out = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $setup -Workspace (Split-Path -Parent $Here) -Quiet 2>&1
            Write-LaunchLog ("リポジトリから更新: " + (($out | Out-String).Trim() -replace "`r?`n", ' / '))
        } catch { Write-LaunchLog "リポジトリからの更新に失敗（今の版で開く）: $_" }
    }
}

function Find-Python {
    $c = @()
    try { $x = & py -3 -c "import sys;print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $x) { $c += ($x | Select-Object -First 1).Trim() } } catch { }
    foreach ($n in 'python', 'python3') {
        $cmd = Get-Command $n -CommandType Application -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\WindowsApps\*' } | Select-Object -First 1
        if ($cmd) { $c += $cmd.Source }
    }
    $c += @(Get-ChildItem 'C:\Python3*\python.exe', (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName)
    foreach ($p in ($c | Select-Object -Unique)) {
        try { $v = & $p -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])" 2>$null; if ($LASTEXITCODE -eq 0 -and [int]($v | Select-Object -First 1) -ge 308) { return $p } } catch { }
    }
    return $null
}

function Test-ElectronPid {
    try {
        $p = [int](Get-Content (Join-Path $Run 'electron.pid') -ErrorAction Stop -TotalCount 1)
        $proc = Get-Process -Id $p -ErrorAction Stop
        if ($proc.Path -and $proc.Path.ToLower().StartsWith($UiDir.ToLower())) { return $p }
    } catch { }
    return 0
}

# --- 1. Python と Electron
$Py = Find-Python
if (-not $Py) { Show-Msg "Python 3.8 以上が見つかりません。`nwinget install Python.Python.3.12 などで入れてから、もう一度開いてください。"; exit 1 }
Set-Content (Join-Path $Run 'python-path.txt') $Py -Encoding ASCII
$ElectronExe = Join-Path $ElDir 'node_modules\electron\dist\electron.exe'
if (-not (Test-Path $ElectronExe)) {
    $npm = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $npm) { Show-Msg "管理ウィンドウの部品（Electron）がまだありません。`nNode.js（npm）を入れてから（winget install OpenJS.NodeJS.LTS）、もう一度開いてください。"; exit 1 }
    Write-LaunchLog 'Electron を npm で取得する（初回のみ）'
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'Inkling 2 Mini Fast mixB 管理ウィンドウ'; $f.ClientSize = New-Object System.Drawing.Size(420, 70); $f.StartPosition = 'CenterScreen'
    $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.TopMost = $true
    $l = New-Object System.Windows.Forms.Label; $l.Location = New-Object System.Drawing.Point(16, 14); $l.Size = New-Object System.Drawing.Size(390, 44)
    $l.Text = "初回の準備をしています（管理ウィンドウの部品を取得・約 250MB）。`n1〜3 分かかります。"
    $f.Controls.Add($l); $f.Show(); [System.Windows.Forms.Application]::DoEvents()
    $np = Start-Process -FilePath $npm.Source -ArgumentList @('install', '--no-audit', '--no-fund') -WorkingDirectory $ElDir -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $Log 'npm-install.out.log') -RedirectStandardError (Join-Path $Log 'npm-install.err.log')
    while (-not $np.HasExited) { [System.Windows.Forms.Application]::DoEvents(); Start-Sleep -Milliseconds 200 }
    # Electron の本体（dist\electron.exe）は npm install では入らないことがある。install.js が取ってくる
    $node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not (Test-Path $ElectronExe) -and $node -and (Test-Path (Join-Path $ElDir 'node_modules\electron\install.js'))) {
        $ni = Start-Process -FilePath $node.Source -ArgumentList @('install.js') -WorkingDirectory (Join-Path $ElDir 'node_modules\electron') -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $Log 'electron-install.out.log') -RedirectStandardError (Join-Path $Log 'electron-install.err.log')
        while (-not $ni.HasExited) { [System.Windows.Forms.Application]::DoEvents(); Start-Sleep -Milliseconds 200 }
    }
    $f.Close()
    if (-not (Test-Path $ElectronExe)) { Show-Msg "管理ウィンドウの部品を取得できませんでした。`n$Log\npm-install.err.log を確認してください。"; exit 1 }
}

# --- 2. 管理サーバー
if (-not $mgr) {
    Remove-Item (Join-Path $Run 'manager-shutdown-requested') -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $Run 'manager.pid'), (Join-Path $Run 'manager-port') -Force -ErrorAction SilentlyContinue
    Start-Process -FilePath $Py -ArgumentList @("`"$(Join-Path $UiDir 'manager.py')`"") -WorkingDirectory $Here -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $Log 'manager-launch.log') -RedirectStandardError (Join-Path $Log 'manager-launch.err.log') | Out-Null
    $t = Get-Date
    while (((Get-Date) - $t).TotalSeconds -lt 30 -and -not $mgr) { Start-Sleep -Milliseconds 300; $mgr = Get-ManagerUrl }
}
if (-not $mgr) { Show-Msg "管理サーバーが起動しません。`n$Log\manager-launch.err.log と manager.log を確認してください。"; exit 1 }
$Url = $mgr.Url

# --- 3. 管理ウィンドウ（Electron）。すでに開いていれば前面に出すだけ（Electron の単一インスタンスの仕組み）
$elPid = Test-ElectronPid
$prevUrl = ''
try { $prevUrl = (Get-Content (Join-Path $Run 'electron-manager-url') -ErrorAction Stop -TotalCount 1).Trim() } catch { }
if ($elPid -and $prevUrl -and $prevUrl -ne $Url) { Stop-Process -Id $elPid -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 800 }
# 他のアプリ（Claude など）の環境から引き継ぐと、Electron が Node として動いて窓が出ない
Remove-Item Env:\ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
$env:LOCAL_LLM_MANAGER_RUN_DIR = $Run
$env:LOCAL_LLM_MANAGER_INTERNAL_DIR = $Here
$env:LOCAL_LLM_MANAGER_URL = $Url
Start-Process -FilePath $ElectronExe -ArgumentList @("`"$ElDir`"", $Url) -WorkingDirectory $ElDir | Out-Null

$ready = $false
for ($i = 0; $i -lt 120; $i++) {
    $h = Get-ManagerUrl
    if (-not $h) { Show-Msg "管理サーバーが終了しました。`n$Log\manager.log を確認してください。"; exit 1 }
    if ($h.Health.electronPageActive) { $ready = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $ready) { Show-Msg "管理ウィンドウが接続しません。`n$Log\manager-electron.log と manager.log を確認してください。"; exit 1 }
Set-Content (Join-Path $Run 'electron-manager-url') $Url -Encoding ASCII
Write-LaunchLog "管理ウィンドウを開いた: $Url（Python = $Py）"
exit 0
