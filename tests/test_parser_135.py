"""What the second December refresh (#133) found wrong, fixed as kinds, not as records (issue 135). Offline.

The texts of the real posts are quoted as they are in the data (public Hacker News comments). A post is read as text, never fetched or opened."""

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from hnradar.cli import app
from hnradar.parse import is_candidate_profile, is_empty_post, is_remark, parse_comment
from test_empty_posts import REAL, comment, fetch, mock_threads

pytestmark = pytest.mark.respx(assert_all_called=False)

runner = CliRunner()

# ---- the real posts ----

R_ENSHITTIFICATION = (
    "I might just be adding to the enshittification, but people just don't care anymore, huh? For every three job postings, I've seeing one post "
    'that should be on the "Who wants to be hired" thread. Recession indicator maybe, this one.'
)
R_MARKET = (
    "Interesting to see how the tech job market is evolving. I'm particularly curious about companies hiring developers who can work effectively "
    "with AI coding tools while still having strong fundamentals in software engineering. Are these skills becoming a major hiring advantage?"
)
R_AFFILIATE = "Im dont hiring but you can find afiliate programs on my website\nhttps://tolodora.com/affiliate-programs"
C_IMMEDIATE = "Immediate Joiner - 12 years - Senior Golang Backend Engineer - Looking Remote only jobs\nMy Resume: https://drive.google.com/file/d/1xcLlfNEwZyDgikDZX5E0jPWbB_J..."

ODOO = (
    "Odoo | Software Developer (Python / JavaScript) | Grand-Rosière (near Brussels), Belgium | Hybrid, 3 days/week in office | Full-time | "
    "€10k signing bonus<p>Odoo is an open-source suite of business apps (CRM, accounting, inventory, payroll...) used by millions."
)
SUSTAIND = "Sustaind | LegalTech | Bielefeld | Remote<p>AI agents with performance guarantee backed by Great Lakes Insurance SE"
AJAX = (
    "Full Stack Engineer | Ajax | NYC Onsite | $210K–$270K + Equity<p>I&#x27;m recruiting for Ajax, a startup building AI-powered software that "
    "automates time tracking and billing workflows for law firms."
)
SMALL_COMPANY = "Small company | Seattle, LA | REMOTE (US) | $100-120k; will consider half-time<p>We work on health applications; C#/.Net experience a must."
ARTEFACT = (
    "Location: United State , Canada , Europe Remote: Yes, No Technologies<p>Artefact is consulting company that includes many AI developers "
    "and stackholders.<p>Artefact is hiring a motivated, business-oriented professional to help grow our technology company."
)

# ---- 1. a comment that is not a post ----


@pytest.mark.parametrize("text", [R_ENSHITTIFICATION, R_MARKET, R_AFFILIATE])
def test_a_remark_about_the_thread_the_market_or_not_hiring_is_not_a_post(text):
    assert is_remark(text) is True


@pytest.mark.parametrize(
    "text",
    [
        REAL,                                                                                      # a header with a role and a place
        "Acme | Dev | Berlin",                                                                     # a one-line post (issue 115)
        "Acme | Dev | Berlin\nFound us in this thread? Great, we are hiring.",                      # a header is never a remark, whatever it says
        "Acme is hiring a backend engineer in Berlin. The job market is hard, so we offer equity and a salary range.",
        "We're hiring engineers. Not hiring juniors right now.",                                    # says it is hiring, and not hiring juniors
        "Acme\nWe are looking for a developer. We know this job market is hard.",
        "Hiring: Backend Engineer at Acme, apply at acme.example/jobs. Saw the job market, so remote only.",
        "Join us at Acme: the job market is hard, our team is small and hiring.",
        "Acme is seeking backend engineers in Berlin. The job market is difficult.",                  # the real shape the review found
        "Acme is looking for backend engineers in Berlin. The job market is difficult.",
        "Globex are hiring a Python developer. Hard job market, so we are flexible.",
        "Initech is currently hiring in this job market.",
        "Hooli is now seeking a designer, whatever the job market says.",
        "Initech is currently seeking engineers. Tough job market.",
        "Hooli is currently looking for a designer in this job market.",
        "Hiring backend engineers in Berlin, not hiring contractors.",                              # the review's own example: an opener, with an exclusion
        "Hiring: backend engineers. We are not hiring recruiters.",
        "Now hiring backend engineers, not hiring juniors.",
        "Currently hiring in Berlin - not hiring remote.",
        "Acme is actively hiring engineers; not hiring contractors.",
        "Looking to hire two engineers, not hiring interns.",
        "Rough job market, so a small team. Hiring one engineer, not hiring a manager.",            # an opener after a full stop
        "India",
        "",
        R_MARKET * 2,                                                                              # over the length cap: a long post the parser read badly stays visible
    ],
)
def test_a_post_with_a_header_a_hiring_cue_or_a_lot_of_text_is_not_a_remark(text):
    assert is_remark(text) is False


