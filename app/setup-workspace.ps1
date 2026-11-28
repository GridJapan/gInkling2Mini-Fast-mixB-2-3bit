# 管理ウィンドウの作業場を作る・最新にする（setup.ps1 と、管理ウィンドウの起動のときに呼ばれる）。
# このリポジトリの app\（ManagementServer\・ManagementWindow\）を、作業場の _internal\ に 1 つにまとめて写す。
#   作業場（既定）: <リポジトリ>\workspace\（Git の管理外）
#   写すもの: 管理サーバー・画面・Electron の設定・起動と再起動のスクリプト・モデルのプロファイル・入口の .bat
#   写さないもの（PC ごと）: _internal\model-settings\・run\・logs\・manager-ui\electron\node_modules\、作業場の engines\・models\
# 中身が同じファイルは写さない。何回実行してもよい。
# 使い方: powershell -ExecutionPolicy Bypass -File <リポジトリ>\app\setup-workspace.ps1 [-Workspace <作業場>] [-Quiet]
param([string]$Workspace = '', [switch]$Quiet)
$ErrorActionPreference = 'Stop'
$Src = Split-Path -Parent $MyInvocation.MyCommand.Path                  # <リポジトリ>\app
if (-not $Workspace) { $Workspace = Join-Path (Split-Path -Parent $Src) 'workspace' }
$I = Join-Path $Workspace '_internal'

$map = @(
    @('ManagementServer\manager-ui\manager.py',                 '_internal\manager-ui\manager.py'),
    @('ManagementWindow\manager-ui\index.html',                 '_internal\manager-ui\index.html'),
    @('ManagementWindow\manager-ui\renderer.js',                '_internal\manager-ui\renderer.js'),
    @('ManagementWindow\manager-ui\style.css',                  '_internal\manager-ui\style.css'),
    @('ManagementWindow\manager-ui\electron\main.js',           '_internal\manager-ui\electron\main.js'),
    @('ManagementWindow\manager-ui\electron\preload.js',        '_internal\manager-ui\electron\preload.js'),
    @('ManagementWindow\manager-ui\electron\package.json',      '_internal\manager-ui\electron\package.json'),
    @('ManagementWindow\manager-ui\electron\package-lock.json', '_internal\manager-ui\electron\package-lock.json'),
    @('ManagementWindow\manager-ui\electron\local-llm-dock-icon.png', '_internal\manager-ui\electron\local-llm-dock-icon.png'),
    @('ManagementWindow\start-manager-window.ps1',              '_internal\start-manager-window.ps1'),
    @('ManagementWindow\restart-manager-window.ps1',            '_internal\restart-manager-window.ps1'),
    @('ManagementWindow\Inkling-mixB-Manager.bat',              'Inkling-mixB-Manager.bat')
)
foreach ($p in (Get-ChildItem (Join-Path $Src 'ManagementServer\model-profiles') -Filter *.json)) {
    $map += , @("ManagementServer\model-profiles\$($p.Name)", "_internal\model-profiles\$($p.Name)")
}

# 中身が同じか（Get-FileHash は使わない。PowerShell 7 から 5.1 を呼ぶと、モジュールの場所を引き継いで読み込めないことがある）
function Same($a, $b) {
    if (-not (Test-Path $b)) { return $false }
    $x = [System.IO.File]::ReadAllBytes($a); $y = [System.IO.File]::ReadAllBytes($b)
    if ($x.Length -ne $y.Length) { return $false }
    return [System.Linq.Enumerable]::SequenceEqual([byte[]]$x, [byte[]]$y)
}

$copied = @()
$electronChanged = $false
foreach ($m in $map) {
    $from = Join-Path $Src $m[0]; $to = Join-Path $Workspace $m[1]
    if (-not (Test-Path $from)) { throw "リポジトリにありません: $from" }
    if (Same $from $to) { continue }
    # Electron を入れ直すのは、package.json の dependencies（Electron の版）か package-lock.json が変わったときだけ
    $depsChanged = $false
    if ($m[1] -like '*electron\package-lock.json') { $depsChanged = $true }
    elseif ($m[1] -like '*electron\package.json') {
        try {
            $a = (Get-Content $from -Raw -Encoding UTF8 | ConvertFrom-Json).dependencies | ConvertTo-Json -Compress
            $b = if (Test-Path $to) { (Get-Content $to -Raw -Encoding UTF8 | ConvertFrom-Json).dependencies | ConvertTo-Json -Compress } else { '' }
            $depsChanged = ($a -ne $b)
        } catch { $depsChanged = $true }
    }
    New-Item -ItemType Directory -Force (Split-Path -Parent $to) | Out-Null
    Copy-Item $from $to -Force
    $copied += $m[1]
    if ($depsChanged) { $electronChanged = $true }
}
foreach ($d in 'model-settings', 'run', 'logs') { New-Item -ItemType Directory -Force (Join-Path $I $d) | Out-Null }
New-Item -ItemType Directory -Force (Join-Path $Workspace 'engines'), (Join-Path $Workspace 'models') | Out-Null
# Electron の版が変わったら、入れ直す（setup.ps1 か、次の起動で）
$nm = Join-Path $I 'manager-ui\electron\node_modules'
if ($electronChanged -and (Test-Path $nm)) { Remove-Item $nm -Recurse -Force; $copied += '（Electron を入れ直す）' }
# 起動スクリプトが自動で更新できるように、写し元を覚える
$srcFile = Join-Path $I 'source-dir.txt'
if (-not (Test-Path $srcFile) -or (Get-Content $srcFile -TotalCount 1 -Encoding UTF8).Trim() -ne $Src) {
    [System.IO.File]::WriteAllText($srcFile, $Src + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
}

if ($copied.Count -eq 0) { Write-Output "作業場は最新です（写したファイル 0 件）: $Workspace" }
else {
    Write-Output ("作業場へ写した: {0} 件 → {1}" -f $copied.Count, $Workspace)
    if (-not $Quiet) { $copied | ForEach-Object { Write-Output "  $_" } }
}
