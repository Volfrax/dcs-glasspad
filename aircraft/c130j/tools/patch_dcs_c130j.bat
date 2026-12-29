@echo off
setlocal
set "SCRIPT_SELF=%~f0"
set "DCS_PATCH_A1=%~1"
set "DCS_PATCH_A2=%~2"
set "DCS_PATCH_A3=%~3"
set "DCS_PATCH_A4=%~4"
set "DCS_PATCH_A5=%~5"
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
DCS GlassPad (C-130J) - Optional CNI_MU/definitions.lua Patch/Unpatch Tool
Zero external dependencies (uses only built-in Windows PowerShell 5.1 / .NET).

What the patch does:
  Encodes each CNI-MU text element's style flags (invert, large, toggle_on)
  and 0-based per-page creation index (seq) into the first 12 hex digits of
  its existing GUID while keeping the final 80 random bits and strict
  {8-4-4-4-12} UUID format intact:
      {C130CA5E-<F><IDX3>-<4hex>-<4hex>-<12hex>}

  - External GUID-based tools continue to see valid, unique GUIDs, identical
    element order, untouched cni_title/cni_scratchpad names, and unchanged text.
  - No backup files are created inside DCS (extra files in Cockpit/Scripts
    can themselves trigger Integrity Check flags).
  - Unpatching removes only the delimited patch block and restores the exact
    original file byte-for-byte.

Usage:
  Double-click patch_dcs_c130j.bat for an interactive prompt, or run:
    patch_dcs_c130j.bat status
    patch_dcs_c130j.bat patch
    patch_dcs_c130j.bat unpatch
    patch_dcs_c130j.bat patch --dcs-dir "D:\DCS World\Beta"
    patch_dcs_c130j.bat patch --target "C:\path\to\definitions.lua"
#>

$ErrorActionPreference = 'Stop'

$PatchStartMarker = '-- >>> DCS-GLASSPAD MODULE:c130j PATCH START >>>'
$PatchEndMarker   = '-- <<< DCS-GLASSPAD MODULE:c130j PATCH END <<<'
$NoEofNlTag       = '-- [dcs-glasspad:c130j:no-eof-nl]'
$RelDefsPath      = 'Mods\aircraft\C130J\Cockpit\Scripts\CNI_MU\definitions.lua'
$ByteEncoding     = [System.Text.Encoding]::GetEncoding(28591)

# Pure Lua 5.1 patch appended at EOF of CNI_MU/definitions.lua.
# Globals are guarded with `or` so repeated dofile() calls reset only the
# per-page sequence counter and never double-wrap CreateElement() or Add().
$LuaPatchBlock = @'
-- >>> DCS-GLASSPAD MODULE:c130j PATCH START >>>
---Encodes CNI-MU ceStringPoly font/invert/toggle metadata into standard GUIDs.
---Leaves cni_title, cni_scratchpad, element order, and random 80-bit tails intact.

__dcs_glasspad_seq = 0
__dcs_glasspad_str_els = __dcs_glasspad_str_els or setmetatable({}, { __mode = "k" })
__dcs_glasspad_orig_CreateElement = __dcs_glasspad_orig_CreateElement or CreateElement
__dcs_glasspad_orig_Add = __dcs_glasspad_orig_Add or Add

local __dcs_glasspad_guid_pat =
    "^%{?[0-9a-fA-F]+%-[0-9a-fA-F]+%-([0-9a-fA-F]+%-[0-9a-fA-F]+%-[0-9a-fA-F]+)%}?$"

---Check whether a ceStringPoly element represents an active toggle variant.
---@param el any DCS ceStringPoly element object
---@param is_large boolean True when the element uses LARGE_FONT_CNI
---@return boolean
local function __dcs_glasspad_is_toggle_on(el, is_large)
    local ctrls = el.controllers
    if type(ctrls) == "table" then
        for i = 1, #ctrls do
            local entry = ctrls[i]
            if type(entry) == "table" and type(entry[1]) == "string" then
                if entry[1]:sub(-3) == "_on" then
                    return true
                end
            end
        end
    end
    -- add_cni_toggle() parents left_on/right_on (large) and left_off/right_off (small).
    return el.parent_element ~= nil and is_large
end

