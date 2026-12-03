"""`scripts/refresh-data.ps1` is PREPARE ONLY: the promises in its header are checked here, because a script cannot be run in CI on every machine."""

import re
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent / "scripts" / "refresh-data.ps1").read_text(encoding="utf-8")
CODE = "\n".join(line for line in SCRIPT.splitlines() if not line.lstrip().startswith("#"))
# The lines that RUN something: the report text printed at the end names the commands the person runs next, so it is not searched for forbidden ones.
EXECUTED = "\n".join(line for line in CODE.splitlines() if re.search(r"Invoke-Logged|& git|& cmd|\$steps \+=|\$fetch ", line))


def test_it_never_pushes_commits_or_publishes():
    for forbidden in (r"git\s+push", r"git\s+commit", r"git\s+add", r"gh\s+pr", r"publish-to-site", r"-Apply\b", r"git\s+reset", r"git\s+clean"):
        assert not re.search(forbidden, EXECUTED), forbidden


def test_it_checks_the_new_file_before_it_touches_the_jobs_file():
    assert CODE.index("check-refresh") < CODE.index("Copy-Item $newFile $jobsFile")
    assert CODE.index("fetch-hiring") < CODE.index("check-refresh")


def test_a_failed_check_stops_before_any_change():
    guard = CODE.split("check-refresh", 1)[1].split("Copy-Item", 1)[0]
    assert "if ($guardCode -ne 0)" in guard and "exit 1" in guard


def test_it_refuses_a_dirty_or_wrong_branch_and_a_second_run():
    assert 'if ($branch -ne "main")' in CODE and "exit 2" in CODE
    assert "--untracked-files=no" in CODE
    assert "System.Threading.Mutex" in CODE


def test_it_sets_utf8_for_the_redirected_log_and_pulls_fast_forward_only():
    assert '$env:PYTHONIOENCODING = "utf-8"' in CODE
    assert "git pull --ff-only" in CODE


def test_dry_run_leaves_before_the_branch_is_made():
    assert CODE.index("if ($DryRun)") < CODE.index("git switch -c")


def test_unchecked_links_are_said_and_pass_the_allow_unchecked_flag_to_the_index():
    assert "build_careers_index.py" in CODE and "--allow-unchecked" in CODE
    assert "links stay unchecked" in CODE


def test_the_sync_script_is_checked_before_anything_is_changed():
    """Review finding: a clone without site/_private got as far as replacing data/jobs.json and then failed in the builders."""
    assert CODE.index("sync-dev-assets.ps1") < CODE.index("git pull --ff-only") < CODE.index("git switch -c")
    assert "is missing" in CODE


def test_a_blank_api_key_is_no_key():
    assert "IsNullOrWhiteSpace($env:URLSCAN_API_KEY)" in CODE


def test_the_documented_schtasks_command_quotes_the_script_path():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    for text in (readme, SCRIPT):
        line = next(l for l in text.splitlines() if "schtasks /Create" in l)
        assert '-File \\"' in line and 'refresh-data.ps1\\""' in line


def test_a_dry_run_never_checks_links():
    """Found by the first real dry run: with URLSCAN_API_KEY set, -DryRun started a three-hour link check."""
    line = next(l for l in CODE.splitlines() if "$haveKey =" in l)
    assert "-not $DryRun" in line and "-not $SkipLinks" in line
