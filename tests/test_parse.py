import pytest

from hnradar.parse import extract_stack, html_to_text, is_candidate_profile, parse_comment

from conftest import FREEFORM_COMMENT, ONSITE_COMMENT, PIPE_COMMENT


def test_pipe_format():
    job = parse_comment(101, PIPE_COMMENT)
    assert job.comment_id == 101
    assert job.company == "Acme"
    assert job.role == "Senior Backend Engineer"
    assert job.location == "Berlin, Germany"
    assert job.remote is True
    assert job.stack == ["Python", "PostgreSQL"]
    assert job.url == "https://acme.example/jobs"
    assert job.raw_text.startswith("Acme | Senior Backend Engineer")


def test_non_pipe_post_falls_back_gracefully():
    job = parse_comment(102, FREEFORM_COMMENT)
    assert job.company == "Initech"
    assert job.role is None
    assert job.location is None
    assert job.remote is True
    assert job.url is None
    assert "Looking for engineers in Austin" in job.raw_text


def test_onsite_only_is_not_remote():
    job = parse_comment(104, ONSITE_COMMENT)
    assert job.role == "Data Analyst"
    assert job.location == "New York, NY"
    assert job.remote is False
    assert job.stack == ["SQL"]


def test_real_place_beats_onsite_marker():
    job = parse_comment(1, "Shepherd (Series B) | ONSITE | San Francisco, CA")
    assert job.location == "San Francisco, CA"
    assert job.remote is False


def test_multi_city_location_with_hybrid_marker():
    job = parse_comment(1, "CoVar | Durham, NC and McLean, VA | Full-time | HYBRID (3 days in office)")
    assert job.location == "Durham, NC and McLean, VA"
    assert job.remote is None


def test_vague_and_non_engineering_roles():
    assert parse_comment(1, "FutureSearch | Multiple senior roles | REMOTE").role == "Multiple senior roles"
    assert parse_comment(1, "Mastra | Founding Sales (Founding AE) | US Remote").role == "Founding Sales (Founding AE)"


def test_url_is_stripped_from_company():
    job = parse_comment(1, "Don't Use This Code: https://dutc.io | Training | Fully Remote (US-only)")
    assert job.company == "Don't Use This Code"


def test_negated_remote_statements_are_not_remote():
    for text in (
        "Remote work is not available",
        "Remote work isn&#x27;t available for this role",
        "Remote is not possible, sorry",
        "Remote unavailable",
    ):
        assert parse_comment(1, f"Foo | Engineer | Berlin<p>{text}").remote is False, text


def test_company_suffix_survives_comma_in_prose_fallback():
    job = parse_comment(1, "We&#x27;re Acme, Inc. hiring engineers in Berlin")
    assert job.company == "Acme, Inc."
    assert parse_comment(1, "Acme Inc. is hiring engineers").company == "Acme Inc"


def test_remote_unknown_when_not_mentioned():
    assert parse_comment(1, "Foo | Engineer | Berlin").remote is None


def test_hn_links_are_not_job_urls():
    html = 'Foo | Engineer | Berlin<p><a href="https://news.ycombinator.com/item?id=1">x</a>'
    assert parse_comment(1, html).url is None


def test_html_to_text_unescapes_and_splits_paragraphs():
    assert html_to_text("a &amp; b<p>c<br>d <i>e</i>") == "a & b\nc\nd e"


