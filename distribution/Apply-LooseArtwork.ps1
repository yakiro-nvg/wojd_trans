param(
    [ValidateSet('Install','Verify','Uninstall','Rollback')][string]$Action='Install',
    [Parameter(Mandatory=$true)][string]$GameClientDir,
    [Parameter(Mandatory=$true)][string]$PackageRoot,
    [switch]$Strict
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'

$BackupDir = Join-Path $GameClientDir 'Binaries\Win64\wojd\loose-artwork-backup'
$PayloadDir = Join-Path $PackageRoot 'payload'
$SrcVideo = Join-Path $PayloadDir 'PWRD_Logo.mp4'
$DstVideo = Join-Path $GameClientDir 'Content\Movies\PWRD_Logo.mp4'
$BakVideo = Join-Path $BackupDir 'PWRD_Logo.mp4.orig'
$TilesMetaPath = Join-Path $PayloadDir 'worldmap-tiles.json'
$TilesBinPath = Join-Path $PayloadDir 'worldmap-tiles.bin'
$TilesBakDir = Join-Path $BackupDir 'tiles'

function Get-BytesSha256([byte[]]$Bytes) {
    $alg = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($alg.ComputeHash($Bytes)).Replace('-','').ToLowerInvariant() }
    finally { $alg.Dispose() }
}

function Get-FileSha256([string]$Path) {
    $s = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    $alg = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($alg.ComputeHash($s)).Replace('-','').ToLowerInvariant() }
    finally { $s.Dispose(); $alg.Dispose() }
}

