#!/usr/bin/env python3
"""Onboarding: interview the user, then write profile.yaml and config.yaml.

    python3 onboard.py                # full interview
    python3 onboard.py --resume cv.md # skip the "where's your resume" question

With GEMINI_API_KEY or ANTHROPIC_API_KEY exported, your resume is parsed into
structured profile fields and your free-text answer about the roles you want is
turned into a search strategy. Without a key, everything still works — you get a
filled-in skeleton to edit by hand, which takes about ten minutes.

Nothing here is sent anywhere except (optionally) to the LLM provider whose key
you exported. Both output files stay local and are gitignored.
"""
import argparse
import os
import shutil
import subprocess
import sys

import yaml

from jobhunt import llm, lang

ROOT = os.path.dirname(os.path.abspath(__file__))

PROFILE = os.path.join(ROOT, "profile.yaml")
CONFIG = os.path.join(ROOT, "config.yaml")
COMPANIES = os.path.join(ROOT, "companies.yaml")
PROFILE_EXAMPLE = os.path.join(ROOT, "profile.example.yaml")
CONFIG_EXAMPLE = os.path.join(ROOT, "config.example.yaml")
COMPANIES_EXAMPLE = os.path.join(ROOT, "companies.example.yaml")
SOURCES = os.path.join(ROOT, "sources.yaml")


def pick_sources(catalogue, profile, remote_wanted):
    """Choose which feeds to enable from sources.yaml, based on where the person is
    and whether they want remote. Returns (feed_entries, explanations)."""
    rules = catalogue.get("selection") or {}
    location = f"{profile.get('location', '')} {profile.get('work_authorization', '')}".lower()

    wanted_tags = set(rules.get("always") or ["always"])
    if remote_wanted:
        wanted_tags |= set(rules.get("if_remote") or ["remote"])
    wanted_tags |= set(rules.get("if_tech") or [])
    for needle, tag in (rules.get("region_tags") or {}).items():
        if str(needle).lower() in location:
            wanted_tags.add(tag)

    feeds, why = [], []
    for src in catalogue.get("sources") or []:
        if src.get("kind") == "per_company":
            continue
        tags = set(src.get("tags") or [])
        hit = tags & wanted_tags
        if not hit:
            continue
        entry = {"name": src.get("name", src["key"]), "ats": src["key"]}
        if src["key"] == "workable":
            entry.update({"max_queries": 8, "pages": 2})
        if src["key"] == "smartrecruiters":
            entry.update({"max_queries": 6, "per_query": 100, "detail_budget": 60})
        feeds.append(entry)
        why.append(f"{src.get('name', src['key'])} ({', '.join(sorted(hit))})")
    return feeds, why


# ------------------------------------------------------------------- prompting
def ask(question, default="", required=False):
    suffix = f" [{default}]" if default else ""
    while True:
        try:
            got = input(f"  {question}{suffix}: ").strip()
        except EOFError:
            got = ""
        if not got and default:
            return default
        if got or not required:
            return got
        print("    (this one is needed)")


def ask_multiline(question):
    print(f"  {question}")
    print("    (write as much as you like; finish with an empty line)")
    lines = []
    while True:
        try:
            line = input("    ")
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line)
    return "\n".join(lines).strip()


def ask_yes(question, default=True):
    d = "Y/n" if default else "y/N"
    got = ask(f"{question} ({d})").lower()
    if not got:
        return default
    return got.startswith("y")


def ask_list(question, default=None):
    got = ask(question, ", ".join(default) if default else "")
    return [p.strip() for p in got.split(",") if p.strip()]


def ask_int(question, default=None):
    while True:
        got = ask(question, str(default) if default is not None else "")
        if not got:
            return default
        try:
            return int(got.replace(",", "").replace(" ", "").replace("_", ""))
        except ValueError:
            print("    (a number, please — e.g. 75000)")


def section(title):
    print(f"\n\033[1m{title}\033[0m")


