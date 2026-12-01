# jobhunt-agent

A small, local job-search agent. It pulls roles from **public ATS feeds**
(Greenhouse, Lever, Ashby) and job-board APIs, filters and scores them against
your profile, and writes a daily Markdown **digest** with a first-draft cover note
per role. For any role you like, it builds a tailored **resume + cover letter +
checklist** package.

**No scraping.** Every source is a public API the company or board publishes on
purpose. Applications are yours to approve: the agent drafts them, and an optional
`submit.py` can fill and send the form once you've read what it wrote — never
inventing an answer, never touching a CAPTCHA, never applying twice.

It is configured entirely through YAML. There is nothing about any particular
person in the code.

---

## Quick start

```bash
git clone https://github.com/teslavr/jobhunt-agent.git
cd jobhunt-agent
python3 -m pip install --user -r requirements.txt

python3 onboard.py           # interview: who you are, what you want, your constraints
python3 run.py               # -> digests/digest_<today>.md
```

`onboard.py` asks who you are, points at your resume, asks what you're hunting for
and what would make a role wrong for you, then writes three files: `profile.yaml`
(you), `config.yaml` (your strategy) and `companies.yaml` (where to look — the source
selection is derived from your location and whether you want remote). All three are
plain YAML you can edit forever after.

If you export an API key first, onboarding reads your resume and designs the search
strategy for you:

```bash
export GEMINI_API_KEY=...      # or: export ANTHROPIC_API_KEY=...
python3 onboard.py --resume ~/Documents/cv.pdf
```

Without a key everything still works — you fill in a few fields by hand, and the
resume tailoring falls back to a mechanical reorder instead of a real rewrite.

**Using Claude Code (or another coding agent)?** Just open the repo and say
*"set me up"* — see [CLAUDE.md](CLAUDE.md). It'll read your resume, interview you,
and write your config files conversationally.

---

## The daily loop

```bash
python3 run.py                          # fresh digest
python3 apply.py --date 2026-07-22 --id 3   # package for job #3
python3 web.py                          # or click through it all at http://127.0.0.1:8765
```

Read `digests/digest_<date>.md`. Each role shows:

- **Score + why** — which weights fired (title, remote, salary, your keyword signals).
- **Do you pass?** — candidate → role fit: strengths, soft gaps, hard blockers.
  Blocked roles (clearance, a language you don't speak, on-site where you can't be)
  are dropped before you ever see them.
- **Suits you?** — role → candidate fit: money against your floor, remote, the things
  you said you wanted, and the things you said you'd rather avoid.
- **A cover-note draft**, in your tone, to edit and send.

`apply.py` writes `applications/<company>_<id>/` containing `resume.md/.docx/.pdf`,
`cover_letter.md/.docx/.pdf` and a `checklist.md` with the apply link, your pass/suits
summary, and the gaps to address. `apply.py` itself never touches a form.

### Sending it (optional)

```bash
pip install -r requirements-apply.txt && python3 -m playwright install chromium

python3 submit.py --date 2026-07-22 --id 3           # show what it would fill, type nothing
python3 submit.py --date 2026-07-22 --id 3 --fill    # fill it, stop at the Submit button
python3 submit.py --date 2026-07-22 --id 3 --send    # fill it and submit
```

It sends exactly the resume and cover letter `apply.py` produced — what you read is
what the employer gets. Four rules it will not break:

- **It never invents an answer.** Values come from `profile.yaml` or from answers you
  wrote in `config.yaml` (`apply.answers`). A required question neither can answer stops
  the send and hands you the form with everything else already filled in.
- **It never claims a submit it can't prove.** After pressing Submit it looks for real
  evidence — a navigation, a confirmation message, the form disappearing. Without one
  the run is logged `uncertain`, not `submitted`, because believing you applied when you
  didn't is worse than any amount of manual work.
- **It never touches a CAPTCHA** or pretends to be human to a bot check. Ashby serves a
  reCAPTCHA, so Ashby is always a hand-off.
- **It never applies twice**, and stops at `apply.daily_cap` per day. Every run appends
  to `applications/submitted.jsonl`.

Automated: **Greenhouse** and **Lever** — stable forms, no bot checks. Everything else
is filled where possible and handed to you.

---

## How it works

```
companies.yaml ─┐
                ├─► sources.py   Greenhouse / Lever / Ashby / board APIs → normalized jobs
config.yaml  ───┤        │
profile.yaml ───┘        ▼
                   score.py      filter by title/location/salary, score 0–100, diversify
                         │
                         ▼
                   fit.py        gate: "do I pass?" (hard blockers only)
                         │
                         ▼
              llm.screen_role()  optional stage 2 — read the actual JD and ask whether
                         │       this really is the kind of role you want. Titles lie.
                         ▼
                   fit.py        rate: "does it suit me?"
                         │
                         ▼
          render.py + coverletter.py → digests/digest_<date>.md
                                     → digests/jobs_<date>.json  (input for apply.py)
```

### Three files, no code changes

