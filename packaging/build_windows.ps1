<#
.SYNOPSIS
    构建 MediaOrganizer-Pro Windows x64 桌面测试版（免安装 ZIP + Inno Setup 安装包）。
.DESCRIPTION
    从同一份干净的 staging 目录生成：
    - dist\MediaOrganizer-Pro-<Version>-Windows-x64.zip
    - dist\MediaOrganizer-Pro-<Version>-Windows-x64-Setup.exe
    - dist\SHA256SUMS.txt
#>
[CmdletBinding()]
param(
    [string]$Version = "1.0.0",
    [string]$PythonVersion = "3.11.9",
    [switch]$SkipInstaller,
    [switch]$RebuildRuntime
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistDir = Join-Path $RepoRoot "dist"
$CacheDir = Join-Path $RepoRoot "build_cache"
$StageName = "MediaOrganizer-Pro-$Version-Windows-x64"
$StageDir = Join-Path $DistDir $StageName
$AppDir = Join-Path $StageDir "app"
$RuntimeDir = Join-Path $StageDir "runtime\python"
$RuntimeCacheDir = Join-Path $CacheDir "python-$PythonVersion-runtime"

New-Item -ItemType Directory -Force -Path $DistDir, $CacheDir | Out-Null

function Write-Step([string]$Msg) {
    Write-Host ""
    Write-Host "==> $Msg" -ForegroundColor Cyan
}

function Find-CscExe {
    $candidates = @(
        "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
        "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    throw "未找到 .NET Framework csc.exe，无法编译 MediaOrganizer-Pro.exe 启动壳。"
}

function Find-IsccExe {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

# 1. 准备或复用缓存的独立嵌入式 Python 运行时（严格独立，不依赖宿主机 Python/.venv）
$EmbedZipName = "python-$PythonVersion-embed-amd64.zip"
$EmbedZipPath = Join-Path $CacheDir $EmbedZipName
$GetPipPath = Join-Path $CacheDir "get-pip.py"
$LockFile = Join-Path $PSScriptRoot "requirements-desktop.lock.txt"
$ReqFile = Join-Path $PSScriptRoot "requirements-desktop.txt"
$RuntimeReadyFlag = Join-Path $RuntimeCacheDir ".runtime_ready"

if ($RebuildRuntime -and (Test-Path $RuntimeCacheDir)) {
    Remove-Item -Recurse -Force $RuntimeCacheDir
}

function Invoke-FileDownload([string]$Url, [string]$OutFile) {
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -fL --retry 3 --retry-delay 2 -o $OutFile $Url
        if ($LASTEXITCODE -eq 0 -and (Test-Path $OutFile)) {
            return
        }
        Remove-Item -Force -ErrorAction SilentlyContinue $OutFile
    }
    Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
}

if (-not (Test-Path $RuntimeReadyFlag)) {
    Write-Step "准备独立嵌入式 Python $PythonVersion (amd64) 运行时"
    if (-not (Test-Path $EmbedZipPath)) {
        $url = "https://www.python.org/ftp/python/$PythonVersion/$EmbedZipName"
        Write-Host "下载 $url ..."
        Invoke-FileDownload -Url $url -OutFile $EmbedZipPath
    }
    if (-not (Test-Path $GetPipPath)) {
        Write-Host "下载 get-pip.py ..."
        Invoke-FileDownload -Url "https://bootstrap.pypa.io/get-pip.py" -OutFile $GetPipPath
    }

    if (Test-Path $RuntimeCacheDir) {
        Remove-Item -Recurse -Force $RuntimeCacheDir
    }
    New-Item -ItemType Directory -Force -Path $RuntimeCacheDir | Out-Null

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($EmbedZipPath, $RuntimeCacheDir)

    # 启用 site-packages 并将 ..\..\app 加入模块搜索路径
    $pthFile = Get-ChildItem $RuntimeCacheDir -Filter "python*._pth" | Select-Object -First 1
    if (-not $pthFile) { throw "未在嵌入式 Python 中找到 ._pth 文件" }
    $pthContent = @(
        "python311.zip"
        "."
        "Lib\site-packages"
        "..\..\app"
        "import site"
    ) -join "`r`n"
    [System.IO.File]::WriteAllText($pthFile.FullName, $pthContent + "`r`n", [System.Text.Encoding]::ASCII)

    $pyExe = Join-Path $RuntimeCacheDir "python.exe"
    $envBackup = @{
        PYTHONPATH = $env:PYTHONPATH
        PYTHONHOME = $env:PYTHONHOME
        VIRTUAL_ENV = $env:VIRTUAL_ENV
    }
    try {
        Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue
        Remove-Item Env:\PYTHONHOME -ErrorAction SilentlyContinue
        Remove-Item Env:\VIRTUAL_ENV -ErrorAction SilentlyContinue
        $env:PYTHONNOUSERSITE = "1"
        $env:PYTHONUTF8 = "1"

        Write-Host "引导安装 pip..."
        & $pyExe $GetPipPath --no-warn-script-location
        if ($LASTEXITCODE -ne 0) { throw "get-pip.py 安装失败 (exit=$LASTEXITCODE)" }

        $installReq = if (Test-Path $LockFile) { $LockFile } else { $ReqFile }
        Write-Host "安装桌面运行依赖 ($installReq)..."
        & $pyExe -m pip install --no-warn-script-location --no-cache-dir -r $installReq
        if ($LASTEXITCODE -ne 0) { throw "pip install 失败 (exit=$LASTEXITCODE)" }

        if (-not (Test-Path $LockFile)) {
            Write-Host "生成完整锁定清单 $LockFile ..."
            $frozen = & $pyExe -m pip freeze --exclude-editable
            if ($LASTEXITCODE -ne 0) { throw "pip freeze 失败" }
            $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
            [System.IO.File]::WriteAllLines($LockFile, $frozen, $utf8NoBom)
        }

        # 自检关键模块可正常导入
        & $pyExe -c "import importlib.metadata, streamlit, PIL, cv2, numpy, mediapipe, requests, pymediainfo, webview, send2trash; print('Runtime OK:', streamlit.__version__, importlib.metadata.version('pywebview'), importlib.metadata.version('Send2Trash'))"
        if ($LASTEXITCODE -ne 0) { throw "独立运行时依赖自检失败" }
    }
    finally {
        foreach ($k in $envBackup.Keys) {
            if ($null -ne $envBackup[$k]) { Set-Item "Env:\$k" $envBackup[$k] }
        }
    }

    # 清理运行时缓存与测试目录以减小包体
    Get-ChildItem -Path $RuntimeCacheDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    Set-Content -Path $RuntimeReadyFlag -Value "ok" -Encoding ascii
} else {
    Write-Step "复用已缓存的独立嵌入式 Python $PythonVersion 运行时"
}

# 2. 清理并重建干净的 staging 目录
Write-Step "组装干净发布目录：$StageDir"
if (Test-Path $StageDir) {
    Remove-Item -Recurse -Force $StageDir
}
New-Item -ItemType Directory -Force -Path $AppDir, (Split-Path $RuntimeDir -Parent) | Out-Null

# 复制独立 Python 运行时
Copy-Item -Path $RuntimeCacheDir -Destination $RuntimeDir -Recurse -Force
Remove-Item -Path (Join-Path $RuntimeDir ".runtime_ready") -Force -ErrorAction SilentlyContinue

# 复制核心应用代码（严格白名单，绝不包含 data/、.env、.venv/、tests/、demo-media/ 等）
$rootFiles = @(
    "app.py",
    "config.py",
    "database.py",
    "models.py",
    "desktop_launcher.py",
    ".env.example"
)
foreach ($f in $rootFiles) {
    Copy-Item -Path (Join-Path $RepoRoot $f) -Destination (Join-Path $AppDir $f) -Force
}

# .streamlit/config.toml
New-Item -ItemType Directory -Force -Path (Join-Path $AppDir ".streamlit") | Out-Null
Copy-Item -Path (Join-Path $RepoRoot ".streamlit\config.toml") -Destination (Join-Path $AppDir ".streamlit\config.toml") -Force

# pages/, ui/, modules/
foreach ($dirName in @("pages", "ui", "modules")) {
    $src = Join-Path $RepoRoot $dirName
    $dst = Join-Path $AppDir $dirName
    Copy-Item -Path $src -Destination $dst -Recurse -Force
    Get-ChildItem -Path $dst -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $dst -Recurse -File -Include "*.pyc","*.pyo" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

# static/assets/（仅复制运行时资产，剔除 *_raw* 与 ref/）
$assetsSrc = Join-Path $RepoRoot "static\assets"
$assetsDst = Join-Path $AppDir "static\assets"
New-Item -ItemType Directory -Force -Path $assetsDst | Out-Null
$runtimeAssets = @(
    "app_logo.png",
    "app_icon.ico",
    "hero_scan.png",
    "kpi_best.png",
    "kpi_groups.png",
    "kpi_scan.png",
    "kpi_space.png",
    "mascot.png",
    "mascot_peek.png",
    "sidebar_scenery.png"
)
foreach ($asset in $runtimeAssets) {
    $srcFile = Join-Path $assetsSrc $asset
    if (-not (Test-Path $srcFile)) { throw "缺少静态资产：$srcFile" }
    Copy-Item -Path $srcFile -Destination (Join-Path $assetsDst $asset) -Force
}

# models/（仅复制可分发基础模型）
$modelsSrc = Join-Path $RepoRoot "models"
$modelsDst = Join-Path $AppDir "models"
New-Item -ItemType Directory -Force -Path $modelsDst | Out-Null
foreach ($m in @("face_landmarker.task", "selfie_multiclass_256x256.tflite", "face_detection_yunet_2023mar.onnx")) {
    $mPath = Join-Path $modelsSrc $m
    if (-not (Test-Path $mPath)) { throw "缺少基础模型：$mPath" }
    Copy-Item -Path $mPath -Destination (Join-Path $modelsDst $m) -Force
}

# 写入打包运行态标记与用户说明
Set-Content -Path (Join-Path $AppDir ".desktop_packaged") -Value $Version -Encoding utf8
Copy-Item -Path (Join-Path $PSScriptRoot "README-Windows.txt") -Destination (Join-Path $StageDir "README-Windows.txt") -Force

# 3. 编译原生无黑框 GUI 启动器 MediaOrganizer-Pro.exe
Write-Step "编译原生桌面入口 MediaOrganizer-Pro.exe"
$csc = Find-CscExe
$exeOut = Join-Path $StageDir "MediaOrganizer-Pro.exe"
$stubCs = Join-Path $PSScriptRoot "launcher_stub.cs"
$iconPath = Join-Path $RepoRoot "static\assets\app_icon.ico"
& $csc /nologo /target:winexe /platform:x64 /optimize+ "/win32icon:$iconPath" "/out:$exeOut" $stubCs
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $exeOut)) {
    throw "MediaOrganizer-Pro.exe 编译失败 (exit=$LASTEXITCODE)"
}

# 4. 打包前安全净度检查（严禁包含 .env、organizer.db、.venv、开发机绝对路径）
Write-Step "执行发布目录净度校验"
$forbidden = @(
    (Join-Path $AppDir ".env"),
    (Join-Path $AppDir "data"),
    (Join-Path $AppDir ".venv"),
    (Join-Path $StageDir "data")
)
foreach ($fp in $forbidden) {
    if (Test-Path $fp) { throw "净度检查失败：发布目录不应包含 $fp" }
}
$dbFiles = Get-ChildItem -Path $StageDir -Recurse -Filter "*.db" -ErrorAction SilentlyContinue
if ($dbFiles) { throw "净度检查失败：发布目录包含数据库文件 $($dbFiles[0].FullName)" }

# 5. 生成免安装 ZIP
Write-Step "生成免安装 ZIP"
$zipPath = Join-Path $DistDir "$StageName.zip"
if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $StageDir,
    $zipPath,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $true
)
Write-Host "已生成：$zipPath" -ForegroundColor Green

