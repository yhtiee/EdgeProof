"""The watchlist on the Markets tab (docs/scanner/watchlist.md §4): picks, release warnings, crowded trades, bias since, what changed."""

from collections import Counter
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.scanner import services, strength
from apps.scanner.models import CalendarEvent, Currency, PairScore
from tests.test_scanner_api import TODAY, client, seeded  # noqa: F401 (fixture)

pytestmark = pytest.mark.django_db


def test_watchlist_picks_the_biggest_leans_two_per_currency(seeded):  # noqa: F811 (fixture)
    body = client().get("/api/v1/scanner/pairs").json()
    watch = body["watchlist"]
    assert 0 < len(watch) <= 6 and [p["watch_rank"] for p in watch] == list(range(1, len(watch) + 1))
    assert all(abs(p["direction"]) >= 2 for p in watch)
    assert all(n <= 2 for n in Counter(c for p in watch for c in strength.legs(p["symbol"])).values())
    sizes = [abs(p["direction"]) for p in watch]
    assert sizes == sorted(sizes, reverse=True)
    assert all(p["market"] in ("forex", "metal") for p in watch)  # indices, stocks and coins aren't on the new model yet


def test_rows_carry_releases_in_the_next_48_hours(seeded):  # noqa: F811 (fixture)
    usd = Currency.objects.get(code="USD")
    now = timezone.now()
    CalendarEvent.objects.create(currency=usd, title="Non-Farm Employment Change", at=now + timedelta(hours=5), impact="High", forecast="150K")
    CalendarEvent.objects.create(currency=usd, title="CPI y/y", at=now + timedelta(hours=60), impact="High")  # beyond the hold
    CalendarEvent.objects.create(currency=usd, title="Pending Home Sales m/m", at=now + timedelta(hours=6), impact="Medium")
    pairs = {p["symbol"]: p for p in client().get("/api/v1/scanner/pairs").json()["pairs"]}
    assert [e["title"] for e in pairs["EURUSD"]["events"]] == ["Non-Farm Employment Change"]
    assert [e["title"] for e in pairs["XAUUSD"]["events"]] == ["Non-Farm Employment Change"]  # gold trades on the dollar
    assert pairs["EURGBP"]["events"] == [] and pairs["SPX500"]["events"] == []


def test_crowded_positioning_is_a_warning(seeded):  # noqa: F811 (fixture)
    eurusd = next(p for p in client().get("/api/v1/scanner/pairs").json()["pairs"] if p["symbol"] == "EURUSD")
    # USD speculators rose every week (top of the year) and EUR fell every week (bottom): both sides are crowded.
    assert len(eurusd["crowded"]) == 2 and "USD" in eurusd["crowded"][0] + eurusd["crowded"][1]


def test_bias_since_is_seeded_then_carried_and_a_flip_restarts_it(seeded):  # noqa: F811 (fixture)
    first = PairScore.objects.get(run=seeded, pair__symbol="EURUSD")
    assert first.direction_label == "very_bearish" and first.direction_since is not None and first.direction_since <= TODAY
    # Pretend yesterday's label was Bullish: today's run sees a flip.
    PairScore.objects.filter(run=seeded, pair__symbol="EURUSD").update(direction_label="bullish")
    flipped = PairScore.objects.get(run=services.run_scoring(TODAY, snapshot=False), pair__symbol="EURUSD")
    assert flipped.direction_since == TODAY and flipped.detail["direction_change"]["from"] == "bullish"
    carried = PairScore.objects.get(run=services.run_scoring(TODAY, snapshot=False), pair__symbol="EURUSD")
    assert carried.direction_since == TODAY and carried.detail["direction_change"]["from"] == "bullish"
    cache.clear()
    row = next(p for p in client().get("/api/v1/scanner/pairs").json()["pairs"] if p["symbol"] == "EURUSD")
    assert row["direction_since"] == TODAY.isoformat() and row["trend_text"] == "Trend agrees"


def test_what_changed_names_the_biggest_mover():
    before = {"JPY": {"rates": -1.0, "inflation": 0.5}, "USD": {"rates": 1.0}}
    now = {"JPY": {"rates": 1.5, "inflation": 0.5}, "USD": {"rates": 1.2}}
    assert strength.what_changed("USDJPY", now, before) == "JPY rate expectations rose"
    assert strength.what_changed("XAUUSD", {"USD": {"inflation": -2.0}}, {"USD": {"inflation": 0.0}}) == "USD inflation fell"
    assert strength.what_changed("EURUSD", before, before) is None  # nothing moved


def test_pair_page_leads_with_the_direction(seeded):  # noqa: F811 (fixture)
    c = client()
    body = c.get("/api/v1/scanner/pairs/eurusd").json()
    assert body["direction_label"] == "very_bearish"
    assert body["direction_summary"].startswith("EUR/USD is Very Bearish at −")
    assert body["strength_effects"]["rates"] < 0  # US rate expectations above the euro's
    gold = c.get("/api/v1/scanner/pairs/xauusd").json()
    assert gold["direction_summary"].startswith("Gold is ") and "dollar reversed" in gold["direction_summary"]
