param(
    [string]$WowRoot = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$AddonSrc = Join-Path $ScriptDir "GeminiPetBridge"

if (-not (Test-Path (Join-Path $AddonSrc "GeminiPetBridge.toc"))) {
    Write-Host "[ERROR] Cannot find GeminiPetBridge source folder at: $AddonSrc" -ForegroundColor Red
    exit 1
}

function Find-WowRoots {
    $found = New-Object System.Collections.Generic.List[string]

    # 1. Windows Registry (Battle.net installer path)
    $regPaths = @(
        "HKLM:\SOFTWARE\WOW6432Node\Blizzard Entertainment\World of Warcraft",
        "HKLM:\SOFTWARE\Blizzard Entertainment\World of Warcraft",
        "HKCU:\SOFTWARE\Blizzard Entertainment\World of Warcraft"
    )
    foreach ($rp in $regPaths) {
        try {
            if (Test-Path $rp) {
                $val = (Get-ItemProperty -Path $rp -ErrorAction SilentlyContinue).InstallPath
                if ($val) {
                    $clean = $val.Trim().TrimEnd('\')
                    # InstallPath often points to "...\World of Warcraft\_retail_" -> step up if flavor folder
                    if ((Split-Path -Leaf $clean) -match '^_.*_$') {
                        $clean = Split-Path -Parent $clean
                    }
                    if ((Test-Path $clean) -and (-not $found.Contains($clean))) {
                        $found.Add($clean)
                    }
                }
            }
        } catch {
            # ignore registry read errors
        }
    }

    # 2. Common install directories across local drives
    $drives = @("C:", "D:", "E:", "F:", "G:")
    $relPaths = @(
        "Program Files (x86)\World of Warcraft",
        "Program Files\World of Warcraft",
        "World of Warcraft",
        "Games\World of Warcraft",
        "Battle.net\World of Warcraft",
        "Blizzard\World of Warcraft"
    )
    foreach ($d in $drives) {
        if (-not (Test-Path "$d\")) { continue }
        foreach ($rel in $relPaths) {
            $cand = Join-Path "$d\" $rel
            if ((Test-Path $cand) -and (-not $found.Contains($cand))) {
                $found.Add($cand)
            }
        }
    }
    return $found
}

$FlavorNames = @("_classic_era_", "_forever_", "_classic_", "_anniversary_", "_retail_", "_ptr_", "_xptr_")

$RootsToScan = New-Object System.Collections.Generic.List[string]
if ($WowRoot.Trim()) {
    $cleanArg = $WowRoot.Trim().Trim('"').TrimEnd('\')
    if (-not (Test-Path $cleanArg)) {
        Write-Host "[ERROR] Specified path does not exist: $cleanArg" -ForegroundColor Red
        exit 1
    }
    $RootsToScan.Add($cleanArg)
} else {
    $autoRoots = Find-WowRoots
    foreach ($r in $autoRoots) { $RootsToScan.Add($r) }
}

if ($RootsToScan.Count -eq 0) {
    Write-Host "Could not auto-detect your World of Warcraft folder." -ForegroundColor Yellow
    $manual = Read-Host "Please paste your World of Warcraft root folder (e.g. D:\World of Warcraft)"
    $manual = ($manual + "").Trim().Trim('"').TrimEnd('\')
    if (-not $manual -or -not (Test-Path $manual)) {
        Write-Host "[ERROR] Invalid folder path. Aborted." -ForegroundColor Red
        exit 1
    }
    $RootsToScan.Add($manual)
}

$InstalledTargets = New-Object System.Collections.Generic.List[string]

foreach ($root in $RootsToScan) {
    # Support user passing either the WoW root OR a direct flavor folder like "...\_classic_era_"
    $leaf = Split-Path -Leaf $root
    if ($FlavorNames -contains $leaf) {
        $flavorDirs = @($root)
    } else {
        $flavorDirs = @()
        foreach ($fl in $FlavorNames) {
            $p = Join-Path $root $fl
            if (Test-Path $p) {
                $flavorDirs += $p
            }
        }
        # Also detect any other "_*_" flavor folder that contains Wow.exe / WowClassic.exe or Interface/
        Get-ChildItem -Path $root -Directory -ErrorAction SilentlyContinue | Where-Object {
            $_.Name -match '^_.+_$' -and ($flavorDirs -notcontains $_.FullName)
        } | ForEach-Object {
            if ((Test-Path (Join-Path $_.FullName "Interface")) -or (Test-Path (Join-Path $_.FullName "Wow.exe")) -or (Test-Path (Join-Path $_.FullName "WowClassic.exe"))) {
                $flavorDirs += $_.FullName
            }
        }
    }

function Detect-ClientInterfaceVersion([string]$FlavorDir) {
    $addonsDir = Join-Path $FlavorDir "Interface\AddOns"
    if (-not (Test-Path $addonsDir)) { return "" }
    $counts = @{}
    $tocFiles = Get-ChildItem -Path $addonsDir -Filter "*.toc" -Recurse -Depth 2 -ErrorAction SilentlyContinue | Where-Object {
        $_.Directory.Name -ne "GeminiPetBridge" -and $_.Directory.Name -notlike "Blizzard_*"
    } | Select-Object -First 40
    foreach ($tf in $tocFiles) {
        try {
            $lines = Get-Content -Path $tf.FullName -TotalCount 12 -ErrorAction SilentlyContinue
            foreach ($line in $lines) {
                if ($line -match '^\s*##\s*Interface\s*:\s*(.+)$') {
                    $raw = $Matches[1].Trim()
                    foreach ($part in ($raw -split ',')) {
                        $num = $part.Trim()
                        if ($num -match '^\d{5,6}$') {
                            if (-not $counts.ContainsKey($num)) { $counts[$num] = 0 }
                            $counts[$num] = $counts[$num] + 1
                        }
                    }
                    break
                }
            }
        } catch {
            # ignore unreadable toc
        }
    }
    if ($counts.Count -eq 0) { return "" }
    $best = $counts.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 1
    return [string]$best.Key
}

    foreach ($fdir in $flavorDirs) {
        $destDir = Join-Path $fdir "Interface\AddOns\GeminiPetBridge"
        New-Item -ItemType Directory -Force -Path $destDir | Out-Null

        # Auto-match the exact ## Interface version from existing working addons in this client
        $flavorLeaf = Split-Path -Leaf $fdir
        $detectedIface = Detect-ClientInterfaceVersion $fdir
        if ($flavorLeaf -eq "_forever_" -and -not $detectedIface) {
            $detectedIface = "16001"
        } elseif ($flavorLeaf -eq "_forever_" -and $detectedIface -ne "16001") {
            # Forever client build interface is 16001; ensure it is always primary
            $detectedIface = "16001"
        }
        $tocText = Get-Content -Path (Join-Path $AddonSrc "GeminiPetBridge.toc") -Raw -Encoding UTF8
        if ($detectedIface) {
            $tocText = [regex]::Replace($tocText, '(?m)^\s*##\s*Interface\s*:.*$', "## Interface: $detectedIface")
        }
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText((Join-Path $destDir "GeminiPetBridge.toc"), $tocText, $utf8NoBom)
        Copy-Item -Force -Path (Join-Path $AddonSrc "GeminiPetBridge.lua") -Destination (Join-Path $destDir "GeminiPetBridge.lua")
        $InstalledTargets.Add($destDir)
        $ifaceNote = if ($detectedIface) { " (Interface: $detectedIface)" } else { "" }
        Write-Host "[OK] Installed GeminiPetBridge -> $destDir$ifaceNote" -ForegroundColor Green
    }
}

if ($InstalledTargets.Count -eq 0) {
    Write-Host "[WARN] No WoW flavor folders (_classic_era_, _forever_, _retail_, etc.) found under: $($RootsToScan -join ', ')" -ForegroundColor Yellow
    Write-Host "Tip: Run with explicit path, e.g.:  .\install-wow-addon.ps1 -WowRoot 'D:\World of Warcraft'" -ForegroundColor Cyan
    exit 1
}

Write-Host ""
Write-Host "Done! Installed to $($InstalledTargets.Count) WoW client(s)." -ForegroundColor Cyan
Write-Host "Next step: Restart WoW (or /reload), enable 'GeminiPetBridge' in AddOns, and type /gpb in chat to verify." -ForegroundColor Gray
