"""Currency strength, the watchlist's direction (docs/scanner/watchlist.md §3; strength.py). Pure functions, no database."""

from datetime import UTC, date, datetime, timedelta

from apps.scanner import strength
from apps.scanner.scoring import Obs

AS_OF = date(2026, 11, 27)


def daily(start: float, step: float, days: int = 60, last: date = AS_OF) -> list[Obs]:
    """A daily series ending on `last`, moving `step` a day."""
    return [Obs(last - timedelta(days=days - 1 - i), start + step * i, "D") for i in range(days)]


def test_rate_expectations_level_and_change_against_the_others():
    yields = {
        "USD": daily(4.0, 0.0),  # level 4.0, flat
        "EUR": daily(2.0, 0.0),
        "JPY": daily(1.0, 0.0),
        "GBP": daily(3.0 - 59 * 0.01, 0.01),  # ends at 3.0, rising 0.28 over 4 weeks
    }
    r = strength.rate_expectations(yields, AS_OF)
    # Average level 2.5: USD is 1.5 above → level score 1.5 (a third of the rate score).
    assert r["USD"]["gap"] == 1.5
    # GBP: level +0.5, and it rose 0.28 (4 weeks) / 0.56 (8 weeks) while the average rose 0.07 / 0.14.
    assert r["GBP"]["rel_changes"] == {"28": 0.21, "56": 0.42}
    gbp = 0.5 / 3 + 2 * ((0.21 / 0.30 * 2) + 2.0) / 2 / 3  # the 8-week change is capped at +2
    assert abs(r["GBP"]["score"] - round(gbp, 3)) < 1e-3
    assert r["JPY"]["score"] < 0 < r["USD"]["score"]


def test_rate_expectations_drop_stale_readings_and_need_four_currencies():
    old = daily(3.0, 0.0, last=AS_OF - timedelta(days=20))
    yields = {"USD": daily(4.0, 0), "EUR": daily(2.0, 0), "JPY": daily(1.0, 0), "GBP": daily(3.0, 0), "CAD": old}
    assert "CAD" not in strength.rate_expectations(yields, AS_OF)  # 20 days old: too stale for a daily series
    assert strength.rate_expectations({**yields, "CHF": old}, AS_OF)["CHF"]  # Swiss yields arrive monthly: still counts
    assert strength.rate_expectations({"USD": daily(4.0, 0), "EUR": daily(2.0, 0), "JPY": daily(1.0, 0)}, AS_OF) == {}


def test_risk_mood():
    up, down = [100 + i for i in range(60)], [200 - i for i in range(60)]
    calm, fearful = [30 - 0.2 * i for i in range(60)], [10 + 0.2 * i for i in range(60)]
    assert strength.risk_state(up, calm) == 1
    assert strength.risk_state(down, fearful) == -1
    assert strength.risk_state(up, fearful) == 0
    assert strength.risk_score("JPY", -1) == 2.0  # risk-off supports the yen
    assert strength.risk_score("AUD", -1) == -2.0
    assert strength.risk_score("EUR", -1) is None  # not a risk-mood currency: the factor is left out


def test_surprises_fade_over_two_weeks():
    end = datetime(2026, 11, 27, 23, 59, tzinfo=UTC)
    releases = {
        "cpi": [{"at": end - timedelta(days=7), "actual": 3.1, "forecast": 3.0, "forecast_text": "3.0%", "previous": 2.9}],
        "rates": [{"at": end - timedelta(days=1), "actual": 4.0, "forecast": 4.25}],  # a surprise cut
        "jolts": [{"at": end - timedelta(days=1), "actual": 9.0, "forecast": 8.0}],  # not a major release
    }
    s = strength.surprises(releases, end)
    # CPI beat, half faded (+0.5); the rate cut missed, barely faded (−1 × 13/14).
    assert s["score"] == round(0.5 - 13 / 14, 3)
    assert [r["indicator"] for r in s["releases"]] == ["cpi", "rates"]
    assert strength.surprises({"cpi": [{"at": end - timedelta(days=20), "actual": 3.1, "forecast": 3.0}]}, end) is None


def test_strength_direction_and_gold():
    s, parts = strength.strength({"rates": 2, "inflation": 2, "labour": 2, "growth": 2, "risk": None, "surprises": None})
    assert s == 10.0 and set(parts) == {"rates", "inflation", "labour", "growth"}
    assert strength.strength({"rates": None, "inflation": 2, "labour": 2, "growth": 2})[0] is None  # no rate reading
    assert strength.strength({"rates": 1, "inflation": 2})[0] is None  # too few factors
    assert strength.direction(6.0, -2.0) == 4.0
    assert strength.gold_direction(4.0) == -2.0  # a strong dollar weighs on gold
    assert strength.growth_score(2, None) == 2 and strength.growth_score(None, None) is None
