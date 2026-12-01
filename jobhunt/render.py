"""Render the scored jobs into a Markdown digest."""
from .coverletter import draft, letter_languages
from .lang import name_of
from . import fx

_VERDICT = {"strong": "✅ strong", "likely": "🟢 likely", "stretch": "🟡 stretch",
            "blocked": "⛔ blocked"}


def _labels(cfg):
    out = {}
    for key, spec in (cfg.get("tracks") or {}).items():
        out[key] = spec.get("label", key) if isinstance(spec, dict) else key
    return out


def _verdict_mini(cf):
    v = _VERDICT.get(cf.get("verdict", ""), cf.get("verdict", "?"))
    strengths = "; ".join(cf.get("strengths", [])[:2])
    gaps = f" · ⚠️ {'; '.join(cf.get('gaps', []))}" if cf.get("gaps") else ""
    return f"{v} — {strengths or '—'}{gaps}"


def render_digest(top, stats, track_counts, errors, date_str, profile, cfg, local_feed=None):
    labels = _labels(cfg)
    cur = (profile.get("salary") or {}).get("currency", "")
    floor = (cfg.get("salary") or {}).get("floor")
    lines = []
    lines.append(f"# Job digest — {date_str}\n")
    lines.append(
        f"Scanned public ATS feeds → **{stats['raw']}** postings → "
        f"**{stats['kept']}** in-scope matches. Showing top **{len(top)}** "
        f"(max {cfg.get('max_per_company', 3)} per company).\n"
    )
    if labels:
        track_bits = " · ".join(f"{labels[t]}: {track_counts.get(t, 0)}" for t in labels)
        lines.append(f"**By track:** {track_bits}\n")
    for track, label in labels.items():
        if track_counts.get(track, 0) == 0:
            lines.append(
                f"> ⚠️ **{label} = 0** in this run. Some kinds of role are rarely posted on "
                f"an ATS at all — hunt those through `linkedin_searches.py` (Layer 2) or by "
                f"adding companies that do post them to `companies.yaml`.\n"
            )
    tf = stats.get("role_filtered")
    tf_bit = (f"{tf} filtered by the LLM role screen" if tf is not None
              else "LLM role screen skipped (no API key)")
    floor_bit = f"{stats.get('below_salary', 0)} below your floor" + \
                (f" ({floor:,} {cur})" if floor else "")
    lines.append(
        f"> Funnel: {stats['no_title_match']} off-title · {stats['excluded_title']} "
        f"excluded-title · {stats['off_scope_loc']} off-location · "
        f"{stats.get('restricted_loc', 0)} region-restricted (can't work from there) · "
        f"{floor_bit} · {stats['below_min']} below min-score · "
        f"{stats.get('blocked', 0)} hard-blocked (didn't pass) · {tf_bit}.\n"
    )
    lines.append("_No auto-apply. These are leads for you to review and send yourself._\n")
    lines.append("---\n")

    for i, job in enumerate(top, 1):
        label = labels.get(job["track"], job["track"])
        sal_str = job.get("salary_summary") or \
            fx.fmt_range(job.get("salary_annual_min"), job.get("salary_annual"), cur) or ""
        sal = f" · 💰 {sal_str}" if sal_str else ""
        loc = job["location"] or ("Remote" if job["remote"] else "—")
        tier = job.get("company_tier")
        tier_bit = f" · {tier}-tier" if tier and tier != "?" else ""
        lines.append(f"## {i}. [{job['score']}] {job['title']} — {job['company']}")
        lines.append(f"**{label}**{tier_bit}"
                     f"{' · 🇺🇸 US-HQ' if job['us_hq'] else ''} · 📍 {loc}{sal}")
        lines.append("")

        cf = job.get("candidate_fit") or {}
        rf = job.get("role_fit") or {}
        if cf:
            bits = "; ".join(cf.get("strengths", [])[:3]) or "—"
            line = f"**Do you pass?** {_VERDICT.get(cf['verdict'], cf['verdict'])} — {bits}"
            if cf.get("gaps"):
                line += f"  ·  ⚠️ gaps: {'; '.join(cf['gaps'])}"
            lines.append(line)
        if rf:
            pluses = "; ".join(rf.get("pluses", [])) or "—"
            line = f"**Suits you?** {rf['score']}/100 — 👍 {pluses}"
            if rf.get("flags"):
                line += f"  ·  ⚠️ {'; '.join(rf['flags'])}"
            lines.append(line)
        lines.append("")

        lines.append("**Why it scored:**")
        for r in job["reasons"]:
            lines.append(f"- {r}")
        lines.append("")
        lines.append(f"🔗 {job['url']}")
        lines.append(f"📝 Prepare application: `python3 apply.py --date {date_str} --id {i}`")
        lines.append("")
        want, have = letter_languages(job, profile, cfg)
        if want != have:
            lines.append(f"🗣 The posting is in {name_of(want)}; this template draft is in "
                         f"{name_of(have)}. `apply.py` writes the letter in {name_of(want)} "
                         f"(with an LLM key or a coding agent) — or add `cover.languages."
                         f"{want}` templates to config.yaml to get drafts here too.")
            lines.append("")
        lines.append("<details><summary>Cover-note draft (edit before sending)</summary>\n")
        lines.append(draft(job, profile, cfg))
        lines.append("\n</details>")
        lines.append("\n---\n")

    if local_feed:
        lines.append(f"## {cfg.get('local_label', '🌍 Local boards')}\n")
        lines.append("_Nearby roles you'd otherwise miss — they rarely outscore the big "
                     "remote listings, so they get their own section._\n")
        for job in local_feed:
            cf = job.get("candidate_fit") or {}
            sal = f" · 💰 {job['salary_summary']}" if job.get("salary_summary") else ""
            lines.append(f"**#{job['idx']}. {job['title']} — {job['company']}**  "
                         f"[{job['score']}]{sal} · 📍 {job['location'] or 'Remote'}")
            lines.append(f"- Do you pass? {_verdict_mini(cf)}")
            lines.append(f"- 🔗 {job['url']}  ·  "
                         f"`python3 apply.py --date {date_str} --id {job['idx']}`")
            lines.append("")
        lines.append("---\n")

    if errors:
        lines.append("### Fetch warnings")
        for e in errors:
            lines.append(f"- {e}")
        lines.append("")

    return "\n".join(lines)
