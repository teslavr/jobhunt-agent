#!/usr/bin/env python3
"""End-to-end test of submit.py, including a real Submit click — against a local
fixture served over http, never a real employer.

    python3 tests/test_submit.py

Covers: plan-only mode types nothing · --send fills and submits · the run is logged ·
a second --send refuses to apply twice · the daily cap stops a run · a form with an
unanswerable required field is handed off instead of submitted.
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
DATE = "1999-01-01"                       # a date no real run will ever use

failures = []


def check(name, ok, detail=""):
    print(f"  {'✓' if ok else '✗'} {name}" + ("" if ok else f"\n      {detail}"))
    if not ok:
        failures.append(name)


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=FIXTURES)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    handler.log_message = lambda *a, **k: None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def write_state(port, form="lever.co/apply.html"):
    """A shortlist, a profile, a config and an application package — the state
    submit.py expects, all under test-only names."""
    os.makedirs(os.path.join(ROOT, "digests"), exist_ok=True)
    url = f"http://127.0.0.1:{port}/{form}"
    job = {"idx": 1, "company": "Fixture Co", "title": "Solutions Engineer",
           "url": url, "apply_url": url, "location": "Remote", "remote": True,
           "description": "", "source": "lever", "score": 50, "track": "t",
           "reasons": [], "candidate_fit": {}, "role_fit": {}}
    with open(os.path.join(ROOT, "digests", f"jobs_{DATE}.json"), "w") as f:
        json.dump([job], f)

    pkg = os.path.join(ROOT, "applications", "fixture-co_1")
    os.makedirs(pkg, exist_ok=True)
    with open(os.path.join(pkg, "resume.pdf"), "wb") as f:
        f.write(b"%PDF-1.4\n%fixture\n")
    with open(os.path.join(pkg, "cover_letter.md"), "w") as f:
        f.write("Dear team, I am writing about the role.")
    return url


def run_submit(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "submit.py"),
                           "--date", DATE, "--id", "1", *args],
                          capture_output=True, text=True, cwd=ROOT, timeout=180)


def log_entries():
    path = os.path.join(ROOT, "applications", "submitted.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def cleanup(saved_profile, saved_config):
    for p in [os.path.join(ROOT, "digests", f"jobs_{DATE}.json"),
              os.path.join(ROOT, "applications", "submitted.jsonl")]:
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(os.path.join(ROOT, "applications", "fixture-co_1"), ignore_errors=True)
    for name, saved in (("profile.yaml", saved_profile), ("config.yaml", saved_config)):
        path = os.path.join(ROOT, name)
        if saved is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w") as f:
                f.write(saved)


def main():
    # Preserve whatever real config the user has; restore it at the end.
    def read(name):
        p = os.path.join(ROOT, name)
        return open(p).read() if os.path.exists(p) else None
    saved_profile, saved_config = read("profile.yaml"), read("config.yaml")

    with open(os.path.join(ROOT, "profile.yaml"), "w") as f:
        f.write("name: Jane Roe\nemail: jane@example.com\nphone: '+49 30 000000'\n"
                "location: Berlin, Germany\nlinkedin: linkedin.com/in/janeroe\nwebsite: ''\n"
                "languages: {english: native, german: professional}\n"
                "experience:\n  - {title: PM, company: Example GmbH, dates: '2021-', bullets: []}\n")
    with open(os.path.join(ROOT, "config.yaml"), "w") as f:
        f.write("apply:\n  daily_cap: 10\n  answers: []\n")

    httpd, port = serve()
    try:
        write_state(port)
        if os.path.exists(os.path.join(ROOT, "applications", "submitted.jsonl")):
            os.remove(os.path.join(ROOT, "applications", "submitted.jsonl"))

        print("\nPlan only (no flags) — must type nothing")
        r = run_submit()
        check("exits cleanly", r.returncode == 0, r.stderr[-400:])
        check("says plan only", "Plan only" in r.stdout, r.stdout[-300:])
        check("lists the fields it would fill", "Will fill:" in r.stdout)
        check("logged as planned", log_entries()[-1]["status"] == "planned", log_entries()[-1:])

        print("\n--send — fills and actually submits")
        r = run_submit("--send")
        check("exits cleanly", r.returncode == 0, r.stderr[-400:])
        check("reports success", "Submitted." in r.stdout, r.stdout[-400:])
        last = log_entries()[-1]
        check("logged as submitted", last["status"] == "submitted", last)
        check("landed on the confirmation page", "submitted.html" in last.get("note", ""), last)

        print("\n--send again — must refuse")
        r = run_submit("--send")
        check("refuses a duplicate", "Not applying twice" in (r.stdout + r.stderr),
              (r.stdout + r.stderr)[-300:])

        print("\nDaily cap")
        with open(os.path.join(ROOT, "config.yaml"), "w") as f:
            f.write("apply:\n  daily_cap: 1\n  answers: []\n")
        write_state(port, form="lever.co/apply.html")     # same url, so also a dup...
        os.remove(os.path.join(ROOT, "applications", "submitted.jsonl"))
        with open(os.path.join(ROOT, "applications", "submitted.jsonl"), "w") as f:
            f.write(json.dumps({"at": __import__("datetime").datetime.now().isoformat(),
                                "url": "http://elsewhere/x", "status": "submitted"}) + "\n")
        r = run_submit("--send")
        check("stops at the cap", "Daily cap reached" in (r.stdout + r.stderr),
              (r.stdout + r.stderr)[-300:])

        print("\nUnanswerable required question — hand off, do not submit")
        with open(os.path.join(ROOT, "config.yaml"), "w") as f:
            f.write("apply:\n  daily_cap: 10\n  answers: []\n")
        os.remove(os.path.join(ROOT, "applications", "submitted.jsonl"))
        # greenhouse fixture has a required free-text question and no config answer
        shutil.copy(os.path.join(FIXTURES, "greenhouse_form.html"),
                    os.path.join(FIXTURES, "lever.co", "gh.html"))
        write_state(port, form="lever.co/gh.html")
        r = run_submit("--send")
        check("hands off instead of submitting", "Handed to you" in r.stdout, r.stdout[-400:])
        last = log_entries()[-1]
        check("logged as handed_off", last["status"] == "handed_off", last)
        check("reason names the unanswerable field",
              "unanswerable" in last.get("note", ""), last)
        os.remove(os.path.join(FIXTURES, "lever.co", "gh.html"))

        print("\nClick that goes nowhere — must NOT be reported as submitted")
        os.remove(os.path.join(ROOT, "applications", "submitted.jsonl"))
        write_state(port, form="lever.co/deadend.html")
        r = run_submit("--send")
        check("does not claim success", "Submitted." not in r.stdout, r.stdout[-300:])
        check("says it could not confirm", "could not confirm" in r.stdout, r.stdout[-300:])
        last = log_entries()[-1]
        check("logged as uncertain", last["status"] == "uncertain", last)
    finally:
        httpd.shutdown()
        cleanup(saved_profile, saved_config)

    print(f"\n{'ALL PASSED' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
