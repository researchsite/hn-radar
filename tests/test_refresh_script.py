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
