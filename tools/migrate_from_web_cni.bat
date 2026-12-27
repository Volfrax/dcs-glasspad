@echo off
setlocal
set "SCRIPT_SELF=%~f0"
set "MIGRATE_A1=%~1"
set "MIGRATE_A2=%~2"
set "MIGRATE_A3=%~3"
set "MIGRATE_A4=%~4"
set "MIGRATE_A5=%~5"
set "MIGRATE_A6=%~6"
set "MIGRATE_A7=%~7"
set "MIGRATE_A8=%~8"
set "INTERACTIVE=0"
if "%~1"=="" set "INTERACTIVE=1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$s=[IO.File]::ReadAllText($env:SCRIPT_SELF); $m='# __PS_'+'PAYLOAD__'; $i=$s.IndexOf($m); if($i -lt 0){Write-Error 'Embedded script payload missing.'; exit 1}; Invoke-Expression $s.Substring($i+$m.Length)"
set "RC=%ERRORLEVEL%"
if "%INTERACTIVE%"=="1" (
  echo.
  pause
)
exit /b %RC%
# __PS_PAYLOAD__
<#
DCS GlassPad - One-Time Migration Cleanup Tool (from dcs-web-cni)
Zero external dependencies (uses only built-in Windows PowerShell 5.1 / .NET).

Removes legacy dcs-web-cni artifacts cleanly without touching other DCS plugins
(SRS, Tacview, WinWing, DCS-ExportScript, etc.) or custom MonitorSetup viewports:
  1. Strips legacy Export.lua hook blocks and dcs_web_cni_export.lua lines.
  2. Deletes Saved Games\...\Scripts\dcs-web-cni\ folder.
  3. Cleans Config\MonitorSetup\: deletes legacy DCS_Web_CNI.lua, deletes
     shadow-copied presets tagged [dcs-web-cni:shadow-copy], and strips only the
     delimited DCS-WEB-CNI block from custom MonitorSetup files.
  4. Unpatches Mods\aircraft\C130J\Cockpit\Scripts\CNI_MU\definitions.lua
     byte-for-byte (honoring [dcs-web-cni:no-eof-nl]).

Usage:
  Double-click migrate_from_web_cni.bat for interactive cleanup, or run:
    migrate_from_web_cni.bat --saved-games "C:\...\Saved Games\DCS" --dcs-dir "D:\DCS World\Beta" --yes
    migrate_from_web_cni.bat --dry-run
#>

$ErrorActionPreference = 'Stop'

$ExportStartMarker  = '-- >>> DCS-WEB-CNI EXPORT START >>>'
$ExportEndMarker    = '-- <<< DCS-WEB-CNI EXPORT END <<<'
$DisplayStartMarker = '-- >>> DCS-WEB-CNI DISPLAY EXPORT START >>>'
$DisplayEndMarker   = '-- <<< DCS-WEB-CNI DISPLAY EXPORT END <<<'
$DisplayShadowTag   = '-- [dcs-web-cni:shadow-copy]'
$PatchStartMarker   = '-- >>> DCS-WEB-CNI PATCH START >>>'
$PatchEndMarker     = '-- <<< DCS-WEB-CNI PATCH END <<<'
$NoEofNlTag         = '-- [dcs-web-cni:no-eof-nl]'
$RelDefsPath        = 'Mods\aircraft\C130J\Cockpit\Scripts\CNI_MU\definitions.lua'
$ByteEncoding       = [System.Text.Encoding]::GetEncoding(28591)

# Match only the block lines and their trailing newline so adjacent lines never merge.
$ExportBlockRegex = [regex]::new(
    [regex]::Escape($ExportStartMarker) +
    '.*?' +
    [regex]::Escape($ExportEndMarker) +
    '(?:\r?\n)?',
    [System.Text.RegularExpressions.RegexOptions]::Singleline
)

$DisplayBlockRegex = [regex]::new(
    [regex]::Escape($DisplayStartMarker) +
    '.*?' +
    [regex]::Escape($DisplayEndMarker) +
    '(?:\r?\n)?',
    [System.Text.RegularExpressions.RegexOptions]::Singleline
)

