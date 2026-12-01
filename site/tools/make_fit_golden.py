"""Make the shared cases for the browser port of fingerprint and match (AGENTS.md site rule S6).

The expected answers come from the Python reference (`hnradar.fingerprint.build_profile`, `hnradar.match`), never
from the JavaScript. `site/hn-jobs/hn-fit.js` must give the same answers (`site/tests/hn-fit.test.js`), and
`tests/test_fit_golden.py` fails when the committed file no longer matches what this script makes. After a change to
either side:

    uv run python site/tools/make_fit_golden.py
"""

import importlib.util
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from hnradar.draft.schema import ModelDraft
from hnradar.draft.write import _check, facts_prompt, template_lines
from hnradar.fingerprint import build_profile
from hnradar.match import score_job, top_matches
from hnradar.models import Job, Match, Profile
from hnradar.steps import repo_for_match

OUT = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "fit_golden.json"

_spec = importlib.util.spec_from_file_location("build_signals_data", Path(__file__).with_name("build_signals_data.py"))
signals_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(signals_model)


def repo(name, language=None, stars=0, topics=(), size=100, fork=False, description=None):
    return {"name": name, "language": language, "stargazers_count": stars, "topics": list(topics), "size": size,
            "fork": fork, "description": description}


def job(cid, company, stack=(), remote=None, role="Dev", url=None, work_mode=None):
    return Job(comment_id=cid, company=company, role=role, remote=remote, work_mode=work_mode, stack=list(stack), url=url, raw_text=company).model_dump(mode="json")


def profile_cases() -> list[dict]:
    many_languages = [repo(f"r{i}", language=f"Lang{i}", size=100 - i) for i in range(8)]  # 8 languages, only 5 kept
    many_topics = [repo("t", topics=[f"topic{i:02d}" for i in range(14)])]
    many_repos = [repo(f"repo{i:02d}", language="Python", stars=i % 3) for i in range(9)]  # stars tie, name decides
    inputs = {
        "empty": [],
        "forks_only": [repo("f", "Python", 99, ["x"], fork=True)],
        "forks_are_excluded_everywhere": [repo("mine", "Go", 1, ["cli"]), repo("theirs", "Rust", 500, ["cli", "rust"], fork=True)],
        "language_size_is_summed_and_ties_go_by_name": [repo("a", "Python", size=50), repo("b", "Python", size=50), repo("c", "Go", size=100), repo("d", "Ada", size=100)],
        "only_five_languages": many_languages,
        "only_ten_topics_count_then_name": many_topics + [repo("u", topics=["topic13", "topic12"])],
        "only_five_notable_repos_stars_then_name": many_repos,
        "missing_fields": [{"name": "bare"}, {"name": "nulls", "language": None, "size": None, "topics": None, "stargazers_count": None, "description": None}],
        "description_and_null_language": [repo("d", None, 3, description="A job queue"), repo("e", "Python", 3, description=None)],
        "no_language_means_no_size": [repo("z", None, size=9999), repo("y", "Zig", size=1)],
    }
    return [{"name": name, "username": "octo", "repos": repos, "profile": build_profile("octo", repos).model_dump(mode="json")} for name, repos in inputs.items()]


def _profile(languages=(), topics=(), repos=()):
    return build_profile("octo", [repo(n, lang, 1) for n, lang in repos] + [repo(f"t{i}", None, 0, [t]) for i, t in enumerate(topics)] + [repo(f"l{i}", lang, 0, size=1000 - i) for i, lang in enumerate(languages)])


