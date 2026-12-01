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
import urllib.parse
from html import unescape

from . import fx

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
               apply_url=None, salary_summary=None, salary_annual=None,
               salary_annual_min=None):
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
        "salary_annual": salary_annual,    # top of the range, annual, in your currency
        "salary_annual_min": salary_annual_min,    # bottom of the range, if stated
        "updated": updated or "",
    }


# ------------------------------------------------- aggregator feeds (regional + global)
# Salaries from every source are normalized to YOUR currency for scoring. The rate
# table lives in fx.py (live daily rates, `salary.rates` in config as the fallback).
def set_rates(rates):
    """Kept for callers that set a fixed table; run.py now uses fx.load()."""
    fx.set_rates(rates)


def _annual(amount, currency, unit="month"):
    return fx.annual(amount, currency, unit)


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
            ann_lo = _annual(et.get("from"), et.get("currency"), et.get("unit"))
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
                             o.get("publishedAt", ""), salary_summary=summ, salary_annual=ann,
                             salary_annual_min=ann_lo)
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
        ann_lo = _annual(sal.get("from"), sal.get("currency"), "month")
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
                         p.get("posted", ""), salary_summary=summ, salary_annual=ann,
                         salary_annual_min=ann_lo)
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
        ann_lo = _annual(j.get("salary_min"), "usd", "year")
        summ = f"${j.get('salary_min')}–${j.get('salary_max')}" if hi else None
        job = _normalize({"name": j.get("company", "?")}, "remoteok", j.get("position", ""),
                         j.get("location", "") or "Remote", j.get("url", ""),
                         strip_html(j.get("description", "")), str(j.get("date", "")),
                         apply_url=j.get("apply_url", ""), salary_summary=summ, salary_annual=ann,
                         salary_annual_min=ann_lo)
        job["remote"] = True
        jobs.append(job)
    return jobs, None


def _track_queries(tracks_cfg, limit=8):
    """The title phrases to search global job APIs with, longest first (more specific
    queries return better-targeted results). Deduplicated across tracks."""
    seen, out = set(), []
    for spec in (tracks_cfg or {}).values():
        titles = spec.get("titles", []) if isinstance(spec, dict) else spec
        for t in titles or []:
            t = str(t).strip().lower()
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    out.sort(key=lambda s: -len(s))
    return out[:limit]


# ------------------------------------------------- global, query-driven ATS search
# Workable and SmartRecruiters both expose a public search endpoint spanning EVERY
# company on the platform. One fetcher therefore covers thousands of employers with
# no company list to maintain — but the results are only as good as the queries, so
# these are driven by your `tracks:` titles rather than pulled wholesale.

def fetch_workable(entry, tracks_cfg=None):
    """jobs.workable.com global search. Full JD text is included in the list response."""
    queries = _track_queries(tracks_cfg, int(entry.get("max_queries", 8)))
    if not queries:
        return [], "Workable: no track titles to search with"
    pages = int(entry.get("pages", 2))          # 20 postings per page
    jobs, err = [], None
    for q in queries:
        token = None
        for _ in range(pages):
            url = ("https://jobs.workable.com/api/v1/jobs?query="
                   + urllib.parse.quote(q) + (f"&pageToken={token}" if token else ""))
            try:
                data = _get(url)
            except Exception as e:  # noqa: BLE001
                err = f"Workable ({q}): {e}"
                break
            for j in data.get("jobs", []):
                co = j.get("company") or {}
                loc = j.get("location") or {}
                loc_str = ", ".join(str(x) for x in (loc.get("city"), loc.get("subregion"),
                                                     loc.get("countryName")) if x)
                workplace = (j.get("workplace") or "").lower()
                if workplace == "remote" or "TELECOMMUTE" in (j.get("locations") or []):
                    loc_str = f"Remote, {loc_str}" if loc_str else "Remote"
                desc = strip_html(" ".join(str(x) for x in (
                    j.get("description"), j.get("requirementsSection"),
                    j.get("benefitsSection")) if x))
                job = _normalize({"name": co.get("title", "?")}, "workable",
                                 j.get("title", ""), loc_str, j.get("url", ""), desc,
                                 str(j.get("published") or j.get("created") or ""))
                if workplace == "remote":
                    job["remote"] = True
                jobs.append(job)
            token = data.get("nextPageToken")
            if not token:
                break
    return jobs, err


