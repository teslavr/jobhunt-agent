"""Fetchers for public ATS job feeds. Each returns a list of normalized dicts:

    {source, company, company_tier, us_hq, tags, title, location, remote,
     url, description, updated}

Only stdlib (urllib) is used, so there are no runtime deps beyond PyYAML.
Network/HTTP errors for a single company are swallowed and reported, never fatal.
"""
import json
import re
import time
import urllib.request
import urllib.error
from html import unescape

# Identify honestly. Point the URL at your fork if you publish one.
_UA = {"User-Agent": "Mozilla/5.0 (jobhunt-agent; +https://github.com/teslavr/jobhunt-agent)"}
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")


def _get(url, timeout=20, headers=None, retries=2):
    """GET JSON with a couple of retries — long runs occasionally hit transient DNS/timeouts."""
    hdrs = {**_UA, **(headers or {})}
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise last


def strip_html(html):
    if not html:
        return ""
    text = _TAG_RE.sub(" ", unescape(html))
    text = _WS_RE.sub(" ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


_REMOTE_WORDS = ("remote", "anywhere", "distributed", "work from home", "wfh")


def _remote(location, description):
    """Remote is decided by the LOCATION field (what a viewer sees). Fall back to the
    description only when there is no location, so a stray 'remote' in boilerplate text
    can't mislabel an on-site role (e.g. 'London' or 'McLean, VA')."""
    loc = (location or "").lower().strip()
    if loc:
        return any(w in loc for w in _REMOTE_WORDS)
    return any(w in (description or "").lower() for w in _REMOTE_WORDS)


def fetch_greenhouse(company):
    """company: dict from companies.yaml. Returns (jobs, error_or_None)."""
    slug = company["slug"]
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        data = _get(url)
    except Exception as e:  # noqa: BLE001 - report, don't crash the run
        return [], f"{company['name']} (greenhouse/{slug}): {e}"
    jobs = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "") or ""
        desc = strip_html(j.get("content", ""))
        jobs.append(_normalize(company, "greenhouse", j.get("title", ""), loc,
                               j.get("absolute_url", ""), desc, j.get("updated_at", "")))
    return jobs, None


def fetch_lever(company):
    slug = company["slug"]
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        data = _get(url)
    except Exception as e:  # noqa: BLE001
        return [], f"{company['name']} (lever/{slug}): {e}"
    jobs = []
    for j in data:
        cats = j.get("categories") or {}
        loc = cats.get("location", "") or ""
        parts = [j.get("descriptionPlain", "")]
        for lst in j.get("lists", []) or []:
            parts.append(strip_html(lst.get("content", "")))
        parts.append(j.get("additionalPlain", ""))
        desc = "\n".join(p for p in parts if p)
        commitment = cats.get("commitment", "")
        loc_full = ", ".join(x for x in (loc, cats.get("team", ""), commitment) if x)
        jobs.append(_normalize(company, "lever", j.get("text", ""), loc_full,
                               j.get("hostedUrl", ""), desc, str(j.get("createdAt", ""))))
    return jobs, None


def fetch_ashby(company):
    slug = company["slug"]
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    try:
        data = _get(url)
    except Exception as e:  # noqa: BLE001
        return [], f"{company['name']} (ashby/{slug}): {e}"
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        loc = j.get("location", "") or ""
        sec = ", ".join(s.get("location", "") for s in (j.get("secondaryLocations") or []) if s.get("location"))
        loc_full = ", ".join(x for x in (loc, sec) if x)
        desc = j.get("descriptionPlain") or strip_html(j.get("descriptionHtml", ""))
        comp = j.get("compensation") or {}
        salary_summary = comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary")
        job = _normalize(company, "ashby", j.get("title", ""), loc_full,
                         j.get("jobUrl", ""), desc, j.get("publishedAt", ""),
                         apply_url=j.get("applyUrl", ""), salary_summary=salary_summary)
        # Ashby gives an explicit remote flag — trust it over text heuristics
        if j.get("isRemote") or (j.get("workplaceType") == "Remote"):
            job["remote"] = True
        jobs.append(job)
    return jobs, None