# ----------------------------------------------------------------- resume text
def read_resume(path):
    """Best-effort plain text out of .md/.txt/.docx/.pdf. Returns text or None."""
    if not path or not os.path.exists(path):
        return None
    ext = os.path.splitext(path)[1].lower()
    if ext in (".md", ".txt", ".markdown", ".rst"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    if ext == ".docx":
        try:
            from docx import Document
            return "\n".join(p.text for p in Document(path).paragraphs)
        except Exception as e:  # noqa: BLE001
            print(f"    (couldn't read the .docx: {e})")
            return None
    if ext == ".pdf":
        if shutil.which("pdftotext"):
            try:
                out = subprocess.run(["pdftotext", "-layout", path, "-"],
                                     capture_output=True, text=True, timeout=60)
                if out.stdout.strip():
                    return out.stdout
            except Exception:  # noqa: BLE001
                pass
        try:
            import pypdf
            reader = pypdf.PdfReader(path)
            return "\n".join(p.extract_text() or "" for p in reader.pages)
        except Exception:  # noqa: BLE001
            pass
        print("    (can't read PDFs here — install `pypdf`, or export the resume "
              "to .md/.txt and point me at that)")
        return None
    print(f"    (unsupported file type: {ext})")
    return None


# ---------------------------------------------------------------------- writer
def dump(data, path, header):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header)
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, width=88)
    print(f"  wrote {os.path.relpath(path, ROOT)}")