def test_the_length_cap_is_exactly_500_characters():
    base = "This thread shows the job market is rough."
    at = base + " " + "x" * (500 - len(base) - 1)
    assert len(at) == 500 and is_remark(at) is True
    assert is_remark(at + "x") is False


@pytest.mark.parametrize("phrase", ["not hiring", "dont hiring", "don't hiring", "no longer hiring", "NOT HIRING"])
def test_each_way_of_saying_it_is_not_hiring_is_a_remark(phrase):
    assert is_remark(f"I am {phrase} but here is a link\nhttps://example.com/x") is True


@pytest.mark.parametrize("phrase", ["this thread", "the thread", "job market", "tech job market", "job postings", "job posts", "who wants to be hired", "recession"])
def test_each_signal_about_the_thread_or_the_market_is_a_remark_when_nothing_in_the_post_looks_like_a_job(phrase):
    assert is_remark(f"Just thinking about {phrase} today, nothing more.") is True


@pytest.mark.parametrize("stop", [".", "!", "?", ":"])
def test_an_opening_hiring_after_a_sentence_end_is_a_job_cue_and_a_hiring_in_the_middle_of_a_sentence_is_not(stop):
    assert is_remark(f"Thinking about the job market{stop} Hiring one engineer, not hiring a manager.") is False
    assert is_remark("Thinking about the job market: it is odd that everyone is so slow at hiring, and I am not hiring.") is True   # "hiring" inside a sentence is no opener


def test_a_remark_that_mentions_hiring_without_saying_it_is_hiring_stays_a_remark():
    assert is_remark("I am not hiring, sorry. Good luck in this job market.") is True
    assert is_remark("Wondering about the job market: are companies hiring less? I am not hiring.") is True


def test_a_header_with_a_remark_signal_and_no_job_cue_is_still_a_post():
    assert is_remark("Acme | Dev | Berlin\nSaw this thread today.") is False
    assert is_remark("Saw this thread today.\nAcme | Dev | Berlin") is True   # only the FIRST line decides: a pipe on a later line is not a header


def test_the_text_is_stripped_before_its_length_is_counted():
    base = "This thread shows the job market is rough."
    at = base + " " + "x" * (500 - len(base) - 1)
    assert is_remark("  \n" + at + "\n  ") is True and is_remark("  \n" + at + "x\n  ") is False


@pytest.mark.parametrize("cue", ["Hiring backend engineers", "Now hiring", "Currently hiring", "Actively hiring", "to hire", "we are hiring", "we're hiring", "is hiring", "Acme is seeking", "Acme is looking", "Acme are hiring", "Acme is currently hiring", "Acme is currently seeking", "Acme is currently looking", "Acme is now seeking", "we're looking", "apply", "salary", "equity", "requirements", "responsibilities", "full-time", "visa", "benefits", "send your CV", "join us", "join our team"])
def test_each_cue_of_a_real_job_keeps_a_post_even_with_a_remark_signal(cue):
    assert is_remark(f"Thinking about this thread: {cue} please.") is False


# ---- 2. a candidate looking for work ----


def test_the_candidate_of_the_ticket_is_a_candidate_profile():
    assert is_candidate_profile(C_IMMEDIATE) is True


