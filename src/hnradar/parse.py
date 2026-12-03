"""Turn an HN "Who is hiring?" comment (HTML) into a Job. Pure functions, no I/O."""

import re
from html import unescape
from urllib.parse import urlparse

from hnradar.models import Job

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_THREAD_MONTH = re.compile(r"\(\s*([A-Za-z]+)\s+([0-9]{4})\s*\)", re.ASCII)


def thread_month(title: str | None) -> str | None:
    """"YYYY-MM" from a thread title such as "Ask HN: Who is hiring? (December 2026)". Only a full English month name counts: a title
    without one (another language, an abbreviation, a misspelling) gives None, and the date is never used to guess (issue 107)."""
    for name, year in _THREAD_MONTH.findall(title or ""):
        if name.lower() in _MONTHS:
            return f"{year}-{_MONTHS.index(name.lower()) + 1:02d}"
    return None


def previous_month(month: str) -> str:
    """The calendar month before a "YYYY-MM" month: 2026-01 gives 2025-12."""
    year, number = int(month[:4]), int(month[5:7])
    return f"{year - 1:04d}-12" if number == 1 else f"{year:04d}-{number - 1:02d}"


def previous_thread(stories: list[dict]) -> tuple[dict | None, str]:
    """The story of the calendar month before the newest one, from stories listed newest first (issue 110), and a note.
    Without a story it gives None and the reason; a month is never guessed. Of two threads for the same month the newest is used
    and the note says which others were ignored, so a pick between competitors is never silent."""
    newest = thread_month(stories[0]["title"])
    if newest is None:
        return None, "the newest thread's title names no month"
    wanted = previous_month(newest)
    matches = [story for story in stories[1:] if thread_month(story["title"]) == wanted]
    if not matches:
        return None, f"no thread for {wanted} was found"
    chosen, ignored = matches[0], ", ".join(str(story["id"]) for story in matches[1:])
    if ignored:
        return chosen, f"{len(matches)} threads are titled for {wanted}: used the newest ({chosen['id']}) and ignored {ignored}"
    return chosen, ""


_BREAK = re.compile(r"<\s*(?:p|br)\s*/?>", re.I)
_TAG = re.compile(r"<[^>]+>")
_HREF = re.compile(r'href\s*=\s*"([^"]+)"', re.I)

_ROLE = re.compile(
    r"\b(?:engineer\w*|developer\w*|designer|scientist|analyst|manager|architect|"
    r"devops|sre|backend|back-end|frontend|front-end|full[- ]?stack|lead|interns?|tester|sourcer|(?-i:EMs?)|[\w]+-in-residence|"
    r"cto|founder|head of|recruiter|product|researcher|administrator|consultant|"
    r"sales|executive|staff|officer|chief|director|vp|marketing|writer|technician|"
    r"(?:multiple|several)(?:\s+senior)?\s+(?:roles|positions))\b",
    re.I,
)
_LOCATION_KEYWORD = re.compile(r"\b(?:remote(?:ly)?|on-?site|hybrid)\b", re.I)
_ONSITE = re.compile(r"\b(?:on-?site|in[- ]office|in[- ]person)\b", re.I)
_HYBRID = re.compile(r"\bhybrid\b", re.I)
# "City, Region" with letters beyond ASCII ("Kraków, Poland") and an optional parenthesis ("Grand-Rosière (near Brussels), Belgium"); a digit after the comma
# ("Hybrid, 3 days/week") is not a region.
_CITY_COMMA = re.compile(r"^[A-ZÀ-ÖØ-Þ](?:[^\W\d_]|[.'’ -])*(?:\s*\([^()]*\))?,\s*[^\W\d_]")
_PLACES = re.compile(
    r"\b(?:SF|NYC|LA|London|Berlin|Paris|Toronto|Amsterdam|Boston|Seattle|Austin|"
    r"Zurich|Dublin|Tokyo|Singapore|Sydney|Hong Kong|San Francisco|New York|Bay Area|"
    r"Europe|EU|US|USA|UK|Canada|Germany|India|Japan|Switzerland|Netherlands)\b"
)
# Places that are a place only when they are the WHOLE segment (issue 135): inside a name ("Brussels Airlines") they are not.
_PLACE_NAME = re.compile(r"\W*(?:Belgium|Brussels|Bielefeld)\W*$")   # used with .match: anchored at the start already
_URL = re.compile(r"https?://\S+")
_LEADING_FILLER = re.compile(r"^(?:we['’]re|we are|about|at)\s+", re.I)
_COMPANY_END = re.compile(r"\s+(?:-|–|—|is hiring|are hiring)(?=\s|$)|[,.:;(]")

