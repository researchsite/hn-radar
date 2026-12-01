"""The README Commands table must have one row for every command `hnradar --help` lists (ticket 94)."""

import re
from pathlib import Path

import typer
from typer.main import get_command

from hnradar.cli import app

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")


def cli_commands(typer_app, include_hidden=False):
    """Names of the commands `--help` lists; with include_hidden, the hidden ones too."""
    return sorted(
        name for name, command in get_command(typer_app).commands.items() if include_hidden or not command.hidden
    )


def commands_table(text):
    """The table rows between the `## Commands` heading and its first `### ` subsection (empty when absent)."""
    if "## Commands" not in text:
        return ""
    return text.split("## Commands", 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]


def table_commands(text):
    """The command word of each row, `showhn <company>` giving `showhn`, in order (duplicates kept)."""
    return re.findall(r"^\| `([a-z][a-z-]*)[ `]", commands_table(text), flags=re.MULTILINE)


def table_problems(text, typer_app):
    """What is wrong with the Commands table, one message per problem; an empty list means it is right.
    A visible command needs exactly one row; a row for a hidden command is allowed, a row for a command that does not exist is not."""
    rows = table_commands(text)
    existing = cli_commands(typer_app, include_hidden=True)
    problems = []
    problems += [f"`{name}` is in --help but has no row" for name in cli_commands(typer_app) if name not in rows]
    problems += [f"`{name}` has a row but is not a command" for name in sorted(set(rows)) if name not in existing]
    problems += [f"`{name}` has {rows.count(name)} rows" for name in sorted(set(rows)) if rows.count(name) > 1]
    return problems


def demo_app():
    demo = typer.Typer()

    @demo.command("shown")
    def shown() -> None: ...

    @demo.command("secret", hidden=True)
    def secret() -> None: ...

    return demo


def test_the_readme_commands_table_matches_hnradar_help():
    assert table_problems(README, app) == []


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
    assert table_problems("", demo_app()) == ["`shown` is in --help but has no row"]


def test_a_command_with_no_row_is_reported_by_name():
    assert table_problems("## Commands\n| `other` | a |\n", demo_app()) == [
        "`shown` is in --help but has no row",
        "`other` has a row but is not a command",
    ]


def test_a_command_with_two_rows_is_reported_by_name():
    assert table_problems("## Commands\n| `shown` | a |\n| `shown` | b |\n", demo_app()) == ["`shown` has 2 rows"]


def test_a_hidden_command_needs_no_row_but_may_have_one():
    assert table_problems("## Commands\n| `shown` | a |\n", demo_app()) == []
    assert table_problems("## Commands\n| `shown` | a |\n| `secret` | b |\n", demo_app()) == []


def test_removing_or_duplicating_a_real_row_is_reported():
    text = README.replace("| `radar <user>` |", "| `radar-gone <user>` |")
    assert table_problems(text, app) == [
        "`radar` is in --help but has no row",
        "`radar-gone` has a row but is not a command",
    ]
    row = next(line for line in README.splitlines() if line.startswith("| `pulse "))
    assert table_problems(README.replace(row, row + "\n" + row), app) == ["`pulse` has 2 rows"]
