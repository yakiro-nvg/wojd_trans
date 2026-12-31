param(
    [string]$ContentDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'artifacts\content-hd'),
    [string]$Tag = 'content-hd-latest',
    [string]$Repo = 'yakiro-nvg/wojd_trans',
    [switch]$DryRun
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ZipPath = Join-Path $ContentDir 'VI_CONTENT_HD.zip'
$ShaPath = Join-Path $ContentDir 'VI_CONTENT_HD.sha256'
$MetaPath = Join-Path $ContentDir 'vi-content-hd.json'

foreach ($p in @($ZipPath, $ShaPath, $MetaPath)) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
        throw "Missing HD content artifact: $p"
    }
}

$meta = ConvertFrom-Json ([IO.File]::ReadAllText($MetaPath, [Text.Encoding]::UTF8))
$actualSha = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
$actualBytes = (Get-Item -LiteralPath $ZipPath).Length
if ($meta.sha256 -cne $actualSha -or [Int64]$meta.bytes -ne $actualBytes) {
    throw 'VI_CONTENT_HD.zip does not match vi-content-hd.json metadata.'
}
$shaLine = ([IO.File]::ReadAllText($ShaPath, [Text.Encoding]::ASCII)).Trim()
if ($shaLine -cne "$actualSha  VI_CONTENT_HD.zip") {
    throw 'VI_CONTENT_HD.sha256 does not match VI_CONTENT_HD.zip.'
}

$notes = @"
Gói hình ảnh Việt hóa tùy chọn (chỉ cần tải và cài một lần).

Dịch phần chữ nằm trực tiếp trên hình ảnh và khung cảnh trong game: màn hình chờ, biển hiệu/hoành phi/câu đối trong thế giới, sách và cuộn chữ lúc tạo nhân vật, bản đồ khi phóng sát và phụ đề video màn hình đăng nhập.

Cài đặt:
1. Cài gói Việt hóa chính (``VI_PATCH.zip`` hoặc ``VI_LEGACY.zip``) trước và thoát game.
2. Giải nén ``VI_CONTENT_HD.zip`` vào một thư mục riêng rồi chạy ``install-hd.bat``.
(Khi cập nhật ``VI_PATCH.zip`` hoặc ``VI_LEGACY.zip`` bản mới sau này không cần tải hay cài lại gói này.)

Kích thước: $([Math]::Round($actualBytes / 1MB, 1)) MB · SHA-256: ``$actualSha``
Link tải trực tiếp: https://github.com/$Repo/releases/download/$Tag/VI_CONTENT_HD.zip
"@

if ($DryRun) {
    Write-Host "DryRun OK: $ZipPath ($actualBytes bytes, sha256=$actualSha)"
    Write-Host "Would ensure rolling release '$Tag' on '$Repo' and upload VI_CONTENT_HD.zip, VI_CONTENT_HD.sha256, vi-content-hd.json with --clobber."
    exit 0
}

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw 'GitHub CLI (gh) is required to publish content-hd-latest.'
}

$null = & gh release view $Tag --repo $Repo 2>$null
if ($LASTEXITCODE -ne 0) {
    $notesFile = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($notesFile, $notes, [Text.UTF8Encoding]::new($false))
        & gh release create $Tag --repo $Repo --latest=false --title 'WOJD Việt hóa — Gói Nội Dung HD (Tải 1 lần, Latest)' --notes-file $notesFile
        if ($LASTEXITCODE -ne 0) { throw "Failed to create rolling release $Tag" }
    } finally {
        Remove-Item -LiteralPath $notesFile -Force -ErrorAction SilentlyContinue
    }
} else {
    $notesFile = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($notesFile, $notes, [Text.UTF8Encoding]::new($false))
        & gh release edit $Tag --repo $Repo --latest=false --notes-file $notesFile
        if ($LASTEXITCODE -ne 0) { throw "Failed to update notes on rolling release $Tag" }
    } finally {
        Remove-Item -LiteralPath $notesFile -Force -ErrorAction SilentlyContinue
    }
}

& gh release upload $Tag $ZipPath $ShaPath $MetaPath --repo $Repo --clobber
if ($LASTEXITCODE -ne 0) { throw "Failed to upload HD assets to $Tag" }
Write-Host "Published latest-only HD pack: https://github.com/$Repo/releases/download/$Tag/VI_CONTENT_HD.zip"
