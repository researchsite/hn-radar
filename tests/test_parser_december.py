"""The parser fixes found by reading the December posts against their text (issue 124). Every first line below is a real one from the
December 2026 thread (or the November thread for `Los Angeles Only`); the rest of each post is made up, short and has no real link."""

import pytest

from hnradar.parse import extract_url, is_candidate_profile, parse_comment


def post(*lines: str) -> str:
    """A comment as Hacker News sends it: one paragraph per line."""
    return "<p>".join(lines)


def link(url: str, label: str | None = None) -> str:
    return f'<a href="{url}" rel="nofollow">{label or url}</a>'


# ---- 1. a header that says on-site beats a body mention of "remote" ----


@pytest.mark.parametrize(
    "header",
    [
        "BREAKFAST Studio | Senior Software Engineer | Brooklyn, NYC (ONSITE) | Full-time",
        "qSpark | Data Center Operations Engineer | ONSITE | Secaucus, Mahwah & Carteret, NJ | Full-time",
        "Acme | Engineer | Berlin | In person",
        "Acme | Engineer | Berlin | In office",
        "Acme | Engineer | Berlin | In-person",
        "Acme | Engineer | Berlin (on-site)",
    ],
)
def test_a_header_that_says_onsite_wins_over_the_word_remote_in_the_body(header):
    job = parse_comment(1, post(header, "We ship remote updates to the fleet.", "Remote hands are not needed."))
    assert job.remote is False
    assert job.work_mode == "onsite"


def test_a_header_that_offers_remote_stays_remote_whatever_else_it_says():
    job = parse_comment(2, post("Acme | Engineer | ONSITE or REMOTE", "We work on site."))
    assert job.remote is True
    assert job.work_mode == "remote"


@pytest.mark.parametrize(
    "header",
    [
        "Affitor | Software Engineer Intern | San Francisco Bay Area | ONSITE (hybrid: remote most of the week, in person weekly) | INTERNS",
        "Furnace Direct | Automation Engineer | Cape Coral / Fort Myers, FL (mostly in person, some remote) | Full-time",
        "Hand | Founding Systems Engineers | SYDNEY, AU (In-Person), potentially remote for exceptional candidates",
        "Lyra | Full-Time | Applied AI Engineer | Hybrid Remote/SF (US Citizenship Required)",
    ],
)
def test_a_header_that_mixes_on_site_and_remote_words_keeps_the_reading_it_had(header):
    """The stated rule (issue 124, criterion 2): a header that offers remote stays remote. Listed so that a change of the rule shows here."""
    assert parse_comment(3, post(header, "Details follow.")).remote is True


def test_a_body_that_says_no_remote_is_still_not_remote():
    assert parse_comment(4, post("Acme | Engineer | Berlin | REMOTE", "No remote, sorry.")).remote is False


def test_a_post_with_no_header_word_and_a_remote_body_is_remote_as_before():
    assert parse_comment(5, post("Acme | Engineer | Berlin", "Fully remote team.")).remote is True


# ---- 3. the company is read from the first two lines when the first line is a title ----


def test_the_company_follows_a_dash_when_the_first_line_is_a_title():
    job = parse_comment(10, post("AI Software Engineer – Kernal AI (Remote, US)", "We are a small team."))
    assert job.company == "Kernal AI"
    assert job.role == "AI Software Engineer"


@pytest.mark.parametrize(
    "tail",
    ["Remote (US)", "Full-time", "Berlin", "Backend Developer", "we are growing", "Python", "TypeScript", "AWS", "Go", "Python/Django", "Apply now: https://acme.example/jobs", "Apply here", "Hiring now"],
)
def test_what_follows_the_dash_is_a_company_only_when_it_looks_like_one(tail):
    """A place, a setting, a contract term, a role, a technology, a call to action or a lowercase phrase after the dash is not a company name."""
    job = parse_comment(15, post(f"Senior Platform Engineer – {tail}", "Details."))
    assert job.company == "Unknown"
    assert job.role == "Senior Platform Engineer"


def test_the_company_is_on_the_second_line_when_the_first_line_is_a_role():
    job = parse_comment(11, post("Technical Sales Manager", "Klara Systems | https://klarasystems.com | Remote (EST) | Full-time", "We do FreeBSD support."))
    assert job.company == "Klara Systems"
    assert job.role == "Technical Sales Manager"
    assert job.location == "Remote (EST)"