def score_cases() -> list[dict]:
    py_go = _profile(languages=["Python", "Go"], repos=[("fastq", "Python")], topics=["docker", "cli"])
    rusty = build_profile("octo", [repo(f"p{i}", "Python", 10 - i) for i in range(6)] + [repo("tiny", "Rust", 0)])  # Rust is not in the top 5 repos
    five = _profile(languages=["Python", "Go", "Rust", "Java", "Kotlin"], topics=["docker"])
    jobs = {
        "no_overlap": (py_go, job(1, "A", ["COBOL"])),
        "empty_stack": (py_go, job(1, "A", [])),
        "language_and_repo_reason": (py_go, job(2, "B", ["Python"])),
        "language_beats_topic_of_the_same_name": (_profile(languages=["Go"], topics=["go"]), job(3, "C", ["Go"])),
        "topic_only": (py_go, job(4, "D", ["Docker"])),
        "aliases_golang_k8s_postgres": (_profile(languages=["Go"], topics=["kubernetes", "postgresql"]), job(5, "E", ["golang", "k8s", "Postgres"])),
        "next_js_and_symbols": (_profile(languages=["C++", "C#"], topics=["nextjs"]), job(6, "F", ["C++", "C#", "Next.js"])),
        "duplicate_terms_count_once": (_profile(languages=["JavaScript"], topics=["react"]), job(7, "G", ["JS", "javascript", "React", "ReactJS"])),
        "remote_bonus_and_suffix": (py_go, job(8, "H", ["Python", "Docker"], remote=True)),
        "remote_false_and_none_give_no_bonus": (py_go, job(9, "I", ["Python"], remote=False)),
        "hybrid_is_said_and_gives_no_bonus": (py_go, job(31, "Hy", ["Python"], work_mode="hybrid")),
        "hybrid_with_remote_true_keeps_the_remote_text_and_bonus": (py_go, job(32, "Hr", ["Python"], remote=True, work_mode="hybrid")),
        "onsite_and_remote_work_modes_add_no_text_of_their_own": (py_go, job(33, "Os", ["Python"], remote=False, work_mode="onsite")),
        "score_is_capped_at_100": (five, job(10, "J", ["Python", "Go", "Rust", "Java", "Kotlin", "Docker"], remote=True)),
        "a_matched_language_without_a_notable_repo_has_no_repo_reason": (rusty, job(11, "K", ["Rust"])),
        "blank_terms_are_ignored": (py_go, job(12, "L", ["", "!!!", "Python"])),
        "two_languages_two_reasons": (py_go, job(13, "M", ["Go", "Python"])),
    }
    cases = []
    for name, (profile, j) in jobs.items():
        match = score_job(profile, Job.model_validate(j))
        cases.append({"name": name, "profile": profile.model_dump(mode="json"), "job": j, "expected": match.model_dump(mode="json") if match else None})
    return cases


def top_cases() -> list[dict]:
    profile = _profile(languages=["Python", "Go"], topics=["docker"], repos=[("fastq", "Python")])
    sets = {
        "empty_jobs": ([], 3),
        "no_strong_matches": ([job(1, "A", ["COBOL"]), job(2, "B", [])], 3),
        "best_first_and_ranks": ([job(1, "Low", ["Docker"]), job(2, "High", ["Python", "Go"]), job(3, "Mid", ["Python"])], 3),
        "ties_go_to_the_newer_post": ([job(10, "Old", ["Python"]), job(30, "New", ["Python"]), job(20, "Mid", ["Python"])], 3),
        "limit_cuts_the_list": ([job(i, f"Co{i}", ["Python"]) for i in range(1, 8)], 3),
        "limit_larger_than_matches": ([job(1, "A", ["Python"]), job(2, "B", ["COBOL"])], 10),
        "limit_zero": ([job(1, "A", ["Python"])], 0),
        "remote_changes_the_order": ([job(5, "Onsite", ["Python"], remote=False), job(4, "Remote", ["Python"], remote=True)], 3),
    }
    cases = []
    for name, (jobs, limit) in sets.items():
        expected = top_matches(profile, [Job.model_validate(j) for j in jobs], limit)
        cases.append({"name": name, "profile": profile.model_dump(mode="json"), "jobs": jobs, "limit": limit,
                      "expected": [m.model_dump(mode="json") for m in expected]})
    return cases