_NOT_REMOTE = re.compile(
    r"\b(?:no|not|without)\s+remote(?:ly)?\b|\bon-?site only\b|"
    r"\b(?:can['’]?t|cannot|can not|won['’]t|don['’]t|do not|doesn['’]t|unable to)\s+(?:hire|employ|accept|support|allow|offer|consider)\s+(?:\w+\s+){0,2}?remotely\b|"
    r"\b(?:don't|do not|doesn't)\s+(?:do|offer|support|allow)\s+remote\b|"
    r"\bremote(?:\s+work)?\s+(?:(?:is|are)\s+)?(?:not|isn['’]t|aren['’]t)\s+"
    r"(?:available|possible|offered|supported|an option)\b|"
    r"\bremote(?:\s+work)?\s+(?:is\s+)?unavailable\b",
    re.I,
)
_COMPANY_SUFFIX = re.compile(r",?\s+(?:Inc|LLC|Ltd|Corp|GmbH|Co)\b\.?")

_STACK = {
    "python": "Python", "typescript": "TypeScript", "javascript": "JavaScript",
    "rust": "Rust", "golang": "Go", "java": "Java", "kotlin": "Kotlin",
    "swift": "Swift", "scala": "Scala", "elixir": "Elixir", "ruby": "Ruby",
    "rails": "Rails", "php": "PHP", "c++": "C++", "c#": "C#",
    "react": "React", "vue": "Vue", "angular": "Angular", "svelte": "Svelte",
    "next.js": "Next.js", "node.js": "Node.js", "nodejs": "Node.js",
    "django": "Django", "flask": "Flask", "fastapi": "FastAPI",
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "mysql": "MySQL",
    "mongodb": "MongoDB", "redis": "Redis", "kafka": "Kafka", "sql": "SQL",
    "graphql": "GraphQL", "aws": "AWS", "gcp": "GCP", "azure": "Azure",
    "docker": "Docker", "kubernetes": "Kubernetes", "k8s": "Kubernetes",
    "terraform": "Terraform", "pytorch": "PyTorch", "tensorflow": "TensorFlow",
}
_STACK_RE = re.compile(
    r"(?<![\w+#])("
    + "|".join(re.escape(k) for k in sorted(_STACK, key=len, reverse=True))
    + r")(?![\w+#]|\.\w)",
    re.I,
)


def html_to_text(html: str) -> str:
    text = _TAG.sub("", _BREAK.sub("\n", html))
    lines = (line.strip() for line in unescape(text).splitlines())
    return "\n".join(line for line in lines if line)


# "Go" is also an ordinary word, so it only counts as the language when written with a capital G and either
# sits in a list next to another known stack term ("Python, Go, Rust", "Go/Rust", "Go and Kubernetes") or is
# followed by a role word ("Go developer"). "Ready to Go, join us" and "Go for it!" stay out. Misses are
# fine; false hits are not.
_KNOWN = "|".join(re.escape(k) for k in sorted(_STACK, key=len, reverse=True))
_GO = r"(?<![\w+#./=?&:%-])Go(?![\w+#])"
_TERM = r"(?<![\w+#=?&:%])(?i:" + _KNOWN + r")(?![\w+#])"
_SEP = r"\s*(?:[,/|]|\s(?:and|or))\s*"
_GO_RE = re.compile(
    _GO + r"(?:\s+(?:developers?|engineers?|services?|code)\b|" + _SEP + _TERM + r")"
    r"|" + _TERM + _SEP + _GO
)


def extract_stack(text: str) -> list[str]:
    found = [_STACK[m.group(1).lower()] for m in _STACK_RE.finditer(text)]
    if "Go" not in found and _GO_RE.search(text):
        found.append("Go")
    return list(dict.fromkeys(found))


# A link that looks like an application or careers page: a known job-board host, a host that starts with jobs/careers/hiring/apply, or an
# /apply, /careers, /jobs or /join(us) path (the word alone between slashes: "/blog/careers-in-ai" is not one). Issue 124: the first link of a post is
# often the company homepage or an article, and the pages call the stored link "Job link".
_APPLY_HOST = re.compile(
    r"(?:^|\.)(?:greenhouse\.io|grnh\.se|lever\.co|ashbyhq\.com|workable\.com|myworkdayjobs\.com|comeet\.com|comeet\.co|"
    r"smartrecruiters\.com|recruitee\.com|bamboohr\.com|breezy\.hr|teamtailor\.com)$|^(?:jobs|careers|hiring|apply)\.",
    re.I,
)
_APPLY_PATH = re.compile(r"/(?:apply|careers?|jobs?|join(?:-?us)?|work-with-us)(?:[/?#]|$)", re.I)


def _is_application_link(href: str) -> bool:
    parsed = urlparse(href)
    return bool(_APPLY_HOST.search(parsed.hostname or "") or _APPLY_PATH.search(parsed.path))


def extract_url(html: str) -> str | None:
    """The first link of the post that looks like an application page; with none, the first link."""
    links = []
    for href in _HREF.findall(html):
        href = unescape(href)
        parsed = urlparse(href)
        if parsed.scheme in ("http", "https") and parsed.hostname != "news.ycombinator.com":
            links.append(href)
    return next((link for link in links if _is_application_link(link)), links[0] if links else None)