def test_a_title_then_a_sentence_names_no_company():
    job = parse_comment(12, post("Senior Platform Engineer", "We are looking for someone who likes systems and people.", "Apply by email."))
    assert job.company == "Unknown"


def test_a_title_then_a_line_whose_first_part_is_a_place_names_no_company():
    assert parse_comment(13, post("Senior Platform Engineer", "Berlin | Full-time | Remote")).company == "Unknown"


def test_a_title_then_a_line_whose_first_part_is_a_technology_names_no_company():
    assert parse_comment(16, post("Senior Platform Engineer", "Python | Remote | Full-time")).company == "Unknown"


def test_a_title_alone_and_an_empty_comment_name_no_company_and_do_not_fail():
    assert parse_comment(17, "Senior Platform Engineer").company == "Unknown"
    assert parse_comment(18, "").company == "Unknown"


def test_a_title_then_a_line_whose_first_part_is_a_link_names_no_company():
    assert parse_comment(14, post("Senior Platform Engineer", "https://example.com/jobs | Remote | Full-time")).company == "Unknown"


# ---- 4. a headline or a sentence is not a company ----


def test_the_words_before_is_hiring_are_the_company():
    job = parse_comment(20, post("*Thinkwell Is Hiring: AI Engineers, Full-Stack Developers & Business Development Specialists | Remote (US)*", "Early-stage AI consulting."))
    assert job.company == "Thinkwell"


@pytest.mark.parametrize("first", ["We Are Hiring: Engineers | Remote (US)", "Companies Are Hiring: Engineers | Remote (US)", "Founders Are Hiring: Engineers | Remote"])
def test_a_pronoun_or_a_generic_noun_before_is_hiring_is_no_company(first):
    assert parse_comment(21, post(first, "Details.")).company == "Unknown"


def test_a_sentence_with_a_clear_name_gives_the_name():
    job = parse_comment(22, post("Backed by Sequoia Capital, Peregrine is the operational AI platform powering decision making SF / NYC / DC | In-office 4 days", "Staff SWE, Platform (SF)"))
    assert job.company == "Peregrine"


def test_a_sentence_without_a_clear_name_stays_unknown():
    job = parse_comment(23, post("Our mission is to build the best tools for people who ship | Remote", "Details."))
    assert job.company == "Unknown"


def test_a_short_real_name_is_kept():
    assert parse_comment(24, post("Lead Bank | Software Engineer | Remote (US)", "Details.")).company == "Lead Bank"


# ---- 5. a company is not cut at the parenthesis of its link ----


def test_a_link_in_parentheses_after_the_name_leaves_the_bare_name():
    job = parse_comment(30, post("Distru (https://www.distru.com) | AI Product Engineer | REMOTE (Americas & Europe) | Full-Time", "ERP for cannabis."))
    assert job.company == "Distru"


def test_a_name_with_a_note_in_parentheses_keeps_the_note_out_not_the_name():
    assert parse_comment(31, post("Acme (stealth) | Engineer | Berlin", "Details.")).company == "Acme (stealth)"


# ---- 6. a freelancer's availability ad is a candidate profile ----

AD = [
    "Location: (+3) But Worldwide – open to working with companies and clients in any country.",
    "Remote: Yes",
    "Availability: Full-time, part-time, freelance, contract, long-term collaboration.",
    "Technologies: React, JavaScript, Vite, Node.js",
]


def test_availability_and_location_labels_without_a_hiring_cue_are_a_profile():
    assert is_candidate_profile("\n".join(AD))


def test_the_same_labels_with_a_hiring_cue_stay_a_job():
    assert not is_candidate_profile("\n".join(["We're hiring a React developer."] + AD))


def test_a_location_label_alone_is_not_a_profile():
    assert not is_candidate_profile("\n".join([AD[0], AD[1], "Technologies: React"]))


def test_location_and_availability_alone_are_not_enough_for_a_profile():
    """A terse employer post can carry these two labels; a second resume-style label (technologies, a resume, an email) is needed as well."""
    assert not is_candidate_profile("\n".join([AD[0], AD[2], "Salary: 100k"]))


def test_a_resume_label_in_place_of_technologies_also_makes_the_profile():
    assert is_candidate_profile("\n".join([AD[0], AD[2], "Resume: https://example.com/cv.pdf"]))


def test_an_availability_label_alone_is_not_a_profile():
    assert not is_candidate_profile("\n".join([AD[2], AD[3]]))


# ---- 7. a location is the place, not the next field ----


