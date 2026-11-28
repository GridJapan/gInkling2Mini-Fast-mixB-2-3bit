# Inkling 2 Mini Fast mixB の初回の準備（何度実行してもよい）。
#   1. 前提を確かめる（Windows・NVIDIA の GPU とドライバ・Python・Node.js・ディスクの空き）。欠けていれば、何が足りないかを出して止まる
#   2. 作業場（既定 <リポジトリ>\workspace）を作り、管理ウィンドウのアプリを写す
#   3. Hugging Face からモデル（mixB 本体と画像用 mmproj）を落とし、大きさと SHA256 で確かめる（あれば落とさない）
#   4. エンジン（inkling-fast の llama-server）を用意する: 作者のリリースのビルド済み zip を落として SHA256 で確かめる、
#      または -EngineDir で自分でビルドしたものを使う
#   5. 管理ウィンドウの部品（Electron）を npm で入れる
#   6. -DesktopShortcut を付けたら、デスクトップにショートカットを作る（黒い窓を出さずに開く）
#
# 使い方（リポジトリのフォルダで）:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
# オプション:
#   -Workspace <フォルダ>      作業場の場所（既定 <リポジトリ>\workspace）
#   -ModelDir <フォルダ>       モデルの置き場（既定 <作業場>\models\Inkling-2-Mini-Unbound-mixB）。
#                              すでに同じファイルがあるフォルダを指せば、落とさずにそのまま使う（大きさと SHA256 は確かめる）
#   -EngineDir <フォルダ>      自分でビルドした inkling-fast の bin（llama-server.exe のあるフォルダ）。中身を作業場の engines\inkling-fast に写す
#   -CudaBinDir <フォルダ>     -EngineDir と一緒に。cudart64_12.dll・cublas64_12.dll・cublasLt64_12.dll のあるフォルダ（CUDA の bin）
#   -ContextSize <数>          文脈の長さ（262144＝256K が既定。65536＝64K は短い会話で速い）
#   -ProxyPort / -ServerPort   API の口（既定 8232）と llama-server（既定 8233）のポート
#   -DesktopShortcut           デスクトップにショートカットを作る
#   -NoDownload                モデルとエンジンを落とさない（無ければ止まる）
#   -Force                     GPU の確かめ（VRAM・世代）で止めない
param(
    [string]$Workspace = '',
    [string]$ModelDir = '',
    [string]$EngineDir = '',
    [string]$CudaBinDir = '',
    [int]$ContextSize = 0,
    [int]$ProxyPort = 0,
    [int]$ServerPort = 0,
    [switch]$DesktopShortcut,
    [switch]$NoDownload,
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Workspace) { $Workspace = Join-Path $Repo 'workspace' }
$Workspace = [System.IO.Path]::GetFullPath($Workspace)

# ---------------------------------------------------------------- 決まっている値
$HfRepo = 'gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF'
$ModelDirName = 'Inkling-2-Mini-Unbound-mixB'
# Hugging Face の API で SHA256 が取れないときに使う値（2026-11-28 に公開したもの）
$ModelFiles = @(
    @{ Name = 'Inkling-2-Mini-Unbound-mixB.gguf'; Size = [int64]11043480544; Sha256 = '7fe0a9f1a5d2a8ec2dee3ac8fdbfadd2dcccadb7e45901620d4a1eec99916ea8' },
    @{ Name = 'mmproj-Inkling-2-Mini-BF16.gguf';  Size = [int64]641805984;   Sha256 = 'e914997fe07fb2066bfdce855ec7275c15bc2b624e5423149f1027839593d9cb' }
)
# エンジン: inkling-fast の作者（hridaya423）の GitHub のリリース。CUDA 12.4・sm_89（RTX 40 系）だけ
$EngineTag = 'inkling-fast-4d46c81b8'
$EngineZips = @(
    @{ Name = 'llama-inkling-fast-win-cuda12.4-sm89-x64.zip'; Size = [int64]113689484; Sha256 = 'db3730d6996e746f3c94a276dc5c3c9ae3604b26ac4348be44579ee1fcf5f14d' },
    @{ Name = 'cudart-llama-bin-win-cuda-12.4-x64.zip';       Size = [int64]396429015; Sha256 = '8915d2bf1ef174952262f8c5b76f052677ba1f8eab673b6ebb9cea1d38c58558' }
)
$EngineMinBuild = 12620
$MinDriver = [version]'551.61'          # CUDA 12.4 の実行に要る Windows のドライバ
$CudaDlls = @('cudart64_12.dll', 'cublas64_12.dll', 'cublasLt64_12.dll')