$PatchBlockRegex = [regex]::new(
    '(?:\r?\n)?' +
    [regex]::Escape($PatchStartMarker) +
    '(?:\r?\n' + [regex]::Escape($NoEofNlTag) + ')?.*?' +
    [regex]::Escape($PatchEndMarker) +
    '(?:\r?\n)?',
    [System.Text.RegularExpressions.RegexOptions]::Singleline
)

function Add-UniqueDir {
    param([System.Collections.Generic.List[string]]$List, [string]$Candidate)
    if ([string]::IsNullOrWhiteSpace($Candidate)) { return }
    try {
        if (-not (Test-Path -LiteralPath $Candidate -PathType Container)) { return }
        $full = [System.IO.Path]::GetFullPath($Candidate).TrimEnd('\', '/')
        foreach ($existing in $List) {
            if ($existing.Equals($full, [System.StringComparison]::OrdinalIgnoreCase)) {
                return
            }
        }
        $List.Add($full) | Out-Null
    } catch {
        # Ignore inaccessible paths during auto-discovery.
    }
}

function Find-SavedGamesDirs {
    $found = New-Object 'System.Collections.Generic.List[string]'
    $roots = New-Object 'System.Collections.Generic.List[string]'
    try {
        $sgShell = (New-Object -ComObject Shell.Application).NameSpace('shell:SavedGames')
        if ($sgShell -and $sgShell.Self -and $sgShell.Self.Path) {
            Add-UniqueDir $roots $sgShell.Self.Path
        }
    } catch { }
    Add-UniqueDir $roots (Join-Path $env:USERPROFILE 'Saved Games')

    foreach ($root in $roots) {
        foreach ($name in @('DCS', 'DCS.openbeta', 'DCS.release')) {
            Add-UniqueDir $found (Join-Path $root $name)
        }
        try {
            Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -like 'DCS.*' } |
                Sort-Object Name |
                ForEach-Object { Add-UniqueDir $found $_.FullName }
        } catch { }
    }
    return $found
}

