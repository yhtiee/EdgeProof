"""
Scanner API (spec "API endpoints", read-only). Signed-in users only, no gate
(founder decision). Responses are cached until the next scoring run.
"""

import json
import threading
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai import providers as ai_providers
from apps.ai import tutor
from apps.ai.views import EventStreamRenderer, ai_settings
from apps.core.models import Job
from apps.core.views import verify_sweep_signature

from . import backtest, evidence, explain, ingest, services
from .evidence import SOURCE_LABEL
from .health import health
from .models import (
    CalendarEvent,
    CurrencyScore,
    DataSource,
    Explanation,
    FactorScore,
    Pair,
    PairScore,
    RawObservation,
    ScoringRun,
)
from .reference import (
    CALENDAR_LINK,
    CURRENCIES,
    DISCLAIMER,
    EQUITY_FACTORS,
    EQUITY_SIGN,
    FACTOR_LESSON,
    FACTOR_TEXT,
    FACTORS_CURRENCY,
    FACTORS_PAIR,
    LABEL_TEXT,
    MARKETS,
    ORDER,
    instrument,
    is_equity,
)
from .scoring import label_for
from .sources.providers import JOBS


def latest_run() -> ScoringRun:
    run = ScoringRun.objects.filter(is_replay=False, finished_at__isnull=False).order_by("-as_of", "-finished_at").first()
    if not run:
        raise NotFound("The scanner hasn't run yet.")
    return run


# Bump when a response's shape or wording changes, so cached copies built by older code are ignored.
CACHE_VERSION = 6


def cached(request, run: ScoringRun, build):
    key = f"scanner:v{CACHE_VERSION}:{run.id}:{request.get_full_path()}"
    data = cache.get(key)
    if data is None:
        data = build()
        cache.set(key, data, 60 * 60 * 6)
    return Response(data)


def run_meta(run: ScoringRun) -> dict:
    return {
        "as_of": run.as_of.isoformat(),
        "updated_at": run.finished_at.isoformat() if run.finished_at else None,
        "is_weekly_snapshot": run.is_weekly_snapshot,
        "stale": (run.notes or {}).get("stale", []),
        "disclaimer": DISCLAIMER,
    }


def _label(label: str) -> dict:
    return {"label": label, "label_text": LABEL_TEXT.get(label, label)}


def _identity(pair: Pair) -> dict:
    """What every row says about its instrument: symbol, name, market, currencies (FX and gold) or home economy, and any ETF proxy."""
    info = instrument(pair.symbol)
    return {"symbol": pair.symbol, "name": info["name"], "market": info["market"], "home": info["home"], "proxy": info["proxy"],
            "base": pair.base.code if pair.base_id else None, "quote": pair.quote.code if pair.quote_id else None}


def _stale_for(ident: dict, stale: list[str]) -> list[str]:
    """Stale factors behind one row: its own, its currencies' (FX and gold) or its home economy's (indices, stocks, coins)."""
    out = set()
    for entry in stale:
        subject, factor = entry.split(":")
        if subject == ident["symbol"] or subject in (ident["base"], ident["quote"]) or (subject == ident["home"] and factor in EQUITY_FACTORS):
            out.add(factor)
    return sorted(out)


# --- The watchlist (docs/scanner/watchlist.md §4) ----------------------------------------------

EVENT_HOURS = 48  # a hold of up to two days
CROWDED_HIGH, CROWDED_LOW = 90, 10  # COT: net position percentile against the last 52 weeks
TREND_TEXT = {1: "Trend agrees", 0: "Trend unclear", -1: "Price against the bias: wait for the break and retest"}


def _legs(row: dict) -> list[str]:
    """The currencies a row trades: both sides of a pair; the dollar for gold (it has no economy of its own)."""
    if row["market"] == "metal":
        return ["USD"]
    return [c for c in (row["base"], row["quote"]) if c] if row["market"] == "forex" else []


