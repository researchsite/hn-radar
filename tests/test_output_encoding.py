"""Issue 140: a command that prints post text exits 0 when its output stream cannot hold a character of that text (stdout redirected on Windows uses cp1252)."""

import json
import sys

import httpx
import pytest
from typer.testing import CliRunner

from hnradar import cli
from hnradar.cli import app

from conftest import ITEM_URL, ITEM_RESPONSE, SEARCH_RESPONSE, SEARCH_URL

CASES = {
    "arrow": "Acme → Labs",
    "accent": "Café Français",
    "emoji": "Rocket \U0001f680",
    "cjk": "株式会社",
    "surrogate": "Bad \ud800 Name",
}


def _mock(respx_mock, company):
    item = dict(ITEM_RESPONSE, children=[{"id": 101, "type": "comment", "text": f"{company} | Backend Engineer | Berlin | REMOTE<p>We build widgets.", "children": []}])
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=SEARCH_RESPONSE))
    # raw JSON with escapes, as Algolia sends it: httpx cannot encode a lone surrogate itself, json.loads in the client turns "\ud800" back into one
    respx_mock.get(ITEM_URL).mock(return_value=httpx.Response(200, content=json.dumps(item, ensure_ascii=True).encode("ascii"), headers={"content-type": "application/json"}))


@pytest.mark.parametrize("charset", ["cp1252", "ascii", "utf-8"])
@pytest.mark.parametrize("company", CASES.values(), ids=CASES.keys())
def test_fetch_hiring_exits_0_whatever_the_output_encoding(respx_mock, tmp_path, monkeypatch, charset, company):
    monkeypatch.chdir(tmp_path)
    _mock(respx_mock, company)
    out = tmp_path / "jobs.json"

    result = CliRunner(charset=charset).invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert "Wrote 1 jobs" in result.output
    assert len(json.loads(out.read_text(encoding="utf-8"))) == 1


def test_the_file_is_the_same_whatever_the_output_encoding(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _mock(respx_mock, "Acme → Labs")
    files = {}
    for charset in ("cp1252", "ascii", "utf-8"):
        out = tmp_path / f"{charset}.json"
        assert CliRunner(charset=charset).invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)]).exit_code == 0
        files[charset] = out.read_bytes()
    assert files["cp1252"] == files["ascii"] == files["utf-8"]
    assert "Acme → Labs" in files["utf-8"].decode("utf-8")  # the file keeps the raw text; only the screen is lossy


def test_a_character_the_stream_cannot_hold_is_replaced_in_the_table(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _mock(respx_mock, "Acme → Labs")
    result = CliRunner(charset="cp1252").invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(tmp_path / "j.json")])
    assert "Acme ? Labs | Backend Engineer" in result.output


def test_json_output_is_unchanged_and_ascii(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _mock(respx_mock, "Acme → Labs")
    result = CliRunner(charset="cp1252").invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--json"])
    assert result.exit_code == 0
    assert result.stdout.isascii()
    assert json.loads(result.stdout)[0]["company"] == "Acme → Labs"


def test_a_stream_without_reconfigure_or_that_refuses_it_is_left_alone(monkeypatch):
    class Refuses:
        def reconfigure(self, **kwargs):
            raise ValueError("I/O operation on closed file")

    class Plain:
        pass

    monkeypatch.setattr(sys, "stdout", Refuses())
    monkeypatch.setattr(sys, "stderr", Plain())
    cli._make_output_safe()  # neither raises
    monkeypatch.setattr(sys, "stdout", None)  # pythonw has no stdout at all
    cli._make_output_safe()