function Find-DcsInstallDirs {
    $found = New-Object 'System.Collections.Generic.List[string]'
    foreach ($regPath in @(
        'HKCU:\Software\Eagle Dynamics\DCS World OpenBeta',
        'HKCU:\Software\Eagle Dynamics\DCS World'
    )) {
        try {
            $p = (Get-ItemProperty -Path $regPath -ErrorAction Stop).Path
            Add-UniqueDir $found $p
        } catch { }
    }
    try {
        $steam = (Get-ItemProperty -Path 'HKCU:\Software\Valve\Steam' -ErrorAction Stop).SteamPath
        if ($steam) {
            Add-UniqueDir $found (Join-Path ($steam -replace '/', '\') 'steamapps\common\DCSWorld')
        }
    } catch { }
    foreach ($drive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
        foreach ($sub in @(
            'DCS World',
            'DCS World OpenBeta',
            'DCS World\Beta',
            'Games\DCS World',
            'Program Files\Eagle Dynamics\DCS World',
            'Program Files\Eagle Dynamics\DCS World OpenBeta',
            'SteamLibrary\steamapps\common\DCSWorld'
        )) {
            Add-UniqueDir $found (Join-Path $drive.Root $sub)
        }
    }
    return $found
}

function Get-ShortSha256 {
    param([string]$Path)
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($bytes)
        return ([System.BitConverter]::ToString($hash).Replace('-', '').ToLowerInvariant()).Substring(0, 12)
    } finally {
        $sha.Dispose()
    }
}

function Strip-ExportHooks {
    param([string]$Content)
    $cleaned = $ExportBlockRegex.Replace($Content, '')
    # Split preserving exact line endings so unrelated lines stay byte-identical.
    $parts = [regex]::Split($cleaned, '(?<=\n)')
    $sb = New-Object System.Text.StringBuilder
    foreach ($part in $parts) {
        if ($part -eq '') { continue }
        if ($part.ToLowerInvariant().Contains('dcs_web_cni_export.lua')) { continue }
        [void]$sb.Append($part)
    }
    return $sb.ToString()
}

function Remove-PatchText {
    param([string]$Content)
    $m = $PatchBlockRegex.Match($Content)
    if (-not $m.Success) {
        return @{ Text = $Content; Changed = $false }
    }
    $block = $m.Value
    $hadNoEofNl = $block.Contains($NoEofNlTag)
    $prefix = $Content.Substring(0, $m.Index)
    $suffix = $Content.Substring($m.Index + $m.Length)
    if ($hadNoEofNl -and $suffix -eq '') {
        return @{ Text = $prefix; Changed = $true }
    }
    if ($suffix -eq '' -and $prefix -ne '' -and -not $prefix.EndsWith("`n")) {
        $eol = if ($Content.Contains("`r`n")) { "`r`n" } else { "`n" }
        return @{ Text = ($prefix + $eol); Changed = $true }
    }
    return @{ Text = ($prefix + $suffix); Changed = $true }
}

# Collect CLI args forwarded from the batch wrapper.
$rawArgs = @()
foreach ($k in 1..8) {
    $v = [Environment]::GetEnvironmentVariable("MIGRATE_A$k")
    if (-not [string]::IsNullOrEmpty($v)) {
        $rawArgs += $v
    }
}

$sgArgs = New-Object 'System.Collections.Generic.List[string]'
$dcsArgs = New-Object 'System.Collections.Generic.List[string]'
$dryRun = $false
$assumeYes = $false

for ($i = 0; $i -lt $rawArgs.Count; $i++) {
    $tok = $rawArgs[$i]
    switch ($tok.ToLowerInvariant()) {
        '--saved-games' {
            if ($i + 1 -ge $rawArgs.Count) { throw 'Missing path after --saved-games' }
            $i++
            Add-UniqueDir $sgArgs $rawArgs[$i]
        }
        '--dcs-dir' {
            if ($i + 1 -ge $rawArgs.Count) { throw 'Missing path after --dcs-dir' }
            $i++
            Add-UniqueDir $dcsArgs $rawArgs[$i]
        }
        '--dry-run' { $dryRun = $true }
        '--yes'     { $assumeYes = $true }
        '-y'        { $assumeYes = $true }
        default {
            throw "Unknown argument: $tok"
        }
    }
}

$sgDirs  = if ($sgArgs.Count -gt 0) { $sgArgs } else { Find-SavedGamesDirs }
$dcsDirs = if ($dcsArgs.Count -gt 0) { $dcsArgs } else { Find-DcsInstallDirs }

Write-Host '============================================================'
Write-Host '  DCS GlassPad - Legacy dcs-web-cni Cleanup Tool'
Write-Host '============================================================'

# Build a list of planned actions so users see exactly what will change.
$actions = New-Object 'System.Collections.Generic.List[object]'

foreach ($sg in $sgDirs) {
    $exportLua = Join-Path $sg 'Scripts\Export.lua'
    if (Test-Path -LiteralPath $exportLua -PathType Leaf) {
        $txt = [System.IO.File]::ReadAllText($exportLua, $ByteEncoding)
        $cleaned = Strip-ExportHooks $txt
        if ($cleaned -ne $txt) {
            $actions.Add([pscustomobject]@{
                Kind = 'StripExport'
                Path = $exportLua
                Desc = "Strip dcs-web-cni hook from Export.lua: $exportLua"
                NewText = $cleaned
            }) | Out-Null
        }
    }

    $scriptSubdir = Join-Path $sg 'Scripts\dcs-web-cni'
    if (Test-Path -LiteralPath $scriptSubdir -PathType Container) {
        $actions.Add([pscustomobject]@{
            Kind = 'DeleteDir'
            Path = $scriptSubdir
            Desc = "Delete legacy scripts folder: $scriptSubdir"
            NewText = $null
        }) | Out-Null
    }

    $monDir = Join-Path $sg 'Config\MonitorSetup'
    if (Test-Path -LiteralPath $monDir -PathType Container) {
        $legacyFile = Join-Path $monDir 'DCS_Web_CNI.lua'
        if (Test-Path -LiteralPath $legacyFile -PathType Leaf) {
            $actions.Add([pscustomobject]@{
                Kind = 'DeleteFile'
                Path = $legacyFile
                Desc = "Delete legacy MonitorSetup file: $legacyFile"
                NewText = $null
            }) | Out-Null
        }

        $luaFiles = Get-ChildItem -LiteralPath $monDir -Filter '*.lua' -File -ErrorAction SilentlyContinue
        foreach ($f in $luaFiles) {
            if ($f.Name.Equals('DCS_Web_CNI.lua', [System.StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
            $txt = [System.IO.File]::ReadAllText($f.FullName, $ByteEncoding)
            $m = $DisplayBlockRegex.Match($txt)
            if (-not $m.Success) { continue }
            if ($m.Value.Contains($DisplayShadowTag)) {
                $actions.Add([pscustomobject]@{
                    Kind = 'DeleteFile'
                    Path = $f.FullName
                    Desc = "Delete shadow-copied MonitorSetup file: $($f.FullName)"
                    NewText = $null
                }) | Out-Null
            } else {
                $cleaned = $DisplayBlockRegex.Replace($txt, '')
                $actions.Add([pscustomobject]@{
                    Kind = 'StripDisplay'
                    Path = $f.FullName
                    Desc = "Strip DCS-WEB-CNI block from custom MonitorSetup: $($f.FullName)"
                    NewText = $cleaned
                }) | Out-Null
            }
        }
    }
}

foreach ($dcs in $dcsDirs) {
    $defsPath = Join-Path $dcs $RelDefsPath
    if (Test-Path -LiteralPath $defsPath -PathType Leaf) {
        $txt = [System.IO.File]::ReadAllText($defsPath, $ByteEncoding)
        $res = Remove-PatchText $txt
        if ($res.Changed) {
            $actions.Add([pscustomobject]@{
                Kind = 'UnpatchDefs'
                Path = $defsPath
                Desc = "Remove legacy DCS-WEB-CNI patch from definitions.lua: $defsPath"
                NewText = $res.Text
            }) | Out-Null
        }
    }
}

if ($actions.Count -eq 0) {
    Write-Host ''
    Write-Host 'No legacy dcs-web-cni files, hooks, or patches were found.'
    Write-Host 'Nothing to clean up. You can launch DCS GlassPad and click Apply Mode.'
    exit 0
}

Write-Host ''
Write-Host "Found $($actions.Count) legacy item(s) to clean up:"
foreach ($act in $actions) {
    Write-Host "  - $($act.Desc)"
}

if ($dryRun) {
    Write-Host ''
    Write-Host '[Dry Run] No files were modified.'
    exit 0
}

if (-not $assumeYes) {
    Write-Host ''
    $reply = Read-Host 'Proceed with cleanup? [Y/N]'
    if ($reply -notmatch '^(?i)y(es)?$') {
        Write-Host 'Cancelled. No files were modified.'
        exit 0
    }
}

$failed = 0
Write-Host ''
foreach ($act in $actions) {
    try {
        switch ($act.Kind) {
            'DeleteDir' {
                Remove-Item -LiteralPath $act.Path -Recurse -Force
                Write-Host "[OK] Deleted folder: $($act.Path)"
            }
            'DeleteFile' {
                Remove-Item -LiteralPath $act.Path -Force
                Write-Host "[OK] Deleted file  : $($act.Path)"
            }
            'StripExport' {
                [System.IO.File]::WriteAllText($act.Path, $act.NewText, $ByteEncoding)
                Write-Host "[OK] Cleaned Export: $($act.Path)"
            }
            'StripDisplay' {
                [System.IO.File]::WriteAllText($act.Path, $act.NewText, $ByteEncoding)
                Write-Host "[OK] Cleaned MonCfg: $($act.Path)"
            }
            'UnpatchDefs' {
                $before = Get-ShortSha256 $act.Path
                [System.IO.File]::WriteAllText($act.Path, $act.NewText, $ByteEncoding)
                $after = Get-ShortSha256 $act.Path
                Write-Host "[OK] Unpatched defs: $($act.Path) (SHA $before -> $after)"
            }
        }
    } catch [System.UnauthorizedAccessException] {
        $failed++
        Write-Host "[ERR] Access denied: $($act.Path)" -ForegroundColor Red
        Write-Host '      Right-click migrate_from_web_cni.bat and choose "Run as administrator".' -ForegroundColor Yellow
    } catch {
        $failed++
        Write-Host "[ERR] Failed on $($act.Path): $($_.Exception.Message)" -ForegroundColor Red
    }
}

Write-Host ''
if ($failed -gt 0) {
    Write-Host "Completed with $failed error(s). See messages above." -ForegroundColor Yellow
    exit 1
}

Write-Host 'Cleanup complete!'
Write-Host 'Next step: Launch DCS GlassPad and click "Apply Mode" to install the new files.'
exit 0
