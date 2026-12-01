"""Optional LLM tailoring + role screening — provider-agnostic (Gemini or Claude).

Provider is chosen by config `llm.provider`, else auto: GEMINI_API_KEY -> gemini,
ANTHROPIC_API_KEY -> claude, else None (callers fall back to mechanical tailoring
and skip the screen). API keys are read from the environment; this code never
stores or logs them.

Both prompts are built from your own files: the tailoring prompt hard-constrains
the model to facts present in `profile.yaml` (no fabrication) and honours the
`confidential:` list; the screen prompt is assembled from `screen:` in config.yaml.
"""
import json
import os
import urllib.request

from . import lang as _lang

_TONE = (
    "Understated, non-salesy tone. No hype words ('passionate', 'world-class', "
    "'synergy'), no exclamation marks, no invented achievements."
)


def _confidential_rules(profile):
    items = profile.get("confidential") or []
    if not items:
        return ""
    lines = ["Some things must never be named. Refer to them only as stated:"]
    for it in items:
        if isinstance(it, dict):
            lines.append(f"  - Never name {it.get('what', '?')}. "
                         f"Say instead: '{it.get('say_instead', 'a client')}'.")
        else:
            lines.append(f"  - Never name {it}.")
    return "\n".join(lines) + "\n"


def _system(profile):
    return (
        "You tailor a job-seeker's resume and cover letter to one specific role. Hard rules:\n"
        "1. Use ONLY facts present in the PROFILE. Never invent employers, titles, dates, "
        "metrics, tools, or clients. If the role wants something the profile doesn't "
        "support, omit it — do not fabricate.\n"
        f"2. {_TONE}\n"
        f"3. {_confidential_rules(profile) or 'No confidentiality constraints.'}\n"
        "4. Rephrase and reorder emphasis to match the job's vocabulary and priorities, but "
        "keep every claim truthful to the profile.\n"
        "5. Write in exactly the language the request names for each part — not the "
        "language of these instructions.\n"
        "Return ONLY JSON matching the requested shape."
    )


def _provider(cfg):
    p = (cfg.get("llm") or {}).get("provider")
    if p:
        return p
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    return None


def available(cfg=None):
    return _provider(cfg or {}) is not None


def _profile_text(profile):
    lines = [f"Name: {profile.get('name', '')}",
             f"Headline: {profile.get('headline', '')}",
             f"Summary: {str(profile.get('summary', '')).strip()}", "", "Experience:"]
    for e in profile.get("experience") or []:
        lines.append(f"- {e.get('title')} — {e.get('company')} ({e.get('dates')})")
        for b in e.get("bullets") or []:
            lines.append(f"    · {b}")
    flat = [s for grp in (profile.get("skills") or {}).values() for s in grp]
    lines.append("\nSkills: " + ", ".join(flat))
    return "\n".join(lines)


def _first_name(profile):
    return str(profile.get("name", "")).strip().split(" ")[0] or "me"


def _user_prompt(profile, job, cfg=None):
    letter = _lang.name_of(job.get("cover_lang") or _lang.cover_language(job, profile, cfg))
    return (
        f"PROFILE:\n{_profile_text(profile)}\n\n"
        f"JOB:\nTitle: {job.get('title')}\nCompany: {job.get('company')}\n"
        f"Location: {job.get('location')}\n"
        f"Description:\n{(job.get('description') or '')[:6000]}\n\n"
        "Produce JSON with:\n"
        "- summary: a rewritten profile summary tuned to this role, <=90 words, first person, "
        "in the same language as the PROFILE.\n"
        "- experience: one entry per PROFILE job, in the same order, with the SAME `company` "
        "string, and `bullets` reworded toward this role (each <=1 line, only real facts), "
        "in the same language as the PROFILE.\n"
        f"- cover_letter: in {letter}, <=180 words, first person, plain and understated. "
        "Write 2-3 short "
        "paragraphs SEPARATED BY A BLANK LINE (\\n\\n between paragraphs). End with a final "
        f"line '— {_first_name(profile)}' on its own."
    )


def tailor(profile, job, cfg):
    """Return {summary, experience:[{company,bullets}], cover_letter, _model} or None."""
    prov = _provider(cfg)
    if prov == "gemini":
        return _gemini(profile, job, cfg)
    if prov == "claude":
        return _claude(profile, job, cfg)
    return None


# --------------------------------------------------------------- generic JSON call
def json_call(system, prompt, schema, cfg, max_tokens=4000):
    """One structured JSON round-trip against whichever provider is configured.
    `schema` is JSON Schema (Claude style); it is converted for Gemini. Returns the
    parsed object, or None on any error / no key."""
    prov = _provider(cfg)
    if prov == "gemini":
        return _json_gemini(system, prompt, schema, cfg, max_tokens)
    if prov == "claude":
        return _json_claude(system, prompt, schema, cfg, max_tokens)
    return None


