"""
The backtest on the trader's horizon (docs/scanner/watchlist.md §6). The trader takes 4h
break-and-retest entries in the scanner's direction and holds from hours to 2+ days, so the
question is: did the bias point the right way over the next 1, 2, 3 and 5 trading days, and
does the daily-trend filter help? The 4h entries can't be replayed (only daily closes are
stored), so this measures the part the scanner owns: the direction.

Every trading day is scored in memory with services.compute (replay=True: only data released
by that day), so nothing is written to the database. FX pairs and gold only for now. Today's
model (Markets, Scoreboard) is compared with the new one (strength.py) and the trend alone.

Measures, per strategy, period and horizon:
- hit rate: the share of signals where price closed in the signalled direction h days later
  (no change counts as neither);
- move: the average move in the signalled direction, in units of the pair's average daily move
  over the previous 14 days (close to close; no highs and lows are stored, so not a true ATR);
- a 95% interval for the hit rate from day-level averages on days h apart, so overlapping holds
  and the 28 pairs moving together don't make it look surer than it is.
"""

import json
import logging
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from django.utils import timezone

from . import scoring, services, strength
from .reference import GOLD_PAIRS, PAIRS

log = logging.getLogger(__name__)

HORIZONS = (1, 2, 3, 5)
MOVE_DAYS = 14
TUNE = (date(2023, 8, 1), date(2025, 6, 30))  # the daily filter needs 60 closes; prices start 18 May 2023
HELD_OUT_FROM = date(2025, 7, 1)
SYMBOLS = PAIRS + GOLD_PAIRS
WATCHLIST_SIZE, PER_CURRENCY = strength.WATCHLIST_SIZE, strength.PER_CURRENCY
CALENDAR = "EURUSD"  # a day is a trading day when this pair has a close


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


legs = strength.legs


# --- Strategies: a day's rows → {symbol: +1 | −1} ------------------------------------------------


def biased(rows: dict[str, dict], key: str = "final") -> dict[str, int]:
    """A score's Bullish or stronger (≥ +2) / Bearish or weaker (≤ −2) labels as a direction."""
    return {s: _sign(r[key]) for s, r in rows.items() if r.get(key) is not None and abs(r[key]) >= 2}


def markets(rows: dict[str, dict]) -> dict[str, int]:
    """Today's Markets tab: the final bias."""
    return biased(rows, "final")


def scoreboard_board(rows: dict[str, dict]) -> dict[str, int]:
    """Today's Scoreboard tab: its own labels (≥ +4 / ≤ −4)."""
    return {s: _sign(r["board"]) for s, r in rows.items() if r["board"] is not None and abs(r["board"]) >= 4}


def trend_only(rows: dict[str, dict]) -> dict[str, int]:
    """The baseline: the daily trend filter alone, no fundamentals."""
    return {s: r["daily_trend"] for s, r in rows.items() if r["daily_trend"]}


def with_trend(rows: dict[str, dict], key: str = "final") -> dict[str, int]:
    """A bias kept only where the daily trend agrees ("Conflict, skip" otherwise)."""
    return {s: d for s, d in biased(rows, key).items() if rows[s]["daily_trend"] == d}


def markets_with_trend(rows: dict[str, dict]) -> dict[str, int]:
    return with_trend(rows, "final")


def watchlist(rows: dict[str, dict], size: int = WATCHLIST_SIZE, per_currency: int = PER_CURRENCY, key: str = "final",
              trend_filter: bool = True) -> dict[str, int]:
    """The pairs a trader would see (strength.pick_watchlist), optionally only where the trend agrees."""
    candidates = with_trend(rows, key) if trend_filter else biased(rows, key)
    return {s: candidates[s] for s in strength.pick_watchlist({s: rows[s][key] for s in candidates}, size, per_currency)}


STRATEGIES = {
    "markets": ("Markets tab today (final bias ±2)", markets),
    "scoreboard": ("Scoreboard tab today (±4)", scoreboard_board),
    "trend_only": ("Daily trend alone (baseline)", trend_only),
    "markets_with_trend": ("Markets + daily-trend filter", markets_with_trend),
    "watchlist": ("Watchlist picks (top 6, max 2 per currency)", watchlist),
    # The new model (docs/scanner/watchlist.md §3; strength.py)
    "direction": ("New model: direction ±2", lambda rows: biased(rows, "direction")),
    "direction_with_risk": ("New model with risk mood (10%)", lambda rows: biased(rows, "direction_with_risk")),
    "rates_only": ("Rate expectations alone", lambda rows: biased(rows, "rates_only")),
    "direction_with_trend": ("New model + daily-trend filter", lambda rows: with_trend(rows, "direction")),
    "new_watchlist": ("New watchlist, trend filter", lambda rows: watchlist(rows, key="direction")),
    "new_watchlist_open": ("New watchlist, no trend filter", lambda rows: watchlist(rows, key="direction", trend_filter=False)),
}