# 6. 用同一 staging 目录编译 Inno Setup 安装包
$setupPath = Join-Path $DistDir "$StageName-Setup.exe"
if (-not $SkipInstaller) {
    Write-Step "编译 Inno Setup 安装包"
    $iscc = Find-IsccExe
    if (-not $iscc) {
        throw "未找到 Inno Setup 编译器 (ISCC.exe)，请先安装 Inno Setup 6。"
    }
    if (Test-Path $setupPath) { Remove-Item -Force $setupPath }
    $issPath = Join-Path $PSScriptRoot "MediaOrganizer-Pro.iss"
    & $iscc "/DAppVersion=$Version" "/DStagingDir=$StageDir" "/DOutputDir=$DistDir" $issPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $setupPath)) {
        throw "Inno Setup 编译失败 (exit=$LASTEXITCODE)"
    }
    Write-Host "已生成：$setupPath" -ForegroundColor Green
}

# 7. 输出 SHA-256 校验值与体积汇总
Write-Step "计算 SHA-256 校验值"
$shaFile = Join-Path $DistDir "SHA256SUMS.txt"
$lines = @()
foreach ($artifact in @($zipPath, $setupPath)) {
    if (Test-Path $artifact) {
        $h = (Get-FileHash -Path $artifact -Algorithm SHA256).Hash.ToLowerInvariant()
        $item = Get-Item $artifact
        $sizeMB = [Math]::Round($item.Length / 1MB, 2)
        $lines += "$h  $($item.Name)"
        Write-Host ("{0} | {1} bytes ({2} MB) | SHA256: {3}" -f $item.Name, $item.Length, $sizeMB, $h) -ForegroundColor Yellow
    }
}
$lines | Out-File -FilePath $shaFile -Encoding ascii
Write-Host "校验清单已写入：$shaFile" -ForegroundColor Green
