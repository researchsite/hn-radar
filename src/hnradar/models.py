from typing import Literal

from pydantic import BaseModel, Field


class LinkCheck(BaseModel):
    """What a link-reputation lookup said about a job link (issue 27). `clean` means "no known reports" on `checked_at`, never "safe": a page can
    turn bad later, and a service that has seen nothing says nothing. `unknown` is a normal answer and carries its reason."""

    status: Literal["clean", "suspicious", "malicious", "unknown"]
    source: Literal["urlscan"]
    checked_at: str = Field(min_length=10)  # ISO 8601, UTC
    # The link that was checked, as it was sent (no query except a job id). A verdict is about this link only: whoever reads it compares it with the job's own link.
    link: str = Field(min_length=1)
    # The page a reader can open to see the evidence: only a urlscan.io result page is accepted, whatever the file says.
    report_url: str | None = Field(default=None, pattern=r"^https://urlscan\.io/result/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/$")
    reason: str | None = None
    # Where the link landed (issue 130): the host of urlscan's `page.url`, set only when it differs from the host of `link`; never a path, query or port.
    final_host: str | None = Field(default=None, pattern=r"^[a-z0-9._:-]{1,253}$")


class Job(BaseModel):
    comment_id: int
    company: str
    role: str | None = None
    location: str | None = None
    remote: bool | None = None
    # remote | hybrid | onsite | None. Next to `remote`, which is unchanged: it mirrors `remote` (true is remote, false is onsite, None is
    # not stated) except that "hybrid" is set when the header says hybrid without saying remote (issue 76). Files made before it have none.
    work_mode: Literal["remote", "hybrid", "onsite"] | None = None
    stack: list[str] = Field(default_factory=list)
    url: str | None = None
    raw_text: str
    closed: bool = False  # True only with evidence; False means "no evidence", not "open"
    closed_comment_id: int | None = None  # the poster's reply that says so
    # The "Who is hiring?" thread the post is under (issue 107): `month` is "YYYY-MM" from the thread title, `thread_id` its story id.
    # Both are optional so a file made before them still loads; the month is None, never guessed, when the title names none.
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    thread_id: int | None = Field(default=None, gt=0)
    # Written only by `hnradar check-links`; None means the link was not checked (no key, not asked, or the check failed), not that it is fine.
    link_check: LinkCheck | None = None


class ShowHNCandidate(BaseModel):
    story_id: int
    title: str
    points: int
    num_comments: int
    url: str | None = None
    # True when the story URL's host is the requested domain or a subdomain. It means "the story links
    # to that domain", not "the company posted it": a story on notion.so matches for any notion.so page.
    domain_match: bool = False


class ShowHNResult(BaseModel):
    query: str
    domain: str | None = None
    candidates: list[ShowHNCandidate] = Field(default_factory=list)
    total_hits: int
    truncated: bool
    low_confidence: bool
    # True when the requested domain is a shared or platform host (github.com, a job board, ...). Stories that
    # link to it are often other people's, so a domain match there is weak; low_confidence is also set.
    platform_domain: bool = False


class Language(BaseModel):
    name: str
    size_kb: int


class Repo(BaseModel):
    name: str
    description: str | None = None
    stars: int
    language: str | None = None


class Profile(BaseModel):
    username: str
    languages: list[Language] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    notable_repos: list[Repo] = Field(default_factory=list)


class MatchReason(BaseModel):
    kind: str  # language | topic | repo | remote
    text: str
    evidence: str  # the concrete repo, language or topic from the profile


class MatchJob(BaseModel):
    comment_id: int
    company: str
    role: str | None = None
    remote: bool | None = None
    work_mode: Literal["remote", "hybrid", "onsite"] | None = None  # as Job.work_mode (issue 76)
    url: str | None = None


class Match(BaseModel):
    rank: int
    score: int
    job: MatchJob
    reasons: list[MatchReason]


class MatchResult(BaseModel):
    username: str
    generated_at: str
    status: str  # ok | no_strong_matches
    matches: list[Match] = Field(default_factory=list)
