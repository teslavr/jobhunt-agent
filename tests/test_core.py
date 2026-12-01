#!/usr/bin/env python3
"""Salary conversion, posting-language detection, cover-letter language, and tracks.

    python3 tests/test_core.py

No network: the live exchange-rate fetch is replaced by a fixed table.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobhunt import fx, lang, fit, score, coverletter, render, llm  # noqa: E402

failures = []


def check(name, got, want):
    ok = got == want
    print(f"  {'✓' if ok else '✗'} {name}"
          + ("" if ok else f"\n      got:  {got!r}\n      want: {want!r}"))
    if not ok:
        failures.append(name)


def job(**kw):
    base = {"source": "test", "company": "Acme", "title": "HR Manager", "location": "Minsk",
            "remote": True, "us_hq": False, "description": "", "salary_summary": None,
            "salary_annual": None, "salary_annual_min": None, "url": "https://example.com"}
    base.update(kw)
    return base


# 1 USD = 3.0145 BYN, 0.9143 EUR, 4.0847 PLN — the API's shape is "units per 1 base".
_PER_USD = {"USD": 1.0, "BYN": 3.0145, "EUR": 0.9143, "PLN": 4.0847}


def fake_live(base, cache_dir=None):
    assert base.upper() == "USD"
    return {k.lower(): 1.0 / v for k, v in _PER_USD.items()}, "test table"


def no_live(base, cache_dir=None):
    return None, None


def test_fx():
    print("exchange rates")
    notes = fx.load("USD", {"BYN": 0.4}, live=True, fetch=fake_live)
    check("a stale config rate is reported", any("BYN=0.4" in n for n in notes), True)
    # The reported case: 4,000–6,000 BYN a month must not become 28,800 USD a year.
    check("6,000 BYN/month -> ~23,885 USD/yr", fx.annual(6000, "BYN", "month"), 23884)
    check("4,000 BYN/month -> ~15,923 USD/yr", fx.annual(4000, "BYN", "month"), 15923)
    check("hh.ru's BYR code is BYN", fx.annual(6000, "BYR", "month"), 23884)
    check("range text", fx.fmt_range(15923, 23884, "USD"), "~15,923–23,884 USD/yr")

    notes = fx.load("USD", {"BYN": 0.33}, live=False, fetch=fake_live)
    check("live_rates: false uses config as-is", fx.annual(1000, "BYN", "year"), 330)

    notes = fx.load("USD", None, live=True, fetch=no_live)
    check("offline, no config: other currencies stay unknown", fx.annual(1000, "BYN"), None)
    check("offline, no config: own currency still works", fx.annual(1000, "USD", "year"), 1000)
    check("offline note says so", any("unconverted" in n for n in notes), True)

    fx.load("EUR", None, live=True, fetch=no_live)
    check("offline EUR user gets the built-in table", fx.rate("PLN"), 0.23)

    fx.load("USD", None, live=True, fetch=fake_live)
    sal = score.parse_salary_max("Base pay €100,000 – €120,000")
    check("€ amounts in a posting are converted to USD", sal, 131247)
    for text, want in [
        ("we manage $253.6 billion; pension/401k", None),    # AUM and a US pension plan
        ("wage: $33/hr. - $40/hr.", 76800),                   # hourly -> 1,920 h a year
        ("€5,000 per month", 65623),
        ("salary: $95k–$120k", 120000),
        ("$150-180k", 180000),
        ("we raised $40m", None),
        ("a $1,200 learning budget", None),
    ]:
        check(f"posting text {text!r}", score.parse_salary_max(text), want)


def test_money_line():
    print("salary line in 'Suits you?'")
    fx.load("USD", None, live=True, fetch=fake_live)
    profile = {"salary": {"currency": "USD", "floor": 20000}}
    j = job(salary_summary="4,000–6,000 BYN/мес",
            salary_annual=fx.annual(6000, "BYN"), salary_annual_min=fx.annual(4000, "BYN"))
    pluses, flags = [], []
    fit._money(j, profile, pluses, flags)
    check("only the top clears the floor -> said plainly",
          pluses, ["top of the range clears your floor, the bottom doesn't "
                   "(~15,923–23,884 USD/yr; 4,000–6,000 BYN/мес)"])
    pluses, flags = [], []
    fit._money(j, {"salary": {"currency": "USD", "floor": 15000}}, pluses, flags)
    check("whole range above floor", pluses[0].startswith("comp above floor"), True)
    pluses, flags = [], []
    fit._money(j, {"salary": {"currency": "USD", "floor": 30000}}, pluses, flags)
    check("whole range below floor -> flag", flags[0].startswith("comp below floor"), True)

    cfg = {"salary": {"currency": "USD", "target": 20000}, "weights": {"salary_ok": 15},
           "tracks": {"hr": {"titles": ["hr manager"]}}}
    _, _, reasons = score.score_job(dict(j), cfg)
    check("score reason shows the range",
          "top of the range ≥ target (~15,923–23,884 USD/yr)" in reasons, True)


RU = ("Ищем HR-менеджера в продуктовую компанию. Обязанности: полный цикл подбора, "
      "адаптация сотрудников, работа с руководителями, кадровые процессы. Мы предлагаем "
      "официальное оформление, гибкий график и обучение за счёт компании.")
UK = ("Шукаємо HR-менеджера у продуктову компанію. Обов'язки: повний цикл підбору, "
      "адаптація працівників, робота з керівниками. Ми пропонуємо офіційне "
      "працевлаштування, гнучкий графік і навчання за рахунок компанії.")
BE = ("Шукаем HR-менеджара ў прадуктовую кампанію. Абавязкі: поўны цыкл падбору, "
      "адаптацыя супрацоўнікаў, праца з кіраўнікамі. Мы прапануем афіцыйнае "
      "афармленне, гнуткі графік і навучанне за кошт кампаніі.")
EN = ("We are looking for an HR Manager to join our team. You will own the full people "
      "cycle and work with managers on processes. This is a remote role for our EU office.")
PL = ("Poszukujemy HR Managera do naszego zespołu. Oferujemy umowę o pracę oraz "
      "elastyczne godziny. Wymagania: doświadczenie w rekrutacji, praca z menedżerami, "
      "znajomość prawa pracy. Będzie to praca zdalna dla nas i dla klientów.")
DE = ("Wir suchen einen HR Manager für unser Team. Du bist verantwortlich für die "
      "Rekrutierung und die Zusammenarbeit mit den Führungskräften. Wir bieten ein "
      "flexibles Arbeitsmodell und eine moderne Ausstattung bei voller Bezahlung.")


def test_detect():
    print("posting language")
    check("Russian", lang.detect(RU), "ru")
    check("Ukrainian", lang.detect(UK), "uk")
    check("Belarusian", lang.detect(BE), "be")
    check("English", lang.detect(EN), "en")
    check("Polish", lang.detect(PL), "pl")
    check("German", lang.detect(DE), "de")
    check("Russian body under an English title", lang.detect("HR Business Partner\n" + RU), "ru")
    check("too short to tell", lang.detect("HR Manager"), None)


def test_cover_language():
    print("cover-letter language")
    both = {"languages": {"русский": "родной", "english": "professional"}}
    en_only = {"languages": {"english": "native"}}
    cfg = {"cover": {"intros": {"default": "I'm writing about {title} at {company}."},
                     "closing": "Happy to talk."}}
    ru_job = job(lang="ru", description=RU)
    check("Russian posting, Russian speaker -> ru", lang.cover_language(ru_job, both, cfg), "ru")
    check("Russian posting, English only -> en", lang.cover_language(ru_job, en_only, cfg), "en")
    pinned = {"cover": {**cfg["cover"], "language": "en"}}
    check("cover.language: en pins English", lang.cover_language(ru_job, both, pinned), "en")

    check("no ru templates -> (ru wanted, en available)",
          coverletter.letter_languages(ru_job, both, cfg), ("ru", "en"))
    ru_cfg = {"cover": {**cfg["cover"], "languages": {"russian": {
        "intros": {"default": "Пишу по поводу вакансии {title} в {company}."},
        "closing": "Буду рад обсудить.", "differentiators": ["Веду полный цикл найма."]}}}}
    draft = coverletter.draft(ru_job, {**both, "name": "Ivan Petrov"}, ru_cfg)
    check("ru templates -> Russian draft",
          draft, "Пишу по поводу вакансии HR Manager в Acme.\n\n- Веду полный цикл найма."
                 "\n\nБуду рад обсудить.\n\n— Ivan")

    page = render.render_digest(
        [dict(ru_job, score=50, track="hr", reasons=[], candidate_fit={}, role_fit={})],
        {"raw": 1, "kept": 1, "no_title_match": 0, "excluded_title": 0, "off_scope_loc": 0,
         "below_min": 0}, {}, [], "2026-11-30", both, cfg)
    check("digest says the draft is in the wrong language",
          "The posting is in Russian; this template draft is in English" in page, True)

    prompt = llm._user_prompt({**both, "name": "Ivan"}, dict(ru_job, cover_lang="ru"), cfg)
    check("LLM is told the letter's language", "cover_letter: in Russian" in prompt, True)

    gaps = fit.candidate_fit(job(lang="de", description=DE, track="hr"), en_only, {})["gaps"]
    check("posting in a language you don't list -> soft gap",
          gaps, ["posting is in German — not in your languages"])
    cf = fit.candidate_fit(job(description="Fluent English is required.", lang="en"),
                           {"languages": {"английский": "professional"}}, {})
    check("'английский: professional' counts as English", cf["verdict"] != "blocked", True)


def test_tracks():
    print("tracks")
    cfg = {"tracks": {"hr": {"titles": ["hr manager"]}, "rec": {"titles": ["recruiter"]}},
           "weights": {"title_match": 30},
           "signals": [{"key": "cycle", "weight": 20, "label": "full cycle",
                        "keywords": ["full cycle"], "tracks": ["hr"]}],
           "fit": {"strengths": [{"label": "people ops", "keywords": ["full cycle"],
                                  "tracks": ["hr"]}]}}
    hr = job(title="HR Manager", description="full cycle")
    rec = job(title="Recruiter", description="full cycle", company="Beta")
    check("hr-only signal fires on hr", score.score_job(dict(hr), cfg)[0], 50)
    check("hr-only signal skipped on recruiter", score.score_job(dict(rec), cfg)[0], 30)
    check("hr-only strength skipped on recruiter",
          fit.candidate_fit(dict(rec, track="rec"), {}, cfg)["strengths"], [])

    scored = [job(title=f"HR Manager {i}", company=f"C{i}", track="hr", score=90 - i)
              for i in range(10)]
    scored += [job(title=f"Recruiter {i}", company=f"R{i}", track="rec", score=40 - i)
               for i in range(5)]
    top = score.select_top(scored, {"top_n": 6, "max_per_company": 3, "tracks": cfg["tracks"]})
    check("without min_per_track one track takes every slot",
          sum(1 for j in top if j["track"] == "rec"), 0)
    top = score.select_top(scored, {"top_n": 6, "max_per_company": 3,
                                    "tracks": cfg["tracks"], "min_per_track": 2})
    check("min_per_track keeps two recruiter slots",
          sum(1 for j in top if j["track"] == "rec"), 2)


if __name__ == "__main__":
    test_fx()
    test_money_line()
    test_detect()
    test_cover_language()
    test_tracks()
    print(f"\n{'All passed.' if not failures else f'{len(failures)} failed: {failures}'}")
    sys.exit(1 if failures else 0)