def test_stack_uses_whole_words():
    assert extract_stack("JavaScript, Java and golang; Go to market") == ["JavaScript", "Java", "Go"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Stack: Python, Go, Rust, or Zig", True),
        ("We write Go and Kubernetes, not Java", True),
        ("We write Go and run our own database", False),  # a miss is fine
        ("Ready to Go, join us", False),
        ("see https://example.test/?lang=Go,Rust", False),
        ("see https://example.test/?x=Go/Rust&y=Python,Go", False),
        ("Lets Go: apply now", False),
        ("Join the Go/Rust team", True),
        ("Staff Backend Engineer, Go developer positions", True),
        ("SFU in Go, cascading", False),  # a miss is fine
        ("Go for it! Custom Discord apps", False),  # the English verb
        ("We move infrastructure from Go into Elixir", False),  # a miss is fine, a false hit is not
        ("Let's go build things", False),  # lower case
        ("GoLand and Gotham", False),
        ("ago, Gone, Google", False),
        ("", False),
    ],
)
def test_go_is_only_the_language_in_clear_contexts(text, expected):
    assert ("Go" in extract_stack(text)) is expected


def test_golang_and_go_do_not_double_count():
    assert extract_stack("Golang, Go, Rust").count("Go") == 1


# Real posts from the November 2026 thread, shortened (ids in the comments). Profiles first, then real jobs
# that look similar and must stay.
PROFILE_PIPE_FORMAT = (  # 50454490: pipe header, so it even gets a role and remote
    "Hemant Singh | Software Engineer / Backend Engineer | India (REMOTE / ONSITE)\n"
    "I'm a software engineer focused on backend development, primarily working with Java, Spring Boot, and Python.\n"
    "Technical Skills:"
)
PROFILE_INTRO = (  # 50388471
    "I'm Sushant Gangurde, A Software Engineer focused on Full-Stack Development and AI-powered applications.\n"
    "I work with React, Next.js, TypeScript, Node.js, Python, PostgreSQL and MongoDB."
)
PROFILE_INTRO_AND = (  # 50382899
    "I'm Rajneesh Verma, a Full-Stack & AI Engineer currently working with a YC-backed startup.\n"
    "I have hands-on experience building and shipping production-ready applications."
)
PROFILE_RESUME_LABELS = (  # 50403646: the old "Who wants to be hired?" format
    "Location: Estonia Remote:Yes\n"
    "Willing to relocate: No\n"
    "Technologies: React.js,Vue.js, Next.js,Nuxt.js ,TypeScript, SCSS, CSS3, Tailwind CSS, Redux, Zustand\n"
    "Part-time/Freelance: Yes\n"
    "Linkedin: https://www.linkedin.com/in/mustafadalga/\n"
    "Contact info: mustafadalga \\[at\\] gmail \\[dot\\] com\n"
    "Front-end engineer with 7+ years of experience in React/Next.js, Vue/Nuxt.js, and TypeScript."
)
PROFILE_RESUME_LABELS_MORE = {  # the other five resume-label profiles from the thread; contact values removed
    "50344555": (
        "Location: Huntington Beach, CA, USA\nRemote: Yes\nWilling to relocate: No\n"
        "Technologies: C#/.NET, TypeScript, React, PostgreSQL, Linux\nRésumé/CV: https://example.invalid\n"
        "Email: removed\nFractional CTO and contract work: web apps that do real work."
    ),
    "50349800": (
        "Location: Dorset, UK\nRemote: Yes (UK, US and EU time zones)\nWilling to relocate: No\n"
        "Technologies: Ruby on Rails, Python (FastAPI), TypeScript/Node, Go\nRésumé/CV: https://example.invalid\n"
        "Email: removed\nSenior engineer, 15 years. I build complete products on a fixed scope."
    ),
    "50353980": (
        "Location: Andalucía, Spain (CET)\nRemote: Yes, remote only\nWilling to relocate: No (EU citizen)\n"
        "Technologies: TypeScript, React, Next.js, Node.js, Fastify\nRésumé/CV: https://example.invalid\n"
        "Email: removed\nFull-stack engineer, 6+ years on 100% remote teams."
    ),
    "50430411": (
        "Location: Bangalore, India (IST / UTC+5:30)\nRemote: Yes (Worldwide)\n"
        "Willing to relocate: Yes (Worldwide, visa sponsorship required)\n"
        "Technologies: TypeScript, Node.js, Go, Python, React, PostgreSQL\nRésumé/CV: https://example.invalid\n"
        "Email: removed\nSenior Software Engineer (~5 YoE) building real-time AI systems.\nExperience:"
    ),
    "50479091": (
        "Location: India (currently travelling within India; IST, UTC+5:30)\nRemote: Yes, remote only\n"
        "Willing to relocate: No\nTechnologies: React, TypeScript, Python, Kotlin/Spring Boot, GraphQL\n"
        "Résumé/CV: https://example.invalid\nGitHub: https://example.invalid\nEmail: removed\n"
        "Full-stack engineer, ~5 yrs."
    ),
}
JOB_SEEKING_FREELANCER = (  # 50352957: a company looking for a freelancer
    "SEEKING FREELANCER | Devops Engineer | Remote - UK or EU\n"
    "getregistered is a better way to do event registration.\n"
    "We're looking for an experienced devops freelancer to help manage and enhance our GCP + Terraform stack.\n"
    "Please email hn@getregistered.com with LinkedIn / CV / Samples of work."
)
JOB_FOUNDER_INTRO = (  # 50369728
    "Matcha.fm | REMOTE (Worldwide: US / Canada / Europe / UK / LATAM) | Full-time | https://matcha.fm\n"
    "I'm a Canadian repeat founder working on agents that cut the noise in large dataset search.\n"
    "Looking for a great builder (founding software engineer) and a great marketer."
)
JOB_LOOKING_TO_HIRE = (  # 50428062
    "Collabify | Senior Full-Stack Engineer (backend-heavy) | REMOTE (worldwide) | Contract\n"
    "I'm looking to hire our first engineer to own architecture and build product first version.\n"
    "Stack: TypeScript, React/Next.js, Node.js and PostgreSQL."
)
JOB_RECRUITER_INTRO = (  # 50484305
    "*Confidential Healthcare AI Startup | Senior Full Stack Engineer (Frontend-Leaning) | NYC | Hybrid\n"
    "I'm an independent recruiter sourcing for a venture-backed healthcare technology startup.\n"
    "The company has raised $50M+ and is looking for a senior, frontend-focused engineer."
)


