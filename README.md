# HN Radar

Turns the monthly Hacker News "Ask HN: Who is hiring?" thread into structured jobs, and matches them to a
GitHub user's public profile. It reads public data only and runs on your machine.

> **Qodo Hackathon 2026:** the submitted state is the tag [`hackathon-final`](https://github.com/researchsite/hn-radar/tree/hackathon-final). `main` continues after the 2 December 2026 deadline. To get the submitted state: `git clone --branch hackathon-final https://github.com/researchsite/hn-radar`

## Setup

What you do by hand, once. Everything else in this README is a command.

| Step | How | Needed for |
|---|---|---|
| Install Python 3.13+ and [uv](https://docs.astral.sh/uv/) | the commands below; `uv sync` then creates `.venv` and installs the locked dependencies | everything |
| Have an internet connection | | `fetch-hiring`, `showhn`, `fingerprint` (they read public Hacker News and GitHub data) |
| Install [Ollama](https://ollama.com/) and start it | open the Ollama app, or run `ollama serve` | `pulse`, `draft`, `radar` only |
| Download the default model | `ollama pull qwen2.5:7b` | `pulse`, `draft`, `radar` only (the other commands use no model) |
| Choose a GitHub username with several public repos | your own works | `fingerprint`, `match`, `draft`, `radar` |
| Optional: install [Node.js](https://nodejs.org/) 20+ | | the site's JavaScript tests (`uv run pytest` skips them without Node) |
| Optional: set `GITHUB_TOKEN` (a token with no scopes; never commit it) | | a higher GitHub rate limit for `fingerprint` |
| Optional: set `URLSCAN_API_KEY` (a free key from [urlscan.io](https://urlscan.io/); never commit it) | | `check-links` only; without it nothing is checked |

Install uv with its official installer (from the [uv installation page](https://docs.astral.sh/uv/getting-started/installation/), which also lists `pip install uv`, `winget install --id=astral-sh.uv -e` and other ways), then open a new terminal so `uv` is found:

```
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# macOS and Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# if you do not have Python 3.13 yet (any system)
uv python install 3.13
```

Then, from a clone of this repository:

```
uv sync
uv run hnradar --help
```

All commands below are run as `uv run hnradar <command>` from the repository root. Files are written under
`data/` (git-ignored where they contain per-user data).

## Commands

| Command | What it does | Writes |
|---|---|---|
| `fetch-hiring` | Fetches the latest "Who is hiring?" thread and parses each top-level post into a job (company, role, location, remote, work mode, stack, link). | `data/jobs.json` |
| `check-links` | Opt-in: sends each job's link to urlscan.io as an unlisted scan and stores what it found in `link_check` (needs `URLSCAN_API_KEY`). | `data/jobs.json` |
| `check-refresh <file>` | Checks a freshly fetched jobs file against `data/jobs.json` (enough jobs, no duplicate ids, not an older month, no loss inside one month). Exit 1 means it must not replace the current file. | nothing |
| `showhn <company>` | Finds up to 5 candidate Show HN stories for a company, domain matches first. | nothing |
| `fingerprint <user>` | Summarises a public GitHub user's languages, topics and notable repos. | `data/profiles/<user>.json` |
| `match <user>` | Scores the jobs against the user's profile and shows the top 3, each with reasons. | nothing |
| `pulse <story_id>` | Groups a Show HN story's top-level comments into pros, bugs and asks; every item cites its comment ids. Needs Ollama. | `data/pulse/<story_id>.json` |
| `draft <user>` | Writes a 5-line outreach note to the best-matched company, citing one user-reported problem. Needs Ollama. | nothing |
| `radar <user>` | The whole path from a username: fingerprint, match, Show HN, pulse, draft. Needs Ollama. | nothing (a file only with `--out`) |

### fetch-hiring

```
uv run hnradar fetch-hiring                 # whole thread, writes data/jobs.json, prints a table
uv run hnradar fetch-hiring --limit 20 --out data/cache/quick.json   # first 20 posts only (quick test, kept out of git)
uv run hnradar fetch-hiring --out other.json
uv run hnradar fetch-hiring --json          # print JSON instead of a table (writes a file only with --out)
uv run hnradar fetch-hiring --keep-previous-below 100   # keep last month's jobs until the newest thread has 100 jobs (default 150, 0 is off)
uv run hnradar fetch-hiring --check-links   # the monthly refresh: fetch, then check the links with urlscan.io in the same run (see check-links below)
uv run hnradar fetch-hiring --check-links --allow-unchecked   # go on without error when there is no URLSCAN_API_KEY (the links stay unchecked; it says so)
```

Without `--out` the command writes `data/jobs.json`, which is committed (the careers site reads it), so a limited run would replace the full file: pass `--out` for every experiment, and undo a slip with `git checkout data/jobs.json`. In the table, `-` means the post names no role and `?` means it does not say whether the job is remote.

Each job also records the thread it is under, which is not read from the post: `month` (such as `2026-12`) comes from the thread title, and `thread_id` is the Hacker News story id of that "Who is hiring?" thread. Both are empty in a file made before they existed, and `month` stays empty when the title names no English month (it is never guessed from a date).

Early in a month the newest thread is thin (a thread had 43 comments on its first day against 376 for the month before). So `fetch-hiring` also keeps the previous month's jobs while the newest thread has fewer than 150 jobs: it fetches the thread of the calendar month before and writes both, newest month first, each job with its own `month` and `thread_id`. At 150 jobs or more it writes the newest month only. Change the number with `--keep-previous-below N`; 0 turns it off. `--limit` is a quick test of the newest thread and never adds the previous month. If the previous thread cannot be fetched the command stops with an error and writes no file. If there is no thread for the month before, it writes the newest thread alone and says why on stderr. If two threads carry the month before, it uses the newest and names the others on stderr.

Posts by people looking for work (not hiring) are skipped and counted (`Skipped N candidate profile(s)`), and so are comments with almost no text and too few facts to be a job, such as one that says only a place (`Skipped N posts with almost no text`), and so are remarks that are not job posts: a comment about the thread, the job market or hiring in general, or one that says its author is not hiring, with no header and no sign of a job (`Skipped N remarks that are not job posts`). So `--limit 20` can give fewer than 20 jobs.

Run it once a month, or after a parser change, to refresh `data/jobs.json`. HN responses are cached in
`data/cache/`. If the cache cannot be written, the command still finishes and prints one
warning on stderr; a failed HN request is still an error.

### check-links

```
uv run hnradar check-links                   # checks the link of every job in data/jobs.json and writes link_check into it
uv run hnradar check-links --out checked.json --workers 2
uv run hnradar check-links --no-cache        # check every link again (results are kept for 14 days)
uv run hnradar check-links --max-wait 30     # wait at most 30 minutes for the quota (default 180; 0: stop at the reserve)
```

This command is **opt-in** and sends data to a third party: every job link goes to [urlscan.io](https://urlscan.io/) as an `unlisted` scan, without its query string
(except a job-id parameter such as `gh_jid`, which can be what picks the job, and only when its value looks like a job id: a number, a short code like `R-12345`, or a UUID;
a token has none of those shapes, so it is never sent. Every other parameter is tracking, or can be a token, and is dropped),
and urlscan's scanner visits the page. We never fetch a link from a post ourselves. Set `URLSCAN_API_KEY` first (a free key; the command never prints it, and without it
nothing is checked, nothing is written and the exit code is 0). A scan takes 10 to 30 seconds; `--workers` (1 to 8, default 4) checks several at once.

**The quota decides how long a run takes.** A free key allows 60 unlisted scans a minute, **100 an hour** and 1000 a day, so a first run on about 280 links takes roughly **three hours**
whatever `--workers` is, and a month later is much less because of the 14-day cache. You do not have to watch it or run it again: the command reads your quota
(`GET /api/v1/quotas`) before it sends a scan, **waits while 10% or less of any window is left**, looks again (every 5 seconds for the minute, 60 for the hour, 300 for the day),
and goes on by itself when the quota is back. It says what it is waiting for, and again every five minutes. A 429 that still comes (the key is used elsewhere too) is waited out for
the seconds urlscan gives and that link is tried again, twice; a 429 on the *result* of a scan that was already sent pauses every worker for the whole time urlscan gives (within `--max-wait`) and then asks for that same scan again, it never sends the link a second time, and if it keeps coming the run stops like for any rate limit.
`--max-wait MINUTES` (default 180; 0 means never wait and stop at the reserve) is the longest it waits for one window: the last wait is cut to the time that is left, so it never goes past the limit,
and past it the run stops as for any limit, saves what it has, and says when to run it again. If the quota cannot be read, the run says so once, goes on without a count (a 429 is still waited out),
and tries to read it again a minute later. A link answered from the cache costs no quota. One thing the gate cannot do: a scan that was allowed a moment before another worker got a 429 is still sent
(at most one per worker, each costing one unit of quota, and a 429 on it is waited out like any other).

Each job gets `link_check`: `status` is `clean`, `suspicious`, `malicious` or `unknown`, `link` is the link that was checked, and the urlscan report page is `report_url`. A check is about
the link it names: if a job's link has changed (or it has none), its saved check is dropped, even when the new check fails. **`clean` means "no known reports"
on the day of the check, not that a page is safe**: a page can turn bad later, so a result is reused for only 14 days. The status is read from urlscan's overall verdict;
its machine-learning-only flag is not a finding. `unknown` is a normal answer and carries a reason: urlscan has no verdict for some pages, and urlscan sometimes removes a scan (HTTP 410, `urlscan.io removed this scan`): that is a final answer, kept for the 14 days like any other, so the link is not sent again and the run does not fail. A rejected key, or a rate limit that outlasts the waiting described above, stops the run (the links already
checked are kept and cached); a link that fails is named and the others go on; neither is ever recorded as `clean`. Exit code 1 when any link failed or the run stopped.
A **link shortener** (`bit.ly`, `youtu.be`, `grnh.se`) is sent like any other link: urlscan's scanner follows the redirect (our own code never does, and the only host it ever requests is `urlscan.io`), and the verdict is the one of the page the short link led to. When that page is on another host than the link, `link_check.final_host` records the host (never the path or the query: a redirect can carry a token, and the file is public). **The limit:** a short link's target can change, and a page can show a scanner something else than it shows a person, so a verdict on a short link is a snapshot of one day and weaker than one on a direct link. Short links are kept in the cache for the same 14 days.
**Ctrl-C** is safe: the links not started are cancelled and never sent, the checks already running (at most `--workers`) finish, what was checked is saved, and the exit code is 130.
Run the command again to go on, because the links already checked come from the cache.

Run `check-links` **after** `fetch-hiring` (or use `fetch-hiring --check-links`, which does both in one run, with the same defaults: 4 at a time, up to 3 hours of waiting for the quota, and without a key it stops with exit code 1 unless you add `--allow-unchecked`): a refresh writes the jobs file without `link_check`, and the command puts it back. The index build (`site/tools/build_careers_index.py`) **refuses a file where more than 5% of the links have no link check**, so a forgotten run cannot reach the site without a word; `--allow-unchecked` builds anyway and says so. Results from the last 14 days come from the cache
(`data/cache/`), so the second run only scans links that are new or older than that.

### showhn

```
uv run hnradar showhn Acme
uv run hnradar showhn Acme --domain acme.com   # story URLs on that domain rank first
uv run hnradar showhn Acme --json
```

Prints a "low confidence" note when no story URL matches the domain. It also flags a platform domain
(github.com, notion.so, a job board, a form host): stories that link to it may belong to someone else, so
the result has `platform_domain: true` and `low_confidence: true`.

The check errs on the side of flagging. A company's own page on a platform (`acme.github.io`,
`acme.notion.site`) is flagged, and so is a company that is itself a listed platform (`substack.com`). The
list in `showhn.py` is a start: a platform that is not listed is treated as an ordinary domain.

### fingerprint

```
uv run hnradar fingerprint octocat
uv run hnradar fingerprint octocat --out-dir data/profiles
```

A user with no public repos gets an empty profile. Profiles are per-user data: keep them out of git and do
not publish them.

### match

```
uv run hnradar match octocat                  # needs data/jobs.json and data/profiles/octocat.json
uv run hnradar match octocat --json
uv run hnradar match octocat --jobs data/jobs.json --profiles-dir data/profiles
```

Run `fingerprint` first. `match` reads the committed `data/jobs.json`, so it works on a fresh clone; `fetch-hiring` refreshes the jobs. Scoring is deterministic: language matches 20 points each, topic
matches 10, a remote bonus of 5 only when something else matched, capped at 100. Ties go to the newer post.
The command exits with an error if the profile is missing, malformed, belongs to another user, or if two
profile files differ only by letter case.

`No strong matches for <user> in N jobs.` is a result, not an error: no job matched strongly enough. It happens with a small jobs file (run the full `fetch-hiring` first, not a `--limit` run) or a user with few public repos. Try a GitHub username that has several repos in languages the jobs mention.

### draft

```
uv run hnradar draft octo                          # needs a profile and data/jobs.json; uses a saved pulse if there is one
uv run hnradar draft octo --model qwen2.5:7b --pulse-dir data/pulse
```

Tries the 10 best matches in order, and prints which line cites which comment. A match is used only if its job link has a domain that is not a platform
host, a Show HN links to that domain, and the thread has a `pulse` "bug" whose cited comments are all in the
thread. If none qualifies it prints `No cited problem found` with the reason per company and writes no draft
(exit 0). The note says "a Show HN that links to ..." because a link does not show the company posted it.
Under the note it prints the repo description, each cited comment (cleaned, cut to 300 characters) and its HN
link. Lines 1, 3, 4 and 5 of the note are fixed sentences built from the facts: the greeting uses the GitHub username (never a first name), and line 3 states only the repo's name, language and description. Only line 2, what users reported, is written by the model, and it is held to the problem and the comments it cites: one sentence, no link or address, and no number that is in none of them. Read the evidence before you send anything: line 2 can still word what users said loosely, and nothing here judges whether your repo is a good fit. Nothing is sent. A careers subdomain (`jobs.acme.com`) is searched as given and may find no story. A company's own page on a
platform (`acme.github.io`) and a company that is itself a listed platform are skipped on purpose: the safe
side, not a solved case. If the 10 best matches give no draft, it says lower-ranked matches were not checked.

If `draft` or `radar` stops with `Error: ... model output was invalid after 2 attempts: ...` (for example `the sentence must list the ids of its comments`), the citation check rejected the model's text and no draft was written (`radar --out` still saves a file, with `status: failed` and the step). That is the check doing its job, not a broken install. A small model does not give the same answer every time, so run the command again, try a larger model (`ollama pull qwen2.5:14b`, then `--model qwen2.5:14b`; it needs more memory than the default and is about a 9 GB download, and it may pass the check), or try another GitHub user. A draft is not guaranteed for every user.

Two other errors come from Ollama itself. `cannot reach Ollama at <url>; is it running?` means Ollama is not running: open the Ollama app or run `ollama serve`. `Ollama returned HTTP <status> for model <name>: <reason>` ends with Ollama's own reason, so read it. A reason about the model not being found means it is not installed: run `ollama pull <name>` and try again. A reason about running out of memory means the model does not fit: close other models or apps, or use the default `qwen2.5:7b`, then run it again. On the test machine, `radar` with `qwen2.5:14b` sometimes stopped on its first run with `HTTP 500 ... CUDA error: out of memory` and the same command passed when it was run again (the count is in [docs/fresh-setup-check.md](docs/fresh-setup-check.md); the cause was not investigated). For any other reason, read it and run the command again: a model run can fail once and pass on the next try. If it keeps failing, the reason is Ollama's to explain.

### radar

```
uv run hnradar radar octo                          # username only: fingerprint, match, Show HN, pulse, draft
uv run hnradar radar octo --json --out radar.json  # JSON to stdout and to a file (about one person: keep it private)
uv run hnradar radar octo --limit 5 --depth 15     # look for 5 drafts, going down at most 15 matches (defaults 3 and 10)
```

`radar.json` is in `.gitignore` so it is not committed by accident; if you pick another file name, keep it out of git yourself.

The end-to-end run, using the same functions as the single commands. It prints one progress line per step on stderr, then the companies it looked at. Expect a few minutes. This is one measurement on one machine, not a typical figure: a single run with `qwen2.5:14b` took about 2.5 minutes (the `pulse` step 93 s, `draft` 30 s), and yours will differ. A quiet terminal between progress lines is not a hang. It goes down the best matches, a few at a time, until it has `--limit` drafts (default 3) or has looked at `--depth` matches (default 10), so a company far down the list can still get a draft; a run that finds its drafts in the top matches looks no further. For each company: fit reasons, the Show HN story that links to the job link's domain, the problem users reported with its comment ids, and a 5-line draft with its evidence. A company with no such story, no cited problem or no matched repo is listed with the reason and gets no draft; the run is then `partial`, and when the depth ran out first it says that lower-ranked matches were not checked. A user with no public repos or no strong match gets a friendly message (exit 0). A step that fails (GitHub, HN, the model) or a jobs file that is missing or unreadable stops the run with `Error: radar stopped at step '<name>': ...` and exit 1; no companies are shown, and `--out` records `status: failed` with the step. A saved pulse (`data/pulse/<story_id>.json`) is used instead of asking the model. A real run is in [docs/radar-example.md](docs/radar-example.md). Nothing is sent.

## Careers site

`site/hn-jobs/` is a static site (job explorer, company directory, "Check yours" with a GitHub username box that matches in the browser). It is built from `data/jobs.json` and published into the RawWeights site by a local script; everything about it, the data build order and the checks are in [site/README.md](site/README.md). The monthly refresh, in order:

```
uv run hnradar fetch-hiring --check-links
powershell -File site/_private/sync-dev-assets.ps1
uv run python site/tools/build_showhn_data.py
uv run python site/tools/build_pulse_data.py      # needs Ollama
uv run python site/tools/build_signals_data.py
uv run python site/tools/build_careers_index.py
powershell -File site/_private/publish-to-site.ps1  # dry run; -Apply to copy
```

### Scheduled refresh (Windows)

`scripts/refresh-data.ps1` does the first six lines for you and stops there. It fetches into a scratch file, runs `hnradar check-refresh`, and only when the check passes
puts the file on a `data/refresh-<date>` branch and builds the site data. It never commits, pushes or publishes: you review the branch, open the PR and publish as before.
A failed check leaves `data/jobs.json` untouched, and the log is in `logs/refresh-<time>.log`. Try it with `-DryRun` (fetch and check only), then schedule it in a clone of its own:

```
schtasks /Create /TN HNRadarRefresh /SC WEEKLY /D MON /ST 09:00 /TR "powershell -NoProfile -ExecutionPolicy Bypass -File \"C:\path to\clone\scripts\refresh-data.ps1\""
```

It refuses to start (exit 2) when the checkout is not on `main`, has changed tracked files, has no `site/_private/sync-dev-assets.ps1` (git-ignored: copy the `site/_private` folder into a fresh clone), or another run is active. Links are checked only when `URLSCAN_API_KEY` is set in the task's environment.

## Typical session

```
uv run hnradar fetch-hiring
uv run hnradar fingerprint octocat     # use your own GitHub username
uv run hnradar match octocat
```

## Tests

```
uv run pytest
node --test site/tests/hn-ai.test.js site/tests/hn-draft.test.js site/tests/hn-fit.test.js site/tests/hn-github.test.js site/tests/hn-linkcheck.test.js site/tests/hn.test.js site/tests/og-images.test.js     # the site's JavaScript (pytest also runs it when node is installed)
```

Node 20+ is needed for the `node` line. With Node installed, `uv run pytest` reports 1 skipped test on Windows: a file-permission check that does not apply there. Without Node, the JavaScript tests are skipped as well.

GitHub Actions runs both on every pull request and on `main` (`.github/workflows/tests.yml`). A green run means those tests passed on a clean Linux machine; the review gate and the real-data run are separate.

## Third-party licences

Every Python package in `uv.lock`, which is what `uv sync` installs (the test tools included), with the licence each one declares in its own package metadata (read on 28 Nov 2026). `httpx`, `pydantic` and `typer` are the direct runtime dependencies and `pytest` and `respx` the direct development ones; the rest are pulled in by them.

| Package | Licence |
|---|---|
| `httpx` (direct) | BSD-3-Clause |
| `pydantic` (direct) | MIT |
| `typer` (direct) | MIT |
| `pytest` (direct, development) | MIT |
| `respx` (direct, development) | BSD-3-Clause |
| `pluggy`, `iniconfig`, `pydantic-core`, `anyio`, `h11`, `rich`, `markdown-it-py`, `mdurl`, `annotated-types`, `annotated-doc`, `typing-inspection` | MIT |
| `httpcore`, `idna` | BSD-3-Clause |
| `pygments` | BSD-2-Clause |
| `colorama` | BSD (declared as a classifier, no version) |
| `shellingham` | ISC |
| `typing-extensions` | PSF-2.0 |
| `packaging` | Apache-2.0 OR BSD-2-Clause |
| `certifi` | MPL-2.0 |

`certifi` (installed by `httpx`) is the only package under the MPL-2.0, a file-level licence: it asks that changes to certifi's own files be shared. This project installs certifi as published, does not modify it and does not copy it into this repository. A repository scan listed it as a licence type to be aware of, not as a vulnerability.

## Licence

HN Radar is released under the [MIT licence](LICENSE).

## How this was built

HN Radar was built in public as a small "software factory", with AI doing most of the typing and a person deciding and checking:

- **Tickets first.** Every change starts as a GitHub issue with the result, acceptance criteria and edge cases written before any code.
- **Claude Code wrote the code and tests**, working from the ticket and the rules in [AGENTS.md](AGENTS.md). One early change (PR #9) was written by a local agent run through `scripts/agent-poll.ps1`. The author ran every command, read the output, pushed and merged. No pull request was merged without that.
- **Qodo reviews every pull request**, and a local `qodo review` runs before the push. A pull request into `main` is not merged while a valid High or Medium finding is open. A finding is fixed, or dismissed by the author with evidence (a few were dismissed as false positives, and the PR says why).
- **Tests are the proof.** A change ships edge-case tests, and the pull request description shows a table of every input, limit and upstream call with the test that covers it, or `N/A` with a reason. GitHub Actions runs the test suite on a clean machine for every pull request.
- **Real data, not only mocks.** The parser and the site were run against the live "Who is hiring?" thread and the output was read before merging.
- **A stranger can follow the README.** The setup was checked several times from a clean clone, each time by a new AI session that was told to use only the README, and each gap it found in the README was fixed. [docs/fresh-setup-check.md](docs/fresh-setup-check.md) has the prompt to repeat the check, what each pass found, and what is still open or was not proven.

The decisions and the Qodo findings are in this repository's closed issues and pull requests; the day-by-day replies are in the [Qodo Hackathon 2026 discussions](https://github.com/orgs/qodo-hackathon/discussions).

## Contributing

See [AGENTS.md](AGENTS.md) for the quality gate and review rules.
