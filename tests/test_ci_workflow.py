"""The CI workflow must run the checks AGENTS.md names, with the least permissions (ticket 70)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def run_commands():
    return [m.strip() for m in re.findall(r"^\s+run: (.+)$", WORKFLOW, flags=re.MULTILINE)]


def test_it_runs_on_every_pull_request_and_on_main():
    assert re.search(r"^on:\n  pull_request:\n  push:\n    branches: \[main\]", WORKFLOW, flags=re.MULTILINE)


def test_the_token_can_only_read():
    assert re.search(r"^permissions:\n  contents: read\n", WORKFLOW, flags=re.MULTILINE)
    assert "write" not in re.sub(r"#.*", "", WORKFLOW).lower()  # no job asks for write access


def test_it_installs_from_the_lock_file_and_fails_when_the_lock_is_out_of_date():
    assert "uv sync --locked" in run_commands()


def test_it_runs_the_commands_agents_md_names_for_verification():
    """AGENTS.md "Verify": the pytest and node commands, character for character (the fetch-hiring smoke check needs the network)."""
    verify = AGENTS.split("## Verify", 1)[1].split("\n## ", 1)[0]
    # the node command names every test file (no glob: PowerShell and Node 20 do not expand one), so it is built from the folder
    node = "node --test " + " ".join(f"site/tests/{f.name}" for f in sorted((ROOT / "site" / "tests").glob("*.test.js")))
    for command in ("uv run pytest -q", node):
        assert command in verify, f"AGENTS.md no longer names: {command}"
        assert command in run_commands(), f"the workflow does not run: {command}"


def test_the_python_version_matches_the_project():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.13"' in project
    assert 'python-version: "3.13"' in WORKFLOW


def test_every_node_test_file_is_in_the_workflow_command():
    """A new site/tests/*.test.js must be added to the command (Node 20 does not expand a glob), so CI cannot skip it."""
    arguments = node_test_arguments(next(c for c in run_commands() if c.startswith("node --test")))
    for test_file in sorted((ROOT / "site" / "tests").glob("*.test.js")):
        assert f"site/tests/{test_file.name}" in arguments, f"{test_file.name} is not run by the workflow"


def node_test_arguments(command):
    """Whole arguments, not substrings: site/tests/fit.test.js is a suffix of site/tests/hn-fit.test.js (Qodo, PR 71)."""
    return command.split()[2:]


def test_a_file_whose_path_is_a_suffix_of_a_listed_one_does_not_count_as_run():
    arguments = node_test_arguments("node --test site/tests/hn-fit.test.js site/tests/hn-github.test.js")
    assert "site/tests/hn-fit.test.js" in arguments
    assert "site/tests/fit.test.js" not in arguments  # a substring check would accept this
    assert "site/tests/github.test.js" not in arguments
    assert node_test_arguments("node --test") == []  # no file named at all
