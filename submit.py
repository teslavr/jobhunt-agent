#!/usr/bin/env python3
"""Fill in — and optionally send — an application you have already reviewed.

    python3 submit.py --date 2026-07-22 --id 3            # plan only, touches nothing
    python3 submit.py --date 2026-07-22 --id 3 --fill     # fill the form, stop at Submit
    python3 submit.py --date 2026-07-22 --id 3 --send     # fill and press Submit

Requires the optional extras:  pip install -r requirements-apply.txt
                               python3 -m playwright install chromium

Run `apply.py` first — this sends the resume and cover letter that produced, so what
gets submitted is exactly what you read.

What it will not do:
  - invent an answer. A required question your profile and config can't answer stops
    the run and hands you the form, with everything else already filled in.
  - touch a CAPTCHA, or pretend to be a human to a bot check.
  - apply twice. Every send is recorded in applications/submitted.jsonl.
"""
import argparse
import datetime as _dt
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(ROOT, "applications", "submitted.jsonl")


def _load_yaml(name):
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        raise SystemExit(f"Missing {name} — run `python3 onboard.py` first.")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _slug(s):
    """Must match apply.py's — that's where the package folder name comes from."""
    import re
    ascii_ = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return ascii_ or re.sub(r"\W+", "-", s.lower()).strip("-_") or "company"


