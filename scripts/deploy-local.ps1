#Requires -Version 5.1
<#
.SYNOPSIS
    本地反复调试专用：把 custom_components/hoymiles 推到 HA 并重启核心。

.DESCRIPTION
    与 scripts/deploy-g2.ps1（面向 _g2src 独立集成的旧脚本）无关，这是
    ha_beta 分支工作流的快通道。流程：

      1. 本地预检     manifest.json 可解析 + 所有 .py 语法编译
      2. 远端备份     当前版本 -> /config/.g2_backup_<ts>（保留最近 5 份）
      3. 打包上传     tar.gz，排除 __pycache__
      4. 远端解包     覆盖 /config/custom_components/hoymiles
      5. 远端校验     manifest.json 有效性 + 文件数
      6. 重启核心     ha core restart，等待 core 响应
      7. 日志检查     grep hoymiles，过滤 omnibattery 刷屏

.PARAMETER SkipRestart
    只上传不重启。适合连续改多个文件后统一重启。

.PARAMETER NoBackup
    跳过远端备份。快，但失去即时回滚能力。

.PARAMETER Target
    覆盖默认的 HA 地址（默认 10.88.65.188）。

.EXAMPLE
    .\deploy-local.ps1

.EXAMPLE
    .\deploy-local.ps1 -SkipRestart
#>
[CmdletBinding()]
param(
    [switch]$SkipRestart,
    [switch]$NoBackup,
    [string]$Target = '10.88.65.188'
)

$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
$HaPort     = 2222
$HaUser     = 'root'
$Domain     = 'hoymiles'
$RemotePath = "/config/custom_components/$Domain"

$RepoRoot  = Split-Path -Parent $PSScriptRoot
$LocalPath = Join-Path $RepoRoot "custom_components\$Domain"
$KeyFile   = Join-Path $env:USERPROFILE '.ssh\id_ed25519_ha_g2'

$GitUsr = 'D:\Soft\git\Git\usr\bin'
$SshExe = Join-Path $GitUsr 'ssh.exe'
$ScpExe = Join-Path $GitUsr 'scp.exe'
# 注意：Git 自带的 tar.exe 缺 gzip 后端（报 "gzip: command not found"），
# 必须用 Windows 内置的 bsdtar，它内置 zlib 可正常压缩。
$TarExe = Join-Path $env:SystemRoot 'System32\tar.exe'

function Write-Step { param($m) Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function Write-Ok   { param($m) Write-Host "  [OK]   $m" -ForegroundColor Green }
function Write-Warn { param($m) Write-Host "  [WARN] $m" -ForegroundColor Yellow }
function Write-Fail { param($m) Write-Host "  [FAIL] $m" -ForegroundColor Red }

$SshBase = @(
    '-o', 'BatchMode=yes'
    '-o', 'StrictHostKeyChecking=no'
    '-o', 'UserKnownHostsFile=/dev/null'
    '-o', 'ConnectTimeout=15'
    '-o', 'LogLevel=ERROR'
    '-i', $KeyFile
)

function Invoke-Remote {
    param([Parameter(Mandatory)][string]$Command, [switch]$AllowFail)
    # -n: 不继承 stdin，避免远端命令等待输入而挂起
    $out = & $SshExe @SshBase -n -p $HaPort "$HaUser@$Target" $Command 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0 -and -not $AllowFail) {
        throw "remote failed (exit $LASTEXITCODE): $Command`n$out"
    }
    return $out
}

# ---------------------------------------------------------------------------
# 0. 前置检查
# ---------------------------------------------------------------------------
Write-Step '0/7  前置检查'
foreach ($p in @($LocalPath, $KeyFile, $SshExe, $ScpExe, $TarExe)) {
    if (-not (Test-Path $p)) { throw "missing: $p" }
}
Write-Ok 'paths and tools present'

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) { $python = (Get-Command python3 -ErrorAction SilentlyContinue).Source }
if (-not $python) { throw 'python not found (needed for syntax pre-check)' }
Write-Ok "python: $python"