@pytest.mark.parametrize(
    "text",
    [
        "Senior Python Developer, 8 years, looking for remote roles\nResume: example.com/cv",
        "8 years in backend - open to work",
        "Immediate Joiner | Java\nMy CV: example.com/x",
        "Data Engineer. Looking for opportunities in Europe\nMy Resume: example.com",
    ],
)
def test_other_ways_a_person_offers_themselves_are_candidate_profiles(text):
    assert is_candidate_profile(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Looking for remote jobs? We are hiring engineers\nMy Resume: example.com",            # a hiring cue: a job
        "Acme | Looking for backend jobs board engineers | Berlin",                              # looks like the phrase, has no second signal
        "Looking for roles at Acme? 3 years experience required.\nApply: acme.example",          # the years come after: a requirement, not a person's history
        "Looking for a job board developer\nAcme is hiring",
        "Immediate start | Backend Engineer | Berlin",                                           # not "immediate joiner"
        "Acme | Dev | Berlin\nOpen to work with us? We're hiring.",
        "Backend Engineer, 5 years experience required\nLooking for roles to fill",
        "Acme is looking for senior engineering roles\nEmail: jobs@acme.example",                  # the review's own example: an employer, with an e-mail line
        "Acme is looking for senior engineering roles\nMy Resume: example.com/cv",                   # "is looking" is a hiring cue even beside a resume line
        "Globex are seeking engineering roles to fill, 8 years of growth\nMy CV: example.com",
        "Initech is currently looking for open roles\nResume: example.com",
        "Hooli is now seeking jobs board engineers\nMy Resume: example.com",
        "Looking for senior engineering roles, 5 years, contact below\nEmail: jobs@acme.example",  # an e-mail line alone is not a resume line
        "Looking for senior engineering roles\nLinkedIn: example.com/in/x\nContact info: x@y.example",
    ],
)
def test_a_post_that_is_a_job_is_not_taken_for_a_candidate(text):
    assert is_candidate_profile(text) is False


@pytest.mark.parametrize("line", ["Resume: example.com", "My Resume: example.com", "CV: example.com", "My CV: example.com", "R\u00e9sum\u00e9: example.com", "Resume (PDF): example.com"])
def test_only_a_resume_or_cv_line_is_the_second_signal_of_a_person(line):
    assert is_candidate_profile("Senior Python Developer, looking for remote roles\n" + line) is True


def test_a_line_that_only_starts_with_cv_or_resume_is_not_a_resume_line():
    assert is_candidate_profile("Senior Python Developer, looking for remote roles\nCV writing tips for developers") is False
    assert is_candidate_profile("Senior Python Developer, looking for remote roles\nResume builders are everywhere") is False


@pytest.mark.parametrize(
    "employer",
    ["Acme is looking for engineers", "Acme are looking for engineers", "Acme is seeking engineers", "Acme are seeking engineers", "Acme is currently looking for engineers",
     "Acme is currently seeking engineers", "Acme is now looking for engineers", "Acme are now seeking engineers"],
)
def test_each_way_an_employer_says_it_is_looking_stops_a_post_from_being_a_candidate(employer):
    """The candidate phrase ("looking for roles") and a resume line are both there: only the employer cue can keep the post."""
    assert is_candidate_profile(f"{employer}, looking for roles in Berlin\nMy Resume: example.com") is False
    assert is_candidate_profile("Dev, looking for roles in Berlin\nMy Resume: example.com") is True   # the same line without the employer is a candidate


def test_the_plural_keeps_a_company_that_has_years_in_business_and_wants_a_job_board_developer_out_of_the_candidates():
    assert is_candidate_profile("Acme, 10 years in business, looking for a job board developer\nMy Resume: example.com") is False
    assert is_candidate_profile("Acme, 10 years in business, looking for jobs\nMy Resume: example.com") is True


def test_the_phrase_allows_four_words_between_looking_for_and_jobs_and_no_more():
    assert is_candidate_profile("Dev, 8 years, looking for remote senior python backend jobs\nResume: example.com") is True       # four words
    assert is_candidate_profile("Dev, 8 years, looking for remote senior staff python backend jobs\nResume: example.com") is False  # five words


# ---- 3. a field label is not a company ----


def test_a_post_that_starts_with_a_field_label_takes_its_company_from_the_text():
    job = parse_comment(1, ARTEFACT)
    assert job.company == "Artefact"


@pytest.mark.parametrize(
    "label",
    ["Location", "Remote", "Technologies", "Technology", "Salary", "Visa", "Position", "Role", "Company", "Stack", "Tech stack", "Email", "E-mail", "Phone", "Website", "URL", "Link", "LinkedIn", "Resume", "R\u00e9sum\u00e9", "CV"],
)
def test_each_label_is_refused_as_a_company_and_the_text_names_it(label):
    assert parse_comment(1, f"{label}: Berlin<p>Globex is hiring a Python developer.").company == "Globex"


@pytest.mark.parametrize("label", ["Location", "Remote", "Technologies"])
def test_a_label_with_no_company_in_the_text_is_unknown(label):
    assert parse_comment(1, f"{label}: Berlin<p>A nice place to work, apply by mail.").company == "Unknown"