function Say($m) { Write-Host $m }
function Step($m) { Write-Host ''; Write-Host "== $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "  OK  $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  注意 $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host ''; Write-Host "止まりました: $m" -ForegroundColor Red; exit 1 }

function Get-Sha256($path) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $fs = [System.IO.File]::OpenRead($path)
    try { return ([System.BitConverter]::ToString($sha.ComputeHash($fs)) -replace '-', '').ToLower() } finally { $fs.Dispose(); $sha.Dispose() }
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
        try { $v = & $p -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])" 2>$null; if ($LASTEXITCODE -eq 0 -and [int]($v | Select-Object -First 1) -ge 310) { return $p } } catch { }
    }
    return $null
}

function Get-EngineBuild($exe) {
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exe; $psi.Arguments = '--version'; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
        $psi.WorkingDirectory = Split-Path -Parent $exe
        $p = [System.Diagnostics.Process]::Start($psi)
        $out = $p.StandardOutput.ReadToEndAsync(); $err = $p.StandardError.ReadToEndAsync()
        if (-not $p.WaitForExit(60000)) { try { $p.Kill() } catch { }; return 0 }
        $text = $out.Result + $err.Result
        if ($text -match 'build\s+(\d+)') { return [int]$Matches[1] }
    } catch { }
    return 0
}

function Get-FreeBytes($path) {
    $root = [System.IO.Path]::GetPathRoot($path)
    try { return (New-Object System.IO.DriveInfo($root)).AvailableFreeSpace } catch { return [int64]-1 }
}