def fetch_smartrecruiters(entry, tracks_cfg=None):
    """jobs.smartrecruiters.com global search. The list response carries no JD text,
    so postings whose title matches a track get one extra detail fetch (capped)."""
    queries = _track_queries(tracks_cfg, int(entry.get("max_queries", 8)))
    if not queries:
        return [], "SmartRecruiters: no track titles to search with"
    per_query = int(entry.get("per_query", 100))
    detail_budget = int(entry.get("detail_budget", 60))
    jobs, err = [], None
    for q in queries:
        url = ("https://jobs.smartrecruiters.com/sr-jobs/search?keyword="
               + urllib.parse.quote(q) + f"&limit={per_query}&offset=0")
        try:
            data = _get(url)
        except Exception as e:  # noqa: BLE001
            err = f"SmartRecruiters ({q}): {e}"
            continue
        for p in data.get("content", []):
            co = p.get("company") or {}
            loc = p.get("location") or {}
            bits = [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()]
            loc_str = ", ".join(str(b) for b in bits if b)
            if loc.get("remote"):
                loc_str = f"Remote, {loc_str}" if loc_str else "Remote"
            title = p.get("name", "")
            desc = ""
            if detail_budget > 0 and _track_titled(title, tracks_cfg):
                detail_url = (p.get("actions") or {}).get("details")
                if detail_url:
                    detail_budget -= 1
                    try:
                        sections = ((_get(detail_url).get("jobAd") or {})
                                    .get("sections") or {})
                        desc = strip_html(" ".join(
                            str((s or {}).get("text", "")) for s in sections.values()
                            if isinstance(s, dict)))
                    except Exception:  # noqa: BLE001 — best effort, never fatal
                        pass
            job = _normalize({"name": co.get("name", "?")}, "smartrecruiters", title,
                             loc_str, p.get("applyUrl", ""), desc or title,
                             str(p.get("releasedDate", "")),
                             apply_url=p.get("applyUrl", ""))
            if loc.get("remote"):
                job["remote"] = True
            jobs.append(job)
    return jobs, err


# ------------------------------------------------------------ aggregator job boards
def fetch_remotive(entry=None):
    """remotive.com — curated remote board, global."""
    try:
        data = _get("https://remotive.com/api/remote-jobs")
    except Exception as e:  # noqa: BLE001
        return [], f"Remotive: {e}"
    jobs = []
    for j in data.get("jobs", []):
        job = _normalize({"name": j.get("company_name", "?")}, "remotive",
                         j.get("title", ""),
                         j.get("candidate_required_location", "") or "Remote",
                         j.get("url", ""), strip_html(j.get("description", "")),
                         str(j.get("publication_date", "")),
                         salary_summary=j.get("salary") or None)
        job["remote"] = True
        jobs.append(job)
    return jobs, None


def fetch_arbeitnow(entry=None):
    """arbeitnow.com — Europe-heavy board (lots of Germany), free API."""
    try:
        data = _get("https://www.arbeitnow.com/api/job-board-api")
    except Exception as e:  # noqa: BLE001
        return [], f"Arbeitnow: {e}"
    jobs = []
    for j in data.get("data", []):
        job = _normalize({"name": j.get("company_name", "?")}, "arbeitnow",
                         j.get("title", ""), j.get("location", ""), j.get("url", ""),
                         strip_html(j.get("description", "")) + " " +
                         " ".join(j.get("tags") or []),
                         str(j.get("created_at", "")))
        if j.get("remote"):
            job["remote"] = True
        jobs.append(job)
    return jobs, None


def fetch_jobicy(entry=None):
    """jobicy.com — remote board, global."""
    try:
        data = _get("https://jobicy.com/api/v2/remote-jobs?count=100")
    except Exception as e:  # noqa: BLE001
        return [], f"Jobicy: {e}"
    jobs = []
    for j in data.get("jobs", []):
        desc = strip_html(j.get("jobDescription", "") or j.get("jobExcerpt", ""))
        job = _normalize({"name": j.get("companyName", "?")}, "jobicy",
                         j.get("jobTitle", ""), j.get("jobGeo", "") or "Remote",
                         j.get("url", ""), desc, str(j.get("pubDate", "")))
        job["remote"] = True
        jobs.append(job)
    return jobs, None


def fetch_himalayas(entry=None):
    """himalayas.app — remote board; often carries an explicit salary range."""
    try:
        data = _get("https://himalayas.app/jobs/api?limit=100")
    except Exception as e:  # noqa: BLE001
        return [], f"Himalayas: {e}"
    jobs = []
    for j in data.get("jobs", []):
        hi = j.get("maxSalary") or j.get("minSalary")
        period = (j.get("salaryPeriod") or "year").lower()
        ann = _annual(hi, j.get("currency") or "usd", period) if hi else None
        ann_lo = _annual(j.get("minSalary"), j.get("currency") or "usd", period)
        summ = (f"{j.get('minSalary')}–{j.get('maxSalary')} "
                f"{j.get('currency', '')}/{period}") if hi else None
        loc = ", ".join(j.get("locationRestrictions") or []) or "Remote"
        desc = strip_html(j.get("description", "") or j.get("excerpt", ""))
        job = _normalize({"name": j.get("companyName", "?")}, "himalayas",
                         j.get("title", ""), loc, j.get("applicationLink", ""), desc,
                         str(j.get("pubDate", "")), salary_summary=summ,
                         salary_annual=ann, salary_annual_min=ann_lo)
        job["remote"] = True
        jobs.append(job)
    return jobs, None


_ITEM_RE = re.compile(r"<item>(.*?)</item>", re.S)
_FIELD_RE = {k: re.compile(rf"<{k}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{k}>", re.S)
             for k in ("title", "link", "description", "pubDate", "region", "type")}


