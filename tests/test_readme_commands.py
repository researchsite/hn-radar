"""The README Commands table must have one row for every command `hnradar --help` lists (ticket 94)."""

import re
from pathlib import Path

import typer
from typer.main import get_command

from hnradar.cli import app

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")


def cli_commands(typer_app):
    """Names of the visible commands. A hidden command is not in `--help`, so the README need not list it."""
    return sorted(name for name, command in get_command(typer_app).commands.items() if not command.hidden)


def commands_table(text):
    """The table rows between the `## Commands` heading and its first `### ` subsection (empty when absent)."""
    if "## Commands" not in text:
        return ""
    return text.split("## Commands", 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]


def table_commands(text):
    """The command word of each row, `showhn <company>` giving `showhn`, in order (duplicates kept)."""
    return re.findall(r"^\| `([a-z][a-z-]*)[ `]", commands_table(text), flags=re.MULTILINE)


def test_every_command_in_help_has_one_row_and_every_row_is_a_command():
    rows = table_commands(README)
    assert len(rows) == len(set(rows)), f"a command has two rows in the README Commands table: {rows}"
    assert sorted(rows) == cli_commands(app), "README Commands table and `hnradar --help` list different commands"


def test_the_table_reader_takes_the_command_word_and_ignores_the_header_and_other_sections():
    text = (
        "## Commands\n\n| Command | What it does | Writes |\n|---|---|---|\n"
        "| `fetch-hiring` | x | y |\n| `showhn <company>` | x | y |\n| `radar` | x | y |\n\n"
        "### fetch-hiring\n\n| `other` | not part of the table |\n"
    )
    assert table_commands(text) == ["fetch-hiring", "showhn", "radar"]


def test_the_table_reader_sees_nothing_in_an_empty_text_or_without_the_heading():
    assert table_commands("") == []
    assert table_commands("| `radar` | x | y |\n") == []


def test_the_table_reader_keeps_a_duplicate_so_the_check_can_fail_on_it():
    assert table_commands("## Commands\n| `radar` | a |\n| `radar` | b |\n") == ["radar", "radar"]


def test_a_hidden_command_is_not_required_in_the_table():
    demo = typer.Typer()

    @demo.command("shown")
    def shown() -> None: ...

    @demo.command("secret", hidden=True)
    def secret() -> None: ...

    assert cli_commands(demo) == ["shown"]


def test_a_missing_and_an_unknown_command_are_both_reported():
    text = "## Commands\n| `fetch-hiring` | a |\n| `nope` | b |\n"
    assert sorted(table_commands(text)) != cli_commands(app)
