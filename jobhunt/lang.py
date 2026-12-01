"""Which language a posting is written in, and which language to answer it in.

Detection is a heuristic, no dependencies: the Cyrillic letters that only Russian,
Ukrainian or Belarusian use, and common short words for the Latin-script languages.
It returns None when the text is too short or unclear — callers then keep the default.
"""
import re

NAMES = {"en": "English", "ru": "Russian", "uk": "Ukrainian", "be": "Belarusian",
         "pl": "Polish", "de": "German", "fr": "French", "es": "Spanish",
         "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "cs": "Czech"}

# How people write a language in profile.yaml: English names, native names, codes.
_ALIASES = {
    "english": "en", "английский": "en", "англійська": "en", "angielski": "en",
    "englisch": "en",
    "russian": "ru", "русский": "ru", "російська": "ru", "rosyjski": "ru", "russisch": "ru",
    "ukrainian": "uk", "украинский": "uk", "українська": "uk", "ukraiński": "uk",
    "belarusian": "be", "белорусский": "be", "беларуская": "be", "białoruski": "be",
    "polish": "pl", "польский": "pl", "polski": "pl", "polnisch": "pl",
    "german": "de", "немецкий": "de", "deutsch": "de", "niemiecki": "de",
    "french": "fr", "французский": "fr", "français": "fr", "francais": "fr",
    "spanish": "es", "испанский": "es", "español": "es", "espanol": "es",
    "italian": "it", "итальянский": "it", "italiano": "it",
    "portuguese": "pt", "португальский": "pt", "português": "pt", "portugues": "pt",
    "dutch": "nl", "nederlands": "nl", "czech": "cs", "čeština": "cs", "чешский": "cs",
}

# Levels that count as "can work in it" — shared with fit.py's language blockers.
SPOKEN_LEVELS = ("professional", "native", "fluent", "c1", "c2", "bilingual",
                 "родной", "свободный", "свободно")

_STOP = {
    "en": "the and to of for with you our we are is will be this on as your".split(),
    "pl": "się jest oraz dla że będzie przez nas oferujemy wymagania doświadczenie "
          "praca pracy".split(),
    "de": "und der die das mit für ist wir sie ein eine von auf bei ihre deine".split(),
    "fr": "et le la les des une pour avec vous nous est dans sur votre".split(),
    "es": "y el los las del para con por una que es en nuestro tu".split(),
    "it": "il di per con che una sono del della nel ti nostro".split(),
    "pt": "os em para com que uma é do da você nosso não".split(),
    "nl": "en het van een voor met je wij zijn op jouw".split(),
    "cs": "se je pro na že jsou nebo jako také".split(),
}
_WORD = re.compile(r"[^\W\d_]+", re.U)


def code_of(name):
    """'Russian' / 'русский' / 'ru' -> 'ru'; unknown -> None."""
    n = str(name or "").strip().lower()
    if n in NAMES:
        return n
    return _ALIASES.get(n)


def name_of(code):
    return NAMES.get(code, code or "")


def detect(text):
    text = (text or "")[:4000]
    letters = [c for c in text.lower() if c.isalpha()]
    if len(letters) < 60:
        return None
    cyr = [c for c in letters if "а" <= c <= "я" or c in "ёіїєґў"]
    if len(cyr) > 0.4 * len(letters):
        n = {c: cyr.count(c) for c in "іїєґўиыэъщ"}
        if n["ў"] >= 2 and n["і"] > n["и"]:
            return "be"
        if n["ї"] + n["є"] + n["ґ"] + n["і"] > n["ы"] + n["э"] + n["ъ"] + n["щ"]:
            return "uk"
        return "ru"
    words = _WORD.findall(text.lower())
    counts = {lg: sum(1 for w in words if w in stop) for lg, stop in _STOP.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= 3 else None


def spoken(profile):
    """Codes of the languages the candidate works in (professional or better)."""
    out = set()
    for name, level in ((profile or {}).get("languages") or {}).items():
        c = code_of(name)
        if c and str(level).strip().lower() in SPOKEN_LEVELS:
            out.add(c)
    return out


def cover_language(job, profile, cfg):
    """The language the cover letter should be written in.

    `cover.language` in config.yaml: `match_posting` (default) answers in the posting's
    language when you work in it, otherwise in `cover.default_language` (the language
    your templates and profile are written in, `en` unless set). Any other value — a
    code like `en` — pins one language for everything."""
    cover = (cfg or {}).get("cover") or {}
    home = code_of(cover.get("default_language")) or "en"
    want = str(cover.get("language") or "match_posting").strip().lower()
    if want != "match_posting":
        return code_of(want) or home
    posting = job.get("lang")
    if posting and posting in spoken(profile):
        return posting
    return home
