"""Two-way fit, heuristic (text over the job description; no runtime LLM):

  candidate_fit(job, profile, cfg) -> "Do I clear the bar?"  strengths / gaps / blockers
  role_fit(job, profile, cfg)      -> "Does it suit me?"     money / wants / anti-criteria

Nothing here is hard-coded about any particular person: every rule comes from
`config.yaml` (`fit:` and `criteria:`) and `profile.yaml`. Deliberately conservative —
flags are prompts for a human to verify, not verdicts.
"""
import re

# Languages a posting might demand. Anything in `languages:` in profile.yaml at
# professional level or better is treated as spoken and never blocks.
_LANGS = ["english", "german", "french", "spanish", "italian", "dutch", "arabic",
          "mandarin", "chinese", "japanese", "korean", "portuguese", "swedish",
          "polish", "hebrew", "danish", "norwegian", "finnish", "czech", "turkish"]

_FLUENCY_CUES = ("native", "fluent", "fluency", "professional", "proficiency",
                 "business-level", "business level")
_LANG_SOFT = ("plus", "bonus", "nice to have", "preferred", "ideally", "a merit",
              "an advantage")

_SPOKEN_LEVELS = ("professional", "native", "fluent", "c1", "c2")


def _lang_required(sent, spoken):
    """A sentence hard-blocks on language only if it names exactly one non-spoken
    language alongside a fluency cue, with no 'preferred/plus/bonus' qualifier.
    Two-plus languages in one sentence reads as a flexible menu ('an additional
    European language such as German, French, Dutch...'), not a hard gate — real
    single-language asks ("native-level Arabic", "full German proficiency") name one."""
    if not any(w in sent for w in _FLUENCY_CUES) or any(w in sent for w in _LANG_SOFT):
        return None
    found = [l for l in _LANGS if l in sent and l not in spoken]
    return found[0] if len(found) == 1 else None


def _text(job):
    return f"{job['title']}\n{job['description']}".lower()


def _has(text, *phrases):
    return any(p in text for p in phrases if p)


def _hit(text, rule, title=""):
    """True if a config rule's keywords appear. `scope: title` matches the title only."""
    words = [str(k).lower() for k in (rule.get("keywords") or [])]
    if not words:
        return False
    haystack = title.lower() if rule.get("scope") == "title" else text
    return any(w in haystack for w in words)


def _spoken(profile):
    """Languages the candidate can work in (professional or better)."""
    ok = set()
    for lang, lvl in (profile.get("languages") or {}).items():
        if str(lvl).lower() in _SPOKEN_LEVELS:
            ok.add(str(lang).lower())
    return ok or {"english"}


def _authorized_in(profile, place):
    """Does the profile's work authorization cover `place` (a config string)?"""
    if not place:
        return False
    auth = str(profile.get("work_authorization") or "").lower()
    return str(place).lower() in auth


# ---------------------------------------------------------------- candidate fit
def candidate_fit(job, profile, cfg):
    fitcfg = (cfg or {}).get("fit") or {}
    text = _text(job)
    title = job["title"]
    strengths, gaps, blockers = [], [], []

    # Hard blockers from config, skipped when the candidate is authorized there anyway
    for rule in fitcfg.get("blockers") or []:
        if _authorized_in(profile, rule.get("skip_if_authorized_in")):
            continue
        if _hit(text, rule, title):
            blockers.append(rule.get("label", "blocker"))

    # A language demand the candidate can't meet (engine, from profile.languages)
    spoken = _spoken(profile)
    for sent in re.split(r"[.\n]", text):
        lang = _lang_required(sent, spoken)
        if lang:
            blockers.append(f"requires strong {lang.capitalize()} (not in your languages)")
            break

    # On-site somewhere the candidate can't be (engine, from profile + config)
    if not job["remote"] and not profile.get("open_to_relocation", False):
        loc = job["location"].lower()
        loccfg = (cfg or {}).get("location") or {}
        eligible = [str(w).lower() for w in (loccfg.get("eligible") or [])]
        eligible += [str(w).lower() for w in (loccfg.get("local") or [])]
        if loc and not _has(loc, "remote", *eligible):
            blockers.append(f"on-site in {job['location']} (no relocation)")

    # Soft gaps — worth addressing, not disqualifying
    for rule in fitcfg.get("soft_gaps") or []:
        if _hit(text, rule, title):
            gaps.append(rule.get("label", "gap"))

    years = profile.get("years_experience")
    m = re.search(r"(\d{2})\+?\s*years", text)
    if m and int(m.group(1)) >= 10:
        asked = int(m.group(1))
        if years:
            gaps.append(f"senior bar ({asked}+ yrs) — you have ~{years}, check the domain")
        else:
            gaps.append(f"senior bar ({asked}+ yrs) — check the specific domain")

    # Strengths
    for rule in fitcfg.get("strengths") or []:
        if _hit(text, rule, title):
            strengths.append(rule.get("label", "match"))

    if blockers:
        verdict, score = "blocked", 15
    else:
        score = 60 + 9 * len(strengths) - 13 * len(gaps)
        score = max(20, min(100, score))
        verdict = "strong" if score >= 82 else "likely" if score >= 60 else "stretch"
    return {"verdict": verdict, "score": score, "strengths": strengths,
            "gaps": gaps, "blockers": blockers}


