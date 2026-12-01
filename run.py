#!/usr/bin/env python3
"""jobhunt-agent — fetch, filter, score, and write today's digest.

    python3 run.py                     # -> digests/digest_<today>.md (+ jobs_<today>.json)
    python3 run.py --doctor            # check which company ATS slugs still resolve
    python3 run.py --date 2026-07-18   # override the date stamp (default: today, UTC)

Public ATS feeds only — no scraping, no auto-apply. A human reviews and sends.
"""
import argparse
import datetime as _dt
import json
import os
import sys

import yaml

from jobhunt import sources, score, render, fit, llm, fx, lang

ROOT = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        example = name.replace(".yaml", ".example.yaml")
        hint = (f"\n  Missing {name}. Run `python3 onboard.py` to create it"
                f"{f', or copy {example} and edit it' if os.path.exists(os.path.join(ROOT, example)) else ''}.")
        raise SystemExit(hint)
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def doctor(companies):
    print("Checking ATS slugs...\n")
    ok = 0
    for c in companies:
        fn = sources.FETCHERS.get(c.get("ats"))
        if not fn:
            print(f"  ??  {c['name']}: no fetcher for ats={c.get('ats')}")
            continue
        jobs, err = fn(c)
        tag = f"{c['ats']}/{c.get('slug', '-')}"
        if err:
            print(f"  ✗   {c['name']} ({tag}): unreachable")
        else:
            ok += 1
            print(f"  ✓   {c['name']:<20} {tag:<24} {len(jobs)} postings")
    print(f"\n{ok}/{len(companies)} companies reachable.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doctor", action="store_true", help="check ATS slugs and exit")
    ap.add_argument("--date", default=None, help="date stamp YYYY-MM-DD (default: today UTC)")
    args = ap.parse_args()

    cy = _load("companies.yaml")
    companies = cy.get("companies", [])
    feeds = cy.get("feeds", [])
    if args.doctor:
        doctor(companies + feeds)
        return

    cfg = _load("config.yaml")
    profile = _load("profile.yaml")
    date_str = args.date or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    salcfg = cfg.get("salary") or {}
    base = salcfg.get("currency") or (profile.get("salary") or {}).get("currency") or "EUR"
    for note in fx.load(base, salcfg.get("rates"), live=salcfg.get("live_rates", True),
                        cache_dir=os.path.join(ROOT, "digests")):
        print(f"  {note}", file=sys.stderr)

    print(f"Fetching {len(companies)} companies + {len(feeds)} feeds...", file=sys.stderr)
    jobs, errors = sources.fetch_all(companies + feeds, cfg.get("tracks"))
    print(f"  {len(jobs)} raw postings, {len(errors)} fetch warnings", file=sys.stderr)

    scored, stats = score.filter_and_score(jobs, cfg)
    print(f"  {stats['kept']} in-scope matches after filter+score", file=sys.stderr)

    # Candidate gate: "do I pass?" — drop hard blockers (clearance, language, on-site).
    gated, blocked = [], 0
    for j in scored:
        j["lang"] = lang.detect(f"{j['title']}\n{j['description']}")
        cf = fit.candidate_fit(j, profile, cfg)
        j["candidate_fit"] = cf
        if cf["verdict"] == "blocked":
            blocked += 1
            continue
        gated.append(j)
    stats["blocked"] = blocked
    print(f"  {blocked} dropped as hard-blocked, {len(gated)} you could pass", file=sys.stderr)

    # Stage 2 — LLM role screen. Titles lie: the regex scorer can't reliably tell a
    # "Solutions Architect" that is really pre-sales from one that is really an infra
    # role. Needs GEMINI_API_KEY or ANTHROPIC_API_KEY; silently skipped otherwise.
    screened = gated
    if cfg.get("llm", {}).get("role_filter", True) and llm.available(cfg):
        screened, dropped = [], 0
        for j in gated:
            verdict = llm.screen_role(j, cfg)
            j["role_screen"] = verdict
            if verdict is not None and verdict.get("match") is False:
                dropped += 1
                continue
            screened.append(j)
        stats["role_filtered"] = dropped
        print(f"  {dropped} filtered by the LLM role screen, {len(screened)} left",
              file=sys.stderr)
    else:
        stats["role_filtered"] = None

    top = score.select_top(screened, cfg)
    for i, j in enumerate(top, 1):
        j["idx"] = i
        j["role_fit"] = fit.role_fit(j, profile, cfg)
        j["cover_lang"] = lang.cover_language(j, profile, cfg)

    # A dedicated local section, so nearby roles stay visible even when bigger
    # remote listings outscore them.
    top_ids = {id(j) for j in top}
    local_sources = [str(s).lower() for s in (cfg.get("local_sources") or [])]
    local_feed = [j for j in screened
                  if (j["source"] in local_sources or j.get("region") == "local")
                  and id(j) not in top_ids][:5]
    for k, j in enumerate(local_feed, start=len(top) + 1):
        j["idx"] = k
        j["role_fit"] = fit.role_fit(j, profile, cfg)
        j["cover_lang"] = lang.cover_language(j, profile, cfg)

    md = render.render_digest(top, stats, score.track_counts(gated), errors, date_str,
                              profile, cfg, local_feed)

    out_dir = os.path.join(ROOT, "digests")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"digest_{date_str}.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    # Persist the shortlist so `apply.py` can build a package for a chosen job.
    json_path = os.path.join(out_dir, f"jobs_{date_str}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(top + local_feed, f, ensure_ascii=False, indent=1)
    print(f"\nWrote {out_path}\nWrote {json_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
