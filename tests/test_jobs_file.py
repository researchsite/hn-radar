"""The committed jobs file holds openings only: the browser match (site/hn-jobs/hn-fit.js) does not filter profiles."""

import json
from pathlib import Path

from hnradar.models import Job
from hnradar.parse import is_candidate_profile

JOBS = Path(__file__).resolve().parent.parent / "data" / "jobs.json"


def test_the_committed_jobs_file_has_no_candidate_profile_posts():
    jobs = [Job.model_validate(j) for j in json.loads(JOBS.read_text(encoding="utf-8"))]
    # 50724367 ("Immediate Joiner - 12 years - ... - Looking Remote only jobs", with a resume link) is named by the rule of issue 135 and is still in the file until the data
    # refresh that follows that PR; the refresh removes it and this set becomes empty again. Any other candidate fails here.
    known_until_the_next_refresh = {50724367}
    assert {j.comment_id for j in jobs if is_candidate_profile(j.raw_text)} <= known_until_the_next_refresh
