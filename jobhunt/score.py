"""Filtering + scoring. Pure functions over normalized job dicts + config.

All targeting lives in `config.yaml`: `tracks:` (which titles you want), `signals:`
(keyword bonuses/penalties), `weights:`, `location:` and `salary:`.
"""
import re

from . import fx

_SALARY_RE = re.compile(
    r"([$€£])\s?(\d{1,3}(?:[.,]\d{3})+|\d{2,3})(?![.,]?\d)\s?([kK]\b)?"
    r"|(?<![\d(])(\d{2,3})\s?[kK]\b"
)
_SYMBOL = {"$": "usd", "€": "eur", "£": "gbp"}
# What follows an amount: a period ("/hr", "per month") or a scale that means it isn't
# pay at all ("$253.6 billion under management", "$40M raised").
_PERIOD_RE = re.compile(r"\s*(?:/|per\s|an\s|a\s)\s*(hour|hr|h|month|mo|year|yr|annum)\b")
_SCALE_RE = re.compile(r"\s*(?:million|billion|bn|mn|m|b)\b")


def _text(job):
    return f"{job['title']}\n{job['location']}\n{job['description']}".lower()


def _titles_of(track_cfg):
    """A track is {label, titles: [...]}; a bare list is accepted too."""
    if isinstance(track_cfg, dict):
        return track_cfg.get("titles") or []
    return track_cfg or []


def match_track(title, tracks_cfg):
    """Return (track, matched_phrase) or (None, None)."""
    t = title.lower()
    for track, spec in (tracks_cfg or {}).items():
        for p in _titles_of(spec):
            if str(p).strip().lower() in t:
                return track, str(p).strip()
    return None, None


def excluded(title, exclude_list):
    t = title.lower()
    return next((p for p in (exclude_list or []) if str(p).strip().lower() in t), None)


def region(job, cfg):
    """'local' (reserved shortlist slots) | 'eligible' | 'us' | 'other'."""
    loc = job["location"].lower()
    loccfg = cfg.get("location") or {}
    local_words = [str(w).lower() for w in (loccfg.get("local") or [])]
    local_sources = [str(s).lower() for s in (cfg.get("local_sources") or [])]
    if job["source"] in local_sources or (local_words and any(w in loc for w in local_words)):
        return "local"
    if any(str(w).lower() in loc for w in (loccfg.get("eligible") or [])):
        return "eligible"
    if job["us_hq"] or "united states" in loc:
        return "us"
    return "other"


_US_ONLY_PHRASES = ("within the united states", "must be located in the u", "u.s.-based",
                    "us-based", "authorized to work in the united states",
                    "must reside in the united states", "must be based in the us",
                    "located anywhere in the united states", "est or pst", "pst or est",
                    "eastern time", "pacific time", "east coast", "west coast",
                    " est,", " pst,", "(est", "(pst", ", est", ", pst")
# Sales-territory suffixes in a title (", East"/", West") with no eligible-region marker
_TERRITORY = (", east", ", west", ", central", "- east", "- west", "(est", "(pst")


def location_verdict(job, cfg):
    """One coherent gate: can this person work this role from where they are?
    Returns 'ok' | 'restricted' | 'offscope'. An eligible region always wins over a
    co-listed ineligible one (e.g. 'United States, Ireland, Spain' -> ok)."""
    lk = cfg.get("location") or {}
    loc = job["location"].lower()
    eligible = [str(w).lower() for w in (lk.get("eligible") or [])] + \
               [str(w).lower() for w in (lk.get("local") or [])] + \
               [str(w).lower() for w in (cfg.get("location_ok") or [])]
    if any(w in loc for w in eligible):
        return "ok"
    if any(str(w).lower() in loc for w in (lk.get("ineligible") or [])):
        return "restricted"
    # A territory-scoped role ("Solutions Engineer, East / West") with no eligible location
    if any(w in job["title"].lower() for w in _TERRITORY):
        return "restricted"
    # "Remote - <region>" pinned to a place that isn't eligible (the check above already
    # let eligible regions through, so anything left here is somewhere you can't work).
    if re.search(r"remote\s*[-–—,]\s*\S", loc):
        return "restricted"
    if job["remote"]:
        desc = job["description"][:700].lower()
        return "restricted" if any(w in desc for w in _US_ONLY_PHRASES) else "ok"
    # On-site with a stated location that matched nothing eligible: it's somewhere you
    # can't work, even if the description happens to say "hybrid" somewhere. Only when
    # there is NO location at all do we fall back to reading the text.
    if loc.strip():
        return "offscope"
    blob = job["description"][:300].lower()
    if any(str(w).lower() in blob for w in (cfg.get("remote_signals") or [])) or \
       any(str(w).lower() in blob for w in (cfg.get("location_ok") or [])):
        return "ok"
    return "offscope"


def parse_salary_max(text):
    """Rough: the largest plausible annual salary in the text, converted to your
    currency, else None. "$150k" is converted from USD; a bare "150k" with no symbol is
    taken as your currency; "$40/hr" and "€5,000 per month" are annualized. A US
    "401k" pension, "$2.5 billion" and amounts with an unknown rate are skipped."""
    best = None
    for m in _SALARY_RE.finditer(text):
        sym, raw, k, bare = m.group(1), m.group(2), m.group(3), m.group(4)
        tail = text[m.end():m.end() + 16].lower()
        if bare == "401" or _SCALE_RE.match(tail):
            continue
        num = int((raw or bare).replace(",", "").replace(".", ""))
        period = _PERIOD_RE.match(tail)
        unit = period.group(1) if period else "year"
        if bare or k or (len(raw) <= 3 and not period):   # "150k" / "$150–180k" style
            num *= 1000
        annual = num * {"hour": 1920, "hr": 1920, "h": 1920,
                        "month": 12, "mo": 12}.get(unit, 1)
        if not 30000 <= annual <= 1000000:
            continue
        val = fx.convert(annual, _SYMBOL[sym]) if sym else annual
        if val:
            best = max(best or 0, int(val))
    return best