---Wrap DCS CreateElement() to track ceStringPoly objects without mutating userdata.
---@param kind string Element class name (e.g. "ceStringPoly", "ceSimple")
---@return any
function CreateElement(kind)
    local obj = __dcs_glasspad_orig_CreateElement(kind)
    if kind == "ceStringPoly" and obj ~= nil then
        __dcs_glasspad_str_els[obj] = true
    end
    return obj
end

---Stamp {C130CA5E-<F><IDX3>-<tail>} onto each ceStringPoly before Add().
---@param el any DCS indicator element object
local function __dcs_glasspad_stamp_element(el)
    local seq = __dcs_glasspad_seq
    __dcs_glasspad_seq = seq + 1

    local name = el.name
    if type(name) ~= "string" or name == "cni_title" or name == "cni_scratchpad" then
        return
    end

    local tail = name:match(__dcs_glasspad_guid_pat)
    if not tail then
        return
    end

    local sd = el.stringdefs
    local is_large = (sd == LARGE_FONT_CNI)
        or (type(sd) == "table" and type(sd[1]) == "number" and sd[1] > 0.0052)
    local is_invert = (el.material == "cni_font_green_invert")
    local is_on = __dcs_glasspad_is_toggle_on(el, is_large)

    local flags = 0
    if is_invert then flags = flags + 1 end
    if is_large then flags = flags + 2 end
    if is_on then flags = flags + 4 end

    el.name = string.format("{C130CA5E-%X%03X-%s}", flags, seq % 4096, tail)
end

---Wrap DCS Add() safely so unexpected element fields never break cockpit rendering.
---@param el any DCS indicator element object
function Add(el)
    if el ~= nil and __dcs_glasspad_str_els[el] then
        pcall(__dcs_glasspad_stamp_element, el)
    end
    return __dcs_glasspad_orig_Add(el)
end
-- <<< DCS-GLASSPAD MODULE:c130j PATCH END <<<
'@

# Matches the appended patch block plus the single newline separator before it.
$PatchBlockRegex = [regex]::new(
    '(?:\r?\n)?' +
    [regex]::Escape($PatchStartMarker) +
    '(?:\r?\n' + [regex]::Escape($NoEofNlTag) + ')?.*?' +
    [regex]::Escape($PatchEndMarker) +
    '(?:\r?\n)?',
    [System.Text.RegularExpressions.RegexOptions]::Singleline
)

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

function Read-ExactText {
    param([string]$Path)
    return $ByteEncoding.GetString([System.IO.File]::ReadAllBytes($Path))
}

function Write-ExactText {
    param([string]$Path, [string]$Text)
    [System.IO.File]::WriteAllBytes($Path, $ByteEncoding.GetBytes($Text))
}

function Test-IsPatched {
    param([string]$Content)
    return ($Content.Contains($PatchStartMarker) -and $Content.Contains($PatchEndMarker))
}

function Remove-PatchText {
    param([string]$Content)
    $match = $PatchBlockRegex.Match($Content)
    if (-not $match.Success) {
        return @{ Text = $Content; Changed = $false }
    }
    $block = $match.Value
    $hadNoEofNl = $block.Contains($NoEofNlTag)
    $prefix = $Content.Substring(0, $match.Index)
    $suffix = $Content.Substring($match.Index + $match.Length)

    if ($hadNoEofNl -and $suffix.Length -eq 0) {
        return @{ Text = $prefix; Changed = $true }
    }
    if ($suffix.Length -eq 0 -and $prefix.Length -gt 0 -and -not $prefix.EndsWith("`n")) {
        $eol = if ($Content.Contains("`r`n")) { "`r`n" } else { "`n" }
        return @{ Text = ($prefix + $eol); Changed = $true }
    }
    return @{ Text = ($prefix + $suffix); Changed = $true }
}

function Add-PatchText {
    param([string]$Content)
    if (-not $Content.Contains('function add_cni_el') -or -not $Content.Contains('function add_cni_toggle')) {
        throw 'Target file does not look like DCS C-130J CNI_MU/definitions.lua (missing add_cni_el / add_cni_toggle).'
    }

    $stripped = Remove-PatchText $Content
    $baseText = $stripped.Text
    $eol = if ($baseText.Contains("`r`n")) { "`r`n" } else { "`n" }
    $noEofNl = -not $baseText.EndsWith("`n")

    $normLines = ($LuaPatchBlock -replace "`r`n", "`n").TrimEnd("`n").Split("`n")
    $lineList = New-Object 'System.Collections.Generic.List[string]'
    foreach ($ln in $normLines) { $lineList.Add($ln) }
    if ($noEofNl) {
        $lineList.Insert(1, $NoEofNlTag)
    }

    $patchBody = [string]::Join($eol, $lineList)
    $sep = if ($noEofNl) { $eol } else { '' }
    $newText = $baseText + $sep + $patchBody
    return @{ Text = $newText; Changed = ($newText -ne $Content) }
}