def _watch_fields(p: PairScore) -> dict:
    """The watchlist reading of one row; empty for indices, stocks and coins (their scoring hasn't moved over yet)."""
    if not p.direction_label:
        return {"direction": None, "direction_label": None}
    trend = p.daily_trend
    if trend is not None and p.direction:  # the trend's sign relative to the bias
        trend = trend * (1 if p.direction > 0 else -1)
    leaning = p.direction_label not in ("neutral", "insufficient")
    return {
        "direction": p.direction, "direction_label": p.direction_label, "direction_label_text": LABEL_TEXT.get(p.direction_label, ""),
        "direction_since": p.direction_since.isoformat() if p.direction_since else None,
        "direction_change": (p.detail or {}).get("direction_change"), "watch_rank": p.watch_rank,
        "trend": trend if leaning else None, "trend_text": TREND_TEXT.get(trend) if leaning and trend is not None else None,
    }


def _crowded(run: ScoringRun) -> dict[str, str]:
    """Currencies whose speculator positioning is at a 52-week extreme: a warning, not part of the score."""
    out = {}
    for code, detail in FactorScore.objects.filter(run=run, factor="cot", currency__code__in=ORDER).values_list("currency__code", "detail"):
        pct = (detail or {}).get("percentile")
        if pct is None:
            continue
        side = "highest" if pct >= CROWDED_HIGH else "lowest" if pct <= CROWDED_LOW else None
        if side:
            out[code] = (f"Speculators' {code} position is near its {side} in a year ({pct:.0f}th percentile). "
                         "A crowded trade can unwind fast.")
    return out


def _events_ahead(codes: set[str]) -> dict[str, list[dict]]:
    """High-impact releases for these currencies in the next 48 hours (Forex Factory calendar), by currency."""
    now = timezone.now()
    out: dict[str, list[dict]] = {c: [] for c in codes}
    qs = CalendarEvent.objects.filter(currency__code__in=codes, impact="High", at__gte=now, at__lte=now + timedelta(hours=EVENT_HOURS))
    for e in qs.select_related("currency").order_by("at"):
        out[e.currency.code].append({"currency": e.currency.code, "title": e.title, "at": e.at.isoformat(),
                                     "forecast": e.forecast, "previous": e.previous})
    return out


def _rank_score(row: dict) -> float | None:
    """FX and gold rank by the watchlist's direction; indices, stocks and coins still by their final bias."""
    return row["direction"] if row.get("direction_label") else row["final_score"]


class PairsView(APIView):
    """GET /scanner/pairs?market=&label=&currency=&strong=1: every instrument from the latest run, ranked."""

    def get(self, request):
        run = latest_run()

        def build():
            rows = PairScore.objects.filter(run=run).select_related("pair__base", "pair__quote")
            stale = (run.notes or {}).get("stale", [])
            crowded = _crowded(run)
            out = []
            for p in rows:
                ident = _identity(p.pair)
                out.append({
                    **ident, "score": p.score, **_label(p.label),
                    "rank": p.rank, "change_wow": p.change_wow, "agreement": (p.detail or {}).get("agreement"),
                    "stale_factors": _stale_for(ident, stale),
                    # Final bias: regime (`score`) blended with momentum (docs/scanner/scoreboard.md).
                    # A run from before the scoreboard has no final bias: fall back to the regime score.
                    "final_score": p.final_score if p.final_label else p.score,
                    "final_label": p.final_label or p.label, "final_rank": p.final_rank if p.final_label else None,
                    "momentum": p.momentum, "mixed": p.mixed, "board_score": p.board_score,
                    **_watch_fields(p),
                })
                out[-1]["crowded"] = [crowded[c] for c in _legs(out[-1]) if c in crowded]
            out.sort(key=lambda r: (_rank_score(r) is None, -(_rank_score(r) or 0), r["symbol"]))
            return {**run_meta(run), "pairs": out, "markets": MARKETS}

        response = cached(request, run, build)
        # Releases ahead change by the hour, so they're added after the cache.
        events = _events_ahead({c for p in response.data["pairs"] for c in _legs(p)})
        all_pairs = [{**p, "events": sorted((e for c in _legs(p) for e in events.get(c, [])), key=lambda e: e["at"])}
                     for p in response.data["pairs"]]
        watchlist = sorted((p for p in all_pairs if p.get("watch_rank")), key=lambda p: p["watch_rank"])
        label, currency, strong = request.query_params.get("label"), request.query_params.get("currency", "").upper(), request.query_params.get("strong")
        market = request.query_params.get("market")
        pairs = all_pairs
        if market:
            pairs = [p for p in pairs if p["market"] == market]
        if label:
            pairs = [p for p in pairs if p["label"] == label]
        if currency:
            pairs = [p for p in pairs if currency in (p["base"], p["quote"])]
        if strong in ("1", "true"):
            pairs = [p for p in pairs if p["label"] in ("very_bullish", "very_bearish")]
        return Response({**response.data, "pairs": pairs, "watchlist": watchlist, "event_hours": EVENT_HOURS})