@pytest.mark.parametrize(
    "text",
    [PROFILE_PIPE_FORMAT, PROFILE_INTRO, PROFILE_INTRO_AND, PROFILE_RESUME_LABELS],
    ids=["pipe-format", "intro", "intro-ampersand-title", "resume-labels"],
)
def test_candidate_profiles_are_detected(text):
    assert is_candidate_profile(text)


@pytest.mark.parametrize("post_id", sorted(PROFILE_RESUME_LABELS_MORE))
def test_every_known_resume_label_profile_is_detected(post_id):
    assert is_candidate_profile(PROFILE_RESUME_LABELS_MORE[post_id])


@pytest.mark.parametrize(
    "text",
    [JOB_SEEKING_FREELANCER, JOB_FOUNDER_INTRO, JOB_LOOKING_TO_HIRE, JOB_RECRUITER_INTRO],
    ids=["seeking-freelancer", "founder-intro", "looking-to-hire", "recruiter-intro"],
)
def test_real_jobs_that_look_like_profiles_stay(text):
    assert not is_candidate_profile(text)


def test_ordinary_jobs_are_not_profiles():
    for html in (PIPE_COMMENT, FREEFORM_COMMENT, ONSITE_COMMENT):
        assert not is_candidate_profile(html_to_text(html))


@pytest.mark.parametrize(
    "text",
    [
        "I'm looking for a developer to help build Acme's product.",
        "I'm a founder looking for a developer to join the build.",
        "I am seeking an engineer for a six-month contract.",
        "Hi, I'm Max and I need a designer for our launch.",
    ],
)
def test_first_person_request_for_a_role_is_a_job(text):
    assert not is_candidate_profile(text)