def _extract_remote(text: str, first_line: str) -> bool | None:
    if _NOT_REMOTE.search(text):
        return False
    # Headers like "Acme | ONSITE | Berlin" say it outright, and they beat a "remote" further down ("remote updates", "remote hands"). A header
    # that also says remote or hybrid ("ONSITE or REMOTE", "ONSITE (hybrid: remote most of the week)") offers remote: it falls through (issue 124).
    if _ONSITE.search(first_line) and not _HYBRID.search(first_line) and not _REMOTE_WORD.search(first_line):
        return False
    if _REMOTE_WORD.search(text):
        return True
    return None


_REMOTE_WORD = re.compile(r"\bremote(?:ly)?\b", re.I)


def _extract_work_mode(first_line: str, remote: bool | None) -> str | None:
    """hybrid when the header (the first line: its segments, its location) says hybrid and does not also say remote ("REMOTE or HYBRID" and
    "Hybrid, remote friendly" offer remote, so they stay remote); otherwise the same as `remote`: true is remote, false is onsite, None is
    not stated. A hybrid word further down the post is not read: a "hybrid" that is not in the header is often a different thing."""
    if _HYBRID.search(first_line) and not _REMOTE_WORD.search(first_line):
        return "hybrid"
    return "remote" if remote is True else "onsite" if remote is False else None


# "Contract, hourly, 10-20 h/week" has the shape of "City, Region" but is a contract term; "Los Angeles Only" is a place; a link is neither (issue 124).
_NOT_PLACE = re.compile(r"\b(?:full[- ]?time|part[- ]?time|contract(?:or)?|hourly|freelance|intern(?:ship)?|permanent|salary|equity|h/week|hours?)\b", re.I)
# A segment that is ONLY a pay term is no company (issue 135): "Commission based". A name that contains one ("Bonus Labs", "Competitive Edge") is a name.
_PAY_TERM = re.compile(
    r"\W*(?:commission(?:[- ](?:based|only))?|unpaid|volunteer|stipend|competitive(?:\s+pay)?|negotiable|bonus|benefits)\W*$", re.I   # .match: anchored at the start; "salary" is refused by _NOT_PLACE
)
_PLACE_ONLY = re.compile(r"^(?:(?-i:[A-Z])[\w.'’-]*\s+){1,3}Only$")


_PAY_START = re.compile(r"^\W*(?:commission|unpaid|volunteer|stipend|competitive|negotiable|bonus|benefits)\b", re.I)


def _is_place(segment: str) -> bool:
    if _URL.search(segment) or extract_stack(segment) or _PAY_START.match(segment):   # "Competitive pay (base), Bonus" has the shape of "City (note), Region" and is no place
        return False
    city_comma = _CITY_COMMA.match(segment) and not _NOT_PLACE.search(segment)
    place_only = _PLACE_ONLY.match(segment) and not _ROLE.search(segment) and not _NOT_PLACE.search(segment)
    return bool(city_comma or _PLACES.search(segment) or place_only or _PLACE_NAME.match(segment))


# A "company" that is really a job title: "DevOps Engineer", "Head of Global GTM + Regional Sales Partners" (issue 77). At least two
# words and a title noun at the end (or "Head of ...", "VP of ...", "Chief ...") so a real name such as "Lead Bank", "Product Hunt", a
# company called "Writer" or "Nimble Engineering" is not read as a title. A company that really ends in "Engineers" would be wrongly
# read as a title: measured on the live thread, none does.
_TITLE_NOUN = r"(?:engineers?|developers?|designers?|scientists?|analysts?|managers?|architects?|recruiters?|researchers?|administrators?|consultants?|technicians?|officers?|directors?)"
# "Software Engineer, Platform" and "Staff Engineer, Infrastructure": a title, a comma and one to three words of team (round three). A legal suffix after the comma ("Platform Engineers, Inc.") makes it a name.
_TITLE_ONLY = re.compile(
    r"^(?:[\w&/+.#-]+\s+){1,5}" + _TITLE_NOUN + r"(?:\s*,\s*(?!(?:Inc|LLC|Ltd|Corp|GmbH|Co)\b)[\w&/+.#-]+(?:\s+[\w&/+.#-]+){0,2})?$|^(?:head|vp|vice president|director|chief)\s+of\s+\S",
    re.I,
)
# "Erica Holloway | Talent Sourcer @ Footprint | NYC": a recruiter's name where the company goes, the company after the "@".
_PERSON = re.compile(r"^[A-Z][a-z]+(?:\s[A-Z][a-z]+){1,2}$")
_ROLE_AT = re.compile(r"^(?P<role>.+?)\s+@\s+(?P<company>\S.*)$")


def _is_title_only(name: str) -> bool:
    name = name.strip()
    return len(name) <= 60 and bool(_TITLE_ONLY.match(name))


