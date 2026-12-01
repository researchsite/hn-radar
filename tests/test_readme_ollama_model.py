"""The README Setup must name the Ollama model the code uses by default (ticket 96)."""

import re
from pathlib import Path

from hnradar.sources.ollama import DEFAULT_MODEL

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")


def setup_section(text):
    """The text between the `## Setup` heading and the next `## ` heading (empty when there is no Setup)."""
    if "## Setup" not in text:
        return ""
    return text.split("## Setup", 1)[1].split("\n## ", 1)[0]


def pulled_models(text):
    """The model named by each `ollama pull <model>` in Setup, in order (later sections may pull other models)."""
    return re.findall(r"ollama pull ([^\s`)]+)", setup_section(text))


def model_problems(text, default):
    """What is wrong with the README's pull line, one message each; an empty list means it names the default model once."""
    models = pulled_models(text)
    if not models:
        return ["Setup has no `ollama pull` line"]
    if len(set(models)) > 1:
        return [f"Setup pulls different models: {sorted(set(models))}"]
    if models[0] != default:
        return [f"Setup pulls {models[0]} but the code's default model is {default}"]
    return []


def test_setup_pulls_the_model_the_code_uses_by_default():
    assert model_problems(README, DEFAULT_MODEL) == []


def test_a_different_model_in_setup_is_reported():
    text = "## Setup\nrun `ollama pull other:1b`\n"
    assert model_problems(text, "qwen2.5:7b") == ["Setup pulls other:1b but the code's default model is qwen2.5:7b"]


def test_no_pull_line_and_no_setup_are_reported():
    assert model_problems("## Setup\nnothing here\n", "m") == ["Setup has no `ollama pull` line"]
    assert model_problems("", "m") == ["Setup has no `ollama pull` line"]
    assert model_problems("## Commands\n`ollama pull m`\n", "m") == ["Setup has no `ollama pull` line"]


def test_two_pull_lines_with_different_models_are_reported():
    text = "## Setup\n`ollama pull a:1` and `ollama pull b:2`\n"
    assert model_problems(text, "a:1") == ["Setup pulls different models: ['a:1', 'b:2']"]


def test_a_pull_line_in_a_later_section_does_not_count_or_conflict():
    text = "## Setup\n`ollama pull m`\n## Commands\n`ollama pull bigger:14b`\n"
    assert model_problems(text, "m") == []


def test_the_real_readme_reports_a_changed_default():
    assert model_problems(README, DEFAULT_MODEL + "-next") == [
        f"Setup pulls {DEFAULT_MODEL} but the code's default model is {DEFAULT_MODEL}-next"
    ]
