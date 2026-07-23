# Finding roles on LinkedIn with a browser assistant

The code agent can't see LinkedIn — scraping the feed or the job board at volume is
against LinkedIn's terms and gets accounts banned. But you can point a **browser
assistant** (Claude for Chrome, ChatGPT agent / Atlas, or similar) at the search links
this project generates, and have it do the tedious part: open each search, read the
results, and hand you a shortlist.

The line that keeps your account safe is simple: **the assistant reads, you act.**
Reading a couple of searches in your own logged-in session, at human pace, looks
exactly like you scrolling — LinkedIn has no problem with that. What gets accounts
flagged is *acting* like a bot: sending connection requests or DMs in bulk, clicking
Apply automatically, or racing through hundreds of pages. So the assistant's job stops
at "here's what I found"; sending the DM or the application is always your click.

That matters here more than anywhere else, because the whole LinkedIn play is the
**warm intro** — a real message from you to a founder's post. Automating that both
risks the account and throws away the one thing that makes it work.

## Setup

1. Generate the links:

   ```bash
   python3 linkedin_searches.py      # -> linkedin_searches.md
   ```

2. Make sure you're logged into LinkedIn in the browser your assistant drives.

3. Open `linkedin_searches.md`, then paste the prompt below into the assistant. Paste
   the links from that file where the prompt asks for them (or just tell the assistant
   to read `linkedin_searches.md` if it has file access).

## The prompt

> You are helping me **find** job leads on LinkedIn. You will only READ pages and
> report what you find. You must NOT send connection requests, must NOT send messages
> or DMs, must NOT click Apply or Easy Apply, and must NOT submit any form. If a task
> seems to need any of those, stop and tell me instead.
>
> Work in my already-logged-in LinkedIn session. Go at a normal human pace — one
> search at a time, no opening dozens of tabs, no fast bulk scrolling. You are browsing
> like a person, not harvesting.
>
> I'll give you a set of LinkedIn search links. They are of two kinds:
> - **Jobs board** links — already filtered to remote + past week. Read the listings.
> - **Feed posts** links — these land on the Posts search. First set **Date posted →
>   Past week** and sort by **Latest**, then read the newest ~20 posts.
>
> For each genuinely relevant hit, collect:
> - company (or the person, if it's a feed post by a founder/hiring manager)
> - role / title
> - location & whether it's remote
> - the direct link to the post or listing
> - date posted
> - one line on why it fits what I'm after
>
> Skip reposts, obvious recruiter spam, and anything off-target. Then give me a single
> **shortlist table, most relevant first**, and nothing I need to scroll past. For any
> feed post worth a warm reply, you may draft a short, plain, non-salesy message I could
> send — but leave it for me to review and send myself.
>
> Here are the searches:
> [paste the links from linkedin_searches.md]

## After the shortlist

- For a **feed post**: open it yourself, and reply or DM the poster in your own words.
  A two-line message referencing their actual post beats any template.
- For a **job listing**: if it's on an ATS you recognise (Greenhouse, Lever, Ashby),
  drop the company into `companies.yaml` so the code agent tracks it from now on, and
  use `apply.py` / `submit.py` for the application itself.

## What to keep the assistant away from

- Sending connection requests or messages on your behalf.
- Clicking Apply / Easy Apply, or filling application forms on LinkedIn.
- "Find 500 people matching X and message them" — that's the bot behaviour LinkedIn
  bans, and it's the fastest way to lose the account your warm-intro strategy runs on.

Read-only and human-paced is the whole trick. Keep it there.