def _to_gemini_schema(node):
    if not isinstance(node, dict):
        return node
    out = {}
    for k, v in node.items():
        if k == "additionalProperties":
            continue
        if k == "type" and isinstance(v, str):
            out["type"] = v.upper()
        elif k == "properties":
            out["properties"] = {pk: _to_gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out["items"] = _to_gemini_schema(v)
        else:
            out[k] = v
    return out


def _json_gemini(system, prompt, schema, cfg, max_tokens):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    model = (cfg.get("llm") or {}).get("gemini_model", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _to_gemini_schema(schema),
            "maxOutputTokens": max_tokens,
            "temperature": 0.2,
        },
    }
    try:
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            resp = json.load(r)
        return json.loads(resp["candidates"][0]["content"]["parts"][0]["text"])
    except Exception:  # noqa: BLE001
        return None


def _json_claude(system, prompt, schema, cfg, max_tokens):
    try:
        import anthropic
        client = anthropic.Anthropic()
        model = (cfg.get("llm") or {}).get("model", "claude-opus-4-8")
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------- onboarding (onboard.py) --
_EXPERIENCE_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "years_experience": {"type": "integer"},
        "skills": {
            "type": "object",
            "properties": {
                "core": {"type": "array", "items": {"type": "string"}},
                "domain": {"type": "array", "items": {"type": "string"}},
                "tools": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["core", "domain", "tools"],
            "additionalProperties": False,
        },
        "experience": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "company": {"type": "string"},
                    "dates": {"type": "string"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "company", "dates", "bullets"],
                "additionalProperties": False,
            },
        },
        "education": {"type": "array", "items": {"type": "string"}},
        "languages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"language": {"type": "string"}, "level": {"type": "string"}},
                "required": ["language", "level"],
                "additionalProperties": False,
            },
        },
        "differentiators": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "summary", "years_experience", "skills", "experience",
                 "education", "languages", "differentiators"],
    "additionalProperties": False,
}

_EXTRACT_SYSTEM = (
    "You turn a resume into structured data for a job-search tool. Hard rules:\n"
    "1. Extract ONLY what the resume actually says. Never invent employers, dates, "
    "metrics, or skills. Leave a list empty rather than guessing.\n"
    f"2. {_TONE} Rewrite bullets to be plain and factual, one line each.\n"
    "3. `differentiators` are 3-4 plain sentences naming what genuinely sets this "
    "person apart, drawn strictly from the resume — no adjectives-as-achievements.\n"
    "4. `languages.level` must be one of: native, professional, limited, basic. If the "
    "resume doesn't say, use 'professional' for the language the resume is written in "
    "and omit the rest.\n"
    "Return ONLY JSON matching the requested shape."
)


def extract_profile(resume_text, cfg):
    """Parse a resume into profile fields. Returns a dict or None (no key / error)."""
    prompt = ("Resume:\n\n" + resume_text[:24000] +
              "\n\nExtract the structured profile.")
    return json_call(_EXTRACT_SYSTEM, prompt, _EXPERIENCE_SCHEMA, cfg, max_tokens=4000)


_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "tracks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "label": {"type": "string"},
                    "titles": {"type": "array", "items": {"type": "string"}},
                    "linkedin_titles": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["key", "label", "titles", "linkedin_titles"],
                "additionalProperties": False,
            },
        },
        "title_exclude": {"type": "array", "items": {"type": "string"}},
        "screen": {
            "type": "object",
            "properties": {
                "looking_for": {"type": "string"},
                "accept_when": {"type": "string"},
                "reject_when": {"type": "string"},
            },
            "required": ["looking_for", "accept_when", "reject_when"],
            "additionalProperties": False,
        },
        "strengths": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "keywords": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["label", "keywords"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["tracks", "title_exclude", "screen", "strengths"],
    "additionalProperties": False,
}

_SEARCH_SYSTEM = (
    "You configure a job-search agent. Given what a person does and what they want "
    "next, produce the search strategy.\n"
    "- `tracks`: 1-3 distinct kinds of role they're hunting. `key` is a lowercase "
    "slug; `label` is a short display name (an emoji prefix is fine); `titles` are "
    "lowercase job-title SUBSTRINGS matched against real postings — include the "
    "common variants (e.g. 'sales engineer', 'solutions engineer', 'pre-sales'). "
    "8-12 per track. `linkedin_titles` are the 4-5 strongest of those, for search.\n"
    "- `title_exclude`: title substrings that should disqualify a posting outright "
    "(wrong seniority, adjacent-but-wrong functions).\n"
    "- `screen`: prose for an LLM screen that reads the full job description and "
    "decides whether it really is this kind of role, since titles mislead. Base "
    "`reject_when` on what this person specifically does NOT want to do.\n"
    "- `strengths`: 3-6 things that, if a posting mentions them, mean it lines up "
    "with this person's background. `keywords` are lowercase substrings.\n"
    "Return ONLY JSON matching the requested shape."
)