def _currency_block(run: ScoringRun, code: str, sources: dict) -> dict:
    cs = CurrencyScore.objects.select_related("currency").get(run=run, currency__code=code)
    factors = FactorScore.objects.filter(run=run, currency__code=code).exclude(factor__startswith="m_")  # scoreboard cells are served separately
    st = cs.strength_detail or {}
    return {
        "code": code, "name": cs.currency.name, "central_bank": cs.currency.central_bank, "score": cs.score, **_label(cs.label),
        "factors_used": cs.factors_used,
        # Currency strength (strength.py): the same scores the Markets tab and the watchlist rank by.
        "strength": cs.strength, "strength_label": label_for(cs.strength) if cs.strength_detail is not None else None,
        "strength_factors": st.get("factors"), "strength_parts": st.get("parts"), "rate_inputs": st.get("rates"),
        "surprises": st.get("surprises"), "risk_state": st.get("risk_state"),
        "factors": {f.factor: {"score": f.score, "raw": f.raw_value, "stale": f.is_stale, "detail": f.detail,
                               "source": SOURCE_LABEL.get(sources.get((f.factor, code), ""), "")} for f in factors},
    }


def _sources() -> dict:
    out = {}
    for factor, ccy, pair, name in RawObservation.objects.values_list("factor", "currency__code", "pair__symbol", "source__name").distinct():
        out[(factor, ccy or pair)] = name
    return out


class CurrenciesView(APIView):
    """GET /scanner/currencies: the currency strength board."""

    def get(self, request):
        run = latest_run()

        def build():
            sources = _sources()
            codes = list(CurrencyScore.objects.filter(run=run, currency__code__in=ORDER).values_list("currency__code", flat=True))  # gold isn't a currency
            blocks = [_currency_block(run, c, sources) for c in codes]
            key = "strength" if any(b["strength_label"] for b in blocks) else "score"  # runs from before the watchlist have no strength
            blocks.sort(key=lambda b: (b[key] is None, -(b[key] or 0)))
            return {**run_meta(run), "currencies": blocks, "factor_text": _factor_text(), "strength_text": STRENGTH_TEXT}

        return cached(request, run, build)


STRENGTH_TEXT = {
    "rates": {"name": "Rate expectations", "weight": 0.40, "about": (
        "The 2-year government bond yield: its level against the other currencies, and how it moved over 4 and 8 weeks against "
        "theirs. It shows where markets think the central bank is heading.")},
    "inflation": {"name": "Inflation", "weight": 0.20, "about": "Consumer prices against the central bank's target, and their direction."},
    "labour": {"name": "Jobs", "weight": 0.15, "about": "The change in the unemployment rate over three months."},
    "growth": {"name": "Growth", "weight": 0.15, "about": "GDP growth and business confidence together."},
    "surprises": {"name": "Recent surprises", "weight": 0.15, "about": (
        "Major releases (CPI, jobs, GDP, retail sales, rate decisions) against forecast over the last two weeks, fading to zero.")},
    "risk": {"name": "Risk mood", "weight": 0.0, "about": (
        "Risk-on or risk-off, for the yen, franc and commodity currencies. Shown only: it didn't improve the backtest.")},
}


def _factor_text() -> dict:
    return {f: {"name": FACTOR_TEXT[f][0], "about": FACTOR_TEXT[f][1], "lesson": FACTOR_LESSON[f]} for f in FACTOR_TEXT}


def _signed(v: float) -> str:
    return f"{v:+.1f}".replace("-", "−")