function Get-CandidateDcsDirs {
    $dirs = New-Object 'System.Collections.Generic.List[string]'
    $addDir = {
        param([string]$d)
        if (-not [string]::IsNullOrWhiteSpace($d)) {
            $clean = $d.Trim().Trim('"')
            if ($clean -and -not $dirs.Contains($clean)) { $dirs.Add($clean) }
        }
    }

    # Check Windows Registry for Eagle Dynamics standalone installs.
    foreach ($regPath in @(
        'HKCU:\Software\Eagle Dynamics\DCS World OpenBeta',
        'HKCU:\Software\Eagle Dynamics\DCS World'
    )) {
        try {
            $val = (Get-ItemProperty -Path $regPath -Name 'Path' -ErrorAction Stop).Path
            & $addDir $val
        } catch { }
    }

    # Check Steam install path if present.
    try {
        $steamPath = (Get-ItemProperty -Path 'HKCU:\Software\Valve\Steam' -Name 'SteamPath' -ErrorAction Stop).SteamPath
        if ($steamPath) {
            $steamDcs = Join-Path ($steamPath -replace '/', '\') 'steamapps\common\DCSWorld'
            & $addDir $steamDcs
        }
    } catch { }

    # Common standalone and Steam locations across C:, D:, E:.
    foreach ($p in @(
        'D:\DCS World\Beta',
        'D:\DCS World',
        'C:\Program Files\Eagle Dynamics\DCS World OpenBeta',
        'C:\Program Files\Eagle Dynamics\DCS World',
        'E:\DCS World\Beta',
        'E:\DCS World',
        'C:\Program Files (x86)\Steam\steamapps\common\DCSWorld',
        'D:\SteamLibrary\steamapps\common\DCSWorld',
        'E:\SteamLibrary\steamapps\common\DCSWorld'
    )) {
        & $addDir $p
    }
    return $dirs
}

function Resolve-DefinitionsLua {
    param([string]$DcsDir, [string]$Target, [bool]$IsInteractive)

    if (-not [string]::IsNullOrWhiteSpace($Target)) {
        $p = $Target.Trim().Trim('"')
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
            throw "Target file not found: $p"
        }
        return (Resolve-Path -LiteralPath $p).Path
    }

    if (-not [string]::IsNullOrWhiteSpace($DcsDir)) {
        $d = $DcsDir.Trim().Trim('"')
        $cand = Join-Path $d $RelDefsPath
        if (-not (Test-Path -LiteralPath $cand -PathType Leaf)) {
            throw "C-130J definitions.lua not found at: $cand"
        }
        return (Resolve-Path -LiteralPath $cand).Path
    }

    $candidates = Get-CandidateDcsDirs
    foreach ($base in $candidates) {
        $cand = Join-Path $base $RelDefsPath
        if (Test-Path -LiteralPath $cand -PathType Leaf) {
            return (Resolve-Path -LiteralPath $cand).Path
        }
    }

    if ($IsInteractive) {
        Write-Host 'Could not auto-detect your DCS C-130J installation.' -ForegroundColor Yellow
        $manual = Read-Host 'Paste (or drag & drop) your DCS folder or definitions.lua path'
        if (-not [string]::IsNullOrWhiteSpace($manual)) {
            $clean = $manual.Trim().Trim('"')
            if (Test-Path -LiteralPath $clean -PathType Leaf) {
                return (Resolve-Path -LiteralPath $clean).Path
            }
            $cand = Join-Path $clean $RelDefsPath
            if (Test-Path -LiteralPath $cand -PathType Leaf) {
                return (Resolve-Path -LiteralPath $cand).Path
            }
            throw "Could not find definitions.lua at: $clean"
        }
    }

    throw 'Could not auto-detect DCS C-130J definitions.lua. Pass --dcs-dir "<DCS root>" or --target "<path>\definitions.lua".'
}