def design_search(background, wanted, avoid, cfg):
    """Turn free-text answers into tracks/exclusions/screen/strengths. None on error."""
    prompt = (f"BACKGROUND (what they've done):\n{background}\n\n"
              f"WANTED (the roles they're hunting):\n{wanted}\n\n"
              f"AVOID (what would make a role wrong for them):\n{avoid or '—'}\n\n"
              "Produce the search configuration.")
    return json_call(_SEARCH_SYSTEM, prompt, _SEARCH_SCHEMA, cfg, max_tokens=3000)


# ------------------------------------------------------------------ role screen
def _screen_system(cfg):
    sc = cfg.get("screen") or {}
    looking = str(sc.get("looking_for", "roles matching the configured titles")).strip()
    accept = str(sc.get("accept_when", "")).strip()
    reject = str(sc.get("reject_when", "")).strip()
    parts = [f"You screen job postings for a candidate targeting: {looking}\n"]
    if accept:
        parts.append(f"Mark match=true when {accept}\n")
    if reject:
        parts.append(f"Mark match=false when {reject}\n")
    parts.append("Judge the actual work described in the posting, not the job title — "
                 "titles are frequently misleading.\n"
                 "Return ONLY JSON matching the requested shape.")
    return "\n".join(parts)


def _screen_prompt(job):
    return (
        f"Title: {job.get('title')}\nCompany: {job.get('company')}\n"
        f"Description:\n{(job.get('description') or '')[:6000]}\n\n"
        "Classify this posting."
    )


def screen_role(job, cfg):
    """Return {match: bool, reason: str} or None (no key / error -> caller keeps job)."""
    prov = _provider(cfg)
    if prov == "gemini":
        return _screen_gemini(job, cfg)
    if prov == "claude":
        return _screen_claude(job, cfg)
    return None


_SCREEN_GEMINI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "match": {"type": "BOOLEAN"},
        "reason": {"type": "STRING"},
    },
    "required": ["match", "reason"],
}


def _screen_gemini(job, cfg):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    lc = cfg.get("llm") or {}
    model = lc.get("gemini_model", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": _screen_system(cfg)}]},
        "contents": [{"role": "user", "parts": [{"text": _screen_prompt(job)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _SCREEN_GEMINI_SCHEMA,
            "maxOutputTokens": 300,
            "temperature": 0.1,
        },
    }
    try:
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.load(r)
        text = resp["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except Exception:  # noqa: BLE001 - any error -> caller keeps the job (fail open)
        return None


_SCREEN_CLAUDE_SCHEMA = {
    "type": "object",
    "properties": {
        "match": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["match", "reason"],
    "additionalProperties": False,
}


def _screen_claude(job, cfg):
    try:
        import anthropic
        client = anthropic.Anthropic()
        model = (cfg.get("llm") or {}).get("model", "claude-opus-4-8")
        resp = client.messages.create(
            model=model,
            max_tokens=300,
            system=_screen_system(cfg),
            output_config={"format": {"type": "json_schema",
                                      "schema": _SCREEN_CLAUDE_SCHEMA}},
            messages=[{"role": "user", "content": _screen_prompt(job)}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- Gemini (REST)
_GEMINI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "experience": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "company": {"type": "STRING"},
                    "bullets": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["company", "bullets"],
            },
        },
        "cover_letter": {"type": "STRING"},
    },
    "required": ["summary", "experience", "cover_letter"],
}


def _gemini(profile, job, cfg):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    lc = cfg.get("llm") or {}
    model = lc.get("gemini_model", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": _system(profile)}]},
        "contents": [{"role": "user", "parts": [{"text": _user_prompt(profile, job, cfg)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _GEMINI_SCHEMA,
            "maxOutputTokens": int(lc.get("max_tokens", 3000)),
            "temperature": 0.4,
        },
    }
    try:
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        with urllib.request.urlopen(req, timeout=90) as r:
            resp = json.load(r)
        text = resp["candidates"][0]["content"]["parts"][0]["text"]
        data = json.loads(text)
        data["_model"] = f"Gemini ({model})"
        return data
    except Exception:  # noqa: BLE001 - any error -> mechanical fallback
        return None


# ---------------------------------------------------------------- Claude (SDK)
_CLAUDE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "experience": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "company": {"type": "string"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["company", "bullets"],
                "additionalProperties": False,
            },
        },
        "cover_letter": {"type": "string"},
    },
    "required": ["summary", "experience", "cover_letter"],
    "additionalProperties": False,
}


def _claude(profile, job, cfg):
    try:
        import anthropic
        client = anthropic.Anthropic()
        lc = cfg.get("llm") or {}
        model = lc.get("model", "claude-opus-4-8")
        resp = client.messages.create(
            model=model,
            max_tokens=int(lc.get("max_tokens", 3000)),
            system=_system(profile),
            output_config={"format": {"type": "json_schema", "schema": _CLAUDE_SCHEMA}},
            messages=[{"role": "user", "content": _user_prompt(profile, job, cfg)}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "")
        data = json.loads(text)
        data["_model"] = f"Claude ({model})"
        return data
    except Exception:  # noqa: BLE001
        return None