def _track_bonus(spec):
    return int(spec.get("bonus", 0)) if isinstance(spec, dict) else 0


def score_job(job, cfg):
    """Return (score, track, reasons[list of str]). None track => filtered out upstream."""
    w = cfg.get("weights") or {}
    text = _text(job)
    reasons = []
    score = 0

    track, phrase = match_track(job["title"], cfg.get("tracks"))
    if track:
        pts = int(w.get("title_match", 30))
        score += pts
        reasons.append((pts, f"title match: “{phrase}” ({track})"))
        score += _track_bonus((cfg.get("tracks") or {}).get(track))

    if job["remote"] and job["us_hq"]:
        pts = int(w.get("remote_us_hq", 0))
        if pts:
            score += pts
            reasons.append((pts, "remote role at a US-HQ company"))

    for sig in cfg.get("signals") or []:
        if sig.get("tracks") and track not in sig["tracks"]:
            continue        # this signal is scoped to other tracks
        words = [str(k).lower() for k in (sig.get("keywords") or [])]
        haystack = job["title"].lower() if sig.get("scope") == "title" else text
        if words and any(k in haystack for k in words):
            pts = int(sig.get("weight", 0))
            score += pts
            label = sig.get("label", sig.get("key", "signal"))
            reasons.append((pts, f"{label}{' (penalty)' if pts < 0 else ''}"))

    # salary: prefer a source-normalized annual number; else regex the text/summary
    salcfg = cfg.get("salary") or {}
    cur = salcfg.get("currency") or ""
    sal = job.get("salary_annual")
    lo = job.get("salary_annual_min")
    if sal is None:
        sal = parse_salary_max((job.get("salary_summary") or "") + " " + text)
        lo = None
        job["salary_annual"] = sal          # one number for scoring, fit and the digest
    job["_sal"] = sal
    target = salcfg.get("target")
    if sal and target and sal >= target:
        pts = int(w.get("salary_ok", 15))
        score += pts
        what = "salary ≥ target" if not lo or lo >= target else "top of the range ≥ target"
        reasons.append((pts, f"{what} ({fx.fmt_range(lo, sal, cur)})"))
    job["salary"] = f"{sal:,}" if sal else None

    reasons.sort(key=lambda r: -r[0])
    return score, track, [r[1] for r in reasons]


def filter_and_score(jobs, cfg):
    """Returns (scored[list of dict], stats[dict])."""
    scored = []
    stats = {"raw": len(jobs), "excluded_title": 0, "off_scope_loc": 0, "no_title_match": 0,
             "below_min": 0, "restricted_loc": 0, "below_salary": 0}
    seen = set()
    floor = (cfg.get("salary") or {}).get("floor")
    for job in jobs:
        key = (job["company"].lower(), re.sub(r"\s+", " ", job["title"].lower()).strip())
        if key in seen:
            continue
        seen.add(key)
        if excluded(job["title"], cfg.get("title_exclude")):
            stats["excluded_title"] += 1
            continue
        track, _ = match_track(job["title"], cfg.get("tracks"))
        if not track:
            stats["no_title_match"] += 1
            continue
        verdict = location_verdict(job, cfg)
        if verdict == "restricted":
            stats["restricted_loc"] += 1     # pinned to a region you can't work from
            continue
        if verdict == "offscope":
            stats["off_scope_loc"] += 1
            continue
        s, track, reasons = score_job(job, cfg)
        # money floor: discard only when the salary is KNOWN and below the minimum
        if floor and job.get("_sal") and job["_sal"] < floor:
            stats["below_salary"] += 1
            continue
        if s < cfg.get("min_score", 0):
            stats["below_min"] += 1
            continue
        job["score"] = s
        job["track"] = track
        job["reasons"] = reasons
        job["region"] = region(job, cfg)
        scored.append(job)
    scored.sort(key=lambda j: -j["score"])
    stats["kept"] = len(scored)
    return scored, stats


def track_counts(scored):
    counts = {}
    for j in scored:
        counts[j["track"]] = counts.get(j["track"], 0) + 1
    return counts


def select_top(scored, cfg):
    """Diversify: at most max_per_company per company, up to `min_local` local roles so
    nearby leads aren't buried under higher-scored ones elsewhere, and up to
    `min_per_track` roles per track. The final list is shown score-sorted."""
    top_n = cfg.get("top_n", 12)
    cap = cfg.get("max_per_company", 3)
    min_local = cfg.get("min_local", 0)
    picked, per_co = [], {}

    def add(job):
        co = job["company"].lower()
        if job in picked or per_co.get(co, 0) >= cap:
            return False
        picked.append(job)
        per_co[co] = per_co.get(co, 0) + 1
        return True

    # 1) reserve slots for the best local roles
    for job in [j for j in scored if j.get("region") == "local"]:
        if sum(1 for p in picked if p.get("region") == "local") >= min_local:
            break
        if len(picked) >= top_n:
            break
        add(job)
    # 2) reserve slots per track, so one kind of role can't crowd out another
    min_track = cfg.get("min_per_track", 0)
    if min_track:
        for track in (cfg.get("tracks") or {}):
            for job in [j for j in scored if j.get("track") == track]:
                if sum(1 for p in picked if p.get("track") == track) >= min_track:
                    break
                if len(picked) >= top_n:
                    break
                add(job)
    # 3) fill the rest by score
    for job in scored:
        if len(picked) >= top_n:
            break
        add(job)
    picked.sort(key=lambda j: -j["score"])
    return picked[:top_n]