# A header part that is the post's text and not a header field (round three): a link followed by words ("https://zed.dev/ Zed is a company for developers, ..."), or a contract
# term that goes on as a sentence ("Full Time LiveKit is building the infrastructure layer ..." after a header with no spaces around its pipes). Such a part is neither a role nor a place.
# A link alone, and a contract term with a title ("Full-time Senior Engineer"), are not text.
_STARTS_WITH_LINK = re.compile(r"\W*(?:https?://|www\.)", re.I)
_STARTS_WITH_TERM = re.compile(r"\W*(?:full[- ]?time|part[- ]?time|contract(?:or)?|freelance|permanent|intern(?:ship)?)\b", re.I)
TEXT_SEGMENT_WORDS = 8  # a sentence is longer than a header field: "Full Time Senior Engineer" (4 words) is a role, a verb in 8 words or more is a sentence


def _is_text_segment(segment: str) -> bool:
    words = segment.split()
    if _STARTS_WITH_LINK.match(segment):
        return len(words) > 1
    return bool(_STARTS_WITH_TERM.match(segment)) and len(words) >= TEXT_SEGMENT_WORDS and bool(_SENTENCE_VERB.search(segment))


def _parse_pipe_line(segments: list[str]) -> tuple[str, str | None, str | None]:
    company, rest = segments[0], segments[1:]
    role = next((s for s in rest if not _STARTS_WITH_LINK.match(s) and not _is_text_segment(s) and _ROLE.search(s)), None)  # a link is no role even when its address holds "engineer"
    candidates = [s for s in rest if s != role and not _is_text_segment(s)]
    # A real place beats a bare "ONSITE"/"HYBRID" marker, which often precedes the city.
    location = next((s for s in candidates if _is_place(s)), None) or next(
        (s for s in candidates if _LOCATION_KEYWORD.search(s) and not _URL.search(s)), None
    )
    if role and _PERSON.match(company):
        at = _ROLE_AT.match(role)
        if at:
            return at.group("company"), at.group("role"), location
    if role is None and _is_title_only(company):  # the title stands where the company should be
        # "Full Stack Engineer | Ajax | NYC Onsite | ...": the company is the first later part that is a plausible name; when none is, it is unknown (issue 135)
        # (the place was read above: a plausible name is never a place and never a place keyword, so it cannot have been the place; parse_comment cleans the name)
        named = next((s for s in candidates if _plausible_company(_clean_company(s))), None)
        return named or "Unknown", company, location
    return company, role, location


# "Thinkwell Is Hiring: AI Engineers, ..." as the first part of a header: the words before "Is Hiring" are the company, unless they are a pronoun or
# a generic noun ("We Are Hiring", "Companies Are Hiring"), which leaves the company unknown. A first part of six or more words that holds
# "is" or "are" is a sentence ("Backed by Sequoia Capital, Peregrine is the ..."): its subject is the company when that is a clear name, else unknown.
_HEADLINE = re.compile(r"^(?P<name>(?:(?-i:[A-Z])[\w&.'’-]*\s+){0,3}(?-i:[A-Z])[\w&.'’-]*)\s+(?:is|are)\s+hiring\b", re.I)
# Third-person verbs that a description uses after its subject ("Lobox Recruiter brings recruitment and ..."), with is/are (round three). _SENTENCE_VERB is also used by _is_text_segment.
_VERBS = r"(?:is|are|brings|offers|provides|helps|builds|makes|gives|connects|lets|enables|delivers|powers|creates|develops|combines|turns)"
_SENTENCE_VERB = re.compile(r"\s" + _VERBS + r"\s", re.I)
_SENTENCE = re.compile(r"^(?:[^,]{1,60},\s+)?(?P<name>(?-i:[A-Z])[\w&.'’-]*(?:\s(?-i:[A-Z])[\w&.'’-]*){0,2})\s+" + _VERBS + r"\b", re.I)


def _name_in_headline_or_sentence(name: str) -> str:
    headline = _HEADLINE.match(name)
    if headline:
        return headline.group("name") if _is_a_company_name(headline.group("name")) else "Unknown"
    if len(name.split()) >= 6 and _SENTENCE_VERB.search(name):
        sentence = _SENTENCE.match(name)
        return sentence.group("name") if sentence and _is_a_company_name(sentence.group("name")) else "Unknown"
    return name


# A description where the company name should be (issue 135): "Small company | Seattle, LA | REMOTE (US) | ...". The WHOLE name must be one of these (after the
# case, the hyphens, a leading "a/an/the" and the spaces are normalised): "Small Company Inc", "Stealth Labs" and "Startup Studio" are names.
_GENERIC_COMPANIES = frozenset({
    "company", "small company", "tiny company", "startup", "small startup", "early stage startup", "stealth", "stealth startup", "stealth mode", "stealth mode startup",
    "stealth company", "confidential", "confidential company", "tech company", "tech startup", "software company", "growing company", "growing startup", "funded startup",
    "well funded startup", "remote company", "remote startup", "our company", "my company", "our startup", "my startup", "small team",
})
_ARTICLE = re.compile(r"^(?:an?|the)\s+")