def signals_cases() -> list[dict]:
    """Files the browser must accept or refuse exactly as the Python model does (hn-fit.js checkSignals)."""
    story = {"story_id": 900, "title": "Show HN: Acme", "domain": "acme.com", "url": "https://news.ycombinator.com/item?id=900"}
    problem = {"summary": "It crashes on start", "comment_ids": [901, 902]}
    evidence = [{"comment_id": 901, "text": "It crashed", "url": "u1"}, {"comment_id": 902, "text": "Same", "url": "u2"}]
    ok = {"status": "ok", "show_hn": story, "problem": problem, "evidence": evidence}

    def file(**entries):
        return {"generated_at": "2026-11-22T12:00:00+00:00", "jobs": entries}

    cases = {
        "empty_jobs_object": file(),
        "every_status_valid": file(a={"status": "no_show_hn", "note": "no domain in the job link"}, b={"status": "no_pulse", "show_hn": story},
                                   c={"status": "not_enough_signal", "show_hn": story}, d={"status": "no_cited_problem", "show_hn": story}, e=ok),
        "ok_entry_valid": file(**{"1": ok}),
        "evidence_in_another_order": file(x={**ok, "evidence": list(reversed(evidence))}),
        "extra_fields_are_ignored": file(x={**ok, "extra": 1}),
        "null_optional_fields": file(x={"status": "no_show_hn", "show_hn": None, "problem": None, "note": None}),
        "ok_without_evidence": file(x={**ok, "evidence": []}),
        "ok_with_one_comment_missing": file(x={**ok, "evidence": evidence[:1]}),
        "ok_with_an_extra_comment": file(x={**ok, "evidence": evidence + [{"comment_id": 903, "text": "t", "url": "u"}]}),
        "ok_without_problem": file(x={"status": "ok", "show_hn": story, "evidence": evidence}),
        "ok_without_story": file(x={**ok, "show_hn": None}),
        "no_pulse_without_story": file(x={"status": "no_pulse"}),
        "no_show_hn_with_a_problem": file(x={"status": "no_show_hn", "problem": problem}),
        "no_pulse_with_evidence": file(x={"status": "no_pulse", "show_hn": story, "evidence": evidence}),
        "unknown_status": file(x={"status": "maybe"}),
        "missing_status": file(x={"note": "n"}),
        "problem_with_no_comment_ids": file(x={**ok, "problem": {"summary": "s", "comment_ids": []}}),
        "ok_with_empty_comment_ids_and_no_evidence": file(x={**ok, "problem": {"summary": "s", "comment_ids": []}, "evidence": []}),
        "comment_id_as_text": file(x={**ok, "problem": {"summary": "s", "comment_ids": ["901", 902]}}),
        "story_id_as_text": file(x={"status": "no_pulse", "show_hn": {**story, "story_id": "900"}}),
        "story_id_boolean": file(x={"status": "no_pulse", "show_hn": {**story, "story_id": True}}),
        "story_id_fraction": file(x={"status": "no_pulse", "show_hn": {**story, "story_id": 900.5}}),
        "story_without_title": file(x={"status": "no_pulse", "show_hn": {k: v for k, v in story.items() if k != "title"}}),
        "note_is_a_number": file(x={"status": "no_show_hn", "note": 5}),
        "entry_is_a_list": file(x=[]),
        "entry_is_null": file(x=None),
        "jobs_is_a_list": {"generated_at": "t", "jobs": []},
        "jobs_missing": {"generated_at": "t"},
        "generated_at_missing": {"jobs": {}},
        "generated_at_a_number": {"generated_at": 5, "jobs": {}},
        "not_an_object": [],
        "one_bad_entry_spoils_the_file": file(good=ok, bad={"status": "ok"}),
    }
    out = []
    for name, data in cases.items():
        try:
            signals_model.SignalsFile.model_validate(data)
            valid = True
        except ValidationError:
            valid = False
        out.append({"name": name, "data": data, "valid": valid})
    return out