function Show-Usage {
    Write-Host 'Usage:'
    Write-Host '  patch_dcs_c130j.bat [status | patch | unpatch] [--dcs-dir "<DCS root>"] [--target "<path>"]'
    Write-Host '  (Or simply double-click patch_dcs_c130j.bat for interactive mode.)'
}

function Show-Status {
    param([string]$Path)
    $text = Read-ExactText $Path
    $state = if (Test-IsPatched $text) { 'PATCHED' } else { 'VANILLA' }
    Write-Host "File:   $Path"
    Write-Host "Status: $state"
    Write-Host "SHA256: $(Get-ShortSha256 $Path)"
}

function Invoke-Patch {
    param([string]$Path)
    $text = Read-ExactText $Path
    $res = Add-PatchText $text
    if (-not $res.Changed) {
        Write-Host "Already up to date (PATCHED): $Path"
        return
    }
    Write-ExactText $Path $res.Text
    Write-Host "Patched successfully: $Path" -ForegroundColor Green
    Write-Host "New SHA256: $(Get-ShortSha256 $Path)"
    Write-Host 'Restart DCS (or reload the mission) if DCS is currently running.'
}

function Invoke-Unpatch {
    param([string]$Path)
    $text = Read-ExactText $Path
    $res = Remove-PatchText $text
    if (-not $res.Changed) {
        Write-Host "Already clean (VANILLA): $Path"
        return
    }
    Write-ExactText $Path $res.Text
    Write-Host "Unpatched successfully (restored VANILLA): $Path" -ForegroundColor Green
    Write-Host "Restored SHA256: $(Get-ShortSha256 $Path)"
}

# Parse arguments handed down from the batch wrapper (preserves spaces safely).
$rawArgs = @($env:DCS_PATCH_A1, $env:DCS_PATCH_A2, $env:DCS_PATCH_A3, $env:DCS_PATCH_A4, $env:DCS_PATCH_A5) |
    Where-Object { $_ -ne $null -and $_ -ne '' }

$action = $null
$dcsDir = $null
$target = $null
$i = 0
while ($i -lt $rawArgs.Count) {
    $tok = $rawArgs[$i]
    switch ($tok.ToLowerInvariant()) {
        '-h'       { Show-Usage; exit 0 }
        '--help'   { Show-Usage; exit 0 }
        '/?'       { Show-Usage; exit 0 }
        'status'   { $action = 'status' }
        'patch'    { $action = 'patch' }
        'unpatch'  { $action = 'unpatch' }
        '--dcs-dir' {
            if ($i + 1 -ge $rawArgs.Count) { Write-Host 'ERROR: Missing value for --dcs-dir' -ForegroundColor Red; exit 1 }
            $dcsDir = $rawArgs[$i + 1]; $i++
        }
        '--target' {
            if ($i + 1 -ge $rawArgs.Count) { Write-Host 'ERROR: Missing value for --target' -ForegroundColor Red; exit 1 }
            $target = $rawArgs[$i + 1]; $i++
        }
        default {
            Write-Host "ERROR: Unknown argument: $tok" -ForegroundColor Red
            Show-Usage
            exit 1
        }
    }
    $i++
}

$isInteractive = ($env:INTERACTIVE -eq '1')

try {
    $defsPath = Resolve-DefinitionsLua -DcsDir $dcsDir -Target $target -IsInteractive $isInteractive

    if ($null -eq $action) {
        Write-Host '=== DCS GlassPad (C-130J) Patch Tool ===' -ForegroundColor Cyan
        Show-Status $defsPath
        Write-Host ''
        $choice = (Read-Host '[P]atch / [U]npatch / [Q]uit').Trim().ToLowerInvariant()
        if ($choice -eq 'p' -or $choice -eq 'patch') {
            $action = 'patch'
        } elseif ($choice -eq 'u' -or $choice -eq 'unpatch') {
            $action = 'unpatch'
        } else {
            exit 0
        }
    }

    switch ($action) {
        'status'  { Show-Status $defsPath }
        'patch'   { Invoke-Patch $defsPath }
        'unpatch' { Invoke-Unpatch $defsPath }
    }
    exit 0
} catch [System.UnauthorizedAccessException] {
    Write-Host ''
    Write-Host "ERROR: Access denied writing to the DCS folder." -ForegroundColor Red
    Write-Host 'Right-click patch_dcs_c130j.bat and choose "Run as administrator", then try again.' -ForegroundColor Yellow
    exit 1
} catch {
    Write-Host ''
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
