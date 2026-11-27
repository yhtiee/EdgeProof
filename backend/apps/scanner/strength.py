"""
Currency strength: the watchlist's direction (docs/scanner/watchlist.md §3.1–3.2). Pure functions.

Each currency gets factor scores on −2…+2:
- rates: rate expectations from the 2-year government yield. One third its level against the
  other currencies (carry), two thirds its 4- and 8-week change against theirs (where the market
  thinks rates are going). NZD has no free 2-year yield, so its 3-month interbank rate stands in.
- inflation, labour: the existing factor scores (scoring.py).
- growth: the average of the existing growth and business-confidence scores.
- risk: risk mood for the currencies that trade on it (safe havens JPY and CHF against risk-on
  AUD, NZD, CAD): the S&P 500 against its 50-day average and the VIX against its own. Weighted 0
  for now (see WEIGHTS).
- surprises: major releases against forecast over the last 14 days, fading to zero.

Strength S = Σ w·f / (2·Σ w) × 10 over the factors present (−10…+10); no rate reading, or
fewer than two other factors, → insufficient. A pair's direction is (S_base − S_quote) / 2,
and gold reads as a neutral currency against the dollar: −S_USD / 2.
"""

from datetime import date, datetime, timedelta

from . import scoreboard
from .scoring import Obs, sma

# Risk mood is off: the backtest (27 Nov 2026, docs/scanner/watchlist.md §6) found it moved the hit rate by
# under a point either way, and the plan kept it only if it helped. Its reading is still worked out and shown.
WEIGHTS = {"rates": 0.40, "inflation": 0.20, "labour": 0.15, "growth": 0.15, "risk": 0.0, "surprises": 0.15}
RISK_WEIGHT_TESTED = 0.10
FACTORS = list(WEIGHTS)

# Rate expectations
LEVEL_PER_POINT = 1.0  # a 2-year yield 1 point above the average scores +1 (capped at ±2)
CHANGE_FULL = 0.30  # a 4- or 8-week change 0.30 points above the average change scores +2
CHANGE_DAYS = (28, 56)
MIN_CURRENCIES = 4  # the comparison needs at least this many currencies with a reading
YIELD_MAX_AGE = {"CHF": 45, "NZD": 75}  # days; Swiss yields come monthly, NZD's stand-in is monthly
YIELD_MAX_AGE_DEFAULT = 10

# Risk mood: how each currency tends to move when markets turn risk-on (+) or risk-off (−).
RISK_SENSITIVITY = {"JPY": -1.0, "CHF": -1.0, "AUD": 1.0, "NZD": 1.0, "CAD": 0.5}
RISK_MA = 50

# Recent surprises
MAJOR_RELEASES = ("cpi", "nfp", "unemp", "gdp", "retail", "rates")
SURPRISE_DAYS = 14


def _clamp(x: float, lo: float = -2.0, hi: float = 2.0) -> float:
    return max(lo, min(hi, x))


def value_on(series: list[Obs], day: date) -> Obs | None:
    """The latest observation dated on or before `day`."""
    found = None
    for o in series:
        if o.period > day:
            break
        found = o
    return found


# --- Rate expectations -------------------------------------------------------------------------


def rate_expectations(yields: dict[str, list[Obs]], as_of: date) -> dict[str, dict]:
    """
    Per currency: {"score", "level", "gap", "changes", "rel_changes", "as_of", "proxy"}, or absent
    when its latest reading is too old. `yields[c]` holds only what was published by `as_of`.
    """
    now: dict[str, dict] = {}
    for c, series in yields.items():
        if not series:
            continue
        last = series[-1]
        if (as_of - last.period).days > YIELD_MAX_AGE.get(c, YIELD_MAX_AGE_DEFAULT):
            continue
        changes = {}
        for days in CHANGE_DAYS:
            then = value_on(series, last.period - timedelta(days=days))
            if then is not None and (last.period - then.period).days <= days + 10:
                changes[days] = last.value - then.value
        now[c] = {"level": last.value, "changes": changes, "as_of": last.period.isoformat(), "proxy": last.extra.get("proxy", False)}
    if len(now) < MIN_CURRENCIES:
        return {}
    mean_level = sum(v["level"] for v in now.values()) / len(now)
    mean_change = {}
    for days in CHANGE_DAYS:
        have = [v["changes"][days] for v in now.values() if days in v["changes"]]
        if len(have) >= MIN_CURRENCIES:
            mean_change[days] = sum(have) / len(have)
    for v in now.values():
        v["gap"] = round(v["level"] - mean_level, 3)
        level_score = _clamp(v["gap"] / LEVEL_PER_POINT)
        rel = {d: v["changes"][d] - mean_change[d] for d in CHANGE_DAYS if d in v["changes"] and d in mean_change}
        v["rel_changes"] = {str(d): round(x, 3) for d, x in rel.items()}
        v["changes"] = {str(d): round(x, 3) for d, x in v["changes"].items()}
        if rel:
            change_score = sum(_clamp(x / CHANGE_FULL * 2) for x in rel.values()) / len(rel)
            v["score"] = round(level_score / 3 + 2 * change_score / 3, 3)
        else:
            v["score"] = round(level_score, 3)
    return now


# --- Risk mood ---------------------------------------------------------------------------------


