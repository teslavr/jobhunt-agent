"""Reading and filling ATS application forms.

Everything here is deliberately conservative: a field is only filled when the value
comes from `profile.yaml` or from an answer you wrote yourself in `config.yaml`.
Nothing is ever invented. A required field this module can't answer is reported as
`unresolved`, which stops the submit and hands the form to you instead.

Supported: Greenhouse, Lever, Ashby. Ashby serves a reCAPTCHA, so it is always a
hand-off — see `blocking_reason()`.
"""
import re

# --- what a page looks like -----------------------------------------------------
_FIELDS_JS = """() => {
  const out = [];
  document.querySelectorAll('input,textarea,select').forEach((el, i) => {
    if (el.type === 'hidden' || el.disabled) return;
    let label = '';
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) label = l.innerText; }
    if (!label && el.closest('label')) label = el.closest('label').innerText;
    if (!label) label = el.getAttribute('aria-label') || el.placeholder || '';
    label = label.split('\\n').join(' ').replace(/\\s+/g, ' ').trim();
    let group = '';
    const fs = el.closest('fieldset, .application-question, [data-qa]');
    if (fs) { const lg = fs.querySelector('legend, label, .application-label'); if (lg) group = lg.innerText.split('\\n').join(' ').trim(); }
    const opts = el.tagName === 'SELECT'
      ? Array.from(el.options).map(o => ({value: o.value, text: o.text.trim()})) : [];
    out.push({idx: i, tag: el.tagName.toLowerCase(), type: (el.type || '').toLowerCase(),
              name: el.name || '', id: el.id || '',
              required: !!(el.required || el.getAttribute('aria-required') === 'true'),
              label: label.slice(0, 120), group: group.slice(0, 120), options: opts});
  });
  return out;
}"""

CAPTCHA_SELECTOR = ("[name='g-recaptcha-response'], .g-recaptcha, iframe[src*='recaptcha'], "
                    "iframe[src*='hcaptcha'], .h-captcha, .cf-turnstile")

_ATS_HOSTS = [("greenhouse", "greenhouse.io"), ("lever", "lever.co"),
              ("ashby", "ashbyhq.com"), ("workable", "workable.com"),
              ("smartrecruiters", "smartrecruiters.com"), ("recruitee", "recruitee.com")]

# Only these are automated. The rest are prepared and handed to the human: either the
# form is client-rendered in ways that change often, or it requires an account.
AUTOMATED = ("greenhouse", "lever")


def detect_ats(url):
    u = (url or "").lower()
    return next((name for name, host in _ATS_HOSTS if host in u), None)


def collect_fields(page):
    return page.evaluate(_FIELDS_JS)


def blocking_reason(ats, fields, page=None):
    """Why this form can't be submitted unattended, or None if it can."""
    if ats not in AUTOMATED:
        return (f"{ats or 'unknown ATS'} is not automated — its form needs a human "
                f"(CAPTCHA, an account, or a layout that changes too often)")
    if any(f["name"] == "g-recaptcha-response" for f in fields):
        return "the form carries a CAPTCHA"
    if page is not None:
        try:
            if page.locator(CAPTCHA_SELECTOR).count():
                return "the form carries a CAPTCHA"
        except Exception:  # noqa: BLE001 — a selector error must never look like "safe"
            return "could not check the page for a CAPTCHA"
    return None


# --- deciding what goes in each field -------------------------------------------
def _norm(field):
    return f"{field.get('label', '')} {field.get('name', '')} {field.get('id', '')}".lower()


def _first_last(profile):
    parts = str(profile.get("name", "")).strip().split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def _current_company(profile):
    exp = profile.get("experience") or []
    return str(exp[0].get("company", "")) if exp else ""


# (regex over label+name+id, profile-derived value). Order matters — first match wins.
def _text_rules(profile, package):
    first, last = _first_last(profile)
    spoken = profile.get("languages") or {}
    return [
        (r"\b(first[\s_-]?name|given[\s_-]?name|fname)\b", first),
        (r"\b(last[\s_-]?name|family[\s_-]?name|surname|lname)\b", last),
        (r"\b(full[\s_-]?name)\b|^name$|_systemfield_name", profile.get("name", "")),
        (r"\be-?mail\b", profile.get("email", "")),
        (r"\b(phone|mobile|telephone)\b", profile.get("phone", "")),
        (r"\b(linked-?in)\b", profile.get("linkedin", "")),
        (r"\b(github)\b", ""),                       # only if the profile says so
        (r"\b(portfolio|website|personal site|url)\b", profile.get("website", "")),
        (r"\b(current company|employer|\borg\b)\b", _current_company(profile)),
        (r"\b(location|city|where are you based|current location)\b",
         profile.get("location", "")),
        # Only a field that actually IS the cover letter gets the cover letter. Open
        # questions ("why do you want to work here?", "why are you leaving?") are for
        # you to answer — via `apply.answers` in config.yaml — never auto-stuffed with
        # a generic letter, which reads exactly as generic as it is.
        (r"cover[\s_-]?letter", package.get("cover_text", "")),
        (r"\b(languages? spoken)\b", ", ".join(str(k).title() for k in spoken)),
    ]


def _config_answers(cfg):
    """User-written canned answers: config.yaml -> apply.answers: [{match, value}]."""
    out = []
    for a in ((cfg.get("apply") or {}).get("answers") or []):
        pattern, value = a.get("match"), a.get("value")
        if pattern and value is not None:
            try:
                out.append((re.compile(str(pattern), re.I), str(value)))
            except re.error:
                continue
    return out


def _language_choice(field, profile):
    """Lever-style 'which languages do you speak' checkbox groups: tick the ones the
    profile actually lists, leave the rest alone."""
    label = (field.get("label") or "").lower()
    for lang in (profile.get("languages") or {}):
        if re.search(rf"\b{re.escape(str(lang).lower())}\b", label):
            return True
    return None