def _summary(sym: str, ps: PairScore, base: dict, quote: dict, trend: dict, retail: dict, contributions: dict) -> str:
    if ps.score is None:
        return f"{sym[:3]}/{sym[3:]} has no score this week: one of its currencies has too little fresh data."
    drivers = sorted(((v, k) for k, v in contributions.items() if v), key=lambda t: -abs(t[0]))[:2]
    names = {f: FACTOR_TEXT[f][0].split(" (")[0].lower() for f in FACTOR_TEXT}
    driver_text = " and ".join(f"{names.get(k, k)} ({_signed(v)})" for v, k in drivers)
    parts = [f"{sym[:3]}/{sym[3:]} is {LABEL_TEXT[ps.label]} at {_signed(ps.score)}."]
    if base["score"] is not None and quote["score"] is not None:
        parts.append(f"The {base['name']} scores {_signed(base['score'])} and the {quote['name']} {_signed(quote['score'])}.")
    if driver_text:
        parts.append(f"The biggest contributions come from {driver_text}.")
    if retail.get("raw") is not None:
        parts.append(f"{retail['raw']:.0f}% of retail traders are long, read contrarian.")
    return " ".join(parts)


def _strength_effects(sym: str, base: dict, quote: dict) -> dict[str, float]:
    """Each strength factor's effect on the pair's direction: (base share − quote share) / 2; gold is the dollar reversed."""
    if sym.startswith("XAU"):
        usd = quote.get("strength_parts") or {}
        return {f: round(-v / 2, 2) for f, v in usd.items()}
    pb, pq = base.get("strength_parts") or {}, quote.get("strength_parts") or {}
    return {f: round((pb.get(f, 0.0) - pq.get(f, 0.0)) / 2, 2) for f in set(pb) | set(pq)}


def _direction_summary(sym: str, ps: PairScore, base: dict, quote: dict, effects: dict[str, float]) -> str | None:
    """The plain-language version of the watchlist reading, for FX pairs and gold."""
    if not ps.direction_label:
        return None
    name = "Gold" if sym.startswith("XAU") else f"{sym[:3]}/{sym[3:]}"
    if ps.direction is None:
        missing = [b["code"] for b in (base, quote) if b.get("strength") is None and b["code"] != "XAU"]
        return f"{name} has no direction today: the {' and '.join(missing)} side has too little fresh data (no rate reading)."
    parts = [f"{name} is {LABEL_TEXT[ps.direction_label]} at {_signed(ps.direction)}."]
    if sym.startswith("XAU"):
        parts.append(f"Gold reads as the dollar reversed: the US dollar's strength is {_signed(quote['strength'])}.")
    else:
        parts.append(f"On currency strength the {base['name']} scores {_signed(base['strength'])} and the {quote['name']} {_signed(quote['strength'])}.")
    top = sorted(((v, f) for f, v in effects.items() if abs(v) >= 0.05), key=lambda t: -abs(t[0]))[:2]
    if top:
        parts.append("The biggest differences: " + " and ".join(f"{STRENGTH_TEXT[f]['name'].lower()} ({_signed(v)})" for v, f in top) + ".")
    if ps.direction_since:
        parts.append(f"It has read {LABEL_TEXT[ps.direction_label]} since {ps.direction_since.strftime('%d %b').lstrip('0')}.")
    return " ".join(parts)


