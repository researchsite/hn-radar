# Scheduled data refresh: fetch the newest "Who is hiring?" thread, check the new file, and (only when the check passes) build every site data file on a data branch.
# PREPARE ONLY: it never pushes, never commits and never publishes. The live site changes only when YOU commit the branch, open the PR and run
# `site\_private\publish-to-site.ps1 -Apply` (steps 3 to 6 of the monthly refresh runbook). A refresh that fails a check leaves data\jobs.json untouched.
# Windows PowerShell 5.1.   Try it first:  powershell -File scripts\refresh-data.ps1 -DryRun
#
# Schedule it (weekly, Monday 09:00; use /SC DAILY and no /D for every day). Use a DEDICATED clone as -Repo so your own work never blocks it:
#   schtasks /Create /TN HNRadarRefresh /SC WEEKLY /D MON /ST 09:00 /TR "powershell -NoProfile -ExecutionPolicy Bypass -File \"C:\path to\clone\scripts\refresh-data.ps1\""   (the inner quotes keep a path with spaces in one piece)
# Exit codes: 0 = done or nothing new, 1 = a check or a step failed (read the log), 2 = refused to start (not on main, tracked files changed, site\_private missing, another run active).
param(
    [switch]$DryRun,                      # fetch and check only: no branch, no change to data\jobs.json, no build
    [switch]$SkipLinks,                   # do not check links with urlscan.io even when URLSCAN_API_KEY is set
    [string]$Repo = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"   # a redirected console is cp1252 on Windows (issue 140): the log keeps the post text

Set-Location $Repo
$logs = Join-Path $Repo "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$log = Join-Path $logs "refresh-$stamp.log"
$report = Join-Path $logs "refresh-report-$stamp.txt"
$newFile = Join-Path $Repo "data\cache\refresh-new.json"
$jobsFile = Join-Path $Repo "data\jobs.json"

function Write-Log {
    param([string]$Message)
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $Message"
    Write-Host $line
    [IO.File]::AppendAllText($log, $line + "`r`n", (New-Object Text.UTF8Encoding($false)))
}

# Run a command line through cmd.exe so stdout and stderr both go to the log (PowerShell 5.1 turns native stderr into errors); returns the exit code.
function Invoke-Logged {
    param([string]$CommandLine)
    Write-Log "> $CommandLine"
    & cmd.exe /c "$CommandLine >> `"$log`" 2>&1"
    return $LASTEXITCODE
}

# Single-instance guard: a named OS mutex that Windows releases when the process ends.
$mutex = New-Object System.Threading.Mutex($false, "Global\HNRadarRefresh")
if (-not $mutex.WaitOne(0)) { Write-Log "Another refresh is running: stopping."; exit 2 }

try {
    # ---- 0. Is it safe to start? ----
    $branch = (& git rev-parse --abbrev-ref HEAD).Trim()
    if ($branch -ne "main") { Write-Log "Refusing to start: the checkout is on '$branch', not main. Use a dedicated clone as -Repo."; exit 2 }
    $dirty = & git status --porcelain --untracked-files=no
    if ($dirty) { Write-Log "Refusing to start: tracked files have changes:`r`n$($dirty -join "`r`n")"; exit 2 }
    # The site builders read site\hn-jobs\data\jobs.json, which only the sync script (git-ignored, kept in site\_private) creates: without it a run would replace data\jobs.json and then fail.
    $sync = Join-Path $Repo "site\_private\sync-dev-assets.ps1"
    if (-not (Test-Path $sync)) { Write-Log "Refusing to start: $sync is missing. Copy the site\_private folder from your main checkout into this clone first (it is git-ignored)."; exit 2 }
    if ((Invoke-Logged "git pull --ff-only") -ne 0) { Write-Log "git pull --ff-only failed: stopping."; exit 1 }

    # ---- 1. Fetch the newest thread into a scratch file (the thin-thread rule keeps last month's jobs: fetch-hiring --keep-previous-below) ----
    New-Item -ItemType Directory -Force (Split-Path $newFile) | Out-Null
    $fetch = "uv run hnradar fetch-hiring --out `"$newFile`""
    $haveKey = (-not [string]::IsNullOrWhiteSpace($env:URLSCAN_API_KEY)) -and -not $SkipLinks -and -not $DryRun   # the link checker strips the key too: a blank one is no key; a dry run never spends the urlscan quota (a first run on a month takes hours)
    if ($haveKey) { $fetch += " --check-links --allow-unchecked" }
    else { Write-Log "No link checks this run (no URLSCAN_API_KEY, -SkipLinks or -DryRun): the links stay unchecked." }
    if ((Invoke-Logged $fetch) -ne 0) { Write-Log "fetch-hiring failed: data\jobs.json was not touched."; exit 1 }

    # ---- 2. Check the new file against the current one ----
    $guardOut = Join-Path $logs "refresh-guard-$stamp.txt"
    & cmd.exe /c "uv run hnradar check-refresh `"$newFile`" --current `"$jobsFile`" > `"$guardOut`" 2>&1"   # captured on its own: a second redirect on the same line would replace the log's
    $guardCode = $LASTEXITCODE
    $guardText = if (Test-Path $guardOut) { Get-Content $guardOut -Raw } else { "" }
    Write-Log "check-refresh said:`r`n$guardText"
    if ($guardCode -ne 0) { Write-Log "The new file failed the check: data\jobs.json was not touched."; exit 1 }

    if ((Get-FileHash $newFile).Hash -eq (Get-FileHash $jobsFile).Hash) { Write-Log "Nothing new: the fetched file is identical to data\jobs.json."; exit 0 }
    if ($DryRun) { Write-Log "Dry run: the file passed the check and differs from data\jobs.json. Nothing was changed."; exit 0 }

    # ---- 3. A data branch with the new file, then every data file the site reads ----
    $name = "data/refresh-$(Get-Date -Format 'yyyy-MM-dd')"
    if (& git branch --list $name) { $name = "$name-$(Get-Date -Format 'HHmm')" }
    if ((Invoke-Logged "git switch -c $name") -ne 0) { Write-Log "Could not create the branch $name."; exit 1 }
    Copy-Item $newFile $jobsFile -Force
    Write-Log "data\jobs.json replaced on branch $name (not committed)."

    $steps = @("powershell -NoProfile -File `"$sync`"")
    $steps += "uv run python site/tools/build_showhn_data.py"
    $ollama = $false
    try { $null = Invoke-WebRequest -Uri "http://localhost:11434/" -UseBasicParsing -TimeoutSec 3; $ollama = $true } catch { }
    if ($ollama) { $steps += "uv run python site/tools/build_pulse_data.py" } else { Write-Log "NOTE: Ollama is not running: the pulse summaries were skipped (run build_pulse_data.py later)." }
    $steps += "uv run python site/tools/build_signals_data.py"
    $steps += "uv run python site/tools/build_careers_index.py" + $(if ($haveKey) { "" } else { " --allow-unchecked" })
    foreach ($step in $steps) {
        if ((Invoke-Logged $step) -ne 0) { Write-Log "STEP FAILED: $step (see the log). The branch $name holds the new jobs file; nothing was committed or published."; exit 1 }
    }

    # ---- 4. The report: what changed, what to do next (by hand) ----
    $lines = @(
        "HN Radar refresh $stamp",
        "Branch: $name (data\jobs.json changed, NOT committed, NOT pushed, NOT published)",
        "",
        "check-refresh:",
        $guardText,
        "Notes from this run: " + $(if ($ollama) { "pulse built" } else { "pulse skipped (no Ollama)" }) + "; " + $(if ($haveKey) { "links checked" } else { "links unchecked" }),
        "",
        "Next, by hand (runbook steps 2 to 6): read the new records (_private\guides\check_new_thread.py), then",
        "  git add data/jobs.json; git commit -m `"data: refresh jobs.json`"; git push -u origin $name",
        "  gh pr create ...  (wait for the review, merge), then publish-to-site.ps1 (dry run, then -Apply) in the site repo and live_check.cjs.",
        "To throw this run away:  git restore data/jobs.json; git switch main; git branch -D $name"
    )
    [IO.File]::WriteAllLines($report, $lines, (New-Object Text.UTF8Encoding($false)))
    Write-Log "Done. Report: $report"
    exit 0
}
catch {
    Write-Log "FAILED: $($_.Exception.Message)"
    exit 1
}
finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
