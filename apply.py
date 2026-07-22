#!/usr/bin/env python3
"""Prepare an application package for ONE job from the digest — for you to review & send.

    python3 apply.py --date 2026-07-18 --id 3

Reads digests/jobs_<date>.json, then writes into applications/<company>_<id>/:
  - resume.md        tailored: skills + experience bullets reordered to the role
  - cover_letter.md  role-specific, in your tone, using your differentiators
  - checklist.md     apply link, "do you pass" summary, gaps to address, flags to weigh

IT NEVER SUBMITS ANYTHING. No form is filled, no message is sent. You proofread and apply.
"""
import argparse
import json
import os
import re

import yaml

from jobhunt import render_docs, llm
from jobhunt.coverletter import intro, closing

ROOT = os.path.dirname(os.path.abspath(__file__))


def _load_yaml(name):
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        raise SystemExit(f"Missing {name} — run `python3 onboard.py` first.")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _flat_skills(profile):
    out = []
    for group in (profile.get("skills") or {}).values():
        out.extend(group)
    return out


def _matched(job_text, phrases):
    jt = job_text.lower()
    return [p for p in phrases if str(p).lower() in jt]


def _contact_line(profile):
    bits = [profile.get("location"), profile.get("email"), profile.get("phone"),
            profile.get("linkedin"), profile.get("website")]
    return " · ".join(str(b) for b in bits if b)


def build_resume_model(profile, job, llm_out=None):
    """Structured, role-tailored resume. If `llm_out` is present (an LLM rewrote the
    summary + bullets), use it; otherwise fall back to a mechanical reorder. Skills,
    education and languages always come straight from the profile — facts, not rewrites."""
    jt = f"{job['title']}\n{job['description']}".lower()
    skills = _flat_skills(profile)
    hit = _matched(jt, skills)
    ordered_skills = (hit + [s for s in skills if s not in hit])[:22]

    llm_bullets = {}
    if llm_out:
        for e in llm_out.get("experience", []):
            if e.get("company") and e.get("bullets"):
                llm_bullets[e["company"].strip().lower()] = e["bullets"]

    experience = []
    for exp in profile.get("experience") or []:
        rewritten = llm_bullets.get(str(exp.get("company", "")).strip().lower())
        if rewritten:
            bullets = rewritten
        else:
            bullets = sorted(exp.get("bullets") or [],
                             key=lambda b: -sum(1 for h in hit if str(h).lower() in b.lower()))
        experience.append({"title": exp.get("title", ""), "company": exp.get("company", ""),
                           "dates": exp.get("dates", ""), "bullets": bullets})

    if llm_out:
        tailored = f"Tailored by {llm_out['_model']} for {job['title']} @ {job['company']}."
    elif hit:
        tailored = f"Tailored for {job['title']} @ {job['company']}: {', '.join(hit[:6])}."
    else:
        tailored = None

    langs = profile.get("languages") or {}
    return {
        "name": profile.get("name", ""),
        "contact": _contact_line(profile),
        "headline": profile.get("headline", ""),
        "tailored_note": tailored,
        "summary": (llm_out.get("summary") if llm_out else None)
                   or str(profile.get("summary", "")).strip(),
        "experience": experience,
        "skills": ordered_skills,
        "education": profile.get("education") or [],
        "languages": ", ".join(f"{str(k).capitalize()} ({v})" for k, v in langs.items()),
    }


def render_resume_md(model):
    L = [f"# {model['name']}", model["contact"], ""]
    if model.get("headline"):
        L += [f"**{model['headline']}**", ""]
    if model.get("tailored_note"):
        L += [f"> _{model['tailored_note']}_", ""]
    L += ["## Summary", model["summary"], "", "## Experience"]
    for exp in model["experience"]:
        L.append(f"### {exp['title']} — {exp['company']}  ·  {exp['dates']}")
        L += [f"- {b}" for b in exp["bullets"]]
        L.append("")
    L += ["## Skills", " · ".join(str(s) for s in model["skills"])]
    if model["education"]:
        L += ["", "## Education"] + [f"- {e}" for e in model["education"]]
    if model["languages"]:
        L += ["", "## Languages", model["languages"]]
    return "\n".join(L)


def tailor_cover(profile, job, cfg, llm_out=None):
    if llm_out and llm_out.get("cover_letter"):
        return llm_out["cover_letter"]
    # Weave in the specific strengths the fit engine found for this role.
    cf = job.get("candidate_fit") or {}
    strengths = cf.get("strengths", [])
    hook = f" What lines up here: {strengths[0].lower()}." if strengths else ""
    n = int(((cfg or {}).get("cover") or {}).get("max_differentiators", 3))
    bullets = "\n".join(f"- {d}" for d in (profile.get("differentiators") or [])[:n])
    parts = [f"{intro(job, cfg)}{hook}"]
    if bullets:
        parts.append(bullets)
    parts.append(closing(job, profile, cfg))
    return "\n\n".join(parts)