| | |
|---|---|
| **`profile.yaml`** | Who you are: contact details, work authorization, salary floor, experience, skills, languages, differentiators, and the tags for what you want / want to avoid. |
| **`companies.yaml`** | Where to look: which feeds are enabled, plus a list of specific employers you care about. |
| **`config.yaml`** | How to hunt: `tracks` (the kinds of role you're after and the title phrases that identify them), `signals` (keyword bonuses and penalties), `fit` (blockers, soft gaps, strengths), `criteria` (what your want/avoid tags actually mean), location scope, salary bars, and the cover-letter templates. |

Each ships as an annotated `*.example.yaml`. Read those — they document every key.

### Tracks

A **track** is one kind of role you're hunting. Most people have one; some have two
or three that need different searches (say, `solutions` and `product`). Each posting
is matched to a track by title substring, scored, and labelled in the digest. Give a
track a `bonus` to float it above the others.

Tracks don't blur into each other. Each posting belongs to exactly one, and the digest
counts them separately. Set `min_per_track` so every track keeps a few slots in the
shortlist. Any rule in `signals` or `fit` can carry `tracks: [key]` so it applies
to that kind of role only. If the strategies differ completely (another location,
another salary floor), use a separate clone of the repo with its own config.

### Languages

The agent detects the language each posting is written in. A posting in a language
you don't list gets a soft gap. When you do work in it, the cover letter is written
in that language: `apply.py` does this with an LLM, and the templated digest drafts
do it when `cover.languages` has templates for that language. `cover.language: en`
pins one language for every letter.

### The LLM role screen (optional, recommended)

Job titles are unreliable — a "Solutions Architect" is sometimes pre-sales and
sometimes Kubernetes. Keyword matching can't tell them apart, because job
descriptions phrase the technical bar a hundred different ways. So stage 2 sends each
surviving posting's full description to an LLM with the `screen:` prose from your
config — what you're looking for, what should be accepted, what should be rejected —
and drops the mismatches. Costs roughly a cent per run. Skipped silently without a key.

### Layer 2 — the LinkedIn feed

Many of the best roles never reach a job board: a founder posts "we're hiring" in the
feed and fills it from the replies within days. Scraping that feed is against
LinkedIn's terms and gets accounts banned, so this repo doesn't. Instead:

```bash
python3 linkedin_searches.py     # -> linkedin_searches.md
```

That writes ready-to-click Boolean searches built from your tracks — both **feed
posts** (where founders announce hiring) and the **job board** (pre-filtered to remote
+ past week). You open one in your own logged-in browser and reply to the poster or
apply. No scraping, no risk to your account.

You can also let a **browser assistant** (Claude for Chrome, ChatGPT agent, …) open
these links and read the results back as a shortlist — reading only, never sending or
applying. The paste-ready prompt and the rules that keep your account safe are in
[docs/LINKEDIN.md](docs/LINKEDIN.md).

---

## Sources

Three kinds, all public APIs. `sources.yaml` is the full catalogue; onboarding picks
the ones that fit your profile and writes them into `companies.yaml`.

**Global ATS search** — one endpoint covering every employer on the platform, so
there is no company list to maintain. These are *searched* using your track titles,
not dumped:

| Source | Scale |
|---|---|
| `workable` | ~16k live postings |
| `smartrecruiters` | ~55k live postings |

**Aggregator boards** — pulled whole, then filtered like everything else:
`remotive`, `weworkremotely`, `himalayas`, `remoteok`, `jobicy` (remote, global) ·
`arbeitnow` (Europe, Germany-heavy) · `justjoin`, `nofluff` (Poland/CEE,
salary-transparent) · `hackernews` (the monthly *Who is hiring* thread — early-stage
startups that are on no board at all).

**Per-company boards** — need a slug, listed under `companies:`. Find it in the
careers URL:

| URL | `ats:` |
|---|---|
| `boards.greenhouse.io/SLUG` | `greenhouse` |
| `jobs.lever.co/SLUG` | `lever` |
| `jobs.ashbyhq.com/SLUG` | `ashby` |
| `SLUG.recruitee.com` | `recruitee` |

```bash
python3 run.py --doctor    # check which slugs still resolve
```

Dead slugs are skipped with a warning, never a crash — and one failing source never
kills a run.

---

## Limits, honestly

- **Fit is heuristic.** It's regex over the posting text, not a careful read. Flags are
  prompts to verify, not verdicts. A US-based role can still show up as "remote" if the
  text says so — the checklist always tells you to confirm remote, timezone, and work
  authorization yourself.
- **Some roles aren't on any ATS.** Venture studios, small startups, and anything filled
  through a network won't appear. That's what the LinkedIn layer is for.
- **Salary normalization is approximate.** Exchange rates are fetched once a day
  (open.er-api.com, only your currency code is sent), with `salary.rates` as the
  offline fallback. Hourly and monthly figures are annualized at 1,920 h / 12 months,
  and the digest shows the whole converted range, not just its top.
- **Scheduling is deliberately manual.** Run it when you want a digest.
- **Auto-submit is not a volume strategy.** It removes the typing, not the thinking. A
  hundred generic applications still lose to five considered ones — the `answers` you
  write in your config are doing the real work, so write them properly.

## Contributing

More sources are the most useful contribution — country-specific boards especially,
since the current set skews English-language and European. A fetcher is one function
returning normalized dicts; see `jobhunt/sources.py` and add it to `sources.yaml` with
tags so onboarding can pick it. Form support for another ATS is the second most useful:
see `jobhunt/forms.py` and add a fixture under `tests/fixtures/`.

Please keep the rules that make this safe to run: **only public APIs**, **never invent
an answer on the user's behalf**, **never claim a submit you can't prove**, and **never
touch a CAPTCHA or a bot check**. `tests/` enforces the last three.

```bash
python3 tests/test_forms.py && python3 tests/test_submit.py
```

MIT licensed.