def test_profile_that_is_looking_for_work_is_still_detected():
    assert is_candidate_profile("I'm a software engineer looking for a new role in Berlin.")


def test_intro_with_a_hiring_cue_is_kept():
    text = "I'm a software engineer and we're hiring two more backend engineers for our team."
    assert not is_candidate_profile(text)


def test_resume_labels_need_the_relocate_line():
    # A job written as "Key: value" lines with Location, Technologies and Email is still a job.
    text = "Company: Acme\nLocation: Berlin\nTechnologies: Python, Go\nEmail: jobs@acme.example"
    assert not is_candidate_profile(text)


@pytest.mark.parametrize("text", ["", "\n", "   ", "https://example.com"])
def test_empty_and_link_only_posts_do_not_crash(text):
    assert not is_candidate_profile(text)


# ---- issue 61: gaps Qodo found on the data refresh ----

JOB_SEEKING_WORK_HEADER = (  # 50495944: a person offering themselves, in the hiring thread
    "SEEKING FREELANCE - Egypt (UTC+2, full EU/UK overlap) - Remote\n"
    "Senior Full-Stack & Creative Frontend Engineer (4+ yrs). I architect Next.js/TypeScript and Node systems.\n"
    "Portfolio: https://example.com"
)


@pytest.mark.parametrize(
    "text",
    [JOB_SEEKING_WORK_HEADER, "SEEKING WORK | Remote | Python developer\nI build APIs.", "Seeking employment - Berlin\nBackend engineer, 6 yrs."],
    ids=["seeking-freelance-header", "seeking-work-pipe", "seeking-employment"],
)
def test_a_seeking_work_header_is_a_candidate_profile(text):
    assert is_candidate_profile(text)


@pytest.mark.parametrize(
    "text",
    [
        "Seeking freelance developers for a six-week build\nWe are a small studio.",
        "SEEKING FREELANCE DEVOPS ENGINEERS | Remote\nOur team runs on GCP.",
        "Seeking work-from-home friendly engineers | Acme\nWe're hiring.",
        "SEEKING FREELANCE - Egypt | Acme is hiring a freelance designer\nWe are hiring.",
        "Seeking a senior engineer | Acme | Berlin",
    ],
    ids=["plural-role", "plural-role-caps", "work-from-home", "hire-cue-in-post", "seeking-a-role"],
)
def test_hiring_posts_that_start_with_seeking_stay(text):
    assert not is_candidate_profile(text)


@pytest.mark.parametrize(
    "first_line, role",
    [
        ("Bechtel | Penetration Tester | Remote or onsite (US) | Full-time", "Penetration Tester"),
        ("Native | Founding Builder-in-Residence | San Francisco or London | REMOTE or ONSITE", "Founding Builder-in-Residence"),
        ("Genentech | 2027 Interns | PD Data Sciences | ONSITE (South San Francisco, CA USA)", "2027 Interns"),
        ("Acme | QA Tester | Berlin", "QA Tester"),
    ],
)
def test_role_titles_that_the_word_list_used_to_miss(first_line, role):
    assert parse_comment(1, first_line).role == role


def test_remotely_counts_as_remote():
    assert parse_comment(1, "New Product | Full Stack Engineer | Meet In The Bay Area / Work Remotely").remote is True


def test_remote_work_not_available_is_still_not_remote():
    assert parse_comment(1, "Foo | Engineer | Berlin<p>Remote work is not available").remote is False


@pytest.mark.parametrize(
    "text",
    [
        "Seeking freelance Rails developers\nWe are a small studio.",
        "Seeking freelance senior Rails developer | Remote\nPlease email us.",
        "Seeking work for our client's project | Acme",
    ],
    ids=["modified-plural", "modified-singular", "work-for-client"],
)
def test_seeking_freelance_with_a_role_after_it_is_a_job(text):
    assert not is_candidate_profile(text)