def test_a_contract_term_is_not_a_location():
    job = parse_comment(40, post("We The Flywheel | Agentic QA Engineer | REMOTE (worldwide) | Contract, hourly, 10-20 h/week", "Details."))
    assert job.location == "REMOTE (worldwide)"


@pytest.mark.parametrize("term", ["Full-time, 40 hours", "Part-time, flexible", "Contract, 6 months", "Freelance, hourly", "Internship, paid"])
def test_other_contract_terms_are_not_a_location_either(term):
    assert parse_comment(41, post(f"Acme | Engineer | {term} | Berlin", "Details.")).location == "Berlin"


def test_a_city_followed_by_only_is_the_place():
    job = parse_comment(42, post("Memorang | Product Engineers + Design Engineers | Full-Time | Los Angeles Only", "Details."))
    assert job.location == "Los Angeles Only"


def test_a_link_in_a_header_field_is_not_a_location():
    job = parse_comment(43, post("Acme | Engineer | https://remote.example/jobs | Full-time", "Details."))
    assert job.location is None


def test_a_link_that_holds_a_place_name_is_not_a_location():
    job = parse_comment(45, post("Acme | Engineer | https://acme.example/jobs-London | Full-time", "Details."))
    assert job.location is None


def test_a_real_city_after_a_link_is_still_found():
    job = parse_comment(44, post("qSpark | Data Center Engineer | ONSITE | https://qspark.co/ | Secaucus, NJ | Full-time", "Details."))
    assert job.location == "Secaucus, NJ"


# ---- 8. the stored job link is the application link when the post names one ----


def test_an_application_host_beats_the_company_homepage():
    html = post(link("https://acme.example"), "Apply: " + link("https://jobs.lever.co/acme/123"))
    assert extract_url(html) == "https://jobs.lever.co/acme/123"


@pytest.mark.parametrize(
    "url",
    [
        "https://boards.greenhouse.io/acme/jobs/1",
        "https://grnh.se/h4368vl55us",
        "https://jobs.ashbyhq.com/acme/abc",
        "https://apply.workable.com/acme/j/1",
        "https://acme.wd1.myworkdayjobs.com/en-US/careers",
        "https://www.comeet.com/jobs/acme/1",
        "https://acme.example/careers",
        "https://acme.example/careers/engineer",
        "https://acme.example/apply",
        "https://acme.example/jobs/42",
        "https://hiring.furnace.direct/automation-engineer",
        "https://careers.acme.example/",
        "https://planting.space/joinus/",
        "https://acme.example/join-us",
        "https://acme.example/work-with-us",
    ],
)
def test_each_kind_of_application_link_is_preferred_to_the_homepage(url):
    assert extract_url(post(link("https://acme.example/"), link(url))) == url


def test_a_github_page_first_and_an_application_page_later_gives_the_application_page():
    html = post(link("https://github.com/acme"), "We use it every day.", link("https://jobs.lever.co/acme"))
    assert extract_url(html) == "https://jobs.lever.co/acme"


def test_a_newspaper_article_first_and_a_careers_page_later_gives_the_careers_page():
    html = post(link("https://news.example/2026/12/acme-raises"), link("https://acme.example/careers"))
    assert extract_url(html) == "https://acme.example/careers"


def test_one_link_only_is_kept_whatever_it_looks_like():
    assert extract_url(post(link("https://acme.example/about"))) == "https://acme.example/about"


def test_several_links_and_none_application_like_gives_the_first():
    html = post(link("https://acme.example/"), link("https://acme.example/blog"), link("https://github.com/acme"))
    assert extract_url(html) == "https://acme.example/"


def test_two_application_links_give_the_first_of_them():
    html = post(link("https://acme.example/"), link("https://jobs.lever.co/acme/1"), link("https://jobs.lever.co/acme/2"))
    assert extract_url(html) == "https://jobs.lever.co/acme/1"


def test_a_hacker_news_link_and_a_non_web_link_are_still_skipped():
    html = post(link("https://news.ycombinator.com/item?id=1"), link("mailto:jobs@acme.example"), link("https://acme.example/careers"))
    assert extract_url(html) == "https://acme.example/careers"


def test_an_empty_comment_has_no_link():
    assert extract_url("") is None


def test_a_post_without_a_link_has_none():
    assert extract_url(post("No links here.")) is None


def test_a_path_that_only_contains_the_word_does_not_count_as_a_careers_page():
    html = post(link("https://acme.example/"), link("https://acme.example/blog/careers-in-ai-are-changing"))
    assert extract_url(html) == "https://acme.example/"