# --- Prices and forward moves --------------------------------------------------------------------


class Prices:
    """Each symbol's daily closes, indexed by date, for forward moves and the average daily move."""

    def __init__(self, closes: dict[str, list[tuple[date, float]]]):
        self.dates = {s: [d for d, _ in c] for s, c in closes.items()}
        self.values = {s: [v for _, v in c] for s, c in closes.items()}
        self.index = {s: {d: i for i, d in enumerate(ds)} for s, ds in self.dates.items()}

    def move(self, symbol: str, day: date, h: int) -> float | None:
        """The close-to-close change h closes after `day`, over the average daily move of the 14 closes up to it."""
        i = self.index.get(symbol, {}).get(day)
        v = self.values.get(symbol)
        if i is None or i < MOVE_DAYS or i + h >= len(v):
            return None
        unit = sum(abs(v[k] - v[k - 1]) for k in range(i - MOVE_DAYS + 1, i + 1)) / MOVE_DAYS
        return (v[i + h] - v[i]) / unit if unit else None


# --- Evaluation ----------------------------------------------------------------------------------


def evaluate(signals: dict[date, dict[str, int]], prices: Prices, h: int) -> dict:
    """Hit rate, average move and a day-level 95% interval for one strategy at one horizon."""
    n = hits = 0
    total = 0.0
    day_rates: list[tuple[date, float]] = []
    for day in sorted(signals):
        day_n = day_hits = 0
        for s, d in signals[day].items():
            m = prices.move(s, day, h)
            if m is None or m == 0:
                continue
            day_n += 1
            day_hits += m * d > 0
            total += m * d
        if day_n:
            n, hits = n + day_n, hits + day_hits
            day_rates.append((day, day_hits / day_n))
    spaced = day_rates[::h]  # days h apart, so holds don't overlap
    ci = None
    if len(spaced) >= 10:
        mean = sum(r for _, r in spaced) / len(spaced)
        sd = math.sqrt(sum((r - mean) ** 2 for _, r in spaced) / (len(spaced) - 1))
        half = 1.96 * sd / math.sqrt(len(spaced))
        ci = [round(mean - half, 3), round(mean + half, 3)]
    return {"signals": n, "days": len(day_rates), "hit_rate": round(hits / n, 3) if n else None,
            "avg_move": round(total / n, 3) if n else None, "ci95": ci, "independent_days": len(spaced)}


def by_currency(signals: dict[date, dict[str, int]], prices: Prices, h: int) -> dict[str, dict]:
    """Hit rate of the signals each currency was part of, so one currency's run can't flatter the whole board."""
    stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for day, sigs in signals.items():
        for s, d in sigs.items():
            m = prices.move(s, day, h)
            if m is None or m == 0:
                continue
            for c in legs(s):
                stats[c][0] += 1
                stats[c][1] += m * d > 0
    return {c: {"signals": n, "hit_rate": round(k / n, 3)} for c, (n, k) in sorted(stats.items())}


def report(rows_by_day: dict[date, dict[str, dict]], prices: Prices, held_out_from: date = HELD_OUT_FROM, tune: tuple = TUNE) -> dict:
    periods = {
        "tune": [d for d in rows_by_day if tune[0] <= d <= tune[1]],
        "held_out": [d for d in rows_by_day if d >= held_out_from],
    }
    out = {"periods": {}, "strategies": {k: label for k, (label, _) in STRATEGIES.items()}, "horizons": list(HORIZONS),
           "move_unit": f"average daily close-to-close move over the previous {MOVE_DAYS} closes"}
    for name, days in periods.items():
        if not days:
            continue
        block = {"from": min(days).isoformat(), "to": max(days).isoformat(), "days": len(days), "results": {}, "by_currency": {}}
        for key, (_, fn) in STRATEGIES.items():
            signals = {d: fn(rows_by_day[d]) for d in days}
            block["results"][key] = {str(h): evaluate(signals, prices, h) for h in HORIZONS}
            if key in ("markets_with_trend", "watchlist", "direction", "new_watchlist_open"):
                block["by_currency"][key] = by_currency(signals, prices, 3)
        out["periods"][name] = block
    return out


# --- Running it ----------------------------------------------------------------------------------


