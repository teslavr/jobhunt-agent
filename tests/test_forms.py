#!/usr/bin/env python3
"""Form planning + filling, against local fixtures that mirror the real DOM of
Greenhouse, Lever and Ashby application forms (captured 2026-07-22).

    python3 tests/test_forms.py

No network, no real employer touched. Run this after changing jobhunt/forms.py.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobhunt import forms  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")

PROFILE = {
    "name": "Jane Roe",
    "email": "jane@example.com",
    "phone": "+49 30 000000",
    "location": "Berlin, Germany",
    "linkedin": "linkedin.com/in/janeroe",
    "website": "",
    "languages": {"english": "native", "german": "professional"},
    "experience": [{"company": "Example GmbH", "title": "PM", "dates": "2021-", "bullets": []}],
}
CFG = {"apply": {"answers": []}}

failures = []


def check(name, got, want):
    ok = got == want
    print(f"  {'✓' if ok else '✗'} {name}"
          + ("" if ok else f"\n      got:  {got!r}\n      want: {want!r}"))
    if not ok:
        failures.append(name)


def values_by_label(assignments):
    out = {}
    for a in assignments:
        key = a["field"].get("label") or a["field"].get("name") or a["field"].get("id")
        out[key] = a["value"]
    return out


def run(page, fixture, ats, package, cfg=CFG):
    page.goto("file://" + os.path.join(FIXTURES, fixture))
    fields = forms.collect_fields(page)
    assignments, unresolved = forms.plan(fields, PROFILE, cfg, package)
    blocked = forms.blocking_reason(ats, fields, page)
    return fields, assignments, unresolved, blocked


def main():
    from playwright.sync_api import sync_playwright

    resume = os.path.join(FIXTURES, "fake_resume.pdf")
    with open(resume, "wb") as f:
        f.write(b"%PDF-1.4\n%fake fixture file\n")
    package = {"resume_pdf": resume, "cover_text": "Dear team, ..."}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        print("\nLever — full name, location, company, language checkboxes")
        fields, assigns, unres, blocked = run(page, "lever.co/apply.html", "lever", package)
        v = values_by_label(assigns)
        check("detects 11 fields", len(fields), 11)
        check("full name", v.get("Full name ✱"), "Jane Roe")
        check("email", v.get("Email ✱"), "jane@example.com")
        check("phone", v.get("Phone"), "+49 30 000000")
        check("current location", v.get("Current location ✱"), "Berlin, Germany")
        check("current company", v.get("Current company"), "Example GmbH")
        check("linkedin", v.get("LinkedIn URL"), "linkedin.com/in/janeroe")
        check("github left empty (not in profile)", "GitHub URL" in v, False)
        check("resume attached", os.path.basename(str(v.get("Resume/CV"))), "fake_resume.pdf")
        check("ticks English", v.get("English (ENG)"), True)
        check("ticks German", v.get("German (DEU)"), True)
        check("does NOT tick Japanese", "Japanese (JPN)" in v, False)
        check("nothing unresolved", [f.get("label") for f, _ in unres], [])
        check("not blocked", blocked, None)

        failed = forms.apply_assignments(page, assigns)
        check("all fields filled without error", failed, [])
        check("name really in the DOM", page.input_value("#f_name"), "Jane Roe")
        check("english checkbox really ticked", page.is_checked("input[name='cards[x][English]']"), True)
        check("japanese checkbox untouched", page.is_checked("input[name='cards[x][Japanese]']"), False)
        check("submit button found", forms.find_submit(page) is not None, True)

        print("\nGreenhouse — split name, and a required question only a human can answer")
        fields, assigns, unres, blocked = run(page, "greenhouse_form.html", "greenhouse", package)
        v = values_by_label(assigns)
        check("first name", v.get("First Name*"), "Jane")
        check("last name", v.get("Last Name*"), "Roe")
        check("email", v.get("Email*"), "jane@example.com")
        check("custom question is unresolved",
              [f.get("label") for f, _ in unres], ["Why do you want to work here?*"])
        check("not blocked by CAPTCHA", blocked, None)
        forms.apply_assignments(page, assigns)
        check("first name in DOM", page.input_value("#first_name"), "Jane")
        check("custom question left blank", page.input_value("#question_999"), "")

        print("\nGreenhouse — the same question, answered by config")
        cfg = {"apply": {"answers": [
            {"match": r"why do you want to work", "value": "Because I know the domain."}]}}
        _, assigns, unres, _ = run(page, "greenhouse_form.html", "greenhouse", package, cfg)
        v = values_by_label(assigns)
        check("config answer used", v.get("Why do you want to work here?*"),
              "Because I know the domain.")
        check("nothing unresolved now", [f.get("label") for f, _ in unres], [])

        print("\nAshby — must be handed off (CAPTCHA)")
        fields, assigns, unres, blocked = run(page, "ashby_form.html", "ashby", package)
        check("CAPTCHA detected", "CAPTCHA" in (blocked or ""), True)
        v = values_by_label(assigns)
        check("still fills what it can", v.get("Name"), "Jane Roe")

        print("\nUnknown ATS is never automated")
        check("unknown ats blocked", forms.blocking_reason(None, [], None) is not None, True)
        check("workable not automated", "not automated" in forms.blocking_reason("workable", [], None), True)

        print("\ndetect_ats")
        check("greenhouse url", forms.detect_ats("https://job-boards.greenhouse.io/x/jobs/1"), "greenhouse")
        check("lever url", forms.detect_ats("https://jobs.lever.co/x/abc/apply"), "lever")
        check("ashby url", forms.detect_ats("https://jobs.ashbyhq.com/x/y/application"), "ashby")
        check("random url", forms.detect_ats("https://careers.example.com/1"), None)

        browser.close()
    os.remove(resume)

    print(f"\n{'ALL PASSED' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