def draft_cases() -> list[dict]:
    """Drafts the browser must accept or refuse exactly as write.py's ModelDraft and _check do (hn-draft.js checkDraft)."""
    domain, repo, known = "acme.com", "fastq", [901, 902]
    good = [
        {"text": "Hello Acme, I am octo.", "comment_ids": []},
        {"text": "A Show HN that links to acme.com had reports that it crashes on start.", "comment_ids": [901]},
        {"text": "My repo fastq is a job queue written in Python.", "comment_ids": []},
        {"text": "I would start by reproducing the crash.", "comment_ids": []},
        {"text": "Would you be open to a short conversation?", "comment_ids": []},
    ]

    def with_line(i, **fields):
        return [{**line, **fields} if n == i else line for n, line in enumerate(good)]

    def drop(i):
        return [line for n, line in enumerate(good) if n != i]

    cases = {
        "valid": {"lines": good},
        "valid_with_extra_fields": {"lines": [{**line, "extra": 1} for line in good], "other": True},
        "ids_on_the_repo_line": {"lines": with_line(2, comment_ids=[902])},
        "ids_on_the_first_line": {"lines": with_line(0, comment_ids=[901])},
        "ids_on_the_last_line": {"lines": with_line(4, comment_ids=[901])},
        "all_comments_on_every_line": {"lines": [{**line, "comment_ids": [901, 902]} for line in good]},
        "valid_missing_comment_ids_means_none": {"lines": [{"text": line["text"]} if n != 1 else line for n, line in enumerate(good)]},
        "valid_repo_in_other_case": {"lines": with_line(2, text="My repo FASTQ is a job queue.")},
        "valid_exactly_300_characters": {"lines": with_line(3, text="x" * 300)},
        "valid_claim_phrase_in_other_case": {"lines": with_line(1, text="a SHOW HN that links to acme.com got a crash report.")},
        "four_lines": {"lines": drop(4)},
        "six_lines": {"lines": good + [{"text": "One more.", "comment_ids": []}]},
        "no_lines_key": {"text": "x"},
        "lines_not_a_list": {"lines": "x"},
        "line_is_text": {"lines": with_line(0, text=None)},
        "empty_text": {"lines": with_line(3, text="")},
        "text_301_characters": {"lines": with_line(3, text="x" * 301)},
        "unknown_comment_id": {"lines": with_line(1, comment_ids=[901, 999])},
        "unknown_id_on_another_line": {"lines": with_line(2, comment_ids=[555])},
        "claim_line_cites_nothing": {"lines": with_line(1, comment_ids=[])},
        "claim_line_without_the_phrase": {"lines": with_line(1, text="Users said it crashes on start.")},
        "claim_line_for_another_domain": {"lines": with_line(1, text="A Show HN that links to other.com got a crash report.")},
        "claim_line_for_a_longer_domain": {"lines": with_line(1, text="A Show HN that links to acme.com.evil got a crash report.")},
        "claim_line_for_a_domain_that_continues": {"lines": with_line(1, text="A Show HN that links to acme.community got a crash report.")},
        "valid_claim_line_ends_with_the_domain": {"lines": with_line(1, text="A Show HN that links to acme.com.")},
        "valid_claim_line_domain_then_comma": {"lines": with_line(1, text="A Show HN that links to acme.com, which crashes on start.")},
        "repo_not_named": {"lines": with_line(2, text="I also write Python.")},
        "company_posted_it": {"lines": with_line(0, text="Hello Acme, I loved your Show HN.")},
        "you_launched": {"lines": with_line(3, text="Since you launched it, I would start by reproducing the crash.")},
        "comment_id_fraction": {"lines": with_line(1, comment_ids=[901.5])},
    }
    out = []
    for name, draft in cases.items():
        try:
            _check(ModelDraft.model_validate(draft), set(known), repo, domain)
            valid = True
        except (ValidationError, ValueError):
            valid = False
        out.append({"name": name, "draft": draft, "known": known, "repo": repo, "domain": domain, "valid": valid})
    return out