# ---------------------------------------------------------------------- role fit
def _ops_management(title, text, rule):
    """The `people_management` anti-criterion is usually not "manages anyone" — it's
    "runs an operations/delivery team". Titles in `leadership_ok` (founder, product
    lead) are fine; managing the functions in `ops_functions` is the thing to flag."""
    t = title.lower()
    ok = [str(x).lower() for x in (rule.get("leadership_ok") or [])]
    ops = [str(x).lower() for x in (rule.get("ops_functions") or [])]
    if ok and _has(t, *ok):
        return False
    if not ops:
        return False
    is_mgmt_title = _has(t, "head of", "director of", "vp ", "vice president",
                         "people manager", "manager,")
    if is_mgmt_title and _has(t, *ops):
        return True
    return _has(text, "manage a team of", "lead a team of", "hire and grow the team",
                "grow and manage the team", "build and lead a team") and _has(text, *ops)


def _money(job, profile, pluses, flags):
    sal = profile.get("salary") or {}
    floor = sal.get("floor") or 0
    cur = sal.get("currency", "EUR")
    money = job.get("salary_summary") or "not listed"
    hi = job.get("salary_annual")
    if hi is None:
        nums = [int(n.replace(",", ""))
                for n in re.findall(r"[\$€£]\s?(\d{2,3}(?:,\d{3})?)[kK]?", money)]
        hi = (max(nums) * 1000 if nums and max(nums) < 1000 else (max(nums) if nums else None))
    if hi is not None and floor:
        if hi >= floor:
            pluses.append(f"comp above floor (~{hi:,} {cur}/yr; {money})")
        else:
            flags.append(f"comp may be below floor (~{hi:,} {cur}/yr; {money})")
    elif job.get("score") and "salary" in " ".join(job.get("reasons", [])):
        pluses.append("salary listed in posting")
    return money


def role_fit(job, profile, cfg):
    crit = (cfg or {}).get("criteria") or {}
    wants_def = crit.get("wants") or {}
    anti_def = crit.get("anti") or {}
    text = _text(job)
    title = job["title"]
    pluses, flags = [], []

    money = _money(job, profile, pluses, flags)

    ops_flagged = False
    for tag in profile.get("anti") or []:
        rule = anti_def.get(tag)
        if not rule:
            continue
        label = rule.get("label", tag)
        special = rule.get("special")
        if special == "onsite":
            if not job["remote"]:
                flags.append(f"{label} ({job['location']})")
        elif special == "ops_management":
            if _ops_management(title, text, rule):
                flags.append(label)
                ops_flagged = True
        elif _hit(text, rule, title):
            flags.append(label)

    for tag in profile.get("wants") or []:
        rule = wants_def.get(tag)
        if not rule:
            continue
        label = rule.get("label", tag)
        special = rule.get("special")
        if special == "remote":
            if job["remote"]:
                pluses.append(label)
        elif special == "ic_track":
            mgmt_rule = anti_def.get("people_management") or {}
            if not ops_flagged and _ops_management(title, text, mgmt_rule):
                flags.append(f"{label} — but this reads as team management")
        elif _hit(text, rule, title):
            pluses.append(label)

    score = 60 + 7 * len(pluses) - 10 * len(flags)
    score = max(0, min(100, score))
    return {"score": score, "pluses": pluses, "flags": flags, "money": money}
