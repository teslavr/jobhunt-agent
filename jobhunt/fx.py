"""Exchange rates for salary normalization.

Every salary is compared in YOUR currency (`salary.currency`). Rates come from
open.er-api.com — free, no key, 160+ currencies including BYN, UAH, KZT and RUB —
fetched at most once a day and cached in `digests/.fx_<BASE>.json`. The request
carries nothing but your currency code.

`salary.rates` in config.yaml is the fallback: used when the fetch fails, and for any
currency the live table lacks. Set `salary.live_rates: false` to use only your own.

Rates are stored as "1 unit of X = this many units of your currency".
"""
import json
import os
import time
import urllib.request

LIVE_URL = "https://open.er-api.com/v6/latest/{base}"
MAX_AGE = 24 * 3600

# Codes boards actually send that aren't the ISO ones (hh.ru still uses RUR / BYR).
_ALIASES = {"rur": "rub", "byr": "byn", "zł": "pln", "zl": "pln", "€": "eur",
            "$": "usd", "£": "gbp"}

# Last-resort table, EUR-based — only meaningful when your currency is EUR.
_EUR_DEFAULTS = {"eur": 1.0, "usd": 0.92, "gbp": 1.17, "pln": 0.23, "chf": 1.05}

_UNIT = {"hour": 1920, "hourly": 1920, "hr": 1920, "month": 12, "monthly": 12,
         "mth": 12, "mo": 12, "year": 1, "yearly": 1, "annual": 1, "yr": 1}

_RATES = dict(_EUR_DEFAULTS)


def code(currency):
    c = str(currency or "").strip().lower()
    return _ALIASES.get(c, c)


def set_rates(rates):
    """Replace the active table. Keys are currency codes, values are units of your
    currency per 1 unit of that currency."""
    global _RATES
    if rates:
        _RATES = {code(k): float(v) for k, v in rates.items()}


def rate(currency):
    return _RATES.get(code(currency))


def convert(amount, currency):
    """`amount` in `currency` -> your currency, or None if the rate is unknown."""
    fx = rate(currency)
    if not amount or fx is None:
        return None
    return amount * fx


def annual(amount, currency, unit="month"):
    """A per-hour / per-month / per-year amount -> annual, in your currency."""
    val = convert(amount, currency)
    if val is None:
        return None
    return int(val * _UNIT.get(str(unit or "month").lower(), 12))


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def fetch_live(base, cache_dir=None, timeout=10):
    """Returns ({code: units of base per 1 unit}, as_of) or (None, None)."""
    base = code(base).upper()
    path = os.path.join(cache_dir, f".fx_{base}.json") if cache_dir else None
    cached = _read_cache(path) if path else None
    if cached and time.time() - cached.get("fetched", 0) < MAX_AGE:
        return cached["rates"], cached.get("as_of", "")
    try:
        req = urllib.request.Request(LIVE_URL.format(base=base),
                                     headers={"User-Agent": "jobhunt-agent"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
        if data.get("result") != "success":
            raise ValueError(data.get("error-type", "bad response"))
        # The API gives "units of X per 1 base"; we want the inverse.
        rates = {k.lower(): 1.0 / v for k, v in data["rates"].items() if v}
        as_of = data.get("time_last_update_utc", "")
        if path:
            try:
                os.makedirs(cache_dir, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"fetched": time.time(), "as_of": as_of, "rates": rates}, f)
            except OSError:
                pass
        return rates, as_of
    except Exception:  # noqa: BLE001 — offline, DNS filter, rate limit: fall back
        if cached:      # a stale table still beats a guessed one
            return cached["rates"], f"{cached.get('as_of', '')} (cached, could not refresh)"
        return None, None


def load(base, configured=None, live=True, cache_dir=None, fetch=fetch_live):
    """Build and activate the rate table for a run. Returns notes worth printing."""
    base = code(base or "eur")
    configured = {code(k): float(v) for k, v in (configured or {}).items()}
    notes, table = [], {}
    if live:
        live_rates, as_of = fetch(base, cache_dir)
        if live_rates:
            table.update(live_rates)
            notes.append(f"exchange rates: live, {as_of}")
            for c, v in sorted(configured.items()):
                lv = live_rates.get(c)
                if lv and abs(v - lv) / lv > 0.10:
                    notes.append(f"config rate {c.upper()}={v:g} is {abs(v - lv) / lv:.0%} "
                                 f"off today's {lv:.4g} {base.upper()} — using today's")
                table.setdefault(c, v)          # only fills currencies the live table lacks
        else:
            notes.append("live exchange rates unavailable — using salary.rates from config")
    if not table:
        if configured:
            table = configured
        elif base == "eur":
            table = dict(_EUR_DEFAULTS)
        else:
            notes.append(f"no exchange rates for {base.upper()}: salaries in other currencies "
                         f"stay unconverted (shown, never filtered out)")
    table[base] = 1.0
    set_rates(table)
    return notes


def fmt_range(lo, hi, currency):
    """'~16,000–24,000 USD/yr', or '~24,000 USD/yr' when only one end is known."""
    if hi is None:
        return None
    cur = str(currency or "").upper()
    if lo and lo < hi:
        return f"~{int(lo):,}–{int(hi):,} {cur}/yr".rstrip()
    return f"~{int(hi):,} {cur}/yr"
