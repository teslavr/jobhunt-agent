# How to actually use this

Plain-language walkthrough. If you've never run a Python script before, this is the
page for you.

## The idea in one sentence

A robot checks hundreds of company career pages and job boards for you, ranks what it
finds against your profile, and drafts your resume and cover letter — you read and
decide, and it can then fill in and send the application for you.

## Why three channels, not one

No single source sees everything:

1. **The agent (this code)** — pulls postings from company career APIs (Greenhouse,
   Lever, Ashby) and job boards. Ranks them, drafts cover notes. Runs when you say so.
2. **The LinkedIn feed** — the best startup roles get posted by founders in the feed and
   never reach a board. The agent generates ready-made searches; you click and DM the
   person directly.
3. **LinkedIn saved alerts** — set up once in LinkedIn itself, and it emails you matches.
   Nothing to do with this repo, but worth ten minutes of your time.

---

## One-time setup

```bash
python3 -m pip install --user -r requirements.txt
python3 onboard.py
```

The interview takes about five minutes. Have your resume file handy — a `.md`, `.txt`,
`.docx` or `.pdf` all work.

**Optional but worth it:** get a free Gemini API key from
[aistudio.google.com](https://aistudio.google.com/apikey) and export it before running
onboarding:

```bash
export GEMINI_API_KEY=your-key-here
```

With a key, the agent reads your resume into structured data, designs your search
strategy, and later rewrites your resume for each specific role. Without one it still
runs — you fill in a bit more by hand and the tailoring is a mechanical reorder. Cost
with a key is roughly a cent per run.

To keep the key set permanently, add that `export` line to `~/.zshrc` (macOS) or
`~/.bashrc` (Linux).

### Then check two things

```bash
python3 run.py --doctor
```

This verifies the company list resolves. Fix or delete any company marked `✗` in
`companies.yaml` — and while you're in there, replace the starter list with companies
you actually want to work for.

The `feeds:` section of that file was chosen for you during onboarding (see
`sources.yaml` for the full catalogue and what each source is good for). Two of them —
Workable and SmartRecruiters — search every employer on those platforms using your
track titles, so they cover the long tail without any list to maintain. The named
company list is how you make sure specific employers you care about are never missed.

Open `profile.yaml` and read it. If onboarding filled in your experience from a resume,
check it got the facts right. If it left a placeholder, replace it with your real roles
now — the resume generator copies it verbatim.

---

## Your routine — 10-15 minutes, whenever you feel like it

### Step 1. Get a fresh list

```bash
python3 run.py
```

A couple of minutes later you have `digests/digest_<today>.md`. Open it in any editor.
You'll see the top roles ranked for you, and for each one: the score and why, **"do you
pass?"**, **"does it suit you?"**, a link, and a draft cover note.

Read the **funnel line** near the top. It tells you how many postings were dropped at
each stage. If everything is getting dropped at one stage, that's a config problem —
see Tuning below.

### Step 2. Prepare an application

Pick a job number from the digest:

```bash
python3 apply.py --date 2026-07-22 --id 3
```

You get a folder under `applications/` with your resume and cover letter as `.md`,
`.docx` and `.pdf`, plus a checklist. **Read them.** The agent is drafting from a
template and a job description — it doesn't know what you know. Fix anything that
reads wrong.

Then either apply at the link yourself, or let the agent do the typing:

```bash
python3 submit.py --date 2026-07-22 --id 3           # show what it would fill
python3 submit.py --date 2026-07-22 --id 3 --send    # fill it and submit
```

This needs the optional extras once:

```bash
pip install -r requirements-apply.txt && python3 -m playwright install chromium
```

Start with no flags — it prints every field and the value it would type, and touches
nothing. When that looks right, add `--send`.

If it says **"handed to you"**, a required question had no answer in your profile or
config. Add it under `apply.answers` in `config.yaml` (notice period, salary
expectation, visa status — the same five questions come up forever) and it will sail
through next time.

If it says **"could not confirm"**, treat that as not applied and go check yourself.
It would rather admit uncertainty than let you believe you applied when you didn't.

### Step 3. Hunt the feed

```bash
python3 linkedin_searches.py
```

Open `linkedin_searches.md` and click a link. Each track gives you a **Jobs board**
search (already filtered to remote + past week) and **feed-post** searches. Skim, then
reply to the poster or apply. Replying to a founder's own post beats a form submission
by a wide margin.

Don't want to click through all of them yourself? Point a **browser assistant** (Claude
for Chrome, ChatGPT agent) at these links: it opens each one in your logged-in browser,
reads the results at human pace, and hands you a shortlist — reading only, it never
connects, messages, or applies. Copy the prompt from
[LINKEDIN.md](LINKEDIN.md) to set it up. That guide also explains the one rule that
keeps your account safe: the assistant finds, **you** send.

---

## Prefer clicking to typing?

```bash
python3 web.py
```

Opens `http://127.0.0.1:8765` — local only, nothing exposed to the internet. Refresh
the list, browse cards, prepare applications, open the LinkedIn searches. The buttons
only fetch and prepare files. **You still apply yourself.**

---

## Tuning

Everything lives in `config.yaml`, and `config.example.yaml` next to it explains every
key. The knobs you'll actually reach for:

| Symptom | Fix |
|---|---|
| Digest is nearly empty | `tracks` titles are too narrow — add the variants postings really use. Or `min_score` is too high. |
| Digest is full of noise | Add phrases to `title_exclude`; raise `min_score`; tighten `tracks`. |
| Wrong kind of role keeps appearing | Sharpen `screen.reject_when` — that's the LLM's instruction for what to throw out. |
| Everything is dropped as "region-restricted" | Your `location.eligible` list doesn't match how postings word locations. Add the wordings you see. |
| Good roles dropped as "hard-blocked" | Check `fit.blockers` — a keyword there is too aggressive. |
| Comp filtering feels wrong | `salary.floor` only drops a role when a salary is actually stated and is below it. |

After any change, just run `python3 run.py` again. Nothing is cached.

---

## What this will never do

**It will never scrape a site that forbids it.** A scraped LinkedIn account is a banned
LinkedIn account, and the feed searches are worth more than anything scraping would add.

**It will never invent an answer for you.** Everything it types comes from your profile
or from answers you wrote yourself. A question it can't answer stops the run.

**It will never tell you it applied unless it can prove it.** A click is not proof; a
confirmation page is.

**It will never touch a CAPTCHA.** If a form has one, you finish that one by hand.

And a word of advice the tool can't enforce: `--send` removes the typing, not the
thinking. The reason this pipeline scores and screens so carefully is that five
considered applications beat a hundred sprayed ones. Auto-submit is there so a good
application costs you thirty seconds instead of ten minutes — not so you can send
three hundred of them.