def collect(start: date, end: date, data: services.Data | None = None, progress=None) -> tuple[dict[date, dict[str, dict]], Prices]:
    """Score every trading day from `start` to `end` in memory, as the scanner would have on that day."""
    data = data or services.Data()
    _, cfg = services.config()
    closes = {s: [(o.period, o.value) for o in sorted(data.series.get(("trend", s), []), key=lambda o: o.period)] for s in SYMBOLS}
    prices = Prices(closes)
    trading = set(prices.dates.get(CALENDAR, []))
    rows_by_day: dict[date, dict[str, dict]] = {}
    day = start
    while day <= end:
        if day in trading:
            result = services.compute(day, data, cfg, replay=True)
            st = result["strength"]
            risk = {c: strength.strength(v["factors"], {**strength.WEIGHTS, "risk": strength.RISK_WEIGHT_TESTED})[0] for c, v in st.items()}
            rates = {c: 5 * v["factors"]["rates"] if v["factors"]["rates"] is not None else None for c, v in st.items()}
            rows = {}
            for s in SYMBOLS:
                p = result["pairs"].get(s)
                if p is None:
                    continue
                i = prices.index.get(s, {}).get(day)
                values = prices.values[s][: i + 1] if i is not None else []
                b, q = legs(s)
                if b == "XAU":
                    alt = {"direction_with_risk": strength.gold_direction(risk["USD"]), "rates_only": strength.gold_direction(rates["USD"])}
                else:
                    alt = {"direction_with_risk": strength.direction(risk[b], risk[q]), "rates_only": strength.direction(rates[b], rates[q])}
                rows[s] = {"regime": p["score"], "final": p["final"], "board": p["board_score"], "direction": p["direction"], **alt,
                           "daily_trend": scoring.daily_trend(values) if values else None}
            rows_by_day[day] = rows
            if progress and len(rows_by_day) % 50 == 0:
                progress(f"scored {len(rows_by_day)} days, up to {day.isoformat()}")
        day += timedelta(days=1)
    return rows_by_day, prices


def run(start: date = TUNE[0], end: date | None = None, progress=None) -> dict:
    rows_by_day, prices = collect(start, end or timezone.localdate(), progress=progress)
    return report(rows_by_day, prices)


# The latest results ship with the app (`manage.py scanner backtest --save`), since a run takes about
# ten minutes; the Evidence tab shows them.
REPORT_PATH = Path(__file__).parent / "data" / "backtest.json"
EVIDENCE_STRATEGIES = {  # what the Evidence tab shows, in order, and what to call each one there
    "direction": "Current model: direction Bullish or Bearish",
    "new_watchlist_open": "Current model: watchlist picks",
    "markets": "Model before 27 Nov 2026 (Markets tab)",
    "scoreboard": "Scoreboard (retired)",
    "trend_only": "Daily trend alone, no fundamentals",
}


def save(result: dict, path: Path = REPORT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**result, "run_on": timezone.localdate().isoformat()}, indent=1), encoding="utf-8")


def evidence(path: Path = REPORT_PATH) -> dict | None:
    """The saved results, trimmed to what the Evidence tab shows; None before the first save."""
    if not path.exists():
        return None
    r = json.loads(path.read_text(encoding="utf-8"))
    keep = [k for k in EVIDENCE_STRATEGIES if k in r["strategies"]]
    periods = {name: {**{k: v for k, v in block.items() if k not in ("results", "by_currency")},
                      "results": {k: block["results"][k] for k in keep},
                      "by_currency": block["by_currency"].get("direction", {})}
               for name, block in r["periods"].items()}
    return {"run_on": r.get("run_on"), "horizons": r["horizons"], "move_unit": r["move_unit"],
            "strategies": {k: EVIDENCE_STRATEGIES[k] for k in keep}, "periods": periods}


def format_report(result: dict) -> str:
    """A plain-text table per period: hit rate at each horizon, the 3-day interval and move, and signal counts."""
    hs = [str(h) for h in result["horizons"]]
    lines = [(f"Hit rate = share of signals right after h trading days (coin flip 50%). Move = average move in the signalled "
              f"direction, in units of the {result['move_unit']}.")]
    for name, block in result["periods"].items():
        lines += ["", f"== {name.replace('_', ' ')}: {block['from']} to {block['to']} ({block['days']} trading days)",
                  f"{'strategy':46}" + "".join(f"{h + 'd':>8}" for h in hs) + f"{'3d 95% CI':>14}{'3d move':>9}{'3d n':>8}"]
        for key, label in result["strategies"].items():
            r = block["results"][key]
            ci = r["3"]["ci95"]
            interval = "{:.0%}-{:.0%}".format(*ci) if ci else "-"
            lines.append(f"{label:46}" + "".join(f"{_pct(r[h]['hit_rate']):>8}" for h in hs)
                         + f"{interval:>14}{_num(r['3']['avg_move']):>9}{r['3']['signals']:>8}")
        for key, cur in block["by_currency"].items():
            lines.append(f"  3d by currency, {result['strategies'][key]}: "
                         + ", ".join(f"{c} {_pct(v['hit_rate'])} ({v['signals']})" for c, v in cur.items()))
    return "\n".join(lines)


def _pct(x: float | None) -> str:
    return f"{x:.1%}" if x is not None else "-"


def _num(x: float | None) -> str:
    return f"{x:+.3f}" if x is not None else "-"