def test_negated_remotely_is_not_remote():
    for text in ("We can&#x27;t hire remotely", "Not remotely, sorry", "We do not hire anyone remotely at the moment"):
        assert parse_comment(1, f"Foo | Engineer | Berlin<p>{text}").remote is False, text


def test_a_product_description_is_not_a_role():
    assert parse_comment(1, "Acme | Form builder SaaS | Berlin").role is None


def test_a_positive_sentence_with_cant_and_remotely_is_still_remote():
    for text in ("We can&#x27;t wait to work remotely with you", "You won&#x27;t regret working remotely with us"):
        assert parse_comment(1, f"Foo | Engineer | Berlin<p>{text}").remote is True, text


# ---- issue 63: role words the header parser used to miss ----

@pytest.mark.parametrize(
    "first_line, role",
    [
        ("Erica Holloway | Talent Sourcer @ Footprint | NYC & SF, USA (onsite)", "Talent Sourcer"),  # the company is after the @ (issue 77)
        ("N26 SE | Data Platform EMs | Berlin, Barcelona | HYBRID | Full-time", "Data Platform EMs"),
        ("N26 SE | Engineering EM | Berlin", "Engineering EM"),
        ("Acme | Interns | Berlin", "Interns"),
    ],
)
def test_sourcer_and_em_are_roles(first_line, role):
    assert parse_comment(1, first_line).role == role


@pytest.mark.parametrize(
    "first_line",
    [
        "Acme | them and em | Berlin",  # the abbreviation is upper case only, and a whole word
        "Acme | Remote | Berlin",
        "Acme | Seed | Berlin",
        "Acme | Embedded systems | Berlin",
        "Acme | Interstate logistics | Berlin",
        "Acme | EMS and fire software | Berlin",  # the acronym EMS (emergency medical services) is not EMs
        "Acme | Resourcer network | Berlin",  # sourcer only at the start of a word
        "SwingVision | Berkeley, CA | Full time + Internships",  # a kind of hire, not a role: unknown beats wrong
        "Acme | Summer Internship | Berlin",
    ],
)
def test_the_new_role_words_do_not_match_inside_other_words(first_line):
    assert parse_comment(1, first_line).role is None


# ---- issue 77: a post with no company name must not put a title, a note or a place where the company goes ----

@pytest.mark.parametrize(
    "html, company, role",
    [
        ("DevOps Engineer<p>Hybrid, 3 days a week in the office<p>Hong Kong", "Unknown", "DevOps Engineer"),
        ("*Software Engineer — Remote — US Only* - US Work Authorization Required<p>Acme is looking for engineers", "Acme", "Software Engineer"),
        ("Head of Global GTM + Regional Sales Partners | REMOTE (worldwide) | Commission based", "Unknown", "Head of Global GTM + Regional Sales Partners"),
        ("Erica Holloway | Talent Sourcer @ Footprint | NYC & SF, USA (onsite)", "Footprint", "Talent Sourcer"),
    ],
)
def test_a_title_where_the_company_should_be_is_the_role_and_the_company_is_unknown(html, company, role):
    job = parse_comment(1, html)
    assert (job.company, job.role) == (company, role)


@pytest.mark.parametrize(
    "html, company, role",
    [
        ("UPDATE (Nov 13): We&#x27;re no longer taking applications.<p>Bridge AI Consulting | AI Consultant, Junior AI Consultant | REMOTE (US) | Full-time", "Bridge AI Consulting", "AI Consultant, Junior AI Consultant"),
        ("update (Nov 20, 2026) - this position has been filled.<p>VALIS (Valis Insights) | Software Engineer, new product line | REMOTE (US)", "VALIS (Valis Insights)", "Software Engineer, new product line"),
    ],
)
def test_an_update_line_on_top_of_a_post_is_not_the_company_and_the_real_header_below_it_is_used(html, company, role):
    job = parse_comment(1, html)
    assert (job.company, job.role) == (company, role)


