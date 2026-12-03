"""Round three of the parser fixes (the four records `check_new_thread.py` listed for the December refresh, issue 142). The first lines are real ones from the
November and December 2026 threads (ids in the test names); the rest of each post is made up and short."""

import pytest

from hnradar.parse import parse_comment


def post(*lines: str) -> str:
    return "<p>".join(lines)


def link(url: str) -> str:
    return f'<a href="{url}" rel="nofollow">{url}</a>'


# ---- 1. a part that is a link plus text is not a role (50341570) ----


def test_zed_a_link_followed_by_text_is_not_the_role():
    job = parse_comment(50341570, post("Zed Industries | North America, South America, Europe REMOTE | " + link("https://zed.dev/") + " Zed is a company for developers, by developers.", "We build an editor."))
    assert job.company == "Zed Industries"
    assert job.role is None
    assert job.location == "North America, South America, Europe REMOTE"


def test_a_link_whose_address_holds_a_role_word_is_not_a_role():
    job = parse_comment(1, post("Acme | " + link("https://engineer.acme.dev/jobs") + " | Berlin | REMOTE", "Details."))
    assert job.role is None
    assert job.location == "Berlin"


def test_a_link_as_the_whole_second_part_keeps_the_company_and_the_role_after_it():
    job = parse_comment(2, post("Zed Industries | https://zed.dev | Senior Engineer | Remote", "Details."))
    assert (job.company, job.role, job.location) == ("Zed Industries", "Senior Engineer", "Remote")


def test_a_role_before_the_link_text_is_kept():
    job = parse_comment(3, post("Acme | Backend Engineer | https://acme.dev We make developer tools for teams | Remote", "Details."))
    assert job.role == "Backend Engineer"


# ---- 2. a sentence is not the company (50350417) ----


def test_lobox_a_description_with_a_third_person_verb_is_no_company():
    text = "Lobox Recruiter brings recruitment and professional networking together in one ecosystem. A new way to discover professionals, build connections and explore hiring opportunities."
    job = parse_comment(50350417, post(text, "Worth checking out!"))
    assert job.company == "Unknown"


@pytest.mark.parametrize("verb", ["brings", "offers", "provides", "helps", "builds", "connects", "enables", "delivers"])
def test_a_clear_name_as_the_subject_of_the_sentence_is_the_company(verb):
    job = parse_comment(4, post(f"Acme Robotics {verb} warehouse teams a way to move parts faster than they could before.", "Hiring engineers."))
    assert job.company == "Acme Robotics"


def test_a_short_real_name_with_a_verb_in_it_is_untouched():
    """Fewer than six words is not a sentence: the rule only looks at a long first part."""
    assert parse_comment(5, post("Offers Inc | Engineer | Berlin", "Details.")).company == "Offers Inc"


def test_is_and_are_behave_as_before():
    job = parse_comment(6, post("Backed by Sequoia Capital, Peregrine is the platform for modern teams | Engineer | NYC", "Details."))
    assert job.company == "Peregrine"


# ---- 3. a header with no spaces around its pipes, then a sentence (50433727) ----


def test_livekit_a_contract_term_that_goes_on_as_a_sentence_is_no_role():
    first = (
        "LiveKit|" + link("http://livekit.io/") + "| VoiceAI | webRTC | Remote | Full Time LiveKit is building the infrastructure layer for the voice-driven era of computing. "
        "Our platform gives developers everything they need to build, test, deploy, scale, and observe agents in production."
    )
    job = parse_comment(50433727, post(first, "More text."))
    assert job.company == "LiveKit"
    assert job.role is None
    assert job.location == "Remote"


@pytest.mark.parametrize("segment", ["Full Time Senior Engineer", "Full-time Backend Engineer", "Contract Staff Engineer"])
def test_a_contract_term_with_a_title_is_still_a_role(segment):
    assert parse_comment(7, post(f"Acme | {segment} | Berlin", "Details.")).role == segment


def test_a_contract_term_alone_is_no_role_and_the_header_is_unchanged():
    job = parse_comment(8, post("LiveKit | VoiceAI | Remote | Full Time", "Details."))
    assert (job.company, job.role, job.location) == ("LiveKit", None, "Remote")


def test_a_long_part_that_does_not_start_with_a_contract_term_is_unchanged():
    long_role = "Backend, Frontend, Mobile and Data Engineers are all wanted for our growing platform team this year"
    assert parse_comment(9, post(f"Acme | {long_role} | Berlin", "Details.")).role == long_role


# ---- 4. a title with a comma before the first pipe is a title (50729097) ----


def test_a_title_with_a_comma_is_the_role_and_the_company_is_unknown():
    job = parse_comment(50729097, post("Software Engineer, Platform | We're Hiring (100% US Remote)", "We’re hiring a Software Engineer, Platform via HeySupport for a fast-growing US AI startup."))
    assert job.company == "Unknown"
    assert job.role == "Software Engineer, Platform"
    assert job.remote is True


@pytest.mark.parametrize("title", ["Staff Engineer, Infrastructure", "Senior Data Scientist, Growth Team", "Software Engineer, Platform"])
def test_other_titles_with_a_comma(title):
    job = parse_comment(10, post(f"{title} | Acme | Remote", "Details."))
    assert (job.company, job.role) == ("Acme", title)  # the second-part rule: the first later part that is a plausible name


@pytest.mark.parametrize("name", ["Acme, Inc.", "Platform Engineers, Inc.", "Platform Developers, LLC", "Hacker Designers, Ltd"])
def test_a_name_with_a_comma_and_a_legal_suffix_is_still_a_name(name):
    job = parse_comment(11, post(f"{name} | Senior Engineer | Berlin", "Details."))
    assert job.company == name


def test_a_title_with_a_comma_and_a_long_tail_is_not_a_title():
    """More than three words after the comma is a sentence, not a team: the header is read as before."""
    job = parse_comment(12, post("Software Engineer, we build tools for the world | Remote", "Details."))
    assert (job.company, job.role, job.location) == ("Software Engineer, we build tools for the world", None, "Remote")  # as before this change (a known weakness, not a title)


def test_acme_a_real_name_with_a_comma_and_no_title_noun_is_a_name():
    assert parse_comment(13, post("Acme, Inc. | Senior Engineer | Berlin", "Details.")).company == "Acme, Inc."
