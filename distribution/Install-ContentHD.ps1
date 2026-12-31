param(
    [ValidateSet('Install','Verify','Uninstall')][string]$Action='Install',
    [string]$GameRoot,
    [string]$PackageRoot=$PSScriptRoot
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Owner='wojd-localization'
$ProcessNames=@('ZhuxianClient-Win64-Shipping','ZhuxianClient')
$PakName='zz_WOJD_CONTENT_HD_P.pak'

function Require($Condition,[string]$Message) { if(-not $Condition){throw $Message} }
function Has($Value,[string]$Name) { return $null -ne $Value -and $Name -in @($Value.PSObject.Properties.Name) }
function Closed {
    $running=@(Get-Process -ErrorAction Stop | Where-Object { $_.ProcessName -in $ProcessNames })
    Require ($running.Count -eq 0) 'Game dang chay. Hay thoat game binh thuong roi chay lai.'
}
function Plain-Existing([string]$Path,[bool]$Directory) {
    $item=Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    Require ([bool]$item.PSIsContainer -eq $Directory) "Sai loai file/thu muc: $Path"
    Require (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) "Khong dung lien ket thu muc/file: $Path"
    $cursor=if($Directory){$item.FullName}else{$item.DirectoryName}
    while($cursor){
        $ancestor=Get-Item -LiteralPath $cursor -Force -ErrorAction Stop
        Require (-not ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint)) "Thu muc cha la lien ket: $cursor"
        $parent=[IO.Directory]::GetParent($cursor)
        $cursor=if($parent){$parent.FullName}else{$null}
    }
    return $item.FullName
}
function Under([string]$Root,[string]$Relative) {
    Require (-not [string]::IsNullOrWhiteSpace($Relative)) 'Duong dan trong goi bi rong.'
    Require (-not [IO.Path]::IsPathRooted($Relative) -and $Relative -notmatch ':') 'Duong dan trong goi phai tuong doi.'
    $parts=@($Relative -split '[\\/]')
    Require ($parts.Count -gt 0 -and @($parts | Where-Object { $_ -eq '' -or $_ -eq '.' -or $_ -eq '..' -or $_ -match '[<>:"|?*]' -or $_.EndsWith('.') -or $_.EndsWith(' ') }).Count -eq 0) 'Duong dan trong goi khong hop le.'
    $base=[IO.Path]::GetFullPath($Root).TrimEnd('\')+'\'
    $path=[IO.Path]::GetFullPath((Join-Path $Root ($parts -join '\')))
    Require ($path.StartsWith($base,[StringComparison]::OrdinalIgnoreCase)) 'Duong dan vuot khoi thu muc du kien.'
    $cursor=$path
    while(-not (Test-Path -LiteralPath $cursor)){
        $parent=[IO.Directory]::GetParent($cursor)
        Require ($null -ne $parent) 'Khong tim thay thu muc cha an toan.'
        $cursor=$parent.FullName
    }
    $item=Get-Item -LiteralPath $cursor -Force
    $null=Plain-Existing $cursor ([bool]$item.PSIsContainer)
    return $path
}
function Pin([string]$Path) {
    $null=Plain-Existing $Path $false
    $stream=[IO.File]::Open($Path,[IO.FileMode]::Open,[IO.FileAccess]::Read,([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    $algorithm=[Security.Cryptography.SHA256]::Create()
    try{
        $length=$stream.Length
        $hash=[BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant()
        Require ($stream.Length -eq $length) "File thay doi trong luc doc: $Path"
        return [pscustomobject]@{exists=$true;bytes=[Int64]$length;sha256=$hash}
    }finally{$stream.Dispose();$algorithm.Dispose()}
}
function Read-Json([string]$Path) {
    $null=Plain-Existing $Path $false
    return ConvertFrom-Json ([IO.File]::ReadAllText($Path,[Text.Encoding]::UTF8))
}
function Resolve-Game([string]$InputPath) {
    if([string]::IsNullOrWhiteSpace($InputPath)){$InputPath=(Read-Host 'Nhap thu muc Game, ZhuxianClient hoac Binaries\Win64').Trim('"')}
    $root=Plain-Existing ([IO.Path]::GetFullPath($InputPath)) $true
    $relative=@('ZhuxianClient-Win64-Shipping.exe','Binaries/Win64/ZhuxianClient-Win64-Shipping.exe','ZhuxianClient/Binaries/Win64/ZhuxianClient-Win64-Shipping.exe','ZXSJ/Game/ZhuxianClient/Binaries/Win64/ZhuxianClient-Win64-Shipping.exe')
    $matches=@()
    foreach($name in $relative){$p=Under $root $name;if(Test-Path -LiteralPath $p -PathType Leaf){$matches+=$p}}
    Require ($matches.Count -eq 1) 'Khong tim thay duy nhat client. Hay chon dung thu muc Binaries\Win64.'
    $exe=$matches[0]
    $bin=[IO.Path]::GetDirectoryName($exe)
    $client=[IO.Path]::GetFullPath((Join-Path $bin '..\..'))
    $null=Plain-Existing $client $true
    $paks=Under $client 'Content/Paks';$null=Plain-Existing $paks $true
    return [pscustomobject]@{exe=$exe;bin=$bin;client=$client;pak=$paks;data=(Under $bin 'wojd')}
}
function Check-Package {
    $script:PackageRoot=Plain-Existing ([IO.Path]::GetFullPath($PackageRoot)) $true
    $manifestPath=Under $script:PackageRoot 'manifest-hd.json'
    $m=Read-Json $manifestPath
    Require ($m.format_version -eq 1 -and $m.owner -ceq $Owner -and $m.variant -ceq 'content-hd') 'Manifest goi HD khong hop le.'
    Require ($m.source_revision -is [string] -and -not [string]::IsNullOrWhiteSpace($m.source_revision)) 'Thieu ma nguon/revision cua goi HD.'
    Require ($m.release_id -is [string] -and $m.release_id -cmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$') 'Release ID goi HD khong hop le.'
    $script:PackageFiles=@{}
    foreach($row in @($m.files)){
        Require ($row.path -is [string]) 'Ten file manifest HD khong hop le.'
        $name=$row.path.Replace('\','/')
        Require ($name -cne 'manifest-hd.json' -and -not $script:PackageFiles.ContainsKey($name)) 'Manifest HD trung ten file.'
        $p=Under $script:PackageRoot $name
        $actual=Pin $p
        Require ([Int64]$actual.bytes -eq [Int64]$row.bytes -and $actual.sha256 -ceq $row.sha256) "File trong goi HD khong khop checksum: $name"
        $script:PackageFiles[$name]=$actual
    }
    $actualNames=@();$pending=@($script:PackageRoot)
    while($pending.Count){
        $directory=$pending[0]
        if($pending.Count -eq 1){$pending=@()}else{$pending=@($pending[1..($pending.Count-1)])}
        foreach($item in Get-ChildItem -LiteralPath $directory -Force){
            Require (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'Goi HD co lien ket file/thu muc.'
            if($item.PSIsContainer){$pending+=$item.FullName}
            else{$name=$item.FullName.Substring($script:PackageRoot.TrimEnd('\').Length+1).Replace('\','/');if($name -cne 'manifest-hd.json'){$actualNames+=$name}}
        }
    }
    Require (((@($actualNames | Sort-Object)) -join "`n") -ceq ((@($script:PackageFiles.Keys | Sort-Object)) -join "`n")) 'Danh sach file thuc khong khop manifest HD.'
    foreach($req in @('Install-ContentHD.ps1','Apply-LooseArtwork.ps1','install-hd.bat','verify-hd.bat','uninstall-hd.bat','README-HD.txt','LICENSE','payload/zz_WOJD_CONTENT_HD_P.pak')){
        Require ($script:PackageFiles.ContainsKey($req)) "Goi HD thieu file: $req"
    }
    $script:Manifest=$m
}

try{
    Check-Package
    $game=Resolve-Game $GameRoot
    Closed
    $srcPak=Under $script:PackageRoot ('payload/'+$PakName)
    $dstPak=Under $game.pak $PakName
    $statePath=Under $game.data 'content-hd-state.json'
    $looseScript=Under $script:PackageRoot 'Apply-LooseArtwork.ps1'
    $pakPin=$script:PackageFiles['payload/'+$PakName]

    if($Action -eq 'Install'){
        $ownerPath=Under $game.data 'ownership.json'
        $corePak=Under $game.pak 'zz_WOJD_LOCALIZATION_P.pak'
        Require ((Test-Path -LiteralPath $ownerPath -PathType Leaf) -or (Test-Path -LiteralPath $corePak -PathType Leaf)) 'Hay cai goi Viet hoa chinh (VI_PATCH.zip hoac VI_LEGACY.zip) truoc khi cai goi HD (VI_CONTENT_HD.zip).'
        Closed
        $tmpPak=Under $game.pak ('.wojd-hd-'+[Guid]::NewGuid().ToString('N')+'.tmp')
        [IO.File]::Copy($srcPak,$tmpPak,$false)
        $tmpPin=Pin $tmpPak
        Require ($tmpPin.bytes -eq $pakPin.bytes -and $tmpPin.sha256 -ceq $pakPin.sha256) 'Checksum PAK HD sau khi sao chep khong khop.'
        Closed
        if(Test-Path -LiteralPath $dstPak){
            $null=Plain-Existing $dstPak $false
            [IO.File]::Replace($tmpPak,$dstPak,[NullString]::Value)
        }else{
            [IO.File]::Move($tmpPak,$dstPak)
        }
        $dstPin=Pin $dstPak
        Require ($dstPin.bytes -eq $pakPin.bytes -and $dstPin.sha256 -ceq $pakPin.sha256) 'Checksum PAK HD dich khong khop.'
        & $looseScript -Action Install -GameClientDir $game.client -PackageRoot $script:PackageRoot
        if(-not (Test-Path -LiteralPath $game.data)){
            Require $false 'Thu muc quan ly wojd chua san sang. Hay cai lai goi Viet hoa chinh truoc.'
        }
        $stateObj=[ordered]@{
            format_version=1
            owner=$Owner
            variant='content-hd'
            release_id=$script:Manifest.release_id
            source_revision=$script:Manifest.source_revision
            installed_at=[DateTime]::UtcNow.ToString('o')
            pak_file=$PakName
            pak_bytes=$pakPin.bytes
            pak_sha256=$pakPin.sha256
        }
        $tmpState=Under $game.data ('.wojd-hd-state-'+[Guid]::NewGuid().ToString('N')+'.tmp')
        $stateBytes=[Text.UTF8Encoding]::new($false).GetBytes(($stateObj | ConvertTo-Json -Depth 10)+"`n")
        [IO.File]::WriteAllBytes($tmpState,$stateBytes)
        if(Test-Path -LiteralPath $statePath){
            $null=Plain-Existing $statePath $false
            [IO.File]::Replace($tmpState,$statePath,[NullString]::Value)
        }else{
            [IO.File]::Move($tmpState,$statePath)
        }
        Write-Host 'Da cai goi Noi Dung HD (zz_WOJD_CONTENT_HD_P.pak + PWRD_Logo + World Map LOD 1).'
        Write-Host 'Goi HD ton tai doc lap voi goi chinh: cap nhat VI_PATCH.zip sau nay khong can cai lai HD.'
    }elseif($Action -eq 'Verify'){
        Require (Test-Path -LiteralPath $dstPak -PathType Leaf) "Chua cai $PakName."
        $dstPin=Pin $dstPak
        Require ($dstPin.bytes -eq $pakPin.bytes -and $dstPin.sha256 -ceq $pakPin.sha256) "$PakName khong khop checksum goi HD."
        & $looseScript -Action Verify -Strict -GameClientDir $game.client -PackageRoot $script:PackageRoot
        Write-Host 'Da kiem tra goi Noi Dung HD: tat ca file hop le.'
    }else{
        Closed
        if(Test-Path -LiteralPath $dstPak -PathType Leaf){
            $null=Plain-Existing $dstPak $false
            Remove-Item -LiteralPath $dstPak -Force
            Write-Host "Da go $PakName."
        }
        & $looseScript -Action Uninstall -GameClientDir $game.client -PackageRoot $script:PackageRoot
        if(Test-Path -LiteralPath $statePath -PathType Leaf){
            $null=Plain-Existing $statePath $false
            Remove-Item -LiteralPath $statePath -Force
        }
        Write-Host 'Da go goi Noi Dung HD. Goi Viet hoa chinh (VI_PATCH/VI_LEGACY) va ban do LOD 12+6 duoc giu nguyen.'
    }
}catch{
    Write-Error $_.Exception.Message -ErrorAction Continue
    exit 1
}