@pytest.mark.parametrize("name", ["Remote Labs", "Location Labs", "Stack Overflow", "Role Models", "Company Kitchen"])
def test_a_real_name_that_starts_with_a_label_word_is_kept(name):
    assert parse_comment(1, f"{name} | Backend Engineer | Berlin").company == name


# ---- 4. the company in the second part of a header ----


def test_the_company_in_the_second_part_when_the_first_part_is_a_title():
    job = parse_comment(1, AJAX)
    assert (job.company, job.role, job.location) == ("Ajax", "Full Stack Engineer", "NYC Onsite")


@pytest.mark.parametrize(
    "header, company, location",
    [
        ("Backend Engineer | Acme Corp | Berlin | REMOTE", "Acme Corp", "Berlin"),
        ("Backend Engineer | Acme | Remote", "Acme", None),
        ("Data Scientist | Globex | Hybrid | London", "Globex", "London"),
    ],
)
def test_a_plausible_name_in_the_second_part_is_the_company_and_the_place_is_read_from_the_rest(header, company, location):
    job = parse_comment(1, header)
    assert job.company == company and job.role == header.split(" | ")[0]
    assert (job.location == location) or (location is None and job.location in (None, "Remote"))


@pytest.mark.parametrize(
    "header",
    [
        "Backend Engineer | Remote | Berlin",
        "Backend Engineer | Python | Berlin",
        "Backend Engineer | Full-time | Berlin",
        "Backend Engineer | https://acme.example/jobs | Berlin",
        "Backend Engineer | Berlin | REMOTE",
        "Backend Engineer | $100k - $120k | Berlin",
        "Backend Engineer | Small company | Berlin",
        "Backend Engineer | Commission based | Berlin",
        "Backend Engineer | Commission only | Berlin",
        "Backend Engineer | Unpaid | Berlin",
        "Backend Engineer | Volunteer | Berlin",
        "Backend Engineer | Stipend | Berlin",
        "Backend Engineer | Competitive | Berlin",
        "Backend Engineer | Negotiable | Berlin",
        "Backend Engineer | Bonus | Berlin",
        "Backend Engineer | Benefits | Berlin",
    ],
)
def test_a_second_part_that_is_not_a_name_leaves_the_company_unknown(header):
    job = parse_comment(1, header)
    assert job.company == "Unknown" and job.role == "Backend Engineer"


def test_the_real_post_with_a_pay_term_in_the_second_part_keeps_its_company_unknown():
    """50402383: "Commission based" was taken as the company by the first version of the rule; the measurement on the real posts caught it."""
    job = parse_comment(1, "Head of Global GTM + Regional Sales Partners | REMOTE (worldwide) | Commission based")
    assert (job.company, job.role) == ("Unknown", "Head of Global GTM + Regional Sales Partners")


@pytest.mark.parametrize(
    "header, place",
    [
        ("Backend Engineer | Python | Berlin", "Berlin"),
        ("Backend Engineer | Remote | London", "London"),
        ("Backend Engineer | Full-time | Hybrid, 3 days/week | Dublin", "Dublin"),
        ("Backend Engineer | Commission based | Toronto", "Toronto"),
    ],
)
def test_a_title_with_no_name_after_it_keeps_the_company_unknown_and_still_reads_the_place(header, place):
    job = parse_comment(1, header)
    assert (job.company, job.role, job.location) == ("Unknown", "Backend Engineer", place)


@pytest.mark.parametrize(
    "name",
    ["Bonus Labs", "Competitive Edge", "Benefits Inc", "Unpaid Media", "Volunteer Match", "Commission Junction", "Stipend Tech", "Negotiable Ltd", "Brussels Airlines", "Bielefeld Software", "Belgium Telecom"],
)
def test_a_real_name_that_contains_a_pay_word_or_a_new_place_is_the_company_in_the_second_part(name):
    job = parse_comment(1, f"Backend Engineer | {name} | Remote")
    assert (job.company, job.role) == (name, "Backend Engineer")
    assert job.location in (None, "Remote")


@pytest.mark.parametrize("name", ["Brussels Airlines", "Bielefeld Software", "Belgium Telecom", "Bonus Labs"])
def test_a_name_that_contains_a_new_place_is_not_a_place(name):
    job = parse_comment(1, f"Acme | Backend Engineer | {name} | Berlin")
    assert job.location == "Berlin"