function Invoke-Install {
    if (-not (Test-Path -LiteralPath $BackupDir)) { $null = [IO.Directory]::CreateDirectory($BackupDir) }
    if ((Test-Path -LiteralPath $SrcVideo) -and (Test-Path -LiteralPath $DstVideo)) {
        if (-not (Test-Path -LiteralPath $BakVideo)) {
            [IO.File]::Copy($DstVideo, $BakVideo, $false)
        }
        [IO.File]::Copy($SrcVideo, $DstVideo, $true)
        Write-Host 'Da cai video mo dau Thanh Van Studio (PWRD_Logo.mp4).'
    }
    if ((Test-Path -LiteralPath $TilesMetaPath) -and (Test-Path -LiteralPath $TilesBinPath)) {
        if (-not (Test-Path -LiteralPath $TilesBakDir)) { $null = [IO.Directory]::CreateDirectory($TilesBakDir) }
        $meta = ConvertFrom-Json ([IO.File]::ReadAllText($TilesMetaPath, [Text.Encoding]::UTF8))
        $bundle = [IO.File]::ReadAllBytes($TilesBinPath)
        $applied = 0; $skipped = 0
        $fmtVer = [int]$meta.format_version
        $groups = @($meta.tiles | Group-Object -Property file)
        foreach ($grp in $groups) {
            $rel = $grp.Name.Replace('/', '\')
            $targetPath = Join-Path $GameClientDir $rel
            if (-not (Test-Path -LiteralPath $targetPath)) { $skipped += $grp.Count; continue }
            $fs = [IO.File]::Open($targetPath, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            try {
                foreach ($tile in $grp.Group) {
                    $sz = [int]$tile.bytes
                    $off = [Int64]$tile.offset
                    $cur = New-Object byte[] $sz
                    $fs.Position = $off
                    $got = $fs.Read($cur, 0, $sz)
                    if ($got -ne $sz) { $skipped++; continue }
                    $curSha = Get-BytesSha256 $cur
                    if ($curSha -eq $tile.patched_sha256) {
                        $applied++
                        continue
                    }
                    $bakFile = Join-Path $TilesBakDir ("{0}_{1}_{2}_{3}.dds" -f ([IO.Path]::GetFileNameWithoutExtension($rel)), $tile.lod, $tile.tx, $tile.ty)
                    $baseBytes = $null
                    if ($curSha -eq $tile.source_sha256) {
                        if (-not (Test-Path -LiteralPath $bakFile)) {
                            [IO.File]::WriteAllBytes($bakFile, $cur)
                        }
                        $baseBytes = $cur
                    } elseif (Test-Path -LiteralPath $bakFile) {
                        $bak = [IO.File]::ReadAllBytes($bakFile)
                        if ($bak.Length -eq $sz -and (Get-BytesSha256 $bak) -eq $tile.source_sha256) {
                            $baseBytes = $bak
                        }
                    }
                    if ($null -eq $baseBytes) {
                        $skipped++
                        continue
                    }
                    if ($fmtVer -eq 3) {
                        $outTile = [byte[]]$baseBytes.Clone()
                        $bx0 = [int]$tile.rect[0]
                        $by0 = [int]$tile.rect[1]
                        $bx1 = [int]$tile.rect[2]
                        $by1 = [int]$tile.rect[3]
                        $rowBytes = ($bx1 - $bx0) * 16
                        $bCursor = [int]$tile.bundle_offset
                        for ($by = $by0; $by -lt $by1; $by++) {
                            [Buffer]::BlockCopy($bundle, $bCursor, $outTile, 148 + ($by * 128 + $bx0) * 16, $rowBytes)
                            $bCursor += $rowBytes
                        }
                    } else {
                        $outTile = New-Object byte[] $sz
                        [Buffer]::BlockCopy($bundle, [int]$tile.bundle_offset, $outTile, 0, $sz)
                    }
                    if ((Get-BytesSha256 $outTile) -ne $tile.patched_sha256) {
                        throw ("World map tile patch checksum mismatch for {0} LOD {1} ({2},{3})" -f $rel, $tile.lod, $tile.tx, $tile.ty)
                    }
                    $fs.Position = $off
                    $fs.Write($outTile, 0, $sz)
                    $applied++
                }
                $fs.Flush($true)
            } finally { $fs.Dispose() }
        }
        Write-Host ("Da cap nhat {0} o ban do the gioi (bo qua {1} o khac phien ban)." -f $applied, $skipped)
    }
}

function Invoke-Verify {
    $ok = $true
    if ((Test-Path -LiteralPath $SrcVideo) -and (Test-Path -LiteralPath $DstVideo)) {
        if ((Get-FileSha256 $SrcVideo) -ne (Get-FileSha256 $DstVideo)) {
            Write-Host 'Canh bao: PWRD_Logo.mp4 chua khop ban Viet hoa.'
            $ok = $false
        }
    }
    $tilesOk = $true
    if ((Test-Path -LiteralPath $TilesMetaPath)) {
        $meta = ConvertFrom-Json ([IO.File]::ReadAllText($TilesMetaPath, [Text.Encoding]::UTF8))
        $matched = 0; $total = @($meta.tiles).Count
        foreach ($grp in @($meta.tiles | Group-Object -Property file)) {
            $rel = $grp.Name.Replace('/', '\')
            $targetPath = Join-Path $GameClientDir $rel
            if (-not (Test-Path -LiteralPath $targetPath)) { continue }
            $fs = [IO.File]::Open($targetPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
            try {
                foreach ($tile in $grp.Group) {
                    $sz = [int]$tile.bytes
                    $cur = New-Object byte[] $sz
                    $fs.Position = [Int64]$tile.offset
                    if ($fs.Read($cur, 0, $sz) -eq $sz -and (Get-BytesSha256 $cur) -eq $tile.patched_sha256) {
                        $matched++
                    }
                }
            } finally { $fs.Dispose() }
        }
        $tilesOk = ($matched -eq $total)
        Write-Host ("Loose artwork verify: video_ok={0}, map_tiles={1}/{2}" -f $ok, $matched, $total)
    }
    if ($Strict -and (-not $ok -or -not $tilesOk)) {
        throw 'Loose artwork verification failed: files do not match expected Vietnamese HD content.'
    }
}

function Invoke-Restore {
    if ((Test-Path -LiteralPath $SrcVideo) -and (Test-Path -LiteralPath $BakVideo) -and (Test-Path -LiteralPath $DstVideo)) {
        [IO.File]::Copy($BakVideo, $DstVideo, $true)
        Write-Host 'Da khoi phuc PWRD_Logo.mp4 goc.'
    }
    if ((Test-Path -LiteralPath $TilesMetaPath) -and (Test-Path -LiteralPath $TilesBakDir)) {
        $meta = ConvertFrom-Json ([IO.File]::ReadAllText($TilesMetaPath, [Text.Encoding]::UTF8))
        $restored = 0
        foreach ($grp in @($meta.tiles | Group-Object -Property file)) {
            $rel = $grp.Name.Replace('/', '\')
            $targetPath = Join-Path $GameClientDir $rel
            if (-not (Test-Path -LiteralPath $targetPath)) { continue }
            $fs = [IO.File]::Open($targetPath, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            try {
                foreach ($tile in $grp.Group) {
                    $bakFile = Join-Path $TilesBakDir ("{0}_{1}_{2}_{3}.dds" -f ([IO.Path]::GetFileNameWithoutExtension($rel)), $tile.lod, $tile.tx, $tile.ty)
                    if (Test-Path -LiteralPath $bakFile) {
                        $orig = [IO.File]::ReadAllBytes($bakFile)
                        if ($orig.Length -eq [int]$tile.bytes) {
                            $fs.Position = [Int64]$tile.offset
                            $fs.Write($orig, 0, $orig.Length)
                            $restored++
                        }
                    }
                }
                $fs.Flush($true)
            } finally { $fs.Dispose() }
        }
        Write-Host ("Da khoi phuc {0} o ban do goc." -f $restored)
    }
}

switch ($Action) {
    'Install' { Invoke-Install }
    'Verify' { Invoke-Verify }
    'Uninstall' { Invoke-Restore }
    'Rollback' { Invoke-Restore }
}