def plan(fields, profile, cfg, package):
    """Decide a value for every field. Returns (assignments, unresolved).

    assignments: [{field, kind, value}] where kind is text|file|check|select
    unresolved:  required fields nothing could answer — these stop the submit.
    """
    text_rules = _text_rules(profile, package)
    canned = _config_answers(cfg)
    assignments, unresolved = [], []

    for f in fields:
        blob = _norm(f)
        group = (f.get("group") or "").lower()
        ftype, tag = f.get("type", ""), f.get("tag", "")

        # 1. file uploads
        if ftype == "file":
            if re.search(r"cover", blob) and package.get("cover_pdf"):
                assignments.append({"field": f, "kind": "file", "value": package["cover_pdf"]})
            elif package.get("resume_pdf"):
                assignments.append({"field": f, "kind": "file", "value": package["resume_pdf"]})
            elif f["required"]:
                unresolved.append((f, "no resume file in the application package"))
            continue

        # 2. answers you wrote yourself always win over the built-in guesses
        canned_hit = next((v for rx, v in canned if rx.search(blob) or rx.search(group)), None)
        if canned_hit is not None:
            kind = "check" if ftype in ("checkbox", "radio") else (
                "select" if tag == "select" else "text")
            value = (canned_hit.lower() in ("true", "yes", "1")) if kind == "check" else canned_hit
            assignments.append({"field": f, "kind": kind, "value": value})
            continue

        # 3. checkboxes / radios: only language pickers are safe to infer
        if ftype in ("checkbox", "radio"):
            choice = _language_choice(f, profile) if re.search(r"language", group + blob) else None
            if choice:
                assignments.append({"field": f, "kind": "check", "value": True})
            elif f["required"] and not re.search(r"language", group + blob):
                unresolved.append((f, "a required choice with no answer in your config"))
            continue

        # 4. selects: match an option against a profile value, else leave it
        if tag == "select":
            value = next((v for rx, v in text_rules if v and re.search(rx, blob)), None)
            opt = None
            if value:
                opt = next((o["value"] for o in f.get("options", [])
                            if o["text"].strip().lower() == str(value).strip().lower()), None)
            if opt is not None:
                assignments.append({"field": f, "kind": "select", "value": opt})
            elif f["required"]:
                unresolved.append((f, "a required dropdown with no matching answer"))
            continue

        # 5. plain text / textarea
        value = next((v for rx, v in text_rules if v and re.search(rx, blob)), None)
        if value:
            assignments.append({"field": f, "kind": "text", "value": value})
        elif f["required"]:
            unresolved.append((f, "a required question only you can answer"))

    return assignments, unresolved


# --- putting values on the page --------------------------------------------------
def _handle(page, field):
    """Locate one field. Prefer the id, then the name, then positional order."""
    if field.get("id"):
        loc = page.locator(f"#{_css_escape(field['id'])}")
        if loc.count() == 1:
            return loc
    if field.get("name"):
        loc = page.locator(f"[name=\"{field['name']}\"]")
        if loc.count() == 1:
            return loc
    return page.locator("input:not([type=hidden]), textarea, select").nth(field["idx"])


def _css_escape(value):
    return re.sub(r"([^a-zA-Z0-9_-])", r"\\\1", value)


def apply_assignments(page, assignments):
    """Fill the page. Returns a list of (field_label, error) for anything that failed."""
    failures = []
    for a in assignments:
        f, kind, value = a["field"], a["kind"], a["value"]
        name = f.get("label") or f.get("name") or f.get("id") or f"field #{f['idx']}"
        try:
            loc = _handle(page, f)
            if kind == "file":
                loc.set_input_files(value)
            elif kind == "check":
                if value:
                    loc.check()
            elif kind == "select":
                loc.select_option(value)
            else:
                loc.fill(str(value))
        except Exception as e:  # noqa: BLE001 — collect, report, never half-submit silently
            failures.append((name, f"{type(e).__name__}: {e}"))
    return failures


SUBMIT_SELECTORS = ("button#submit_app", "button[type=submit]", "input[type=submit]",
                    "button:has-text('Submit application')", "button:has-text('Submit')",
                    "button:has-text('Apply')")


def find_submit(page):
    for sel in SUBMIT_SELECTORS:
        loc = page.locator(sel)
        if loc.count():
            return loc.first
    return None


_CONFIRMATION = ("thank you", "thanks for applying", "application submitted",
                 "application received", "we have received", "we've received",
                 "successfully submitted", "your application has been")


def verify_submitted(page, url_before):
    """Did the click actually submit anything? Returns (ok, evidence).

    Clicking a button proves nothing — client-side validation can silently block it,
    and a half-filled form looks identical to a sent one. Reporting a submit that
    never happened is the worst failure this tool can have: the user stops chasing a
    role they never actually applied to. So we insist on positive evidence.
    """
    try:
        if page.url != url_before:
            return True, f"navigated to {page.url}"
        body = (page.locator("body").inner_text() or "").lower()
        hit = next((p for p in _CONFIRMATION if p in body), None)
        if hit:
            return True, f"page says “{hit}”"
        if page.locator("form").count() == 0:
            return True, "the form is gone from the page"
        errors = page.locator("[aria-invalid='true'], .error, .field_with_errors")
        if errors.count():
            text = (errors.first.inner_text() or "").strip().split("\n")[0][:80]
            return False, f"the form is showing an error: {text or 'validation failed'}"
        return False, "the page did not change and shows no confirmation"
    except Exception as e:  # noqa: BLE001 — an unreadable page is not proof of success
        return False, f"could not verify ({type(e).__name__})"
