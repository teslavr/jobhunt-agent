"""Templated first-draft cover notes.

Everything comes from config (`cover:`) and profile (`differentiators`, `name`).
Understated by default: describe plainly, no hype. A human edits and sends —
the agent never applies for you.
"""


def _first_name(profile):
    return str(profile.get("name", "")).strip().split(" ")[0] or ""


def _fmt(template, job):
    try:
        return str(template).strip().format(title=job.get("title", ""),
                                            company=job.get("company", ""))
    except (KeyError, IndexError):     # a stray brace in a hand-edited template
        return str(template).strip()


def intro(job, cfg):
    intros = ((cfg or {}).get("cover") or {}).get("intros") or {}
    tpl = intros.get(job.get("track")) or intros.get("default") or \
        "I'm reaching out about the {title} role at {company}."
    return _fmt(tpl, job)


def closing(job, profile, cfg):
    cover = (cfg or {}).get("cover") or {}
    tpl = cover.get("closing") or "If this is the kind of problem {company} is working on, I'd be glad to talk."
    sig = cover.get("signature") or "— {first_name}"
    sig = sig.replace("{first_name}", _first_name(profile))
    return f"{_fmt(tpl, job)}\n\n{sig}"


def draft(job, profile, cfg):
    """A first-draft cover note for the digest. `apply.py` builds a richer one."""
    n = int(((cfg or {}).get("cover") or {}).get("max_differentiators", 3))
    diffs = (profile.get("differentiators") or [])[:n]
    bullets = "\n".join(f"- {d}" for d in diffs)
    parts = [intro(job, cfg)]
    if bullets:
        parts.append(bullets)
    parts.append(closing(job, profile, cfg))
    return "\n\n".join(parts)
