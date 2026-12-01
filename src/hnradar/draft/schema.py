from pydantic import BaseModel, Field

LINES = 5
MAX_LINE_CHARS = 300
MAX_CLAIM_CHARS = 250  # the one sentence a model writes (line 2)


class DraftLine(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_LINE_CHARS)
    comment_ids: list[int] = Field(default_factory=list)  # rule 1: a line about what users said lists its comments


class ModelClaim(BaseModel):
    """The only shape accepted from the model (rule 2): one sentence, line 2 of the note, and the comments it comes from."""

    text: str = Field(min_length=1, max_length=MAX_CLAIM_CHARS)
    comment_ids: list[int] = Field(default_factory=list)


class ModelDraft(BaseModel):
    """The assembled note: exactly five lines (four fixed ones and the model's sentence), checked by write._check."""

    lines: list[DraftLine] = Field(min_length=LINES, max_length=LINES)


class Evidence(BaseModel):
    comment_id: int
    text: str  # plain text of the cited comment, cut to MAX_EVIDENCE_CHARS
    url: str


class DraftResult(BaseModel):
    username: str
    company: str
    domain: str
    story_id: int
    repo: str
    repo_language: str | None = None
    repo_description: str | None = None  # printed so the person can check what the draft says about the repo
    model: str
    lines: list[DraftLine]
    evidence: list[Evidence]