@pytest.mark.parametrize("pay", ["Commission", "Commission based", "Commission-based", "Commission only", "Commission-only", "Unpaid", "Volunteer", "Stipend", "Competitive", "Competitive salary", "Competitive pay", "Negotiable", "Bonus", "Benefits", "  commission based. "])
def test_a_segment_that_is_only_a_pay_term_is_never_the_company(pay):
    job = parse_comment(1, f"Backend Engineer | {pay} | Berlin")
    assert (job.company, job.location) == ("Unknown", "Berlin")


@pytest.mark.parametrize("label", ["Email", "E-mail", "email", "Phone", "Website", "URL", "Link", "LinkedIn", "Resume", "CV", "Contact", "Apply", "Location", "Remote", "Salary", "Visa"])
def test_a_field_label_in_the_second_part_is_never_the_company(label):
    job = parse_comment(1, f"Software Engineer | {label} | Berlin")
    assert (job.company, job.role, job.location) == ("Unknown", "Software Engineer", "Berlin")


@pytest.mark.parametrize("header", ["Acme | Backend Engineer | Berlin", "Acme Corp | Senior Developer | Remote", "Globex | Data Scientist | London"])
def test_a_header_that_starts_with_the_company_is_read_as_before(header):
    assert parse_comment(1, header).company == header.split(" | ")[0]


# ---- 5. a description is not a company name ----


def test_a_generic_phrase_where_the_company_goes_is_unknown_and_the_rest_is_read():
    job = parse_comment(1, SMALL_COMPANY)
    assert (job.company, job.role, job.location, job.remote) == ("Unknown", None, "Seattle, LA", True)


@pytest.mark.parametrize(
    "name",
    [
        "Small company", "small company", "SMALL COMPANY", "A small company", "Small company.", "Stealth startup", "Stealth", "Stealth mode", "Stealth-mode startup",
        "A startup", "Startup", "Early-stage startup", "Early stage startup", "Confidential", "Confidential company", "Tech startup", "Well-funded startup", "Our company",
        "  Small   company  ",
    ],
)
def test_each_generic_phrase_is_unknown(name):
    assert parse_comment(1, f"{name} | Berlin | REMOTE | Python").company == "Unknown"


@pytest.mark.parametrize("name", ["Small Company Inc", "Stealth Labs", "Startup Studio", "Company Kitchen", "Confidential Records Ltd", "Small World", "Tiny Startup Fund", "Our Company Ltd"])
def test_a_real_name_that_contains_a_generic_phrase_is_kept(name):
    assert parse_comment(1, f"{name} | Berlin | REMOTE | Python").company == name


# ---- 6. a place is read when the city has accents or the country is not in the list ----


def test_a_city_with_an_accent_and_a_parenthesis_is_the_place_before_a_hybrid_segment():
    job = parse_comment(1, ODOO)
    assert (job.company, job.location) == ("Odoo", "Grand-Rosière (near Brussels), Belgium")


def test_a_city_that_is_not_in_the_list_is_read_before_a_remote_segment():
    job = parse_comment(1, SUSTAIND)
    assert (job.company, job.location) == ("Sustaind", "Bielefeld")


@pytest.mark.parametrize("place", ["Kraków, Poland", "São Paulo, Brazil", "Málaga, Spain", "Göteborg, Sweden", "Östersund, Sweden", "Ávila, Spain", "Brussels", "Belgium"])
def test_a_place_with_a_letter_outside_ascii_or_a_new_country_is_read(place):
    assert parse_comment(1, f"Acme | Backend Engineer | {place} | REMOTE").location == place


@pytest.mark.parametrize("segment", ["Hybrid, 3 days/week", "Contract, hourly, 10-20 h/week", "Full-time, permanent"])
def test_what_is_not_a_place_is_still_not_one(segment):
    job = parse_comment(1, f"Acme | Backend Engineer | {segment}")
    assert job.location in (None, segment) and not job.location == "Contract, hourly, 10-20 h/week"


@pytest.mark.parametrize(
    "pay",
    ["Competitive pay (base), Bonus", "Commission (variable), Berlin", "Unpaid (for now), Equity", "Stipend (monthly), Housing", "Negotiable (DOE), Equity", "Bonus (yearly), Salary", "Benefits (full), Equity",
     "Volunteer (part), Remote", "  competitive pay (base), Bonus", "Unpaid (for now), Housing", "Negotiable (DOE), Housing", "Bonus (yearly), Housing", "Benefits (full), Housing",
     "Commission (variable), Housing", "Stipend (monthly), Housing", "Competitive (base), Housing", "Volunteer (part), Housing"],
)
def test_a_pay_description_with_a_parenthesis_is_never_the_place(pay):
    assert parse_comment(1, f"Acme | Backend Engineer | {pay} | Berlin").location == "Berlin"