def test_a_post_that_is_only_a_place_has_no_company():
    job = parse_comment(1, "India")
    assert (job.company, job.location) == ("Unknown", "India")


def test_a_company_named_like_a_place_keeps_its_name_when_the_post_says_more():
    assert parse_comment(1, "Zurich is hiring a backend developer in Switzerland").company == "Zurich"
    assert parse_comment(1, "Zurich | Backend Developer | Zurich").company == "Zurich"


def test_a_call_to_action_is_not_the_company_and_the_real_header_on_the_next_line_is_used():
    job = parse_comment(1, "Apply here: https://tally.so/r/abc<p>Consumer Physical AI (stealth, robotics) | Mechatronics Engineer, AI Engineer | California / REMOTE (US) | Full-time")
    assert job.company == "Consumer Physical AI (stealth, robotics)"
    assert job.role == "Mechatronics Engineer, AI Engineer"
    assert parse_comment(1, "Apply now: https://x.example/jobs<p>We build robots").company == "Unknown"


@pytest.mark.parametrize(
    "header",
    [
        "Lead Bank | Backend Engineer | NYC",
        "Product Hunt | Senior Engineer | Remote",
        "Writer | Software Engineer | SF",
        "Nimble Engineering | Backend Developer | Remote",
        "Staff Pro | Platform Engineer | Berlin",
    ],
)
def test_a_real_company_with_a_role_word_in_its_name_is_kept(header):
    job = parse_comment(1, header)
    assert job.company == header.split(" | ")[0]
    assert job.role == header.split(" | ")[1]


def test_a_post_that_names_only_a_company_is_kept_as_it_is():
    assert parse_comment(1, "EIOU").company == "EIOU"
    assert parse_comment(1, ".").company == "Unknown"


def test_hiring_for_roles_at_a_company_names_the_company_after_at():
    job = parse_comment(1, "We are hiring for several roles at StudyTurtle, an edutainment brand building learning videos")
    assert (job.company, job.role) == ("StudyTurtle", "several roles")


# ---- issue 78: a role written in a sentence ----

@pytest.mark.parametrize(
    "first_line, role",
    [
        ("Duranta (https://getduranta.com/) is hiring a computer vision engineer, enterprise account representative, and sales representatives. Seattle.", "computer vision engineer"),
        ("Acme is hiring a senior backend developer to build our payments API", "senior backend developer"),
        ("Acme are hiring an SRE lead for the platform team", "SRE lead"),
        ("UNICEF - REMOTE backend dev - Digital Inclusion Division, Connectivity Credits", "backend dev"),
    ],
)
def test_a_role_in_a_hiring_sentence_or_a_dash_header_is_found(first_line, role):
    assert parse_comment(1, first_line).role == role


@pytest.mark.parametrize(
    "first_line",
    [
        "Rapiscan Systems and its parent company OSI are hiring for service techs.",  # no role word
        "Tech Mahindra is hiring engineers (4+YoE) to help enterprises modernize",  # one generic word stays unknown
        "DigitalTolk is hiring for remote positions across Pakistan, India and Philippines. Right now, we are looking for Senior Engineers",
        "DuckDuckGo - we are looking for candidates that are excited to join us on a mission",
        "telli (YF F24) - customer-facing agents - is hiring in Berlin (Eng, GTM, Design) - https://www.telli.com/careers",
        "Acme is hiring people who love building things",
    ],
)
def test_a_prose_post_without_a_clear_role_phrase_keeps_role_none(first_line):
    assert parse_comment(1, first_line).role is None


# ---- issue 78, local review: a role must end in a job noun, and a title is not split inside ----

