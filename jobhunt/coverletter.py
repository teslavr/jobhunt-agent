"""Templated first-draft cover notes.

Everything comes from config (`cover:`) and profile (`differentiators`, `name`).
Understated by default: describe plainly, no hype. A human edits and sends —
the agent never applies for you.

Language: the note is written in the posting's language when you work in it and
`cover.languages.<code>` holds templates for it (see config.example.yaml). Without
those templates the draft stays in your default language, and the digest says so —
`apply.py` with an LLM (or a coding agent) still writes the full letter in the
posting's language.
"""
from .lang import code_of, cover_language


def _first_name(profile):
    return str(profile.get("name", "")).strip().split(" ")[0] or ""


def _fmt(template, job):
    try:
        return str(template).strip().format(title=job.get("title", ""),
                                            company=job.get("company", ""))
    except (KeyError, IndexError):     # a stray brace in a hand-edited template
        return str(template).strip()


def letter_languages(job, profile, cfg):
    """(language the letter should be in, language the templates can produce)."""
    cover = (cfg or {}).get("cover") or {}
    want = job.get("cover_lang") or cover_language(job, profile, cfg)
    home = code_of(cover.get("default_language")) or "en"
    have = want if want == home or want in _blocks(cfg) else home
    return want, have


def _blocks(cfg):
    """`cover.languages`, keyed by code — `ru:` and `russian:` both work."""
    raw = ((cfg or {}).get("cover") or {}).get("languages") or {}
    return {(code_of(k) or str(k).lower()): v for k, v in raw.items() if isinstance(v, dict)}


def _templates(cfg, lang):
    return _blocks(cfg).get(lang) or (cfg or {}).get("cover") or {}


def intro(job, cfg, lang=None):
    intros = _templates(cfg, lang).get("intros") or {}
    tpl = intros.get(job.get("track")) or intros.get("default") or \
        "I'm reaching out about the {title} role at {company}."
    return _fmt(tpl, job)


def closing(job, profile, cfg, lang=None):
    t = _templates(cfg, lang)
    base = (cfg or {}).get("cover") or {}
    tpl = t.get("closing") or base.get("closing") or \
        "If this is the kind of problem {company} is working on, I'd be glad to talk."
    sig = t.get("signature") or base.get("signature") or "— {first_name}"
    sig = sig.replace("{first_name}", _first_name(profile))
    return f"{_fmt(tpl, job)}\n\n{sig}"


def differentiators(profile, cfg, lang=None):
    n = int(((cfg or {}).get("cover") or {}).get("max_differentiators", 3))
    own = _templates(cfg, lang).get("differentiators")
    return (own or profile.get("differentiators") or [])[:n]


def draft(job, profile, cfg):
    """A first-draft cover note for the digest. `apply.py` builds a richer one."""
    _, lang = letter_languages(job, profile, cfg)
    bullets = "\n".join(f"- {d}" for d in differentiators(profile, cfg, lang))
    parts = [intro(job, cfg, lang)]
    if bullets:
        parts.append(bullets)
    parts.append(closing(job, profile, cfg, lang))
    return "\n\n".join(parts)