class PairDetailView(APIView):
    """GET /scanner/pairs/{symbol}: the scorecard, factor by factor, with sources and dates."""

    def get(self, request, symbol):
        run = latest_run()
        pair = get_object_or_404(Pair.objects.select_related("base", "quote"), symbol=symbol.upper())

        def build():
            ps = PairScore.objects.get(run=run, pair=pair)
            sources = _sources()
            if is_equity(pair.symbol):
                return _instrument_detail(run, pair, ps, sources)
            base, quote = _currency_block(run, pair.base.code, sources), _currency_block(run, pair.quote.code, sources)
            pf = {f.factor: {"score": f.score, "raw": f.raw_value, "stale": f.is_stale, "detail": f.detail,
                             "source": SOURCE_LABEL.get(sources.get((f.factor, pair.symbol), ""), "")}
                  for f in FactorScore.objects.filter(run=run, pair=pair)}
            detail = ps.detail or {}
            weights_used = detail.get("weights_used") or 1
            _, cfg = services.config(run.config_version)
            contributions = {}

            def used_weight(block):
                return sum(cfg[f].weight for f, v in block["factors"].items() if f in FACTORS_CURRENCY and v["score"] is not None and not v["stale"])

            wb, wq = used_weight(base), used_weight(quote)
            for f in FACTORS_CURRENCY:
                fb, fq = base["factors"].get(f, {}), quote["factors"].get(f, {})
                cb = cfg[f].weight * fb["score"] / (2 * wb) * 10 if wb and fb.get("score") is not None and not fb.get("stale") else 0
                cq = cfg[f].weight * fq["score"] / (2 * wq) * 10 if wq and fq.get("score") is not None and not fq.get("stale") else 0
                contributions[f] = round(0.7 / weights_used * (cb - cq) / 2, 2) if ps.score is not None else None
            for f in ("trend", "retail"):
                contributions[f] = (detail.get("contributions") or {}).get(f)
            effects = _strength_effects(pair.symbol, base, quote)
            return {
                **run_meta(run), **_identity(pair), **_watch_fields(ps), "strength_text": STRENGTH_TEXT, "strength_effects": effects,
                "direction_summary": _direction_summary(pair.symbol, ps, base, quote, effects),
                "score": ps.score, **_label(ps.label), "rank": ps.rank, "rank_of": _ranked(run),
                "change_wow": ps.change_wow,
                "agreement": detail.get("agreement"), "components": detail.get("components"), "base": base, "quote": quote,
                "pair_factors": pf, "contributions": contributions, "factor_text": _factor_text(),
                "summary": _summary(pair.symbol, ps, base, quote, pf.get("trend", {}), pf.get("retail", {}), contributions),
            }

        return cached(request, run, build)


def _ranked(run: ScoringRun) -> int:
    return PairScore.objects.filter(run=run, rank__isnull=False).count()


ECONOMY_NAME = {"USD": "US", "EUR": "euro area", "GBP": "UK", "JPY": "Japanese", "AUD": "Australian", "NZD": "New Zealand",
                "CAD": "Canadian", "CHF": "Swiss"}


def _instrument_summary(name: str, ps: PairScore, home: str, economy: float | None, contributions: dict, retail: dict) -> str:
    if ps.score is None:
        return f"{name} has no score this week: its home economy has too little fresh data."
    names = {f: FACTOR_TEXT[f][0].split(" (")[0].lower() for f in FACTOR_TEXT} | {"cot": "futures positioning"}
    drivers = sorted(((v, k) for k, v in contributions.items() if v), key=lambda t: -abs(t[0]))[:2]
    parts = [f"{name} is {LABEL_TEXT[ps.label]} at {_signed(ps.score)}."]
    if economy is not None:
        parts.append(f"Read the stock-market way, the {ECONOMY_NAME.get(home, home)} economy scores {_signed(economy)}.")
    if drivers:
        parts.append("The biggest contributions come from " + " and ".join(f"{names.get(k, k)} ({_signed(v)})" for v, k in drivers) + ".")
    if retail.get("raw") is not None:
        parts.append(f"{retail['raw']:.0f}% of retail traders are long, read contrarian.")
    return " ".join(parts)