@pytest.mark.parametrize(
    "first_line",
    [
        "Acme - Engineering team - Backend Engineer",  # a team is not a role (and the third part is not read)
        "Acme is hiring for our engineering team",
        "Acme is hiring an engineering team lead's friends",
        "The Very Long Company Name Inc - Backend Engineer - Remote",  # a first part of more than four words is not a short name
    ],
)
def test_a_team_or_a_long_header_is_not_a_prose_role(first_line):
    assert parse_comment(1, first_line).role is None


def test_a_job_title_with_and_inside_stays_one_role():
    assert parse_comment(1, "Acme is hiring a research and development engineer in Berlin").role == "research and development engineer"


def test_two_titles_joined_by_and_are_two_items_and_the_first_wins():
    assert parse_comment(1, "Acme is hiring a backend engineer and a data scientist").role == "backend engineer"
    assert parse_comment(1, "Acme is hiring engineers and cloud solution architects").role == "cloud solution architects"


def test_a_list_with_a_part_that_is_not_a_title_is_not_read_as_one_long_role():
    # "sales reps" has no job noun: it must not be glued to the titles around it
    assert parse_comment(1, "Acme is hiring engineers and sales reps and marketing managers").role == "marketing managers"
    assert parse_comment(1, "Acme is hiring sales reps and backend engineers").role == "backend engineers"
    assert parse_comment(1, "Acme is hiring sales reps and account executives").role is None


def test_a_single_modifier_before_and_is_part_of_the_title():
    assert parse_comment(1, "Acme is hiring a UI and UX designer").role == "UI and UX designer"


def test_two_job_words_joined_by_and_are_not_one_role_when_the_first_is_not_a_title_modifier():
    assert parse_comment(1, "Acme is hiring writers and engineers").role is None
    assert parse_comment(1, "Acme is hiring sales and engineers").role is None
    assert parse_comment(1, "Acme is hiring research and development engineers in Berlin").role == "research and development engineers"
    assert parse_comment(1, "Acme is hiring a security and cloud engineer").role == "security and cloud engineer"
    assert parse_comment(1, "Acme is hiring development and test engineers").role == "development and test engineers"


@pytest.mark.parametrize("html", ["", "   ", "Acme is hiring", "Acme is hiring ; x", "Acme is hiring - Berlin", "Acme is hiring a,", "Acme is hiring and"])
def test_an_empty_or_cut_off_hiring_phrase_gives_no_role_and_no_error(html):
    assert parse_comment(1, html).role is None


# ---- a company named in the lines after a title-only first line (PR 86 review) ----

def test_a_company_named_in_the_next_lines_is_used_when_the_first_line_is_a_title():
    job = parse_comment(1, "*Software Engineer — Remote — US Only* - US Work Authorization Required<p>Kaveronix is looking for experienced Software Engineers currently based in the United States")
    assert (job.company, job.role) == ("Kaveronix", "Software Engineer")
    job = parse_comment(1, "Head of Global GTM + Regional Sales Partners | REMOTE (worldwide)<p>ABOUT US<p>Dune Labs are hiring their first sales roles")
    assert job.company == "Dune Labs"


@pytest.mark.parametrize(
    "html",
    [
        "DevOps Engineer<p>Hybrid, 3 days a week in the office<p>Hong Kong<p>Full-time<p>We are looking for a DevOps Engineer to own our cloud",
        "DevOps Engineer<p>Candidates are looking for a clear path",
        "DevOps Engineer<p>Our team is looking for an engineer",
        "DevOps Engineer<p>one<p>two<p>three<p>Late Name is looking for people",  # only the next three lines are read
        "DevOps Engineer<p>acme is looking for people",  # not capitalised
    ],
)
def test_a_pronoun_a_plain_noun_a_late_line_or_a_lower_case_name_is_not_a_company(html):
    assert parse_comment(1, html).company == "Unknown"


def test_a_company_in_the_header_is_never_replaced_by_a_name_in_the_text():
    assert parse_comment(1, "Acme | Backend Engineer | Berlin<p>Other Corp is looking for people").company == "Acme"