def _normalize(company, source, title, location, url, description, updated,
               apply_url=None, salary_summary=None, salary_annual=None):
    return {
        "source": source,
        "company": company["name"],
        "company_tier": company.get("tier", "?"),
        "us_hq": bool(company.get("us_hq", False)),
        "tags": company.get("tags", []),
        "title": (title or "").strip(),
        "location": (location or "").strip(),
        "remote": _remote(location, description),
        "url": url,
        "apply_url": apply_url or url,
        "description": description or "",
        "salary_summary": salary_summary,          # human string if the source provides one
        "salary_annual": salary_annual,    # normalized number for scoring, if known
        "updated": updated or "",
    }


# ------------------------------------------------- aggregator feeds (regional + global)
# Salaries from every source are normalized to YOUR currency for scoring. Rates come
# from `salary.rates` in config.yaml (1 unit of X = this many units of your currency);
# these are only the fallback defaults, assuming EUR.
_RATES = {"eur": 1.0, "usd": 0.92, "gbp": 1.17, "pln": 0.23, "chf": 1.05}
_UNIT = {"hour": 1920, "hourly": 1920, "month": 12, "monthly": 12, "mth": 12,
         "year": 1, "yearly": 1}


def set_rates(rates):
    """Called once by run.py with `salary.rates` from config."""
    global _RATES
    if rates:
        _RATES = {str(k).lower(): float(v) for k, v in rates.items()}


def _annual(amount, currency, unit="month"):
    if not amount:
        return None
    fx = _RATES.get((currency or "").lower(), None)
    if fx is None:
        return None
    return int(amount * fx * _UNIT.get((unit or "month").lower(), 12))


def _track_titled(title, tracks_cfg):
    """True if `title` matches one of the track phrases in cfg['tracks'] — used to bound
    the extra per-posting detail fetch below to postings actually worth the round-trip."""
    if not tracks_cfg:
        return False
    t = title.lower()
    for spec in tracks_cfg.values():
        titles = spec.get("titles", []) if isinstance(spec, dict) else spec
        if any(str(p).strip().lower() in t for p in (titles or [])):
            return True
    return False


def fetch_justjoin(entry, tracks_cfg=None):
    """justjoin.it — Poland/EU IT board, salary-transparent (per-hour or per-month).
    The list API only returns title+skill-tags+level, not the actual JD text — the regex
    scorer and the LLM business screen both need real prose to judge these postings, so for
    titles matching a track we fetch the per-posting detail endpoint for its `body` HTML."""
    pages = int(entry.get("pages", 3))
    jobs = []
    for page in range(1, pages + 1):
        url = (f"https://api.justjoin.it/v2/user-panel/offers?page={page}"
               f"&sortBy=published&orderBy=DESC&perPage=100")
        try:
            data = _get(url, headers={"Version": "2"})
        except Exception as e:  # noqa: BLE001
            return jobs, f"JustJoin.it (page {page}): {e}"
        offers = data.get("data", [])
        if not offers:
            break
        for o in offers:
            et = (o.get("employmentTypes") or [{}])[0]
            hi = et.get("to") or et.get("from")
            ann = _annual(hi, et.get("currency"), et.get("unit"))
            summ = (f"{et.get('from')}–{et.get('to')} {et.get('currency','').upper()}/{et.get('unit','')}"
                    if hi else None)
            raw_skills = (o.get("requiredSkills") or []) + (o.get("niceToHaveSkills") or [])
            skills = " ".join(s.get("name", "") if isinstance(s, dict) else str(s) for s in raw_skills)
            body = ""
            if _track_titled(o.get("title", ""), tracks_cfg):
                try:
                    detail = _get(f"https://justjoin.it/api/candidate-api/offers/{o.get('slug','')}")
                    body = strip_html(detail.get("body", ""))
                except Exception:  # noqa: BLE001 — detail fetch is best-effort, never fatal
                    pass
            desc = f"{o.get('title','')}\n{body}\n{skills}\n{o.get('experienceLevel','')}"
            loc = ", ".join(x for x in (o.get("city", ""), o.get("workplaceType", "")) if x)
            job = _normalize({"name": o.get("companyName", "?")}, "justjoin", o.get("title", ""),
                             loc, f"https://justjoin.it/job-offer/{o.get('slug','')}", desc,
                             o.get("publishedAt", ""), salary_summary=summ, salary_annual=ann)
            if o.get("workplaceType") == "remote":
                job["remote"] = True
            jobs.append(job)
    return jobs, None