def prompt_cases() -> dict:
    """The user turn sent to a model: the browser must send the same facts."""
    cited = [{"id": 901, "text": "It crashed for me"}, {"id": 902, "text": "Same here " + "é" * 600}]
    facts = [
        {"name": "with_language_and_description", "username": "octo", "company": "Acme", "domain": "acme.com",
         "repo": {"name": "fastq", "language": "Python", "description": "A job queue"}, "problem": "It crashes on start", "cited": cited},
        {"name": "no_language_no_description", "username": "octo", "company": "Acme", "domain": "acme.com",
         "repo": {"name": "fastq", "language": None, "description": None}, "problem": "It crashes on start", "cited": cited[:1]},
    ]
    for f in facts:
        f["expected"] = facts_prompt(f["username"], f["company"], f["domain"], f["repo"], f["problem"], f["cited"])
    return {"cases": facts}


def template_cases() -> list[dict]:
    """The fixed lines 1, 3, 4 and 5 (write.template_lines): the browser's templateDraft must make the same text (issue 114)."""
    repo = {"name": "fastq", "language": "Python", "description": "A job queue"}
    emoji_edge = "d" * 290 + "\U0001F600" * 20  # the cut falls inside a run of characters outside the basic plane
    cases = [
        ("with_language_and_description", "octo", "Acme", repo),
        ("no_language", "octo", "Acme", {**repo, "language": None}),
        ("empty_language_and_description", "octo", "Acme", {"name": "fastq", "language": "", "description": ""}),
        ("no_description", "octo", "Acme", {**repo, "description": None}),
        ("only_a_name", "octo", "Acme", {"name": "fastq"}),
        ("username_only_no_first_name", "jacobian", "SadServers", {"name": "djangobook.com", "language": "Python", "description": None}),
        ("whitespace_collapsed", "octo", "Acme\n  Corp\t", {**repo, "description": "A  job\n\nqueue "}),
        ("company_that_makes_line_1_exactly_300", "octo", "A" * 282, repo),
        ("company_that_makes_line_1_301_cut", "octo", "A" * 283, repo),
        ("description_1000_characters_cut", "octo", "Acme", {**repo, "description": "d" * 1000}),
        ("cut_inside_non_basic_plane_characters", "octo", "Acme", {**repo, "description": emoji_edge}),
        ("non_latin_text", "octo", "Zürich Café \U0001F680", {"name": "fastq", "language": "Python", "description": "Очередь задач"}),
    ]
    return [
        {"name": name, "username": user, "company": company, "repo": r,
         "expected": {str(i): text for i, text in template_lines(user, company, r).items()}}
        for name, user, company, r in cases
    ]


def repo_cases() -> list[dict]:
    """Which repo of the profile a match names (steps.repo_for_match), for the browser's repoForMatch."""
    out = []
    for case in top_cases():
        profile = Profile.model_validate(case["profile"])
        for match in case["expected"]:
            found = repo_for_match(profile, Match.model_validate(match))
            out.append({"name": f"{case['name']} rank {match['rank']}", "profile": case["profile"], "match": match, "expected": found.name if found else None})
    return out


def make() -> dict:
    return {"profile_cases": profile_cases(), "score_cases": score_cases(), "top_cases": top_cases(), "signals_cases": signals_cases(),
            "draft_cases": draft_cases(), "template_cases": template_cases(), "prompt": prompt_cases(), "repo_cases": repo_cases()}


def render() -> str:
    return json.dumps(make(), indent=1, ensure_ascii=True) + "\n"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"Wrote {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