# 確かめ済みの印（大きさと更新日時が同じなら、11GB の SHA256 を毎回は計算しない）。印は作業場の _internal\verified\ に置く
function Get-MarkPath($path) { return (Join-Path $Workspace ('_internal\verified\' + (Split-Path -Leaf $path) + '.sha256-ok')) }
function Test-Verified($path, $sha) {
    $mark = Get-MarkPath $path
    if (-not (Test-Path $mark)) { return $false }
    $f = Get-Item $path
    $want = "{0} {1} {2} {3}" -f $sha, $f.Length, $f.LastWriteTimeUtc.Ticks, $f.FullName
    return ((Get-Content $mark -TotalCount 1 -Encoding UTF8).Trim() -eq $want)
}
function Set-Verified($path, $sha) {
    $f = Get-Item $path
    $mark = Get-MarkPath $path
    New-Item -ItemType Directory -Force (Split-Path -Parent $mark) | Out-Null
    [System.IO.File]::WriteAllText($mark, ("{0} {1} {2} {3}" -f $sha, $f.Length, $f.LastWriteTimeUtc.Ticks, $f.FullName), (New-Object System.Text.UTF8Encoding($false)))
}

function Get-File($url, $dest, $size) {
    $part = "$dest.part"
    Say "  落としています: $url"
    Say ("  → {0}（{1:N1} GB。途中で止まっても、もう一度 setup.ps1 を実行すれば続きから落とします）" -f $dest, ($size / 1GB))
    & curl.exe -fL --retry 5 --retry-delay 5 -C - -o $part $url
    if ($LASTEXITCODE -ne 0) { Fail "ダウンロードに失敗しました（curl の終了コード $LASTEXITCODE）。ネットワークを確かめて、もう一度実行してください。" }
    Move-Item $part $dest -Force
}

# ---------------------------------------------------------------- 1. 前提
Step '1. 前提を確かめます'
$missing = @()
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) { Fail 'Windows（64 ビット）で実行してください。' }
$os = [Environment]::OSVersion.Version
if ($os.Build -lt 19041) { $missing += "Windows 10 2004 以降か Windows 11（いまは build $($os.Build)）" } else { Ok "Windows（build $($os.Build)）" }
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { $missing += 'curl.exe（Windows 10 1803 以降には入っています）' }

$gpuCap = ''
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if (-not $smi) {
    $missing += 'NVIDIA の GPU とドライバ（nvidia-smi.exe が見つかりません。https://www.nvidia.com/Download/index.aspx からドライバを入れてください）'
} else {
    $line = (& $smi.Source --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
    if (-not $line) { $missing += 'NVIDIA の GPU（nvidia-smi が GPU を返しません）' }
    else {
        $f = $line.Split(',') | ForEach-Object { $_.Trim() }
        $gpuName = $f[0]; $driver = $f[1]; $vram = [int]$f[2]
        try { $gpuCap = (& $smi.Source --query-gpu=compute_cap --format=csv,noheader 2>$null | Select-Object -First 1).Trim() } catch { $gpuCap = '' }
        Ok ("GPU {0}・VRAM {1:N0} MiB・ドライバ {2}・世代（compute capability）{3}" -f $gpuName, $vram, $driver, $(if ($gpuCap) { $gpuCap } else { '不明' }))
        try { if ([version]$driver -lt $MinDriver) { $missing += "NVIDIA のドライバ $MinDriver 以降（いまは $driver）" } } catch { }
        if ($vram -lt 11500 -and -not $Force) { $missing += ("VRAM 12GB 以上の GPU（いまは {0:N0} MiB。-Force を付ければ続けますが、遅いか動きません）" -f $vram) }
        if (-not $EngineDir -and $gpuCap -and $gpuCap -ne '8.9' -and -not $Force) {
            $missing += "ビルド済みのエンジンは RTX 40 系（compute capability 8.9）専用です。この GPU（$gpuCap）では、README の「エンジンを自分でビルドする」でビルドし、-EngineDir で指してください"
        }
    }
}

$Py = Find-Python
if (-not $Py) { $missing += 'Python 3.10 以降（winget install Python.Python.3.12 など。入れたら PowerShell を開き直す）' } else { Ok "Python: $Py" }
$npm = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $npm -or -not $node) { $missing += 'Node.js（npm）。winget install OpenJS.NodeJS.LTS などで入れ、PowerShell を開き直す' } else { Ok ("Node.js: {0}" -f (& $node.Source --version)) }

# 置き場所とディスクの空き
$defaultModelDir = Join-Path $Workspace "models\$ModelDirName"
if (-not $ModelDir) { $ModelDir = $defaultModelDir }
$ModelDir = [System.IO.Path]::GetFullPath($ModelDir)
$needModel = [int64]0
foreach ($m in $ModelFiles) {
    $p = Join-Path $ModelDir $m.Name
    if (-not (Test-Path $p) -or (Get-Item $p).Length -ne $m.Size) {
        $have = if (Test-Path "$p.part") { (Get-Item "$p.part").Length } else { 0 }
        $needModel += $m.Size - $have
    }
}
$needWs = [int64]2.5GB   # エンジン（zip とその展開）と Electron
if ($needModel -gt 0) {
    New-Item -ItemType Directory -Force $ModelDir | Out-Null
    $free = Get-FreeBytes $ModelDir
    if ($free -ge 0 -and $free -lt $needModel + 1GB) { $missing += ("モデルの置き場（{0}）の空き {1:N1} GB 以上（いまは {2:N1} GB）" -f $ModelDir, (($needModel + 1GB) / 1GB), ($free / 1GB)) }
}
New-Item -ItemType Directory -Force $Workspace | Out-Null
$freeWs = Get-FreeBytes $Workspace
if ($freeWs -ge 0 -and $freeWs -lt $needWs) { $missing += ("作業場（{0}）の空き {1:N1} GB 以上（いまは {2:N1} GB）" -f $Workspace, ($needWs / 1GB), ($freeWs / 1GB)) }

if ($missing.Count -gt 0) {
    Write-Host ''
    Write-Host '足りないものがあります:' -ForegroundColor Red
    $missing | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    Fail '上のものをそろえてから、もう一度 setup.ps1 を実行してください。'
}

# ---------------------------------------------------------------- 2. 作業場
Step "2. 作業場を作ります: $Workspace"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Repo 'app\setup-workspace.ps1') -Workspace $Workspace -Quiet
if ($LASTEXITCODE -ne 0) { Fail '作業場を作れませんでした。' }
$Internal = Join-Path $Workspace '_internal'

# ---------------------------------------------------------------- 3. モデル
Step "3. モデルを用意します: $ModelDir"
try {
    $tree = Invoke-RestMethod "https://huggingface.co/api/models/$HfRepo/tree/main" -TimeoutSec 30
    foreach ($m in $ModelFiles) {
        $t = $tree | Where-Object { $_.path -eq $m.Name } | Select-Object -First 1
        if ($t -and $t.lfs -and $t.lfs.oid) {
            if ($t.lfs.oid -ne $m.Sha256 -or [int64]$t.size -ne $m.Size) { Warn "$($m.Name) は Hugging Face で更新されています。Hugging Face の値で確かめます" }
            $m.Sha256 = [string]$t.lfs.oid; $m.Size = [int64]$t.size
        }
    }
    Ok 'Hugging Face の API から大きさと SHA256 を取りました'
} catch { Warn "Hugging Face の API に届きません。このスクリプトに書いた値で確かめます（$($_.Exception.Message)）" }
New-Item -ItemType Directory -Force $ModelDir | Out-Null
foreach ($m in $ModelFiles) {
    $p = Join-Path $ModelDir $m.Name
    if ((Test-Path $p) -and (Get-Item $p).Length -ne $m.Size) {
        Warn "$($m.Name) の大きさが違います（$((Get-Item $p).Length) バイト）。落とし直します"
        Move-Item $p "$p.part" -Force
    }
    if (-not (Test-Path $p)) {
        if ($NoDownload) { Fail "$p がありません（-NoDownload なので落としません）。" }
        Get-File "https://huggingface.co/$HfRepo/resolve/main/$($m.Name)" $p $m.Size
    }
    if (Test-Verified $p $m.Sha256) { Ok "$($m.Name)（確かめ済み）"; continue }
    Say ("  SHA256 を計算しています: {0}（{1:N1} GB。数十秒〜数分）" -f $m.Name, ($m.Size / 1GB))
    $h = Get-Sha256 $p
    if ($h -ne $m.Sha256) {
        Move-Item $p "$p.bad" -Force
        Fail "$($m.Name) の SHA256 が違います（$h）。壊れたファイルを $p.bad に退けました。消してから、もう一度実行してください。"
    }
    Set-Verified $p $m.Sha256
    Ok ("{0}（{1:N0} バイト・SHA256 一致）" -f $m.Name, $m.Size)
}

# ---------------------------------------------------------------- 4. エンジン
$EngDest = Join-Path $Workspace 'engines\inkling-fast'
Step "4. エンジン（inkling-fast の llama-server）を用意します: $EngDest"
$exe = Join-Path $EngDest 'llama-server.exe'
if ($EngineDir) {
    $EngineDir = [System.IO.Path]::GetFullPath($EngineDir)
    if (-not (Test-Path (Join-Path $EngineDir 'llama-server.exe'))) { Fail "$EngineDir に llama-server.exe がありません。" }
    New-Item -ItemType Directory -Force $EngDest | Out-Null
    Get-ChildItem $EngineDir -File | Where-Object { $_.Extension -in '.exe', '.dll' } | Copy-Item -Destination $EngDest -Force
    if ($CudaBinDir) { foreach ($d in $CudaDlls) { $s = Join-Path $CudaBinDir $d; if (Test-Path $s) { Copy-Item $s $EngDest -Force } } }
    Ok "自分でビルドしたものを写しました: $EngineDir"
} elseif ((Test-Path $exe) -and (Get-EngineBuild $exe) -ge $EngineMinBuild) {
    Ok 'すでにあります'
} else {
    if ($NoDownload) { Fail "$exe がありません（-NoDownload なので落としません）。" }
    $dl = Join-Path $Workspace 'downloads'
    New-Item -ItemType Directory -Force $dl, $EngDest | Out-Null
    foreach ($z in $EngineZips) {
        $zp = Join-Path $dl $z.Name
        if (-not (Test-Path $zp) -or (Get-Item $zp).Length -ne $z.Size) {
            Get-File "https://github.com/hridaya423/llama.cpp/releases/download/$EngineTag/$($z.Name)" $zp $z.Size
        }
        $h = Get-Sha256 $zp
        if ($h -ne $z.Sha256) { Remove-Item $zp -Force; Fail "$($z.Name) の SHA256 が違います（$h）。消したので、もう一度実行してください。" }
        Ok "$($z.Name)（SHA256 一致）"
        Expand-Archive -Path $zp -DestinationPath $EngDest -Force
    }
    Remove-Item $dl -Recurse -Force
}
$missingDll = $CudaDlls | Where-Object { -not (Test-Path (Join-Path $EngDest $_)) }
if ($missingDll) { Fail ("エンジンのフォルダに CUDA の DLL がありません: {0}。-CudaBinDir で CUDA の bin を指してください。" -f ($missingDll -join '・')) }
$build = Get-EngineBuild $exe
if ($build -lt $EngineMinBuild) { Fail "llama-server.exe --version の build が $build です（$EngineMinBuild 以上の inkling-fast が要ります）。" }
Ok "llama-server build $build"

# ---------------------------------------------------------------- 5. この PC の設定（model-settings）
$settingsFile = Join-Path $Internal 'model-settings\inkling2_mixb.json'
$cur = @{}
if (Test-Path $settingsFile) {
    try { (Get-Content $settingsFile -Raw -Encoding UTF8 | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $cur[$_.Name] = $_.Value } } catch { }
}
$changed = $false
function SetKey($k, $v) { if ($cur[$k] -ne $v) { $cur[$k] = $v; $script:changed = $true } }
if ($ModelDir -ne $defaultModelDir) { SetKey 'modelDir' $ModelDir } elseif ($cur.ContainsKey('modelDir')) { $cur.Remove('modelDir'); $changed = $true }
if ($ContextSize -gt 0) { SetKey 'contextSize' $ContextSize }
if ($ProxyPort -gt 0) { SetKey 'proxyPort' $ProxyPort }
if ($ServerPort -gt 0) { SetKey 'serverPort' $ServerPort }
if ($changed) {
    $json = ($cur | ConvertTo-Json -Depth 5)
    [System.IO.File]::WriteAllText($settingsFile, $json + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
    Step '5. この PC の設定を書きました'
    Say "  $settingsFile"
    Say ('  ' + ($json -replace "`r?`n", ' '))
}

# ---------------------------------------------------------------- 6. Electron
Step '6. 管理ウィンドウの部品（Electron）を用意します'
$ElDir = Join-Path $Internal 'manager-ui\electron'
$ElectronExe = Join-Path $ElDir 'node_modules\electron\dist\electron.exe'
if (Test-Path $ElectronExe) { Ok 'すでにあります' }
else {
    Say '  npm install（約 250MB・1〜3 分）'
    Push-Location $ElDir
    try {
        & $npm.Source install --no-audit --no-fund
        if (-not (Test-Path $ElectronExe) -and (Test-Path 'node_modules\electron\install.js')) {
            Push-Location 'node_modules\electron'; try { & $node.Source install.js } finally { Pop-Location }
        }
    } finally { Pop-Location }
    if (-not (Test-Path $ElectronExe)) { Fail "Electron を入れられませんでした（$ElDir で npm install を確かめてください）。" }
    Ok 'Electron を入れました'
}
Set-Content (Join-Path $Internal 'run\python-path.txt') $Py -Encoding ASCII

# ---------------------------------------------------------------- 7. ショートカット
$bat = Join-Path $Workspace 'Inkling-mixB-Manager.bat'
if ($DesktopShortcut) {
    Step '7. デスクトップにショートカットを作ります'
    $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Inkling 2 Mini mixB 管理ウィンドウ.lnk'
    $sh = New-Object -ComObject WScript.Shell
    $s = $sh.CreateShortcut($lnk)
    $s.TargetPath = Join-Path $env:WINDIR 'System32\conhost.exe'
    $s.Arguments = ('--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{0}"' -f (Join-Path $Internal 'start-manager-window.ps1'))
    $s.WorkingDirectory = $Internal
    $s.IconLocation = "$ElectronExe,0"
    $s.WindowStyle = 7
    $s.Description = 'Inkling 2 Mini Fast mixB 管理ウィンドウ'
    $s.Save()
    Ok $lnk
}

Write-Host ''
Write-Host '準備ができました。' -ForegroundColor Green
Say "  管理ウィンドウを開く: $bat をダブルクリック$(if ($DesktopShortcut) { '（またはデスクトップのショートカット）' })"
$pp = if ($cur['proxyPort']) { $cur['proxyPort'] } else { 8232 }
Say "  OpenAI 互換 API: http://127.0.0.1:$pp/v1 ・モデル名 inkling2_mixb（管理ウィンドウが開いている間だけ）"