def risk_state(spx: list[float], vix: list[float]) -> int | None:
    """+1 risk-on (S&P 500 above its 50-day average and the VIX below its own), −1 the reverse, 0 mixed."""
    s_ma, v_ma = sma(spx, RISK_MA), sma(vix, RISK_MA)
    if s_ma is None or v_ma is None:
        return None
    a = 1 if spx[-1] > s_ma else -1
    b = 1 if vix[-1] < v_ma else -1
    return (a + b) // 2


def risk_score(currency: str, state: int | None) -> float | None:
    sens = RISK_SENSITIVITY.get(currency)
    if sens is None or state is None:
        return None
    return 2 * sens * state


# --- Recent surprises --------------------------------------------------------------------------


def surprise(indicator: str, release: dict) -> int | None:
    """Beat (+1), in line (0) or miss (−1) against the forecast; a rate decision against its forecast."""
    if indicator == "rates":
        a, f = release.get("actual"), release.get("forecast")
        return None if a is None or f is None else (round(a - f, 4) > 0) - (round(a - f, 4) < 0)
    return scoreboard.release_score(indicator, release.get("actual"), release.get("forecast"), release.get("previous"),
                                    release.get("forecast_text", ""))


def surprises(releases: dict[str, list[dict]], end: datetime) -> dict | None:
    """Major releases in the last 14 days, each fading linearly to zero; capped at ±2. None without any."""
    total, used = 0.0, []
    for ind in MAJOR_RELEASES:
        for r in releases.get(ind, []):
            age = (end - r["at"]).total_seconds() / 86400
            if r["at"] > end or age > SURPRISE_DAYS:
                continue
            s = surprise(ind, r)
            if s is None:
                continue
            weight = 1 - age / SURPRISE_DAYS
            total += s * weight
            used.append({"indicator": ind, "title": r.get("title"), "at": r["at"].isoformat(), "score": s, "weight": round(weight, 2)})
    if not used:
        return None
    return {"score": round(_clamp(total), 3), "releases": used}


# --- Combining ---------------------------------------------------------------------------------


def growth_score(growth: float | None, business: float | None) -> float | None:
    have = [x for x in (growth, business) if x is not None]
    return sum(have) / len(have) if have else None


def strength(factors: dict[str, float | None], weights: dict[str, float] = WEIGHTS) -> tuple[float | None, dict[str, float]]:
    """S = Σ w·f / (2·Σ w) × 10 over the factors present, and each factor's share of S."""
    used = {f: v for f, v in factors.items() if v is not None and weights.get(f)}
    if "rates" not in used or len(used) < 3:
        return None, {}
    total_w = sum(weights[f] for f in used)
    parts = {f: weights[f] * v / (2 * total_w) * 10 for f, v in used.items()}
    return round(sum(parts.values()), 2), {f: round(v, 3) for f, v in parts.items()}


def direction(s_base: float | None, s_quote: float | None) -> float | None:
    if s_base is None or s_quote is None:
        return None
    return round((s_base - s_quote) / 2, 2)


def gold_direction(s_usd: float | None) -> float | None:
    return None if s_usd is None else round(-s_usd / 2, 2)


# --- The watchlist (docs/scanner/watchlist.md §4) ----------------------------------------------

WATCHLIST_SIZE, PER_CURRENCY, WATCH_MIN = 6, 2, 2.0
FACTOR_WORDS = {"rates": "rate expectations", "inflation": "inflation", "labour": "jobs", "growth": "growth",
                "risk": "risk mood", "surprises": "recent data surprises"}


def legs(symbol: str) -> tuple[str, str]:
    return symbol[:3], symbol[3:]


def pick_watchlist(directions: dict[str, float | None], size: int = WATCHLIST_SIZE, per_currency: int = PER_CURRENCY) -> list[str]:
    """
    The pairs to watch: Bullish or Bearish (|direction| ≥ 2), biggest first, at most `per_currency`
    per currency so five yen pairs don't count as five trades. The daily trend is not a filter:
    the backtest found it cost 2–3 points (§6.2).
    """
    picked: list[str] = []
    used: dict[str, int] = {}
    for sym, d in sorted(((s, d) for s, d in directions.items() if d is not None and abs(d) >= WATCH_MIN), key=lambda t: (-abs(t[1]), t[0])):
        if any(used.get(c, 0) >= per_currency for c in legs(sym)):
            continue
        picked.append(sym)
        for c in legs(sym):
            used[c] = used.get(c, 0) + 1
        if len(picked) == size:
            break
    return picked


def what_changed(symbol: str, now: dict[str, dict], before: dict[str, dict]) -> str | None:
    """
    One line on why a pair's direction moved: the factor whose share of the two strengths moved it
    most, e.g. "JPY rate expectations rose". `now` and `before` map currency → its factor shares.
    """
    base, quote = legs(symbol)
    sides = [("USD", -1)] if base == "XAU" else [(base, 1), (quote, -1)]
    best = None
    for code, sign in sides:
        a, b = now.get(code) or {}, before.get(code) or {}
        for f in set(a) | set(b):
            delta = (a.get(f, 0.0) - b.get(f, 0.0)) / 2
            if best is None or abs(delta * sign) > abs(best[2]):
                best = (code, f, delta * sign, delta)
    if best is None or abs(best[2]) < 0.05:
        return None
    code, f, _, own = best
    return f"{code} {FACTOR_WORDS.get(f, f)} {'rose' if own > 0 else 'fell'}"