# ---------------------------------------------------------------------------
# 1. 本地预检
# ---------------------------------------------------------------------------
Write-Step '1/7  本地预检'

$manifestPath = Join-Path $LocalPath 'manifest.json'
try {
    $manifest = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
}
catch {
    Write-Fail "manifest.json 解析失败: $($_.Exception.Message)"
    throw 'aborting: manifest.json is not valid JSON'
}
Write-Ok "manifest.json ok (version=$($manifest.version), domain=$($manifest.domain))"

if ($manifest.domain -ne $Domain) {
    throw "aborting: manifest domain '$($manifest.domain)' != folder '$Domain'"
}

$pyFiles = @(Get-ChildItem -Path $LocalPath -Recurse -Filter *.py -File |
             Where-Object { $_.FullName -notmatch '__pycache__' })
Write-Host "  编译 $($pyFiles.Count) 个 .py 文件..."

$compilePy = @'
import sys, py_compile
bad = 0
for p in sys.argv[1:]:
    try:
        py_compile.compile(p, doraise=True, cfile=None)
    except Exception as e:
        print(f"SYNTAX_ERROR {p}: {type(e).__name__}: {e}")
        bad += 1
if bad:
    sys.exit(1)
print(f"COMPILE_OK {len(sys.argv)-1} files")
'@
$tmpPy = Join-Path $env:TEMP "g2_compile_check.py"
Set-Content -Path $tmpPy -Value $compilePy -Encoding UTF8
try {
    $out = & $python $tmpPy @($pyFiles.FullName) 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        Write-Fail '存在 Python 语法错误，中止部署'
        Write-Host $out -ForegroundColor Red
        throw 'aborting: syntax errors'
    }
    Write-Ok $out.Trim()
}
finally {
    Remove-Item $tmpPy -Force -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------------------
# 2. 远端备份
# ---------------------------------------------------------------------------
Write-Step '2/7  远端备份'
if ($NoBackup) {
    Write-Warn 'skipped (-NoBackup)'
}
else {
    $stamp     = Get-Date -Format 'yyyyMMdd_HHmmss'
    $backupDir = "/config/.g2_backup_$stamp"
    Invoke-Remote "cp -a $RemotePath $backupDir && echo $backupDir" | ForEach-Object { Write-Ok "备份 -> $($_.Trim())" }
    # 只保留最近 5 份
    Invoke-Remote "ls -d /config/.g2_backup_* 2>/dev/null | sort | head -n -5 | xargs -r rm -rf" -AllowFail | Out-Null
}

# ---------------------------------------------------------------------------
# 3. 打包上传
# ---------------------------------------------------------------------------
Write-Step '3/7  打包上传'

$staging = Join-Path $env:TEMP "g2_$([guid]::NewGuid().ToString('N').Substring(0,8))"
New-Item -ItemType Directory -Path $staging -Force | Out-Null
$tarball = Join-Path $staging "$Domain.tar.gz"

try {
    Push-Location (Split-Path -Parent $LocalPath)
    try {
        # bsdtar 无 --force-local，但它本身就能正确处理 "C:\..." 路径
        & $TarExe -czf $tarball --exclude="$Domain/__pycache__" --exclude="$Domain/*/__pycache__" $Domain
        if ($LASTEXITCODE -ne 0) { throw "tar failed (exit $LASTEXITCODE)" }
    }
    finally { Pop-Location }

    $kb = [math]::Round((Get-Item $tarball).Length / 1KB, 1)
    Write-Ok "打包 ${kb} KB"

    $remoteTmp = '/tmp/g2_deploy.tar.gz'
    & $ScpExe @SshBase -P $HaPort $tarball "$HaUser@$Target`:$remoteTmp" 2>&1 | Out-String | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "scp failed (exit $LASTEXITCODE)" }
    Write-Ok "上传 -> $remoteTmp"
}
finally {
    Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------------------
# 4. 远端解包
# ---------------------------------------------------------------------------
Write-Step '4/7  远端解包'

$cmd = (@(
    "rm -rf $RemotePath"
    "cd /config/custom_components"
    "tar -xzf /tmp/g2_deploy.tar.gz"
    "rm -f /tmp/g2_deploy.tar.gz"
    "find $RemotePath -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null"
    "echo EXTRACT_OK"
    "find $RemotePath -type f | wc -l"
) -join ' ; ')

$out = Invoke-Remote $cmd
if ($out -notmatch 'EXTRACT_OK') { throw "extract not confirmed: $out" }
$lines = @($out -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^\d+$' })
if ($lines.Count -gt 0) { Write-Ok "解包完成，远端 $($lines[-1]) 个文件" }
else { Write-Warn '未能读取远端文件数' }

# ---------------------------------------------------------------------------
# 5. 远端校验
# ---------------------------------------------------------------------------
Write-Step '5/7  远端校验'

$remoteManifest = Invoke-Remote "cat $RemotePath/manifest.json"
try {
    $rm = $remoteManifest | ConvertFrom-Json
    Write-Ok "远端 manifest 有效 (version=$($rm.version))"
}
catch {
    Write-Fail '远端 manifest.json 损坏 —— 集成将无法加载！'
    throw 'aborting: remote manifest invalid'
}
if ($rm.version -ne $manifest.version) {
    Write-Warn "版本不一致: 本地 $($manifest.version) / 远端 $($rm.version)"
}
$perm = (Invoke-Remote "stat -c '%U:%G %a' $RemotePath/manifest.json" -AllowFail).Trim()
Write-Ok "权限: $perm"

# ---------------------------------------------------------------------------
# 6. 重启核心
# ---------------------------------------------------------------------------
if ($SkipRestart) {
    Write-Step '6/7  跳过重启 (-SkipRestart)'
}
else {
    Write-Step '6/7  重启核心'
    Invoke-Remote 'ha core restart' -AllowFail | Out-Null
    Write-Ok 'restart 已发出，等待核心启动...'

    $ready = $false
    for ($i = 1; $i -le 40; $i++) {
        Start-Sleep -Seconds 5
        $r = Invoke-Remote 'ha core info --raw-json 2>/dev/null | head -c 200' -AllowFail
        if ($r -match '"version"') { $ready = $true; break }
        Write-Host "  ...等待 $($i*5)s" -ForegroundColor DarkGray
    }
    if ($ready) { Write-Ok '核心已响应' } else { Write-Warn '200s 内未响应，请手动检查' }
}

# ---------------------------------------------------------------------------
# 7. 日志检查
# ---------------------------------------------------------------------------
Write-Step '7/7  日志检查'
Start-Sleep -Seconds 3

# 该 HA 日志被 omnibattery 刷屏，必须过滤掉
$logCmd = "ha core logs 2>/dev/null | grep -iE 'hoymiles|manifest|Traceback|ImportError|IntegrationNotFound' | grep -viE 'omnibattery|MS-A2' | tail -n 40"
$logs = Invoke-Remote $logCmd -AllowFail

if ([string]::IsNullOrWhiteSpace($logs)) {
    Write-Ok '未发现 hoymiles 相关错误'
}
else {
    Write-Host $logs
    if ($logs -match 'manifest')                  { Write-Fail '日志含 manifest 错误' }
    if ($logs -match 'ImportError|ModuleNotFound'){ Write-Fail '日志含导入错误' }
}

Write-Host "`n部署完成" -ForegroundColor Cyan
Write-Host "  目标 : $Target`:$HaPort  ($RemotePath)" -ForegroundColor DarkGray
Write-Host "  版本 : $($manifest.version)" -ForegroundColor DarkGray
if (-not $SkipRestart) {
    Write-Host "  回滚 : ssh -p $HaPort $HaUser@$Target 'rm -rf $RemotePath && cp -a /config/.g2_backup_<ts> $RemotePath && ha core restart'" -ForegroundColor DarkGray
}