def checklist(profile, job, mode="mechanical"):
    cf = job.get("candidate_fit") or {}
    rf = job.get("role_fit") or {}
    L = []
    L.append(f"# Application checklist — {job['title']} @ {job['company']}\n")
    L.append(f"_Resume & cover tailored by: **{mode}**._\n")
    L.append("> ⚠️ **Nothing has been submitted.** These are drafts. Read, edit, then apply "
             "yourself at the link below.\n")
    L.append(f"- **Apply at:** {job.get('apply_url') or job['url']}")
    L.append(f"- **Posting:** {job['url']}")
    if job.get("salary_summary"):
        L.append(f"- **Comp:** {job['salary_summary']}")
    L.append(f"- **Location:** {job['location'] or ('Remote' if job['remote'] else '—')}")
    L.append("")
    L.append(f"**Do you pass?** {cf.get('verdict', '?')} ({cf.get('score', '?')}/100)")
    for s in cf.get("strengths", []):
        L.append(f"- 👍 {s}")
    for g in cf.get("gaps", []):
        L.append(f"- ⚠️ address in cover/interview: {g}")
    for b in cf.get("blockers", []):
        L.append(f"- ⛔ blocker: {b}")
    L.append("")
    L.append(f"**Suits you?** {rf.get('score', '?')}/100")
    for p in rf.get("pluses", []):
        L.append(f"- 👍 {p}")
    for fl in rf.get("flags", []):
        L.append(f"- ⚠️ weigh: {fl}")
    L.append("")
    L.append("**Before you send:** proofread the resume + cover, confirm remote/timezone & "
             "work-authorization fit, and check comp against your floor.")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--tailored", help="path to a JSON {summary, experience, cover_letter} "
                    "written by an agent in-session — used instead of an API call")
    args = ap.parse_args()

    jpath = os.path.join(ROOT, "digests", f"jobs_{args.date}.json")
    if not os.path.exists(jpath):
        raise SystemExit(f"No shortlist at {jpath} — run `python3 run.py --date {args.date}` first.")
    with open(jpath, encoding="utf-8") as f:
        jobs = json.load(f)
    job = next((j for j in jobs if j.get("idx") == args.id), None)
    if not job:
        raise SystemExit(f"No job #{args.id} in {jpath} (have 1..{len(jobs)}).")

    profile = _load_yaml("profile.yaml")
    cfg = _load_yaml("config.yaml")
    out_dir = os.path.join(ROOT, "applications", f"{_slug(job['company'])}_{args.id}")
    os.makedirs(out_dir, exist_ok=True)

    if args.tailored:  # rewritten in-session by a coding agent — no API key needed
        with open(args.tailored, encoding="utf-8") as f:
            llm_out = json.load(f)
        llm_out.setdefault("_model", "coding agent (in-session)")
    else:
        llm_out = llm.tailor(profile, job, cfg)
    mode = llm_out["_model"] if llm_out else "mechanical (no LLM key)"
    model = build_resume_model(profile, job, llm_out)
    cover = tailor_cover(profile, job, cfg, llm_out)

    # Markdown (editable) + DOCX + PDF (submit-ready)
    written = []
    for name, content in {"resume.md": render_resume_md(model),
                          "cover_letter.md": cover,
                          "checklist.md": checklist(profile, job, mode)}.items():
        path = os.path.join(out_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(name)
    for name, fn, arg in [
        ("resume.docx", render_docs.resume_docx, model),
        ("resume.pdf", render_docs.resume_pdf, model),
        ("cover_letter.docx", render_docs.cover_docx, cover),
        ("cover_letter.pdf", render_docs.cover_pdf, cover),
    ]:
        try:
            fn(arg, os.path.join(out_dir, name))
            written.append(name)
        except Exception as e:  # noqa: BLE001 - rendering is best-effort; md always exists
            print(f"  (skipped {name}: {e})")

    print(f"Prepared package for #{args.id}: {job['title']} @ {job['company']}")
    print(f"  tailored by: {mode}")
    print(f"  {out_dir}/")
    for name in written:
        print(f"    - {name}")
    print("\n⚠️  Nothing submitted. Review the files, then apply yourself at:")
    print(f"    {job.get('apply_url') or job['url']}")


if __name__ == "__main__":
    main()