def load_log():
    if not os.path.exists(LOG):
        return []
    out = []
    with open(LOG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    return out


def record(entry):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def package_for(job, job_id):
    """The files apply.py produced for this job."""
    d = os.path.join(ROOT, "applications", f"{_slug(job['company'])}_{job_id}")
    pkg = {"dir": d}
    for key, name in (("resume_pdf", "resume.pdf"), ("cover_pdf", "cover_letter.pdf")):
        path = os.path.join(d, name)
        if os.path.exists(path):
            pkg[key] = path
    cover_md = os.path.join(d, "cover_letter.md")
    if os.path.exists(cover_md):
        with open(cover_md, encoding="utf-8") as f:
            pkg["cover_text"] = f.read().strip()
    return pkg


def describe(assignments, unresolved, redact=True):
    print("\n  Will fill:")
    for a in assignments:
        f = a["field"]
        name = f.get("label") or f.get("name") or f.get("id") or f"#{f['idx']}"
        value = a["value"]
        if a["kind"] == "file":
            shown = os.path.basename(str(value))
        elif a["kind"] == "check":
            shown = "✓"
        else:
            shown = str(value).replace("\n", " ")
            if redact and len(shown) > 60:
                shown = shown[:57] + "..."
        print(f"    • {name[:52]:<54} {a['kind']:<6} {shown}")
    if unresolved:
        print("\n  \033[33mCannot answer (these stop a send):\033[0m")
        for f, why in unresolved:
            name = f.get("label") or f.get("name") or f.get("id") or f"#{f['idx']}"
            print(f"    • {name[:52]:<54} {why}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--fill", action="store_true", help="fill the form, stop before Submit")
    ap.add_argument("--send", action="store_true", help="fill AND press Submit")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("--keep-open", action="store_true",
                    help="leave the browser open at the end so you can finish by hand")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit(
            "Playwright isn't installed. This is an optional extra:\n"
            "    pip install -r requirements-apply.txt\n"
            "    python3 -m playwright install chromium")

    from jobhunt import forms

    jpath = os.path.join(ROOT, "digests", f"jobs_{args.date}.json")
    if not os.path.exists(jpath):
        raise SystemExit(f"No shortlist at {jpath} — run `python3 run.py` first.")
    with open(jpath, encoding="utf-8") as f:
        jobs = json.load(f)
    job = next((j for j in jobs if j.get("idx") == args.id), None)
    if not job:
        raise SystemExit(f"No job #{args.id} in {jpath}.")

    profile = _load_yaml("profile.yaml")
    cfg = _load_yaml("config.yaml")
    apply_cfg = cfg.get("apply") or {}

    url = job.get("apply_url") or job.get("url")
    ats = forms.detect_ats(url)
    pkg = package_for(job, args.id)

    print(f"\n\033[1m{job['title']} @ {job['company']}\033[0m")
    print(f"  {url}")
    print(f"  ATS: {ats or 'unknown'}   package: {os.path.relpath(pkg['dir'], ROOT)}")

    if not pkg.get("resume_pdf"):
        raise SystemExit(f"\n  No resume.pdf in {pkg['dir']}.\n"
                         f"  Run: python3 apply.py --date {args.date} --id {args.id}")

    # Already sent?
    prior = [e for e in load_log() if e.get("url") == url and e.get("status") == "submitted"]
    if prior and args.send:
        raise SystemExit(f"\n  Already submitted on {prior[-1].get('at')}. Not applying twice.")

    # Daily cap — a hedge against a loop, and against turning a targeted hunt into spam.
    cap = int(apply_cfg.get("daily_cap", 10))
    today = _dt.datetime.now().strftime("%Y-%m-%d")
    sent_today = sum(1 for e in load_log()
                     if e.get("status") == "submitted" and str(e.get("at", "")).startswith(today))
    if args.send and sent_today >= cap:
        raise SystemExit(f"\n  Daily cap reached ({sent_today}/{cap}). "
                         f"Raise `apply.daily_cap` in config.yaml if you mean it.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not (args.headed or args.keep_open))
        page = browser.new_page()
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(int(apply_cfg.get("settle_ms", 3500)))

        fields = forms.collect_fields(page)
        blocked = forms.blocking_reason(ats, fields, page)
        assignments, unresolved = forms.plan(fields, profile, cfg, pkg)
        print(f"  {len(fields)} fields on the page")
        describe(assignments, unresolved)

        status, note = "planned", ""
        if not (args.fill or args.send):
            print("\n  Plan only — nothing was typed. Add --fill or --send to act.")
        else:
            failures = forms.apply_assignments(page, assignments)
            for name, err in failures:
                print(f"    \033[33mcould not fill\033[0m {name}: {err}")
            status = "filled"
            if args.send:
                if blocked:
                    status, note = "handed_off", blocked
                elif unresolved:
                    status, note = "handed_off", f"{len(unresolved)} unanswerable required field(s)"
                elif failures:
                    status, note = "handed_off", f"{len(failures)} field(s) failed to fill"
                else:
                    btn = forms.find_submit(page)
                    if btn is None:
                        status, note = "handed_off", "no submit button found"
                    else:
                        before = page.url
                        btn.click()
                        page.wait_for_timeout(int(apply_cfg.get("confirm_ms", 7000)))
                        ok, evidence = forms.verify_submitted(page, before)
                        status = "submitted" if ok else "uncertain"
                        note = evidence

        record({"at": _dt.datetime.now().isoformat(timespec="seconds"),
                "company": job["company"], "title": job["title"], "url": url,
                "ats": ats, "status": status, "note": note})

        print()
        if status == "submitted":
            print("  \033[32m✓ Submitted.\033[0m Logged in applications/submitted.jsonl")
            print(f"  Evidence: {note}")
            print("  Check your email for the confirmation — that's the real receipt.")
        elif status == "uncertain":
            print(f"  \033[33m? Clicked Submit, but could not confirm it went through:\033[0m {note}")
            print("  Treat this as NOT submitted until you've checked. Open the URL above")
            print("  in your own browser and look, or check for a confirmation email.")
            print("  (Logged as `uncertain`, so it won't count as applied.)")
        elif status == "handed_off":
            print(f"  \033[33m→ Handed to you: {note}\033[0m")
            print("  Everything answerable is already filled in. Open the URL above in")
            print("  your own browser, finish the rest, and press Submit yourself.")
        elif status == "filled":
            print("  Filled, stopped before Submit (no --send).")

        if args.keep_open:
            input("\n  Browser is open. Press Enter here to close it...")
        browser.close()

    return 0 if status in ("submitted", "planned", "filled") else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(1)