def _is_generic_company(name: str) -> bool:
    key = " ".join(re.sub(r"[-–—_]", " ", name).casefold().strip(" .:;,!").split())
    return _ARTICLE.sub("", key) in _GENERIC_COMPANIES


def _clean_company(name: str) -> str:
    # "(" is stripped too: a link in parentheses after the name leaves "Distru (" once the link is taken out
    name = _URL.sub("", name).strip(" :-–—*(").strip()
    name = _name_in_headline_or_sentence(name)
    if _is_generic_company(name):
        return "Unknown"
    return name[:80] or "Unknown"


# A link on the first line is removed before the company is read (issue after #145): the cut at the first colon of "https://huq.io/" left "https" as the company, and "Acme https://acme.com
# is hiring" gave "Acme https". A first line that is only a link gives "Unknown": a company guessed from a host is a guess, and a wrong company is worse than none.
_FIRST_LINE_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
# A line that STARTS with "is hiring", "are looking", "is seeking" has no name in it ("https://acme.com is hiring in Berlin" leaves "is hiring in Berlin", which the cut at " is hiring" does not see at the
# start of a line, and it became the company; the same for the line "is hiring in Berlin" without a link). "Seeking Alpha is hiring" and "Issuu is hiring" are untouched: the verb must start the line.
_LEADING_VERB = re.compile(r"(?:is|are)\s+(?:hiring|looking|seeking)\b", re.I)


def _guess_company(first_line: str) -> str:
    line = _LEADING_FILLER.sub("", _FIRST_LINE_LINK.sub(" ", first_line).strip())
    if _LEADING_VERB.match(line):
        return "Unknown"
    name = _COMPANY_END.split(line, maxsplit=1)[0]
    # The cut can land on the comma in "Acme, Inc."; keep the legal suffix.
    suffix = _COMPANY_SUFFIX.match(line, len(name))
    name = name + (suffix.group(0) if suffix else "")
    at = _HIRING_AT.match(name.strip())  # "We are hiring for several roles at StudyTurtle, ...": the company is after "at"
    return _clean_company(at.group("company") if at else name)


_HIRING_AT = re.compile(r"^hiring\s+(?:for\s+)?.+?\s+at\s+(?P<company>[A-Z][\w&.'’-]*(?:\s[A-Z][\w&.'’-]*){0,3})$")
# Not a company name: a call to action or a note where the header should be ("Apply here: https://...", "UPDATE (Nov 13): ...").
# A field label of the thread's template where the company should be ("Location: Europe Remote: Yes ..."), issue 135.
_NOT_A_NAME = re.compile(
    r"^(?:apply(?:\s+(?:here|now|below))?|click here|see below|more info(?:rmation)?|details|contact(?:\s+us)?|update"
    r"|location|remote|technologies|technology|salary|visa|position|role|stack|tech stack|e-?mail|phone|website|url|link|linkedin|r[eé]sum[eé]|cv)$",   # "Company" is covered by _GENERIC_COMPANIES
    re.I,
)


# A role said in a sentence, not in a header (issue 78). Two tight shapes, both measured on a real thread:
# 1) "X is hiring a computer vision engineer, enterprise account representative, and sales rep" (also "are hiring", "hiring for"): the first
#    listed item that is a job title (see _ROLE_HEAD), of at least two words and at most 60 characters, so a bare "engineers" stays unknown;
# 2) "UNICEF - REMOTE backend dev - Digital Inclusion": the second part of a spaced-dash header whose first part is a short name (at most four
#    words), when that part is a job title. This one has no "is hiring" in it; it is in because the ticket names UNICEF, and on the November
#    thread it gave a role to that post only.
# A wrong role is worse than none, so anything else stays None: an item must END in a job noun, so a team ("Engineering team", "our engineering
# team") is not a role, and a title is not split inside ("research and development engineer" stays one role).
_HIRING_PHRASE = re.compile(r"\b(?:is|are)\s+hiring\s+(?:for\s+)?(?:an?\s+)?(?P<phrase>[^.!?\n]{1,160})", re.I)
_PHRASE_END = re.compile(r"\s+(?:to|who|for|in|at|across|based|with|on|near|from)\s+|\s+[-–—]\s+|[;:]", re.I)
_DASH = re.compile(r"\s+[-–—]\s+")
_PLACE_PREFIX = re.compile(r"^(?:remote|on-?site|hybrid)\s+", re.I)
_ROLE_HEAD = re.compile(
    r"(?:engineers?|developers?|devs?|designers?|scientists?|analysts?|managers?|architects?|recruiters?|researchers?|administrators?|"
    r"consultants?|technicians?|officers?|directors?|leads?|interns?|sourcers?|devops|sre|founders?|cto|"
    r"(?:multiple|several)(?:\s+senior)?\s+(?:roles|positions))$",
    re.I,
)