def fetch_nofluff(entry, tracks_cfg=None):
    """nofluffjobs.com — Poland/CEE IT board; salary disclosure is mandatory (monthly).
    Same gap as JustJoin: the list API has no JD prose, so track-matching titles get a
    per-posting detail fetch for the real requirements/description text."""
    try:
        data = _get("https://nofluffjobs.com/api/posting")
    except Exception as e:  # noqa: BLE001
        return [], f"NoFluffJobs: {e}"
    jobs = []
    for p in data.get("postings", []):
        sal = p.get("salary") or {}
        hi = sal.get("to") or sal.get("from")
        ann = _annual(hi, sal.get("currency"), "month")
        summ = (f"{sal.get('from')}–{sal.get('to')} {sal.get('currency','')}/mo ({sal.get('type','')})"
                if hi else None)
        places = (p.get("location") or {}).get("places", [])
        city = places[0].get("city", "") if places else ""
        body = ""
        if _track_titled(p.get("title", ""), tracks_cfg):
            try:
                detail = _get(f"https://nofluffjobs.com/api/posting/{p.get('url','')}")
                req = detail.get("requirements") or {}
                det = detail.get("details") or {}
                body = strip_html(req.get("description", "")) + "\n" + strip_html(det.get("description", ""))
            except Exception:  # noqa: BLE001 — detail fetch is best-effort, never fatal
                pass
        desc = (f"{p.get('title','')}\n{body}\n{p.get('category','')} "
                f"{' '.join(p.get('technology','') if isinstance(p.get('technology'), list) else [p.get('technology','')])}")
        job = _normalize({"name": p.get("name", "?")}, "nofluff", p.get("title", "").strip(),
                         city or "Poland", f"https://nofluffjobs.com/job/{p.get('url','')}", desc,
                         p.get("posted", ""), salary_summary=summ, salary_annual=ann)
        if p.get("fullyRemote"):
            job["remote"] = True
        jobs.append(job)
    return jobs, None


def fetch_remoteok(entry):
    """remoteok.com — global remote board (annual USD)."""
    try:
        data = _get("https://remoteok.com/api")
    except Exception as e:  # noqa: BLE001
        return [], f"RemoteOK: {e}"
    jobs = []
    for j in data[1:] if data else []:  # first item is metadata
        hi = j.get("salary_max") or j.get("salary_min") or 0
        ann = _annual(hi, "usd", "year") if hi else None
        summ = f"${j.get('salary_min')}–${j.get('salary_max')}" if hi else None
        job = _normalize({"name": j.get("company", "?")}, "remoteok", j.get("position", ""),
                         j.get("location", "") or "Remote", j.get("url", ""),
                         strip_html(j.get("description", "")), str(j.get("date", "")),
                         apply_url=j.get("apply_url", ""), salary_summary=summ, salary_annual=ann)
        job["remote"] = True
        jobs.append(job)
    return jobs, None


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby,
            "justjoin": fetch_justjoin, "nofluff": fetch_nofluff, "remoteok": fetch_remoteok}


def fetch_all(companies, tracks_cfg=None):
    """Returns (jobs, errors). companies: list of dicts with an `ats` field.
    tracks_cfg (cfg['tracks'] from config.yaml) is only used by fetch_justjoin/fetch_nofluff
    to decide which postings are worth an extra detail-page fetch for full JD text."""
    jobs, errors = [], []
    for c in companies:
        fn = FETCHERS.get(c.get("ats"))
        if not fn:
            errors.append(f"{c.get('name')}: no fetcher for ats={c.get('ats')}")
            continue
        js, err = fn(c, tracks_cfg) if c.get("ats") in ("justjoin", "nofluff") else fn(c)
        if err:
            errors.append(err)
        jobs.extend(js)
    return jobs, errors