def fetch_weworkremotely(entry=None):
    """weworkremotely.com — RSS. Titles are 'Company: Role', so they get split."""
    try:
        req = urllib.request.Request("https://weworkremotely.com/remote-jobs.rss",
                                     headers=_UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            xml = r.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return [], f"WeWorkRemotely: {e}"
    jobs = []
    for chunk in _ITEM_RE.findall(xml):
        def field(name):
            m = _FIELD_RE[name].search(chunk)
            return unescape(m.group(1).strip()) if m else ""
        raw_title = field("title")
        company, _, title = raw_title.partition(":")
        if not title:
            company, title = "?", raw_title
        jobs.append(_normalize({"name": company.strip()}, "weworkremotely",
                               title.strip(), field("region") or "Remote",
                               field("link"), strip_html(field("description")),
                               field("pubDate")) | {"remote": True})
    return jobs, None


def fetch_hackernews(entry=None):
    """The monthly 'Ask HN: Who is hiring?' thread via the Algolia API. Each top-level
    comment is one posting — early-stage startups that are on no job board at all.
    Free-form text, so the title line is parsed loosely and the whole comment kept."""
    try:
        story = _get("https://hn.algolia.com/api/v1/search?query=%22Ask%20HN%3A%20Who"
                     "%20is%20hiring%3F%22&tags=story&hitsPerPage=1")
        hits = story.get("hits") or []
        if not hits:
            return [], "Hacker News: no 'Who is hiring' thread found"
        thread = _get(f"https://hn.algolia.com/api/v1/items/{hits[0]['objectID']}")
    except Exception as e:  # noqa: BLE001
        return [], f"Hacker News: {e}"
    jobs = []
    for c in thread.get("children") or []:
        text = strip_html(c.get("text") or "")
        if not text.strip():
            continue
        head = text.split("\n")[0][:200]
        # Convention is "Company | Role | Location | Remote | ..." — pipes, mostly.
        parts = [p.strip() for p in head.split("|")]
        company = parts[0] if parts else "?"
        title = parts[1] if len(parts) > 1 else head
        location = " ".join(parts[2:4]) if len(parts) > 2 else ""
        job = _normalize({"name": company}, "hackernews", title, location,
                         f"https://news.ycombinator.com/item?id={c.get('id')}",
                         text, str(c.get("created_at", "")))
        if "remote" in head.lower():
            job["remote"] = True
        jobs.append(job)
    return jobs, None


def fetch_recruitee(company):
    """{slug}.recruitee.com — per-company board, common at EU scale-ups."""
    slug = company["slug"]
    try:
        data = _get(f"https://{slug}.recruitee.com/api/offers/")
    except Exception as e:  # noqa: BLE001
        return [], f"{company['name']} (recruitee/{slug}): {e}"
    jobs = []
    for o in data.get("offers", []):
        loc = ", ".join(str(x) for x in (o.get("city"), o.get("country")) if x)
        desc = strip_html((o.get("description") or "") + " " + (o.get("requirements") or ""))
        job = _normalize(company, "recruitee", o.get("title", ""), loc,
                         o.get("careers_url") or o.get("careers_apply_url", ""), desc,
                         str(o.get("published_at", "")))
        if str(o.get("remote", "")).lower() in ("true", "1", "yes"):
            job["remote"] = True
        jobs.append(job)
    return jobs, None


FETCHERS = {
    # per-company boards (need a slug in companies.yaml)
    "greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby,
    "recruitee": fetch_recruitee,
    # global, query-driven — one entry covers thousands of employers
    "workable": fetch_workable, "smartrecruiters": fetch_smartrecruiters,
    # aggregator boards, pulled whole
    "remoteok": fetch_remoteok, "remotive": fetch_remotive, "arbeitnow": fetch_arbeitnow,
    "jobicy": fetch_jobicy, "himalayas": fetch_himalayas,
    "weworkremotely": fetch_weworkremotely, "hackernews": fetch_hackernews,
    # regional boards
    "justjoin": fetch_justjoin, "nofluff": fetch_nofluff,
}

# Fetchers that take the track titles: either to target a search (workable,
# smartrecruiters) or to decide which postings deserve a detail fetch.
_NEEDS_TRACKS = {"justjoin", "nofluff", "workable", "smartrecruiters"}


def fetch_all(companies, tracks_cfg=None):
    """Returns (jobs, errors). companies: list of dicts with an `ats` field."""
    jobs, errors = [], []
    for c in companies:
        fn = FETCHERS.get(c.get("ats"))
        if not fn:
            errors.append(f"{c.get('name')}: no fetcher for ats={c.get('ats')}")
            continue
        try:
            js, err = fn(c, tracks_cfg) if c.get("ats") in _NEEDS_TRACKS else fn(c)
        except Exception as e:  # noqa: BLE001 — one bad source never kills the run
            errors.append(f"{c.get('name')} ({c.get('ats')}): {e}")
            continue
        if err:
            errors.append(err)
        jobs.extend(js)
    return jobs, errors
