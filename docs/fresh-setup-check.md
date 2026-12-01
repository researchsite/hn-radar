# Checking the setup from a clean clone

The README is the only setup guide HN Radar has. This page records how it was checked, so anyone can repeat the check and see what it did and did not prove.

## What the check is

A new AI agent session is given an empty folder that holds a fresh `git clone` of this repository and one instruction: follow `README.md` and nothing else. It edits no file, installs nothing the README does not tell it to, runs the main commands, and reports what worked, what was missing and which steps a person still has to do by hand. Every gap it reports is a README problem until shown otherwise.

## How to repeat it

1. Clone into a new, empty folder (a folder that was used before still has a `.venv`, a cache and profiles that can hide a missing step):

   ```
   git clone https://github.com/researchsite/hn-radar fresh-check
   cd fresh-check
   git log -1 --oneline
   ```

2. Open a **new** agent session in that folder, not one that has seen this project. Any agent that can run shell commands works.
3. Paste the prompt below. Replace `<USERNAME>` with a GitHub user who has several public repositories, or `match` may find nothing. That is a result, not an error.
4. Save the agent's final table and its list of manual steps.

```
You are testing whether a stranger can get this project running from its README. Pretend you have never seen it.

Rules:
1. Work only inside this folder (a fresh `git clone`). Do not open any folder outside it.
2. Follow README.md only. Do not use any knowledge about this project from before this session. If the README does not say how to do something, that is a finding, not something to fill in from memory.
3. Do NOT edit any file in the repository. Do not install anything except what README.md tells you to. If a tool the README needs is missing, stop that step and record it. Do not run an installer if the tool is already installed: run `<tool> --version` instead.
4. Run these in order and write down, for each one, the exact command, whether it worked, and the one line of output that shows it:
   - Read "Setup": for each requirement, does the README give a command or a link to get it?
   - `uv sync`, then `uv run hnradar --help` (is every command in the README's Commands table?)
   - the README's quick `fetch-hiring --limit` example, exactly as written, then `git status --short` (it must stay clean)
   - `uv run hnradar fingerprint <USERNAME>` and `uv run hnradar match <USERNAME>`
   - `uv run hnradar radar <USERNAME> --model qwen2.5:14b` (needs Ollama; if it is missing or the model is not pulled, quote the error and say whether the README explains it)
   - `uv run pytest`
5. When you hit an error, quote it and say what the README should have said. Do not work around it silently: if you find a workaround, say what it was.
6. Say whether anything in the README text contradicts what you saw.

Finish with one table: step | worked? (yes / no / needed a workaround) | what was missing or unclear. Then a list titled "Manual steps a person still has to do by hand".
```

## What the passes found (30 November to 1 December 2026)

| Pass | Run on | Found | Fixed in |
|---|---|---|---|
| 1 | `main` before any of these changes | The `fetch-hiring --limit 20` example overwrote the committed `data/jobs.json`; `pulse` and `radar` missing from the Commands table; Ollama and its default model never named; no Node version and no note on the one test skipped on Windows; `-`, `?` and an empty `match` result unexplained; no install command for uv (the report said so; the first fix kept the link only) | [#95](https://github.com/researchsite/hn-radar/pull/95) |
| 2 | after #95 | Still no uv install command (not noticed: the tools were already installed on that machine); `draft` and `radar` exit 1 with "model output was invalid after 2 attempts ... cites no comment" and the README did not explain it | [#97](https://github.com/researchsite/hn-radar/pull/97) |
| 3 | after #97 | No estimate of how long `radar` takes (about 2.5 minutes with `qwen2.5:14b`); `match` works from the committed `data/jobs.json` but the README said to fetch first; the two Ollama errors were not described; the draft warning said only a small model overreaches | [#99](https://github.com/researchsite/hn-radar/pull/99) |
| 4 | after #99 | No README problem. Everything ran, and the README's claims matched what the agent saw (2m10s against "about 2.5 minutes", the `partial` text, the overreach warning) | no change needed |
| 5 | after #101 | Everything ran. Two README problems: the sentence "an `HTTP <status>` error usually means the model is not installed" was incomplete (the first `radar` run stopped with `HTTP 500 ... CUDA error: out of memory` for `qwen2.5:14b` and passed on an unchanged re-run); and skipped candidate profiles were not mentioned (`--limit 20` gave 19 jobs and `Skipped 1 candidate profile`). The by-hand steps were spread across four places | [#103](https://github.com/researchsite/hn-radar/pull/103) |
| 6 | after #103 | No README problem. Everything ran; `radar` with `qwen2.5:14b` stopped once with the same out-of-memory error and passed on the re-run that the README tells the reader to do. The agent's remaining notes: Ollama and Node have a link and no install command, and no example username is given (the README says your own works) | no change needed |

`uv run pytest` passed in every pass, with 1 skipped on Windows (1027, 1034, 1040, 1040, 1049 and 1049 tests, as the suite grew). Four tests keep the README in step with the code: the Commands table lists the same commands as `hnradar --help`, Setup names the code's default Ollama model, every package in `uv.lock` has a licence row, and every relative link points to a file that exists.

`radar` with `qwen2.5:14b` needed a second run in 2 of the 4 passes where it was used (passes 5 and 6): the first run stopped with an out-of-memory error from Ollama and the same command passed when run again. Passes 3 and 4 passed the first time. That is one machine, not a rate; the README tells the reader to run it again.

## What the check did not prove

- **The install commands were never run on a bare machine.** On the test machine, in every pass, Python 3.13, uv, Node and Ollama (with `qwen2.5:7b` and `qwen2.5:14b`) were already installed, so the agent confirmed that the README gives a command or link for each, and ran none of them. The uv commands are copied from uv's own installation page.
- **A draft could overreach; this was fixed after the submission.** In a real run, a 14b model opened a draft with a first name it could not know (only the username was known) and described a repository as a solution to a problem its evidence line, `no description`, did not support. The citation check guarded the line that quotes users, not the other lines, and a bigger model did not prevent it. Issue #114 made lines 1, 3, 4 and 5 fixed sentences and left the model only line 2, which the browser already did. The six passes above ran before that change, and the tag `hackathon-final` does not contain it.
- **Seen but not explained:** one Show HN title printed with a replacement character when the output was redirected to a file on Windows. It is probably the console's encoding; it was not investigated.
- The agent is a model. It can miss a gap, as the missing install command in pass 2 shows. Clean-looking passes lower the risk; they do not remove it.