_TITLE_MODIFIER = re.compile(
    r"ui|ux|research|development|design|product|data|security|cloud|front|back|hardware|software|platform|infrastructure|test|qa|mobile|web",
    re.I,
)


def _clean_item(item: str) -> str:
    return _PLACE_PREFIX.sub("", re.sub(r"\s*\([^)]*\)", "", item)).strip()


def _role_item(item: str) -> str | None:
    item = _clean_item(item)
    return item if len(item.split()) >= 2 and len(item) <= 60 and _ROLE_HEAD.search(item) else None


def _role_items(phrase: str) -> list[str]:
    """The items of a list of roles. A comma separates items. "and" or "&" separates them too, except inside a title: a piece without a job noun
    is glued to the piece after it only when it is one of the words that modify a title (_TITLE_MODIFIER: "research and development engineer",
    "UI and UX designer"). Any other piece ("sales reps", "writers") stays its own item, fails the job-noun test later and is not read as part
    of the next title, so "writers and engineers" is two items and not one role."""
    items = []
    for part in re.split(r",\s*(?:and\s+)?", phrase):
        pending = []
        for piece in re.split(r"\s+(?:and|&)\s+", part):
            if not _ROLE_HEAD.search(_clean_item(piece)):
                pending.append(piece)
                continue
            if pending and all(_TITLE_MODIFIER.fullmatch(_clean_item(p)) for p in pending):
                items.append(" and ".join(pending + [piece]))
            else:
                items.extend(pending)
                items.append(piece)
            pending = []
        items.extend(pending)
    return items


def _prose_role(first_line: str) -> str | None:
    hiring = _HIRING_PHRASE.search(first_line)
    if hiring:
        phrase = _PHRASE_END.split(hiring.group("phrase"), maxsplit=1)[0]
        for item in _role_items(phrase):
            role = _role_item(item)
            if role:
                return role
    parts = _DASH.split(first_line)
    if len(parts) >= 2 and len(parts[0].split()) <= 4:
        return _role_item(parts[1])
    return None


# A person offering themselves, not a company hiring. Conservative on purpose: when unsure the post is kept,
# because a missed profile is cheaper than a lost job. Two rules, both measured on a real thread:
# 1) intro style: "I'm Name, a ... engineer" in the first two lines and no hiring cue anywhere in the post
#    (a founder or recruiter also writes "I'm ...", e.g. "I'm an independent recruiter", "I'm looking to hire");
# 2) resume style (the old "Who wants to be hired?" format): a "Willing to relocate:" line plus two more
#    resume labels in the first lines;
# 3) a header that says the poster is seeking work: "SEEKING WORK ...", "SEEKING FREELANCE - Egypt ...". Not
#    "SEEKING FREELANCER | Devops Engineer" (a company looking for one) or "Seeking freelance developers".
_REQUEST = r"(?!(?:looking|seeking|searching|hiring|need|want)\b)"  # "I'm looking for a developer" is a job
_INTRO = re.compile(
    r"^(?:(?:hi|hello)[,!.]?\s+)?(?:i['’]m|i am|my name is)\b(?:" + _REQUEST + r"[^.\n]){0,80}?\b(?:an?|the)\s+"
    r"(?:" + _REQUEST + r"[\w&+/-]+\s+){0,4}?(?:engineer|developer|designer|scientist|analyst|architect)\b",
    re.I,
)
_HIRE_CUE = re.compile(
    r"\bhir(?:e|es|ing)\b|\brecruit\w*|\bwe(?:['’]re| are)\b|\b(?:is|are)\s+(?:currently\s+|now\s+)?(?:looking|seeking)\b|\bjoin (?:us|our)\b|"
    r"\bour (?:team|company|product|startup)\b",
    re.I,
)
_SEEKING_WORK = re.compile(r"^\W*seeking\s+(?:work|freelance|employment)(?![\w-])(?=\s*(?:[-–—|:,.(/]|$))", re.I)
_RELOCATE_LABEL = re.compile(r"^willing to relocate\s*:", re.I)
_LOCATION_LABEL = re.compile(r"^location\s*:", re.I)
_AVAILABILITY_LABEL = re.compile(r"^availability\s*:", re.I)
_RESUME_LABELS = (
    _LOCATION_LABEL,
    re.compile(r"^technologies\s*:", re.I),
    re.compile(r"^(?:r[eé]sum[eé]|cv|linkedin|email|contact info)\b[^:\n]{0,20}:", re.I),
)
# 5) a person who says they are looking for work (issue 135): "Immediate Joiner - 12 years - ... - Looking Remote only jobs" with "My Resume:" under it. The first line
#    must say it ("immediate joiner", "open to work", "looking for ... jobs/roles/opportunities", plural: a company looking for "a job board developer" is not it) AND
#    one more thing must say it is a person: a resume or CV line in the first lines, or years of experience stated BEFORE that phrase ("8 years, looking for roles";
#    "Looking for roles at Acme? 3 years required" is a job). And no hiring cue anywhere.
# A resume or CV line only: an employer gives an e-mail address or a LinkedIn page too, so those are not a sign of a person (issue 135 review).
_RESUME_LINE = re.compile(r"^(?:my\s+)?(?:r[eé]sum[eé]|cv)\b[^:\n]{0,20}:", re.I)
_LOOKING_FOR_WORK = re.compile(r"\bimmediate joiner\b|\bopen to work\b|\blooking\s+(?:for\s+)?(?:[\w-]+\s+){0,4}(?:jobs|roles|opportunities)\b", re.I)
_YEARS = re.compile(r"\b\d{1,2}\+?\s*(?:years?|yrs?)\b", re.I)