def _instrument_detail(run: ScoringRun, pair: Pair, ps: PairScore, sources: dict) -> dict:
    """The scorecard for an index, stock or coin: its home economy read the stock-market way, then its own positioning, trend and crowd."""
    ident = _identity(pair)
    home = _currency_block(run, ident["home"], sources)
    home["factors"] = {f: v for f, v in home["factors"].items() if f in EQUITY_SIGN}  # the currency's own COT isn't used
    for f, v in home["factors"].items():  # the score each economy factor gives a stock market (inflation and rates flip)
        v["equity_score"] = None if v["score"] is None else EQUITY_SIGN[f] * v["score"]
    pf = {f.factor: {"score": f.score, "raw": f.raw_value, "stale": f.is_stale, "detail": f.detail,
                     "source": SOURCE_LABEL.get(sources.get((f.factor, pair.symbol), ""), "")}
          for f in FactorScore.objects.filter(run=run, pair=pair)}
    detail = ps.detail or {}
    contributions = {k: (round(v, 2) if v is not None else None) for k, v in (detail.get("contributions") or {}).items()}
    return {
        **run_meta(run), **ident, "score": ps.score, **_label(ps.label), "rank": ps.rank, "rank_of": _ranked(run), "change_wow": ps.change_wow,
        "agreement": detail.get("agreement"), "components": detail.get("components"), "economy": detail.get("economy"),
        "home_block": home, "economy_name": ECONOMY_NAME.get(ident["home"], ident["home"]), "has_cot": bool(instrument(pair.symbol)["cot"]),
        "pair_factors": pf, "contributions": contributions, "factor_text": _factor_text(),
        "summary": _instrument_summary(ident["name"], ps, ident["home"], detail.get("economy"), contributions, pf.get("retail", {})),
    }


class PairHistoryView(APIView):
    """GET /scanner/pairs/{symbol}/history?weeks=52|all: weekly snapshot scores and closes."""

    def get(self, request, symbol):
        pair = get_object_or_404(Pair, symbol=symbol.upper())
        weeks = request.query_params.get("weeks", "52")
        if weeks != "all" and not weeks.isdigit():
            raise ValidationError({"weeks": ["Use a number of weeks or 'all'."]})
        rows = PairScore.objects.filter(pair=pair, run__is_weekly_snapshot=True).order_by("-run__as_of").values(
            "run__as_of", "score", "label", "close", "run__is_replay"
        )
        if weeks != "all":
            rows = rows[: int(weeks)]
        points = [{"as_of": r["run__as_of"].isoformat(), "score": r["score"], "label": r["label"], "close": r["close"], "replay": r["run__is_replay"]} for r in rows]
        return Response({"symbol": pair.symbol, "points": list(reversed(points)), "disclaimer": DISCLAIMER})


class StatusView(APIView):
    """GET /scanner/status: last run and any stale factors or failing sources."""

    def get(self, request):
        return Response(health())


class EvidenceView(APIView):
    """GET /scanner/evidence: the 1/2/3/5-day backtest of the current model, then how each older label did over 1, 4 and 12 weeks."""

    def get(self, request):
        last = ScoringRun.objects.filter(is_weekly_snapshot=True).order_by("-created_at").values_list("id", flat=True).first()
        key = f"scanner:v{CACHE_VERSION}:evidence:{last}"
        data = cache.get(key)
        if data is None:
            # The backtest on the trader's horizon (docs/scanner/watchlist.md §6) first; the weekly-snapshot record of the older model after it.
            data = {**services.evidence(), "backtest": backtest.evidence(), "disclaimer": DISCLAIMER}
            cache.set(key, data, 60 * 60 * 12)
        return Response(data)


# --- Scheduled jobs (deployed: GitHub Actions → this endpoint, HMAC like the sweep) ------------


def _run_job(job_id, name):
    job = Job.objects.get(pk=job_id)
    job.status = Job.Status.RUNNING
    job.save(update_fields=["status", "updated_at"])
    try:
        if name in JOBS:
            result = {"sources": ingest.run_job(name)}
            run = services.run_scoring()
            result["run"] = str(run.id)
        elif name == "run_scoring":
            result = {"run": str(services.run_scoring().id)}
        else:
            result = health()
        job.status, job.result, job.progress = Job.Status.DONE, result, 100
    except Exception as exc:  # noqa: BLE001 (recorded on the job; the sweep retries stuck jobs)
        job.status, job.error = Job.Status.FAILED, str(exc)[:1000]
    job.save()


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([])
def scheduled_job(request, name):
    """POST /internal/scanner/<job>: starts the job in a thread and returns at once (the free host may sleep)."""
    verify_sweep_signature(request)
    if name not in (*JOBS, "run_scoring", "check_health"):
        raise NotFound("Unknown job.")
    from apps.accounts.models import User

    owner = User.objects.filter(is_superuser=True).order_by("created_at").first() or User.objects.order_by("created_at").first()
    if owner is None:
        raise NotFound("No user to own the job record yet.")
    job = Job.objects.create(user=owner, kind="scanner", payload={"job": name})
    threading.Thread(target=_run_job, args=(job.id, name), daemon=True).start()
    return Response({"job": str(job.id), "started": name}, status=202)



