#!/usr/bin/env python3
"""Generate ready-to-click LinkedIn Boolean search links (feed posts + the job board).

Two kinds of role hide on LinkedIn and never reach an ATS feed:
  - Feed posts — a founder writes "we're hiring", fills it from the replies, done.
  - Job-board listings a company only ever posts to LinkedIn.

Scraping either at volume is against LinkedIn's terms and gets accounts banned, so
this script does NOT scrape. It writes deep-links you open in your own logged-in
browser — one click, human pace. If you point a browser assistant (Claude for Chrome,
ChatGPT agent, …) at these links, keep it to READING and triage: see docs/LINKEDIN.md
for the paste-ready prompt and the rules that keep your account safe.

    python3 linkedin_searches.py     # -> linkedin_searches.md
"""
import os
import urllib.parse

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))


def _or_group(phrases):
    parts = [f'"{p}"' if " " in str(p) else str(p) for p in phrases]
    return "(" + " OR ".join(parts) + ")"


def content_url(query):
    # NOTE: the `datePosted` / `sortBy` URL params are NOT honoured via deep-link
    # (they silently return "No results"), so only keywords are passed here and
    # "Past week" + "Latest" are one click in the UI's filter bar.
    return "https://www.linkedin.com/search/results/content/?" + urllib.parse.urlencode(
        {"keywords": query}, quote_via=urllib.parse.quote
    )


def people_url(query):
    """Find the hiring managers / founders themselves — the warm-intro path."""
    return "https://www.linkedin.com/search/results/people/?" + urllib.parse.urlencode(
        {"keywords": query}, quote_via=urllib.parse.quote
    )


def jobs_url(query, remote=True, past_week=True):
    """The LinkedIn job BOARD (not the feed). Unlike the content search, the job
    search honours filter params in the URL: f_TPR=r604800 = past 7 days,
    f_WT=2 = remote. Keywords accept the same Boolean syntax."""
    params = {"keywords": query}
    if past_week:
        params["f_TPR"] = "r604800"
    if remote:
        params["f_WT"] = "2"
    params["sortBy"] = "DD"                       # date, newest first
    return "https://www.linkedin.com/jobs/search/?" + urllib.parse.urlencode(
        params, quote_via=urllib.parse.quote
    )


def build(cfg):
    lk = cfg.get("linkedin") or {}
    tracks = cfg.get("tracks") or {}
    track_titles = lk.get("track_titles") or {
        k: (v.get("titles", [])[:5] if isinstance(v, dict) else v[:5])
        for k, v in tracks.items()
    }
    labels = {k: (v.get("label", k) if isinstance(v, dict) else k) for k, v in tracks.items()}
    short_titles = lk.get("track_titles_short") or {}
    remote = bool(lk.get("jobs_remote", True))

    out = ["# LinkedIn Boolean searches\n",
           "Roles hide in two places on LinkedIn: **feed posts** (a founder writes "
           "\"we're hiring\") and the **job board**. These links open both, pre-built "
           "from your tracks. Nothing here scrapes — you (or a browser assistant, "
           "reading only) open them in your own logged-in browser.\n",
           "**By hand:** open a link → for Posts, set **Date posted → Past week** and "
           "sort **Latest**; the Jobs links already carry those filters → skim the "
           "newest → reply/DM the poster, or apply. Regenerate with "
           "`python3 linkedin_searches.py`.\n",
           "**With a browser assistant:** paste the prompt in `docs/LINKEDIN.md` — it "
           "opens these, reads the results at human pace, and hands you a shortlist. It "
           "does not connect, DM, or apply; you do that.\n"]

    # A bare `hiring` keyword tolerates a long title list. Quoted multi-word intents
    # ("we're hiring") sometimes silently return 0 results with the same list — put a
    # trimmed list in `linkedin.track_titles_short` for that track if you hit it.
    intent_words = ["hiring", '"looking for"', '"we\'re hiring"']
    for track, titles in track_titles.items():
        if not titles:
            continue
        titles_grp = _or_group(titles)
        short_grp = _or_group(short_titles[track]) if track in short_titles else titles_grp
        out.append(f"\n## {labels.get(track, track)}\n")
        out.append(f"**Titles:** `{titles_grp}`\n")
        out.append(f"- **Jobs board** (Boolean, {'remote, ' if remote else ''}past week): "
                   f"{jobs_url(titles_grp, remote=remote)}")
        for w in intent_words:
            grp = titles_grp if w == "hiring" else short_grp
            out.append(f"- Feed posts — intent “{w}”: {content_url(f'{grp} {w}')}")
        out.append(f"- People (find the hiring managers to DM): {people_url(titles_grp)}")

    out.append("\n---\n_Tips: LinkedIn search supports OR and \"quotes\". Add "
               "`NOT intern` or `NOT \"account executive\"` to trim noise. Some "
               "title-list + quoted-intent combos silently return 0 results on the feed "
               "even though the same titles work with a bare `hiring` — if that happens, "
               "add a trimmed 2-3 title list under `linkedin.track_titles_short` in "
               "`config.yaml`. Toggle the Jobs remote filter with `linkedin.jobs_remote`._\n")
    return "\n".join(out)


def main():
    path = os.path.join(ROOT, "config.yaml")
    if not os.path.exists(path):
        raise SystemExit("Missing config.yaml — run `python3 onboard.py` first.")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    out_path = os.path.join(ROOT, "linkedin_searches.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(build(cfg))
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