def is_candidate_profile(text: str) -> bool:
    """True when the plain-text post is a person's profile rather than a job. See the rules above."""
    lines = text.split("\n")
    head = lines[:8]
    if any(_RELOCATE_LABEL.match(line) for line in head):
        if sum(any(label.match(line) for line in head) for label in _RESUME_LABELS) >= 2:
            return True
    if _SEEKING_WORK.match(lines[0]) and not _HIRE_CUE.search(text):
        return True
    # 4) a freelancer's availability ad: an "Availability:" label, two resume labels ("Location:", "Technologies:", a resume or e-mail line) and no
    #    hiring cue (issue 124). Location and availability alone are not enough: a terse employer post can carry both.
    if any(_AVAILABILITY_LABEL.match(line) for line in head) and not _HIRE_CUE.search(text):
        if sum(any(label.match(line) for line in head) for label in _RESUME_LABELS) >= 2:
            return True
    looking = _LOOKING_FOR_WORK.search(lines[0])
    if looking and not _HIRE_CUE.search(text):
        if any(_RESUME_LINE.match(line) for line in head) or _YEARS.search(lines[0][: looking.start()]):
            return True
    return any(_INTRO.match(line) for line in lines[:2]) and not _HIRE_CUE.search(text)


# 1) A comment that is a remark, not a post (issue 135): about the thread, the market or hiring in general, or says it is not hiring. Conservative on purpose (a miss costs a
# row on the page, a wrong drop costs a job): at most REMARK_CHARS characters, no pipe in the first line (a header is a post), a signal, and NO cue of a real job anywhere.
REMARK_CHARS = 500
_REMARK_SIGNAL = re.compile(
    r"\b(?:this|the) thread\b|\bjob (?:market|postings?|posts)\b|\bwho wants to be hired\b|\brecession\b|\b(?:not|dont|don['’]t|no longer)\s+hiring\b", re.I
)
_JOB_CUE = re.compile(
    r"\bwe(?:['’]re| are)\s+(?:\w+\s+)?(?:hiring|looking|seeking)\b|\b(?:is|are)\s+(?:currently\s+|now\s+)?(?:hiring|looking|seeking)\b|"
    r"(?:^|[.!?:]\s+)hiring\b|\b(?:currently|now|actively)\s+hiring\b|\bto hire\b|"   # "Hiring backend engineers, not hiring contractors": an opener is a job
    r"\b(?:apply|salary|equity|requirements|responsibilities|visa|benefits)\b|"
    r"\bfull[- ]?time\b|\bsend (?:your |us your )?(?:cv|resume)\b|\bjoin (?:us|our)\b",
    re.I,
)


def is_remark(text: str) -> bool:
    """True when the plain-text comment is a remark about the thread, the job market or hiring in general, or says its author is not hiring. See the rules above."""
    text = text.strip()
    if len(text) > REMARK_CHARS:   # an empty text has no signal, so it is never a remark
        return False
    if "|" in text.split("\n", 1)[0]:
        return False
    return bool(_REMARK_SIGNAL.search(text)) and not _JOB_CUE.search(text)


EMPTY_POST_CHARS = 40  # a post shorter than this that gives fewer than two facts is not a job (issue 115)


def job_facts(job: Job) -> int:
    """How many of these the post gave: a named company (`Unknown` and empty are not), a role, a location, a technology, a job link."""
    named = job.company.strip().casefold() not in ("", "unknown")
    return sum([named, bool(job.role), bool(job.location), bool(job.stack), bool(job.url)])


def is_empty_post(job: Job) -> bool:
    """True for a comment that is not a job because it has almost no text and gives almost no facts ("India", ".", a single word). Length and
    facts are both needed: "Acme | Dev | Berlin" is 19 characters and three facts, a real one-line post; a long post with one fact is a job the
    parser read badly, which must stay visible in the data. Characters are counted after whitespace is collapsed."""
    return len(" ".join(job.raw_text.split())) < EMPTY_POST_CHARS and job_facts(job) < 2