# --- Evidence and "Explain it simply" (founder request, docs/scanner §7) ---------------------


def _subject(subject: str) -> str:
    s = subject.upper()
    if s in {c for c, *_ in CURRENCIES} or Pair.objects.filter(symbol=s).exists():
        return s
    raise NotFound("Unknown instrument or currency.")


class FactorEvidenceView(APIView):
    """GET /scanner/factor/{subject}/{factor}: recent prints, official release links and central bank publications."""

    def get(self, request, subject, factor):
        run = latest_run()
        subject = _subject(subject)
        if not evidence.valid_factor(subject, factor):
            raise NotFound("Unknown factor.")
        return cached(request, run, lambda: {**evidence.factor_evidence(run, subject, factor), "disclaimer": DISCLAIMER})


def _explain_blocker(user) -> tuple[int, dict] | None:
    if not ai_providers.enabled():
        return 503, {"code": "ai_off", "message": "AI explanations are switched off on this server."}
    if not ai_settings(user)["ai_enabled"]:
        return 409, {"code": "ai_disabled", "message": "AI features are off in your settings."}
    if tutor.breaker_tripped():
        return 503, {"code": "ai_paused", "message": "AI explanations are paused for the rest of the month while costs are reviewed."}
    return None


class ExplainStatusView(APIView):
    """GET /scanner/explain/status: whether explanations are available and how many new ones are left today."""

    def get(self, request):
        block = _explain_blocker(request.user)
        return Response({"available": block is None, "reason": block[1] if block else None, "remaining": explain.remaining(request.user),
                         "limit": settings.AI.get("scanner_daily_limit", 20)})


class ExplainView(APIView):
    """
    POST /scanner/explain {subject, factor?}: a streamed plain-language explanation
    (server-sent events: meta, text, reset, done | refused | error). Cached answers
    are free; a new one counts toward the daily limit.
    """

    renderer_classes = [JSONRenderer, EventStreamRenderer]

    class Body(serializers.Serializer):
        subject = serializers.RegexField(r"^[A-Za-z0-9]{2,10}$")
        factor = serializers.ChoiceField(choices=[*FACTORS_CURRENCY, *FACTORS_PAIR], required=False, allow_blank=True)

    def post(self, request):
        body = self.Body(data=request.data)
        body.is_valid(raise_exception=True)
        subject = _subject(body.validated_data["subject"])
        factor = body.validated_data.get("factor") or None
        if factor and not evidence.valid_factor(subject, factor):
            raise NotFound("Unknown factor.")
        run = latest_run()
        block = _explain_blocker(request.user)
        if block is None and explain.remaining(request.user) <= 0 and not Explanation.objects.filter(key=explain.cache_key(run, subject, factor)).exists():
            block = 429, {"code": "explain_limit", "message": "You've used today's new explanations. Ones others have already asked for still open, and the count resets at midnight your time."}
        if block:
            code, payload = block
            return Response({**payload, "fields": {}}, status=code, content_type="application/json")
        events = explain.answer_events(request.user, run, subject, factor)

        def sse():
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"

        response = StreamingHttpResponse(sse(), content_type="text/event-stream")
        response["Cache-Control"] = "no-store"
        response["X-Accel-Buffering"] = "no"
        return response


class CalendarView(APIView):
    """GET /scanner/calendar/{subject}: upcoming releases for a currency, both sides of a pair or an instrument's home economy (Forex Factory), next 10 days."""

    def get(self, request, subject):
        subject = _subject(subject)
        codes = evidence.subject_currencies(subject)
        source = DataSource.objects.filter(name="calendar").first()
        return Response({"events": evidence.calendar(codes, back_days=0, ahead_days=10),
                         "fetched_at": source.last_success_at.isoformat() if source and source.last_success_at else None,
                         "link": {"label": CALENDAR_LINK[0], "url": CALENDAR_LINK[1]}})
