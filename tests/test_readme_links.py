"""Every relative link in the README must point to a file that exists (ticket 100)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def relative_links(text):
    """The file part of each markdown link that points into the repository (not `https://`, `mailto:` or `#anchor`)."""
    targets = re.findall(r"\]\(([^)\s]+)\)", text)
    return [t.split("#", 1)[0] for t in targets if not re.match(r"[a-z][a-z0-9+.-]*:", t, re.IGNORECASE) and not t.startswith("#")]


def missing_links(text, root):
    return [link for link in relative_links(text) if link and not (root / link).exists()]


def test_every_relative_link_in_the_readme_points_to_an_existing_file():
    assert relative_links(README), "the README has no relative links: the reader is not looking at them"
    assert missing_links(README, ROOT) == []


def test_a_link_to_a_missing_file_is_reported(tmp_path):
    (tmp_path / "there.md").write_text("x", encoding="utf-8")
    text = "[a](there.md) and [b](docs/gone.md) and ![c](images/none.png)"
    assert missing_links(text, tmp_path) == ["docs/gone.md", "images/none.png"]


def test_external_anchor_and_mailto_links_are_not_checked():
    text = "[a](https://example.com/x) [b](#setup) [c](mailto:a@b.c) [d](HTTP://X.org/y) [e](ftp://h/f)"
    assert relative_links(text) == []


def test_a_link_with_an_anchor_checks_the_file_part(tmp_path):
    (tmp_path / "there.md").write_text("x", encoding="utf-8")
    assert missing_links("[a](there.md#part) [b](gone.md#part)", tmp_path) == ["gone.md"]


def test_an_empty_text_or_one_without_links_finds_nothing(tmp_path):
    assert relative_links("") == []
    assert missing_links("no links here, only (parentheses) and [brackets]", tmp_path) == []


def test_the_new_check_page_is_linked_from_the_readme():
    assert "docs/fresh-setup-check.md" in relative_links(README)