def _plausible_company(name: str) -> bool:
    """A short capitalised name that is not a place, a title, a contract term, a pronoun, a role word, a technology or a call to action. A
    company that is also a technology ("Swift", "Redis") is refused too: unknown is better than a wrong name with a Show HN lookup of its own."""
    return (
        name != "Unknown" and len(name.split()) <= 5 and name[:1].isupper() and _is_a_company_name(name) and not _is_place(name)
        and not _is_title_only(name) and not _NOT_PLACE.search(name) and not _LOCATION_KEYWORD.search(name)
        and not _NOT_A_NAME.match(name) and not _PAY_TERM.match(name) and not _STACK_RE.search(name) and name.lower() != "go"
    )


def _company_after_dash(first_line: str) -> str | None:
    """"AI Software Engineer - Kernal AI (Remote, US)": the company follows the dash, up to the next comma, parenthesis or colon."""
    parts = _DASH.split(first_line, maxsplit=1)
    if len(parts) < 2:
        return None
    name = _clean_company(_COMPANY_END.split(parts[1], maxsplit=1)[0])
    return name if _plausible_company(name) else None


def _company_on_second_line(text: str) -> tuple[str, str | None] | None:
    """A title on the first line and "Klara Systems | link | Remote (EST) | Full-time" on the second: the company, and the place from that line."""
    lines = text.split("\n")
    segments = [s.strip() for s in lines[1].split("|") if s.strip()] if len(lines) > 1 else []
    if len(segments) < 2:
        return None
    found, _role, location = _parse_pipe_line(segments)
    name = _clean_company(found)
    return (name, location) if _plausible_company(name) else None


def _parse_prose(text: str, first_line: str) -> tuple[str, str | None, str | None]:
    """A first line without a pipe: the company is the words before the first cut, unless those words are not a company."""
    company = _guess_company(first_line)
    if _PLACES.fullmatch(text.strip()):  # the whole post is "India": a place is no company
        return "Unknown", None, company
    if _NOT_A_NAME.match(company):  # "Apply here: ...": the real header can be one of the next lines ("Name | Role | Place")
        for line in text.split("\n")[1:4]:
            header = [x.strip() for x in line.split("|") if x.strip()]
            if len(header) >= 2:
                found, role, location = _parse_pipe_line(header)
                return _clean_company(found), role, location
        return "Unknown", None, None
    if _is_title_only(company):  # "DevOps Engineer" on its own line: the title, and no company unless the first two lines name it
        named = _company_after_dash(first_line)
        if named:
            return named, company, None
        second = _company_on_second_line(text)
        if second:
            return second[0], company, second[1]
        return "Unknown", company, None
    return company, _prose_role(first_line), None


# A post whose first line is a title leaves the company "Unknown"; one of the next three lines can still name it: "Kaveronix is looking for experienced
# Software Engineers ...". Only a capitalised name of one to four words, followed by "is/are looking/hiring/seeking". A name is refused when ANY of
# its words is a pronoun, a role word (_ROLE: "Backend Engineers", "Full Stack Engineers") or a generic noun from the list below ("Companies are
# hiring", "Founders are looking"): a post then stays Unknown, which is better than a wrong company with a Show HN lookup of its own.
_NAMED_IN_TEXT = re.compile(
    r"^(?P<name>[A-Z][\w&.'’-]*(?:\s[A-Z][\w&.'’-]*){0,3})\s+(?:is|are)\s+(?:currently\s+|now\s+)?(?:looking|hiring|seeking)\b"
)
_NOT_A_COMPANY_WORD = {
    "we", "i", "you", "they", "it", "this", "that", "there", "here", "our", "the", "a", "an", "who", "what", "if", "all", "some", "many", "several",
    "applicants", "candidates", "people", "everyone", "anyone", "recruiters", "team", "teams", "companies", "company", "startups", "startup",
    "employers", "employer", "founders", "jobs", "job", "roles", "role", "positions", "position", "openings", "hiring", "managers", "agencies",
    "organizations", "organisations", "businesses", "clients", "customers", "users", "folks", "others", "friends", "colleagues",
}


def _is_a_company_name(name: str) -> bool:
    return not _ROLE.search(name) and not any(word.lower() in _NOT_A_COMPANY_WORD for word in name.split())


def _company_named_in_text(text: str) -> str | None:
    for line in text.split("\n")[1:4]:
        match = _NAMED_IN_TEXT.match(line)
        if match and _is_a_company_name(match.group("name")):
            return match.group("name")
    return None


def parse_comment(comment_id: int, html: str) -> Job:
    text = html_to_text(html)
    first_line = text.split("\n", 1)[0] if text else ""
    segments = [s.strip() for s in first_line.split("|") if s.strip()]

    if len(segments) >= 2:
        company, role, location = _parse_pipe_line(segments)
        company = _clean_company(company)
    else:
        company, role, location = _parse_prose(text, first_line)

    if company == "Unknown":
        company = _clean_company(_company_named_in_text(text) or "")
    remote = _extract_remote(text, first_line)
    return Job(
        comment_id=comment_id,
        company=company,
        role=role,
        location=location,
        remote=remote,
        work_mode=_extract_work_mode(first_line, remote),
        stack=extract_stack(text),
        url=extract_url(html),
        raw_text=text,
    )