@pytest.mark.parametrize(
    "line",
    [
        "Backend Engineers are looking for a new home",
        "Full Stack Engineers are hiring",
        "Companies are hiring right now",
        "Startups are looking for people",
        "Founders are seeking help",
        "Product Hunt is hiring",  # a role word anywhere in the name: stays Unknown rather than risk a wrong company
        "Dune Employers are hiring",
    ],
)
def test_a_role_phrase_or_a_generic_noun_anywhere_in_the_name_is_not_a_company(line):
    assert parse_comment(1, "DevOps Engineer<p>" + line).company == "Unknown"


@pytest.mark.parametrize("line, company", [("Kaveronix is looking for people", "Kaveronix"), ("Dune Labs are hiring", "Dune Labs"), ("Other Corp is now hiring", "Other Corp")])
def test_a_plain_company_name_is_still_found(line, company):
    assert parse_comment(1, "DevOps Engineer<p>" + line).company == company


def test_a_name_on_the_third_line_after_the_title_is_the_last_one_read():
    assert parse_comment(1, "DevOps Engineer<p>one<p>two<p>Kaveronix is looking for people").company == "Kaveronix"
    assert parse_comment(1, "DevOps Engineer<p>one<p>two<p>three<p>Kaveronix is looking for people").company == "Unknown"
    assert parse_comment(1, "DevOps Engineer<p>Kaveronix is looking for people<p>Other Corp is hiring").company == "Kaveronix"  # the first name wins


# ---- issue 76: work_mode, a hybrid value next to the unchanged remote field ----

@pytest.mark.parametrize(
    "html, remote, work_mode",
    [
        ("Acme | Backend Engineer | London | HYBRID", None, "hybrid"),
        ("Odoo | Software Developer | Hybrid, 3 days/week in office", None, "hybrid"),
        ("Beacon AI | 3 days hybrid in San Carlos, CA | https://beaconai.co/careers", None, "hybrid"),
        ("Sunsave | Product Engineer | London (Holborn) | ONSITE (hybrid, 3 days/week in office)", None, "hybrid"),
        ("Acme | Engineer | Berlin | REMOTE or HYBRID", True, "remote"),
        ("Acme | Engineer | Hybrid, remote friendly | Berlin", True, "remote"),
        ("KSC Trading | Remote or NYC Hybrid | Full-Time | Engineer", True, "remote"),
        ("Acme | Engineer | Berlin | HYBRID<p>Remote candidates are welcome too.", True, "hybrid"),
        ("Acme | Engineer | Berlin | ONSITE", False, "onsite"),
        ("Acme | Engineer | Berlin<p>We do not offer remote work.", False, "onsite"),
        ("Acme | Engineer | Berlin | REMOTE", True, "remote"),
        ("Acme | Engineer | Berlin", None, None),
        ("Acme | Engineer | Berlin<p>Our office is hybrid, three days a week.", None, None),  # hybrid in the body only: not read
    ],
)
def test_work_mode_says_hybrid_only_when_the_header_does_and_does_not_also_say_remote(html, remote, work_mode):
    job = parse_comment(1, html)
    assert job.remote is remote
    assert job.work_mode == work_mode


def test_a_file_made_before_work_mode_existed_still_loads_and_has_none():
    from hnradar.models import Job

    job = Job.model_validate({"comment_id": 1, "company": "Acme", "remote": True, "raw_text": "x"})
    assert job.work_mode is None
    assert Job.model_validate(job.model_dump()).work_mode is None
    assert "work_mode" in job.model_dump()


def test_the_remote_field_is_the_same_as_before_work_mode_for_every_header():
    # work_mode is additive: hybrid never changes `remote`
    assert parse_comment(1, "Acme | Engineer | Berlin | HYBRID").remote is None
    assert parse_comment(1, "Acme | Engineer | Berlin | HYBRID<p>Remote is possible.").remote is True
