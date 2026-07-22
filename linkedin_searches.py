#!/usr/bin/env python3
"""Generate ready-to-click LinkedIn Boolean *content* (feed/posts) search links.

Many of the best roles — especially at startups — are posted in the LinkedIn FEED by
founders and hiring managers, never reach a job board, and close fast. A code agent
can't see them (scraping the feed is against LinkedIn's terms and gets accounts
banned). This script writes deep-links instead: you open them in your own logged-in
browser, one click, no automation.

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


def build(cfg):
    lk = cfg.get("linkedin") or {}
    tracks = cfg.get("tracks") or {}
    track_titles = lk.get("track_titles") or {
        k: (v.get("titles", [])[:5] if isinstance(v, dict) else v[:5])
        for k, v in tracks.items()
    }
    labels = {k: (v.get("label", k) if isinstance(v, dict) else k) for k, v in tracks.items()}
    short_titles = lk.get("track_titles_short") or {}

    out = ["# LinkedIn Boolean searches (feed / posts)\n",
           "Many good roles get posted in the **feed** by founders and hiring managers, "
           "not on a job board, and close fast. The code agent can't see them; these "
           "links can.\n",
           "**How to use:** open a link in your logged-in browser → it lands on the "
           "**Posts** search → click **Date posted → Past week** and sort by **Latest** "
           "(the date can't be set from the link) → skim the newest → reply or DM the "
           "poster directly. Regenerate with `python3 linkedin_searches.py`.\n"]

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
        for w in intent_words:
            grp = titles_grp if w == "hiring" else short_grp
            out.append(f"- Posts — intent “{w}”: {content_url(f'{grp} {w}')}")
        out.append(f"- People (find the hiring managers to DM): {people_url(titles_grp)}")

    out.append("\n---\n_Tips: LinkedIn content search supports OR and \"quotes\". "
               "Add `NOT intern` or `NOT \"account executive\"` to trim noise. Some "
               "title-list + quoted-intent combos silently return 0 results even though "
               "the same titles work with a bare `hiring` — if that happens, add a "
               "trimmed 2-3 title list under `linkedin.track_titles_short` in "
               "`config.yaml`._\n")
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
