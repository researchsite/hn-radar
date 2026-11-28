"""The plain_help fixture (tests/conftest.py) must turn Typer's coloured, boxed help into plain words."""

import pytest
from typer.testing import CliRunner

from hnradar.cli import app


def test_plain_help_removes_colour_codes_box_borders_and_extra_spaces(plain_help):
    boxed = "\x1b[1;33mUsage:\x1b[0m root  showhn\n\x1b[2m╭─ Options ─╮\x1b[0m\n\x1b[2m│\x1b[0m links to that domain,   \x1b[2m│\x1b[0m\n\x1b[2m│\x1b[0m not that the company posted it \x1b[2m│\x1b[0m\n\x1b[2m╰───────────╯\x1b[0m"
    assert plain_help(boxed) == "Usage: root showhn Options links to that domain, not that the company posted it"


def test_plain_help_of_nothing_is_nothing(plain_help):
    assert plain_help("") == ""
    assert plain_help("\x1b[0m │ ─ \n") == ""


def test_the_terminal_mode_fixture_really_changes_what_typer_prints(terminal_mode):
    """The typer attribute the fixture sets must exist in the locked version (monkeypatch raises if not), and setting it must
    change the raw output: colour codes appear only in forced-terminal mode; the box is always drawn (Qodo, PR 71)."""
    raw = CliRunner().invoke(app, ["showhn", "--help"]).output
    assert ("\x1b[" in raw) is terminal_mode
    assert any(ch in raw for ch in "│╭╮╰╯")


@pytest.mark.parametrize("command", [["showhn", "--help"], ["draft", "--help"], ["radar", "--help"], ["match", "--help"]])
def test_every_help_screen_is_plain_words_in_both_terminal_modes(command, terminal_mode, plain_help):
    """The REAL help screens, cleaned, must read as plain words. plain_help strips colour codes and the whole box-drawing block;
    an escape sequence of another kind (a hyperlink code, say) or another control character that Typer starts to emit would
    stay in the text and fail here, instead of silently breaking the sentences the other tests look for (Qodo, PR 71).
    Strengthening this check found a real gap: the screens also use the square corners U+250C-2518, which an earlier
    list of glyphs in the helper did not cover."""
    raw = CliRunner().invoke(app, command).output
    assert any("─" <= ch <= "╿" for ch in raw), "the raw help has a box, so the cleaning below is really exercised"
    text = plain_help(raw)
    assert text.startswith("Usage:")
    assert "\x1b" not in text, "an escape sequence plain_help does not know is left in the help text"
    assert text.isprintable(), "a control character is left in the help text"