def load_example(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--resume", help="path to your resume (.md/.txt/.docx/.pdf)")
    ap.add_argument("--force", action="store_true", help="overwrite existing files")
    args = ap.parse_args()

    existing = [p for p in (PROFILE, CONFIG, COMPANIES) if os.path.exists(p)]
    if existing and not args.force:
        names = ", ".join(os.path.basename(p) for p in existing)
        print(f"{names} already exist(s).")
        if not ask_yes("Overwrite?", default=False):
            print("Nothing changed.")
            return

    cfg_base = load_example(CONFIG_EXAMPLE)
    has_llm = llm.available(cfg_base)
    todo = []       # things the user must still fix by hand, printed at the end

    print("\n\033[1mjobhunt-agent — setup\033[0m")
    print("Answers go into profile.yaml (you), config.yaml (how to hunt) and")
    print("companies.yaml (where to look). All plain YAML — editable afterwards.")
    if has_llm:
        print("\033[2mAn LLM key is set: your resume and your answers will be parsed "
              "into structured config.\033[0m")
    else:
        print("\033[2mNo LLM key set (GEMINI_API_KEY / ANTHROPIC_API_KEY). Setup still "
              "works — you'll fill in a few things by hand.\033[0m")

    # ---------------------------------------------------------------- identity
    section("1. Who are you")
    profile = {
        "name": ask("Full name", required=True),
        "location": ask("Where are you based (city, country, timezone)", required=True),
        "email": ask("Email", required=True),
        "phone": ask("Phone (optional)"),
        "linkedin": ask("LinkedIn URL or handle (optional)"),
        "website": ask("Personal site / portfolio (optional)"),
    }

    section("2. Where you can work")
    profile["work_authorization"] = ask(
        "Work authorization (e.g. 'EU (Portugal)', 'US citizen', 'UK + EU')", required=True)
    profile["open_to_relocation"] = ask_yes("Open to relocation?", default=False)
    profile["remote_only"] = ask_yes("Remote only?", default=True)
    profile["timezone"] = ask("Your timezone (e.g. CET, GMT, EST)")

    section("3. Money")
    currency = ask("Currency", default="EUR").upper()
    floor = ask_int("Hard minimum, annual (a role below this is dropped)", 60000)
    target = ask_int("The number you actually want, annual", int(floor * 1.2))
    profile["salary"] = {"currency": currency, "floor": floor, "target": target}

    # ------------------------------------------------------------------ resume
    section("4. Your background")
    resume_path = args.resume or ask(
        "Path to your resume (.md / .txt / .docx / .pdf) — blank to skip")
    resume_text = read_resume(os.path.expanduser(resume_path)) if resume_path else None

    parsed = None
    if resume_text and has_llm:
        print("  reading your resume...")
        parsed = llm.extract_profile(resume_text, cfg_base)
        if not parsed:
            print("    (the LLM call didn't come back — falling back to manual)")
    elif resume_text and not has_llm:
        print("    (found the resume, but parsing it needs an LLM key — "
              "I'll leave a skeleton for you to fill in)")

    if parsed:
        profile["years_experience"] = parsed.get("years_experience")
        profile["headline"] = parsed.get("headline", "")
        profile["summary"] = parsed.get("summary", "")
        profile["skills"] = {k: v for k, v in (parsed.get("skills") or {}).items() if v}
        profile["languages"] = {l["language"].lower(): l["level"]
                                for l in (parsed.get("languages") or [])
                                if l.get("language")}
        profile["experience"] = parsed.get("experience") or []
        profile["education"] = parsed.get("education") or []
        profile["differentiators"] = parsed.get("differentiators") or []
        print(f"    got {len(profile['experience'])} roles, "
              f"{sum(len(v) for v in profile['skills'].values())} skills")
    else:
        example = load_example(PROFILE_EXAMPLE)
        profile["years_experience"] = ask_int("Years of experience", 10)
        profile["headline"] = ask("One-line headline (how you'd describe yourself)")
        profile["summary"] = ask_multiline("A short summary — 2-4 sentences:")
        profile["skills"] = {"core": ask_list("Your main skills (comma-separated)")}
        langs = ask_list("Languages you work in (comma-separated)", ["english"])
        profile["languages"] = {l.lower(): "professional" for l in langs}
        profile["experience"] = example["experience"]      # placeholder to edit
        profile["education"] = ask_list("Education (comma-separated, optional)")
        profile["differentiators"] = []
        todo.append("profile.yaml → `experience:` is a PLACEHOLDER copied from the "
                    "example. Replace it with your real roles — the resume generator "
                    "copies it verbatim.")
        todo.append("profile.yaml → `differentiators:` is empty. Add 3 plain sentences "
                    "about what sets you apart; they go into every cover letter.")

    section("5. What you're hunting")
    wanted = ask_multiline("What roles are you looking for? Titles, seniority, "
                           "the kind of work:")
    avoid = ask_multiline("What would make a role wrong for you? "
                          "(the things you don't want to do)")

    background = (f"{profile.get('headline', '')}\n{profile.get('summary', '')}\n" +
                  "\n".join(f"{e.get('title')} at {e.get('company')}"
                            for e in profile.get("experience") or []))

    design = None
    if has_llm and wanted:
        print("  designing your search...")
        design = llm.design_search(background, wanted, avoid, cfg_base)
        if not design:
            print("    (the LLM call didn't come back — using a simple title list)")

    cfg = dict(cfg_base)
    if design:
        tracks, li_titles = {}, {}
        for t in design.get("tracks") or []:
            key = t["key"]
            tracks[key] = {"label": t.get("label", key), "bonus": 0,
                           "titles": t.get("titles") or []}
            li_titles[key] = t.get("linkedin_titles") or (t.get("titles") or [])[:4]
        if tracks:
            cfg["tracks"] = tracks
            cfg["linkedin"] = {"track_titles": li_titles, "track_titles_short": {}}
        if design.get("title_exclude"):
            cfg["title_exclude"] = design["title_exclude"]
        if design.get("screen"):
            cfg["screen"] = design["screen"]
        if design.get("strengths"):
            cfg.setdefault("fit", {})["strengths"] = design["strengths"]
        print(f"    {len(tracks)} track(s): " + ", ".join(tracks))
    else:
        print("  Which job-title phrases should match? Lowercase substrings, as they")
        print("  appear in real postings — include the variants, e.g.")
        print("    sales engineer, solutions engineer, pre-sales, solutions consultant")
        titles = ask_list("titles")
        if titles:
            cfg["tracks"] = {"target": {"label": "🎯 Target roles", "bonus": 0,
                                        "titles": titles}}
            cfg["linkedin"] = {"track_titles": {"target": titles[:5]},
                               "track_titles_short": {}}
        else:
            todo.append("config.yaml → `tracks:` still holds the EXAMPLE job titles. "
                        "Replace them with the ones you're hunting, or every digest "
                        "will be wrong.")
        if wanted:
            cfg.setdefault("screen", {})["looking_for"] = wanted
        else:
            todo.append("config.yaml → `screen:` still holds example prose. Rewrite it "
                        "in your own words, or set `llm.role_filter: false`.")
        if avoid:
            cfg.setdefault("screen", {})["reject_when"] = avoid
        todo.append("config.yaml → `fit.strengths` and `fit.soft_gaps` are generic "
                    "examples. Tune them to your background.")

    section("6. Preferences")
    wants_def = (cfg.get("criteria") or {}).get("wants") or {}
    anti_def = (cfg.get("criteria") or {}).get("anti") or {}
    print("  Which of these matter to you? (comma-separated, blank = all)")
    print("    " + ", ".join(wants_def))
    picked = ask_list("wants")
    profile["wants"] = [w for w in (picked or list(wants_def)) if w in wants_def]
    print("\n  Which are dealbreakers or red flags? (comma-separated, blank = all)")
    print("    " + ", ".join(anti_def))
    picked = ask_list("anti")
    profile["anti"] = [a for a in (picked or list(anti_def)) if a in anti_def]

    profile["confidential"] = []

    # ------------------------------------------------------------- config bits
    cfg["salary"] = {**(cfg.get("salary") or {}), "floor": floor, "target": target,
                     "currency": currency}
    other = sorted(lang.spoken(profile) - {"en"})
    if other:
        names = ", ".join(lang.name_of(c) for c in other)
        todo.append(f"config.yaml → the cover-note templates are in English. Postings in "
                    f"{names} get their letter in that language from apply.py when an LLM "
                    f"key is set; for templated drafts in the digest too, add "
                    f"`cover.languages.<code>` (example in config.example.yaml).")
    section("7. Location scope")
    print("  Which places can you legally work from? These are matched as substrings")
    print("  against a posting's location, so 'europe, emea, remote europe' is right.")
    eligible = ask_list("eligible", (cfg.get("location") or {}).get("eligible", []))
    local = ask_list("Your own city/region, for a reserved local section (optional)")
    cfg["location"] = {**(cfg.get("location") or {}), "eligible": eligible, "local": local}
    if local:
        cfg["local_label"] = ask("Heading for that local section",
                                 default=f"📍 {local[0].title()}")

    # ----------------------------------------------------------------- sources
    section("8. Sources")
    catalogue = load_example(SOURCES)
    feeds, why = pick_sources(catalogue, profile, remote_wanted="remote" in profile["wants"]
                              or profile.get("remote_only"))
    print("  Based on where you are and what you want, I'll enable:")
    for w in why:
        print(f"    • {w}")
    print("\n  The two global ATS searches (Workable, SmartRecruiters) span thousands of")
    print("  employers and are driven by your track titles — they search, not dump.")
    if not ask_yes("Use this selection?", default=True):
        keys = ask_list("Source keys to enable (see sources.yaml)")
        feeds = [f for f in feeds if f["ats"] in keys] or feeds

    companies = load_example(COMPANIES_EXAMPLE)
    companies["feeds"] = feeds
    todo.append("companies.yaml → the `companies:` list is a generic starter. Replace "
                "it with employers you actually care about; the global searches cover "
                "the long tail, but a named list is how you catch the ones you want.")

    header_p = ("# Your profile — written by onboard.py, yours to edit.\n"
                "# See profile.example.yaml for the annotated reference.\n\n")
    header_c = ("# Your hunting strategy — written by onboard.py, yours to edit.\n"
                "# See config.example.yaml for the same file with all the comments\n"
                "# explaining what each key does.\n\n")
    header_co = ("# Where to look — written by onboard.py, yours to edit.\n"
                 "# `feeds:` was picked from sources.yaml; `companies:` is a starter list.\n\n")
    section("Writing files")
    dump(profile, PROFILE, header_p)
    dump(cfg, CONFIG, header_c)
    dump(companies, COMPANIES, header_co)

    if todo:
        print("\n\033[33m\033[1mFix these first — they're still example values:\033[0m")
        for item in todo:
            print(f"  • {item}")

    print("\n\033[1mDone.\033[0m Next:")
    steps = [
        "Skim companies.yaml — the feeds are set; swap the starter company list "
        "for employers you actually care about.",
        "python3 run.py --doctor      # verify the ATS slugs resolve",
        "python3 run.py               # -> digests/digest_<today>.md",
        "python3 web.py               # or click through it in a local UI",
    ]
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {s}")
    print("\nThe agent never applies to anything. You review the drafts and send them.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelled — nothing written.")
        sys.exit(1)
