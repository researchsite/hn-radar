# HN Radar site

The web pages for HN Radar. Plain HTML, CSS and JavaScript, no build step and no server. This folder is kept separate from the hackathon work on purpose: it is built here so every change goes through the normal pull request and review flow, then it is **copied into the RawWeights site** (the pages in `/hn-jobs/`; the CSS and JS go to the site's `/includes/`, data, pictures and videos to its shared `/data/` and `/images/` folders; the copy script does the rewiring, see below).

Only public build-time data is shown (`data/jobs.json`, later pulse and Show HN data). Per-user data (GitHub profile, match, draft) is never published or stored here: see [AGENTS.md](../AGENTS.md) rule 5.

## Layout

```
site/
  README.md              this file (committed)
  hn-jobs/               THE deployable folder
    index.html           job explorer (search, filters, detail view; a month filter, badge and row when the file holds two or more months, issue 112)
    insights.html        top technologies, remote and hybrid share, what posts leave out
    company.html         without ?job=: directory of every company with a teaser and a search box;
                         with ?job=<comment_id>: that company's hiring post, Show HN posts, pulse (issue 41)
    journey.html         placeholder: coming soon (issue 31)
    check.html           Check yours: type a GitHub username to see the fit in the browser, or load the radar.json that `hnradar radar USER --out radar.json` made on your own computer (issues 31, 56)
    hn.css, hn.js        shared styles and helpers (text cleaning, safe links, designed states); hn.js holds PATHS
    hn-fit.js            profile and match logic for the browser: a port of fingerprint.py and match.py (no DOM, no network); the Python code is the reference (issue 56)
    hn-draft.js          the five-line note: the rules (a port of draft/write.py), the facts for a model, a fixed template and the check for the one sentence a model may write; no DOM or network (issue 57)
    hn-ai.js             asks Chrome's built-in model (the Prompt API) to reword line 2, on this computer; the API is passed in, so Node tests use a fake
    hn-github.js         the one request the page makes for a person: their public repos from api.github.com (no storage; fetch is passed in, so Node tests drive every failure)
    data/jobs.json       dev copy of ../../data/jobs.json (git-ignored, refreshed by the sync script)
    images/, videos/     pictures and videos used by the pages (committed; video names start with hn-jobs-)
    pagefind/            jobs-only search index, built by tools/build_careers_index.py (git-ignored)
  tools/                 build_careers_index.py: builds that index (tested in tests/test_careers_index.py)
                         make_fit_golden.py: makes the shared test cases for hn-fit.js from the Python reference
  tests/                 hn-fit.test.js, hn-github.test.js, hn-draft.test.js, hn-ai.test.js, hn-linkcheck.test.js, hn.test.js, og-images.test.js: Node tests (node --test site/tests/hn-ai.test.js site/tests/hn-draft.test.js site/tests/hn-fit.test.js site/tests/hn-github.test.js site/tests/hn-linkcheck.test.js site/tests/hn.test.js site/tests/og-images.test.js); also run by uv run pytest when node is installed
  includes/, fonts/      dev copies of the live site's design system, nav, footer and fonts (git-ignored)
  favicon.svg, site.webmanifest, images/favicon-*.png   dev copies of the site's icons (git-ignored)
  _private/              local-only notes, templates, prompts and scripts (git-ignored; never committed)
```

Pages use the **same relative paths as on the live site** for the site's own files (`../includes/brand.css`, `../includes/rw-nav.js`, `../includes/rw-footer.js`). That is why `includes/` and `fonts/` sit next to `hn-jobs/` here: the page works unchanged in both places. Nothing from them is tracked in git.

### Where data, pictures and videos live: one variable
Pages never write a data, picture or video path themselves. They use `HN.paths` from `hn-jobs/hn.js`:

```js
var PATHS = { data: './data/', images: './images/', videos: './videos/', search: './pagefind/' };   // dev: inside hn-jobs/
```
```js
H.loadJSON(H.paths.data + 'jobs.json', ...)        // a picture: H.paths.images + 'diagram.png'
```

On the live site these are shared folders at the site root, so the move changes that one line to
`{ data: '../data/', images: '../images/hn-jobs/', videos: '../images/videos/', search: './pagefind/' }` and moves the files to match.
`site/_private/publish-to-site.ps1` does both (see "Moving"). To change the live layout later, change that line (and the table at the top of the script), nothing else.

| Kind | Dev (here) | Live site |
|---|---|---|
| Pages | `hn-jobs/` | `hn-jobs/` |
| `hn.css`, `hn.js`, `hn-fit.js`, `hn-github.js`, `hn-draft.js`, `hn-ai.js` | `hn-jobs/` | `includes/rw-hn.css`, `includes/rw-hn.js`, `includes/rw-hn-fit.js`, `includes/rw-hn-github.js`, `includes/rw-hn-draft.js`, `includes/rw-hn-ai.js` |
| Data (JSON) | `hn-jobs/data/` | `data/` |
| Pictures | `hn-jobs/images/` | `images/hn-jobs/` |
| Videos | `hn-jobs/videos/hn-jobs-<name>.mp4` | `images/videos/hn-jobs-<name>.mp4` |
| Search index (jobs only) | `hn-jobs/pagefind/` | `hn-jobs/pagefind/` (replaced on every publish) |

The CSS and JS are loaded by plain `<link>` and `<script>` tags, which cannot read a variable. So in the dev layout they stay in `hn-jobs/` (the folder is self-contained and nothing of ours sits in the git-ignored `includes/`), and the copy script moves them to the site's `includes/` as `rw-hn.css` / `rw-hn.js` and rewrites those two tags in the copied pages (`./hn.css` becomes `../includes/rw-hn.css`). It stops with an error if a page has no such tag.

### Company page: data it reads and how to test it
`company.html` with no `?job=` is the **company directory**: every post from `jobs.json` as a card (company, role, place, technologies, a teaser taken from the text after the post's first line), the best-documented first (a score of stated facts: technologies, role, place, remote, job link, post length; a sort option gives A to Z), 50 at a time, with a search box for name, role, place or technology (`?q=` presets it). It is not meant to repeat the job explorer: the explorer filters posts, this page is the entry to one company. Picking a card opens `company.html?job=<comment_id>`; an invalid or unknown id shows a note above the directory instead of a dead end.

`company.html?job=<comment_id>` reads three files, all through `H.paths.data` (so they move with the one variable):

| File | What | Produced by | Today |
|---|---|---|---|
| `jobs.json` | the hiring post | `hnradar fetch-hiring` | exists |
| `showhn/<comment_id>.json` | Show HN candidates for that job (`hnradar showhn --json` shape, `built/showhn_result.schema.json`) | not saved anywhere yet (gap 3 in issue 32) | missing: the page shows "not produced yet" |
| `pulse/<story_id>.json` | pros, bugs and asks for one Show HN thread (`planned/pulse.schema.json`) | `hnradar pulse` (issue 13, not built) | missing: the page shows "not produced yet" |

Jobs, Insights and Companies show a small status pill, "Job posts from Hacker News · Data last updated <date>", taken from the `Last-Modified` header of `jobs.json` (the day the file was copied after a crawl). The pill sits in a slot that already holds its height, so nothing moves when it appears; with no header it stays hidden. Every page uses the same wide wrapper (`rw-hn-wrap--wide`), so switching tabs does not change the width of the content.

Every state is designed: missing file ("not produced yet"), invalid file, no Show HN post (`no_show_hn`), low confidence, "5 of 813" when truncated, `not_enough_signal`. A pulse point without a valid HN comment id is never shown, and the page says how many were hidden (AGENTS.md rule 1).

Real Show HN data: run `uv run python site/tools/build_showhn_data.py` (see the build table below). To test pulse or odd cases with fixtures, copy files from `_private/schema/examples/` into `hn-jobs/data/pulse/` (or `showhn/`). `publish-to-site.ps1` publishes only an allowlist: `jobs.json`, `showhn-index.json`, `signals.json` and `showhn/<number>.json`. `pulse/<number>.json` is published too, so keep fixtures out of `hn-jobs/data/pulse/` and `hn-jobs/data/showhn/` (keep them elsewhere, or delete them before publishing).

### Building every data file, in order
Run from the repo root, in this order. Steps 3 to 6 read the dev copy `site/hn-jobs/data/jobs.json`, so the sync comes right after the fetch. Each step reads what the earlier ones wrote: `signals.json` (5) is built from the Show HN files (3) and the pulses (4), and the search index (6) from `jobs.json`; the publish script (7) refuses an index that is older than `jobs.json`.

| # | Data | Command | Output | Notes |
|---|---|---|---|---|
| 1 | Hiring posts, and their link checks | `uv run hnradar fetch-hiring --check-links` | `data/jobs.json` | monthly; network; needs `URLSCAN_API_KEY`; the first run on a month of links takes about three hours (urlscan's quota), and Ctrl-C is safe: run it again to go on |
| 2 | Dev copies | `powershell -File site/_private/sync-dev-assets.ps1` | `site/hn-jobs/data/jobs.json` and the site's includes and fonts | after every step 1 |
| 3 | Show HN, one file per job | `uv run python site/tools/build_showhn_data.py` | `site/hn-jobs/data/showhn/<comment_id>.json`, `showhn-index.json` | about 2 minutes, network. Skips jobs that already have a current file; `--limit 20` to try, `--refresh` to redo all. A failed lookup is listed and writes nothing |
| 4 | Pulse, one file per Show HN story | `uv run python site/tools/build_pulse_data.py` | `site/hn-jobs/data/pulse/<story_id>.json` | needs a local Ollama model (default `qwen2.5:7b`; `--model qwen2.5:14b` is slower and better) and the network. Picks, for each company, its 2 most commented Show HN stories that link to the company's own domain (`--per-company`, `--name-matches` adds name-only matches), summarises each once, skips stories that already have a file (`--refresh` redoes them, `--limit 5` to try). Several hiring posts of one company count as one company. Only stories saved in the Show HN files are considered (at most 5 per company), so a busy story ranked lower is not summarised. A thread with too few comments writes nothing (a refresh removes the old file); a failed story is listed; it stops after 3 failures in a row. One story by hand: `uv run hnradar pulse <id> --out site/hn-jobs/data/pulse/<id>.json` |
| 5 | Show HN and pulse of every job in one file, for the browser match | `uv run python site/tools/build_signals_data.py` | `site/hn-jobs/data/signals.json` | after steps 3 and 4 (and every refresh of them); no model, no search: it reads the saved files and fetches the threads of stories that have a pulse (cached). Fails without writing if a saved file is broken or a thread cannot be read. A job with no current Show HN file gets no entry (the page says "not checked") |
| 6 | Jobs search index | `uv run python site/tools/build_careers_index.py` | `site/hn-jobs/pagefind/` | after every step 2 (the publish script refuses an older index). It refuses a file where more than 5% of the links have no link check (the badges and the "Hide links with reports" filter come from them); `--allow-unchecked` builds anyway and says so |
| 7 | Publish to the live site | `powershell -File site/_private/publish-to-site.ps1` (dry run), then `-Apply` | the site project | see "Moving the folder" below |

The whole monthly refresh, copy and paste (steps 1 to 7, the last one a dry run; step 4 needs Ollama running; steps 1, 3, 4 and 5 need the network, and step 5 only for the threads of stories that have a pulse and are not cached yet; each command is safe to run again):

```powershell
uv run hnradar fetch-hiring --check-links
powershell -File site/_private/sync-dev-assets.ps1
uv run python site/tools/build_showhn_data.py
uv run python site/tools/build_pulse_data.py
uv run python site/tools/build_signals_data.py
uv run python site/tools/build_careers_index.py
powershell -File site/_private/publish-to-site.ps1        # dry run; add -Apply to copy
```

If a step fails, fix it and run that step and the ones after it: a later file built from an older earlier one is the usual mistake (a `signals.json` older than `jobs.json` marks new jobs "not checked"). `build_signals_data.py` and `build_careers_index.py` fail without writing when an input is broken; `build_showhn_data.py` and `build_pulse_data.py` list the jobs or stories that failed and exit 1.

`signals.json` is what the username box on `check.html` reads for Show HN threads and what users said (one file for every job, so the request never names a company; it is rebuilt after the Show HN and pulse files, and `hn-fit.js` refuses a file that does not follow the same rules as `build_signals_data.py`, which the golden cases check). The search index covers hiring posts only. Show HN and pulse files are read per company by `company.html`; the directory uses `showhn-index.json` only to put companies with a Show HN post first. The generated folders are git-ignored; keep test fixtures out of `hn-jobs/data/showhn/` and `hn-jobs/data/pulse/` because the publish script copies everything there that looks like a real file.

### Careers search: its own Pagefind index
The job explorer searches the full text of every post with [Pagefind](https://pagefind.app), the same library and version (1.6.0) as the RawWeights site search, but with a **separate index that holds jobs only**.

```powershell
uv run python site/tools/build_careers_index.py     # after every refresh of hn-jobs/data/jobs.json
```

- It writes one small page per job to a temporary folder, runs `npx pagefind@1.6.0` on it (the same CLI as the site's `npm run build`; needs Node) and writes the index to `hn-jobs/pagefind/`. The old index is replaced only after the new one is complete and has exactly one page per job.
- **No conflict with the site search:** the index lives in `hn-jobs/pagefind/`, the site's own is `/pagefind/`. They share no files and no state. The site's `pagefind.yml` is not changed (do not add `hn-jobs/*.html` to its glob), and the HN Radar pages are not part of the site index.
- The page (`HN.search` in `hn.js`) loads `hn-jobs/pagefind/pagefind.js` with the JS API and reads **only the comment id** of each result: no excerpt or other index text is ever put in the page.
- If the index cannot be loaded or queried, the box falls back to the old match on company, role, location and technologies and says so on the page.
- Pagefind matches word starts (`rus` finds `rust`), not letters inside a word (the old box did). Several words must all appear.
- `publish-to-site.ps1` refuses to publish an index that is older than `hn-jobs/data/jobs.json`.

### Check yours: how to try it without committing anything
`check.html` is a guided page: a short header with a 3-step progress (your GitHub, your matches, your note), one input, and the explanations in small "i" tooltips (hover, keyboard focus or click; Escape closes) instead of on the page. The command-line path is behind "Use the command line instead". It has two inputs. **A username**: the browser asks `api.github.com` for that user's public repos (`hn-github.js`, no cookies, no referrer, nothing stored), matches them with `jobs.json` (`hn-fit.js`) and adds, for each match, the Show HN thread that links to the company's domain and the problem users reported with its comments, from `signals.json`. For a match with a cited problem and a repo of yours that the match names, a **Write a note** button builds the five-line note on this computer from a fixed template (`hn-draft.js`: it can say only what the facts say). If the browser has Chrome's built-in model (the Prompt API; it runs on this computer and Chrome may download it the first time), once a note exists, a **Template | Built-in AI** switch and an **Edit AI instructions** link appear in the card (the instructions are editable, with a reset); without a model neither is shown. A reworded line 2 is tagged "reworded by the AI", and "Line 2 as the template wrote it" shows the difference. The model writes one sentence only (what users reported); it must start with "A Show HN that links to <domain>", cite held comments, end the domain where the sentence says it does, and contain no number, link or address that is not in the facts and no more than two words that are in neither the problem nor the comments (`checkClaim`; the word rule is a heuristic, not a proof), and the whole note is checked again by the rules of `draft/write.py`. If the model fails, the template note stays and a message says why. The draft says which writer made it. If `signals.json` cannot be loaded the fit is still shown with a note, and a job missing from the file reads "not checked", never "no Show HN". The requests the page makes are the two static data files (the same for every visitor) and that one GitHub call; GitHub allows 60 requests an hour per network address, and the page says so when the limit is used up. **A result file** made by `hnradar radar`: read with `FileReader` in the browser tab, no request carries it. Like every HN Radar page it loads `includes/analytics.js` (Microsoft Clarity counts page views and clicks), and everything a person types or is shown on it is masked from Clarity with `data-clarity-mask="True"` (see "Analytics and masking" below). Every text from the file is written with `textContent`; a draft is shown only if its claim line cites a comment; a point about what users said with no valid comment id is dropped with a note; a `failed` result shows only the failed step.

```powershell
powershell -File site/_private/sync-dev-assets.ps1        # once: dev copies of the site's includes and fonts
python -m http.server 8000 --directory site               # then open http://localhost:8000/hn-jobs/check.html
uv run hnradar radar YOUR-GITHUB-USERNAME --out radar.json   # your own result; then drop radar.json on the page
```

The **Try an example** button shows a made-up developer (`example-developer`) matched against three real jobs, with the real SadServers Show HN comments. The data sits in the page as `<script type="application/json" id="ck-example-data">` (no request), and a warning note above the result says it is an example. The draft in it was written by hand, never by a model and never sent; it is the only draft in the repository.

Nothing needs to be committed: the page is a plain file under `site/`, the server only serves your working copy. For every state without running the model, use the local, git-ignored samples in `site/_private/samples/` (`SYNTHETIC` ones come from the test fakes, not from real people): three drafts, partial, no matches, failed, hostile text with invalid parts, and a file that is not a result.

### The site's own icon and manifest files
The shared nav script (`includes/rw-nav.js`) adds the favicon, `apple-touch-icon` and `site.webmanifest` links to the `<head>` of every page. The pages here do not reference them and do not need them. They are copied into the dev folder only so the preview server does not log 404s for them.

## Run it locally

From the repo root:

```powershell
powershell -File site/_private/sync-dev-assets.ps1    # copy includes, fonts, icons and data/jobs.json (first time, and after data or design changes)
python -m http.server 8000 --directory site
```

Open http://localhost:8000/hn-jobs/. Use a server, not a `file://` URL, because the page loads JSON with `fetch`. The pages show real data only after the build steps in "Building every data file, in order" (the sync alone gives the job list; Show HN, the company teasers, the username box's Show HN threads and the search need steps 3 to 6).

Tests for the site code: `node --test site/tests/hn-ai.test.js site/tests/hn-draft.test.js site/tests/hn-fit.test.js site/tests/hn-github.test.js site/tests/hn-linkcheck.test.js site/tests/hn.test.js site/tests/og-images.test.js` (Node 20 or newer, no packages; the files are named because PowerShell does not expand `*` for Node and Node 20 does not either; a new test file goes into this command, into the README and into AGENTS.md), and `uv run pytest -q`, which runs the same Node tests when `node` is installed and checks that the pages and this README agree (`tests/test_site_pages.py`).

## Rules for every page

1. **Design:** use the site's design tokens from `includes/brand.css`: the `--rw-*` variables (`--rw-text`, `--rw-text-muted`, `--rw-card`, `--rw-border`, `--rw-orange`, `--rw-link`, `--rw-font-display`, `--rw-r-md` ...). The design guide mentions `--md-sys-color-*` names, but the live `brand.css` defines only `--rw-*`, the two fonts already loaded there (Space Grotesk for headings, Inter for body) and the `rw-` class prefix (`rw-hn-` for new HN Radar components). Never hard-code colours. Light and dark themes both work: keep the inline theme script from the template at the top of `<head>`.
2. **Start from a template:** copy `_private/templates/base.html` for a plain page, `tool.html` for an interactive one, and read `_private/reference/unslop.html` for a page that loads a JSON file (the pattern is the same here, but the path comes from `H.paths.data`). `_private/templates/components.html` shows every UI component.
3. **Untrusted text:** post text comes from Hacker News and can contain anything. Write it with `textContent` only, never `innerHTML`; remove control and bidirectional characters first (see `clean()` in `hn-jobs/hn.js`).
4. **Citations:** any statement about what users said shows its HN comment link. No uncited claims.
5. **Never a blank screen:** a missing or invalid JSON file shows a visible message; an empty list shows an empty state.
6. **Statuses are designed states, not errors:** `low_confidence`, `truncated`, `no_strong_matches` and the others in the schemas (`_private/schema/`).
7. **Accessible and small:** keyboard friendly, visible focus, contrast AA, works from 360 px wide, no frameworks unless a page truly needs one.
8. **Page area:** wrap the page content in a `<div id="content" class="rw-hn-wrap">`, not `<main>`. The page owns this area; the nav and footer are the site's components and must not be touched by page styles.
9. **Paths:** relative only. The site's own files via `../includes/`; data, pictures and videos only through `H.paths` (never a literal path in a page). No absolute `/hn-jobs/...` paths, so the folder can be moved or renamed.

## Adding a page

1. Copy a template into `site/hn-jobs/` (for example `hn-jobs/insights.html`).
2. Replace the SEO placeholders (title, description, canonical `https://rawweights.com/hn-jobs/<page>.html`, Open Graph).
3. Keep the nav and footer blocks and the theme script as they are.
4. Read data with `H.paths.data + '<file>.json'` (add the file to the sync script if it is new); use `H.paths.images` / `H.paths.videos` for media. Shared CSS or JS goes in `hn.css` / `hn.js`.
5. Open the page locally in light and dark mode and at 360 px wide.

## Moving the folder into the RawWeights site

Do this when the pages are done, in a separate branch of the site project, and review that pull request there. The site project deploys from its **`gh-pages`** branch (there is no `main`): branch from it and open the pull request against it.

1. Run the sync script, then `powershell -File site/_private/publish-to-site.ps1` (a dry run that lists the files) and again with `-Apply`. It copies the pages to `hn-jobs/` (with the two tags rewritten), `hn.css`, `hn.js`, `hn-fit.js`, `hn-github.js`, `hn-draft.js` and `hn-ai.js` to `includes/rw-hn.css`, `includes/rw-hn.js`, `includes/rw-hn-fit.js`, `includes/rw-hn-github.js`, `includes/rw-hn-draft.js` and `includes/rw-hn-ai.js`, `hn-jobs/data/*` to the site's `data/`, `hn-jobs/images/*` to `images/hn-jobs/` and `hn-jobs/videos/*` to `images/videos/` and the search index `hn-jobs/pagefind/` to the same place (replacing it), and rewrites the `PATHS` line in the copied `rw-hn.js` to those places. Nothing else is copied: not the dev copies of includes and fonts, not `data/profiles/`. It also lists leftovers from the earlier layout (`hn-jobs/data/`, `hn-jobs/hn.css`, `hn-jobs/hn.js` in the site project) to delete there.
   By hand instead: copy the pages; copy `hn.css`, `hn.js`, `hn-fit.js`, `hn-github.js`, `hn-draft.js` and `hn-ai.js` to `includes/rw-hn.css`, `includes/rw-hn.js`, `includes/rw-hn-fit.js`, `includes/rw-hn-github.js`, `includes/rw-hn-draft.js` and `includes/rw-hn-ai.js` and change the `./hn*.css` and `./hn*.js` tags in each page that uses them (`check.html` loads all six scripts; every other page loads `hn.css` and `hn.js`); move the data, pictures and videos as in the table above; set `PATHS` in `rw-hn.js` to `{ data: '../data/', images: '../images/hn-jobs/', videos: '../images/videos/', search: './pagefind/' }`.
2. Registering the pages (nav entry, `?v=` bump, `sitemap.xml`, `llms.txt`) is done by the site's own job: do not do it by hand here. The site's `pagefind.yml` and `pagefind/` are not touched either: HN Radar has its own index (see above).
3. Do not `git add -A` in the site project (it has unrelated daily changes); add explicit paths.
4. Open `/hn-jobs/` locally and check the nav, footer, dark mode, search and the JSON paths.
5. What changes when the company page goes live: `company.html` is copied like the other pages and needs no edit, but (a) `publish-to-site.ps1` publishes `data/` only from its allowlist, so only `jobs.json`, `showhn-index.json`, `signals.json`, `showhn/<number>.json` and `pulse/<number>.json` go out (never schema examples: delete test fixtures from those folders first); (b) its `<meta name="robots" content="noindex">` should be removed when it is ready to be found, and the page added to the site's sitemap by the site's own job; (c) the "data last updated" date comes from the `Last-Modified` header: on GitHub Pages that is the deploy day of `data/jobs.json`, so deploy it on the day of the crawl or the date will be later than the crawl.
6. Monthly, in this order (the table in "Building every data file, in order" has the commands): `hnradar fetch-hiring`, the sync script, `build_showhn_data.py`, `build_pulse_data.py`, `build_signals_data.py`, `build_careers_index.py`, then the publish script. `data/jobs.json`, the search index and `signals.json` always travel together: a `signals.json` older than `jobs.json` leaves new jobs marked "not checked" and shows old signals for the rest. The allowlist that decides which data files go out lives in the local, git-ignored `site/_private/publish-to-site.ps1` (it must list `signals.json`); the dry run lists every file it would copy, so check that `data\signals.json` is in it.

The full checklist, with the exact commands and the open decisions (placeholder pages, nav placement, which account pushes), is in `site/_private/MOVE_TO_SITE.md`.

## Building with an agent

`site/_private/BUILD_PROMPT.md` is a ready prompt for a design and front-end thread. It points to the data schemas and examples, the design guide and the templates, and states the constraints above.

### Match logic in the browser (`hn-fit.js`)
`hn-fit.js` turns a list of public repos into a profile and ranks jobs the same way `hnradar match` does (issue 56). It has no DOM, network or storage code, and a test fails if it gains any. The Python code (`fingerprint.py`, `match.py`) is the reference: `site/tools/make_fit_golden.py` makes `tests/fixtures/fit_golden.json` from it (32 cases: edge cases and real behaviours such as aliases, ties and the 100 cap), `tests/test_fit_golden.py` fails when that file is out of date, and `site/tests/hn-fit.test.js` fails when the JavaScript gives a different answer. Change either side, run `uv run python site/tools/make_fit_golden.py`, and commit both. The rules for site code are in AGENTS.md ("Site rules").

### Limits in the note code, and the tests that pin them (issue 57)
Change a limit and its tests together; a limit that exists in Python as well is changed in both places and `uv run python site/tools/make_fit_golden.py` is run.

| Limit | Value | Where | Tests (exactly at the limit, and one over) |
|---|---|---|---|
| A line of the note | 300 characters (code points) | `hn-draft.js` `checkDraft`, `draft/schema.py` `MAX_LINE_CHARS` | golden `valid_exactly_300_characters`, `text_301_characters`; `hn-draft.test.js` "exactly 300 ... outside the BMP" |
| The model's sentence (line 2) | 250 characters | `hn-draft.js` `checkClaim` | `hn-draft.test.js` "250 characters pass, 251 do not" |
| Words of the sentence that are in neither the problem nor the comments it cites | 2 | `hn-draft.js` `MAX_EXTRA_WORDS` | `hn-draft.test.js` "a sentence that adds claims ..." (0, 2 accepted, 3 refused) |
| A comment as the model receives it | 500 characters, cut plainly (Python `facts_prompt` does the same); in the browser `signals.json` already holds comments cut at 400 with a visible "…", so the model gets those | `hn-draft.js` `buildPrompt`, `draft/write.py` `facts_prompt`, `build_signals_data.py` `EVIDENCE_CHARS` | `hn-draft.test.js` "cut at exactly 500 characters"; `test_build_signals_data.py` "exactly the cap and the cut is visible" |
| A comment shown as evidence | 300 characters, cut marked "…" | `hn-draft.js` `toResult` | `hn-draft.test.js` "cut at exactly 300 characters, with the cut marked" |
| Template line 2 | the summary is added only if 20 characters of it fit; line 3 cut at 300 | `hn-draft.js` `templateDraft` | `hn-draft.test.js` "a very long domain ...", "the template line 2 uses exactly the 300 characters", "line 3 is cut at exactly 300" |
| The person's instructions for the model | 4000 characters | `hn-ai.js` `MAX_INSTRUCTIONS` | `hn-ai.test.js` "instructions of exactly the limit ..." |
| Attempts to get an accepted sentence | 2 (the Python client's `ATTEMPTS`) | `hn-ai.js` | `hn-ai.test.js` "retried once", "two rejected answers ..." |
| Time | 15 s to learn if a model is available; 30 min to start a session (a first download); 120 s per answer | `hn-ai.js` | `hn-ai.test.js` "availability that never answers ...", "a download that never finishes", "a model that never answers times out", "ignores the abort signal" |

### Remote, hybrid and on-site (`work_mode`, issue 76)

`jobs.json` has a `work_mode` next to `remote`: `remote`, `hybrid`, `onsite` or `null`. `remote` is unchanged (true, false or null). `work_mode` mirrors it (true is `remote`, false is `onsite`, null is `null`) except that it says `hybrid` when the header (the first line of the post, its segments and its location) says hybrid and does not also say remote: `REMOTE or HYBRID` and `Hybrid, remote friendly` offer remote and stay `remote`, and a "hybrid" further down the post is not read. A file made before the field existed has none and never counts as hybrid. The explorer has a Hybrid filter (`index.html?remote=hybrid`), the insights page counts it, and the company page says it; every post is in exactly one of Remote, Hybrid, Not remote and Not stated. The fit text gives the remote bonus for `remote: true` only; a hybrid post (with `remote` not true) gets "(the post says hybrid)" on the first reason, in `match.py` and `hn-fit.js` together (shared golden cases), with no points.

### The old address /careers/

The section was first published at `/careers/` and now lives at `/hn-jobs/`: a company site's "Careers" reads as "work at RawWeights", and `hn-jobs` is what people search for (Hacker News jobs). GitHub Pages cannot send a real redirect (no server configuration), so each old page is a small page in `site/redirects/careers/`: it moves the visitor to the matching new page by script (keeping `?job=...`, `?q=...` and the `#` part), by a meta refresh when script is off, and by a link, and it names the new address as canonical for search engines. The publish script copies these pages to `careers/` in the site project and lists whatever else is left in the old `careers/` folder (the old search index) for you to delete. `tests/test_site_pages.py` checks that every page has its redirect page, that it points at the matching new page and keeps the query, and that no page still names `/careers/`.

### Analytics and masking (site rule S2)
Every HN Radar page loads `includes/analytics.js` (Microsoft Clarity, plus the site host's visit counter, which is added at the edge and is not in the page code). They count page views and clicks. They must never record what a person types or what was pulled for them, so each of these carries `data-clarity-mask="True"` (Clarity then shows a masked block instead of the text):
- `check.html`: the username box, the paste box, the instructions box for the built-in AI, and the whole results area `#ck-out` (username, languages, repositories, matches, notes);
- `index.html`: the search box `#hn-q`; `company.html`: the search box `#co-q`.

The pages with nothing typed (`insights.html`, `journey.html`) need no mask. A new text input, textarea or results area gets the attribute when it is added. Dropdowns, radio buttons, checkboxes, file pickers and buttons (the order, the remote filter, the picker for a story, the file chooser) hold a choice or a command, not text a person typed or anything pulled for them, so they are not masked and their clicks are counted (the chosen file's content is shown only inside the masked results area); `tests/test_site_pages.py` fails when a text input or textarea on a HN Radar page has no mask, when a page forgets the analytics script, or when a page says it uses none. It also fails when a field is made in a way the mask test cannot see (`document.createElement`, markup in a string, `contenteditable`, or `el()` with a computed tag name): make fields with `el('input', {...})` or write them in the page's HTML. Whether Clarity really hides the masked parts is visible only in the Clarity dashboard: after a change to these pages, open one recording of the page and look for masked blocks where the username and results were.