def test_a_segment_with_a_digit_after_the_comma_is_not_a_place_so_a_real_place_after_it_wins():
    job = parse_comment(1, "Acme | Backend Engineer | Hybrid, 3 days/week | Berlin")
    assert job.location == "Berlin"


def test_a_parenthesis_in_the_city_does_not_stop_it_from_being_the_place():
    job = parse_comment(1, "Acme | Backend Engineer | Hybrid, 3 days/week | Wroc\u0142aw (city centre), Poland")
    assert job.location == "Wroc\u0142aw (city centre), Poland"


def test_a_hybrid_segment_is_still_the_place_when_there_is_no_other():
    assert parse_comment(1, "Acme | Backend Engineer | Hybrid, 3 days/week").location == "Hybrid, 3 days/week"


# ---- fetch-hiring skips and counts the remarks ----


def test_remarks_are_skipped_and_counted_apart_from_the_other_skips(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, R_MARKET), comment(3, R_AFFILIATE.replace("\n", "<p>")), comment(4, "India"), comment(5, C_IMMEDIATE.replace("\n", "<p>"))])
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [1]
    assert "Skipped 2 remarks that are not job posts" in result.output
    assert "Skipped 1 candidate profile" in result.output and "Skipped 1 post with almost no text" in result.output


def test_one_remark_is_singular(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, R_MARKET)])
    result, _ = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert "Skipped 1 remark that is not a job post" in result.output


def test_no_remark_says_nothing(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL)])
    result, _ = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert "Skipped" not in result.output


def test_json_keeps_stdout_valid_and_puts_the_remark_note_on_stderr(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, R_MARKET)])
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["fetch-hiring", "--json", "--keep-previous-below", "0"])
    assert result.exit_code == 0, result.output
    assert [j["comment_id"] for j in json.loads(result.stdout)] == [1]
    assert "Skipped 1 remark that is not a job post" in result.stderr and "Skipped" not in result.stdout


def test_the_previous_thread_is_read_the_same_way_and_the_counts_add_up(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, R_MARKET)], nov=[comment(11, REAL), comment(12, R_ENSHITTIFICATION), comment(13, "Hello")])
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [1, 11]   # "Hello" is a post with almost no text
    assert "Skipped 2 remarks that are not job posts" in result.output


def test_a_remark_does_not_count_towards_the_threshold(respx_mock, tmp_path, monkeypatch):
    newest = [comment(1, REAL), comment(2, REAL.replace("Acme", "Beta")), comment(3, R_MARKET), comment(4, R_ENSHITTIFICATION)]  # 2 jobs and 2 remarks
    previous = mock_threads(respx_mock, newest, nov=[comment(11, "Old | Engineer | Paris")])
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", "3")
    assert result.exit_code == 0, result.output
    assert previous.called and [r["comment_id"] for r in records] == [1, 2, 11]


# ---- the committed file: what this PR names, until the data refresh that follows ----

# The records that the rules of this PR drop and that the committed file still holds. The data PR that follows this one refetches both threads with the new rules and
# empties these sets (issue 135, acceptance criterion 9); until then the tests below name them, so a record that is NOT in the set fails.
KNOWN_REMARKS = {50723233, 50724790, 50729482}
KNOWN_CANDIDATES = {50724367}   # also pinned in tests/test_jobs_file.py


def _committed():
    path = Path(__file__).resolve().parent.parent / "data" / "jobs.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_committed_file_holds_no_remark_except_the_ones_the_next_refresh_removes():
    found = {r["comment_id"] for r in _committed() if is_remark(r["raw_text"])}
    assert found <= KNOWN_REMARKS, f"a remark is in the committed file and is not named here: {sorted(found - KNOWN_REMARKS)}"


def test_the_posts_this_pr_drops_are_exactly_the_four_the_ticket_names():
    """The measured effect on the 322 posts of both threads: nothing else is dropped, so no real job is lost."""
    dropped = {r["comment_id"] for r in _committed() if is_remark(r["raw_text"]) or is_candidate_profile(r["raw_text"]) or is_empty_post(parse_comment(r["comment_id"], r["raw_text"]))}
    assert dropped == KNOWN_REMARKS | KNOWN_CANDIDATES
