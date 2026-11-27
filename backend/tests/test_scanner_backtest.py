"""The trader's-horizon backtest (docs/scanner/watchlist.md §6): pure parts, no database or network."""

from datetime import date, timedelta

from apps.scanner import backtest, scoring

D0 = date(2026, 1, 5)


def days(n: int) -> list[date]:
    return [D0 + timedelta(days=i) for i in range(n)]


def test_daily_trend_filter():
    up = [100 + i for i in range(60)]
    assert scoring.daily_trend(up) == 1
    assert scoring.daily_trend([200 - i for i in range(60)]) == -1
    assert scoring.daily_trend(up[:-1] + [80]) == 0  # a drop below the 20- and 50-day averages: no clear trend
    assert scoring.daily_trend(up[:59]) is None  # 50 closes + a 10-day slope needs 60


def test_forward_move_is_in_average_daily_moves():
    # 15 closes rising by 1 a day, then +2 and −6: the average daily move over the 14 closes up to day 14 is 1.
    values = [100 + i for i in range(15)] + [116, 110]
    prices = backtest.Prices({"EURUSD": list(zip(days(len(values)), values, strict=True))})
    assert prices.move("EURUSD", D0 + timedelta(days=14), 1) == 2.0
    assert prices.move("EURUSD", D0 + timedelta(days=14), 2) == -4.0
    assert prices.move("EURUSD", D0 + timedelta(days=13), 1) is None  # not 14 moves of history yet
    assert prices.move("EURUSD", D0 + timedelta(days=15), 2) is None  # no close 2 days later


def test_evaluate_counts_hits_and_skips_flat_moves():
    values = [100 + i for i in range(15)] + [116, 116, 120]
    prices = backtest.Prices({"EURUSD": list(zip(days(len(values)), values, strict=True)),
                              "GBPUSD": list(zip(days(len(values)), values, strict=True))})
    day = D0 + timedelta(days=14)
    r = backtest.evaluate({day: {"EURUSD": 1, "GBPUSD": -1}}, prices, 1)
    assert (r["signals"], r["hit_rate"], r["avg_move"]) == (2, 0.5, 0.0)  # one right (+2), one wrong (−2)
    flat = backtest.evaluate({day + timedelta(days=1): {"EURUSD": 1}}, prices, 1)
    assert flat["signals"] == 0  # 116 → 116 is neither a hit nor a miss
    assert r["ci95"] is None  # too few independent days for an interval


def row(final, trend, board=0):
    return {"regime": final, "final": final, "board": board, "daily_trend": trend}


def test_strategies_and_the_watchlist_limits():
    rows = {
        "USDJPY": row(-8, -1), "EURJPY": row(-7, -1), "GBPJPY": row(-6, -1),  # three yen pairs, all agreeing
        "CHFJPY": row(-2.29, 1, board=4),  # the 27 Nov case: fundamentals bearish, trend up → conflict, skip
        "EURUSD": row(1.5, 1), "AUDNZD": row(3, 0),
    }
    assert backtest.markets(rows) == {"USDJPY": -1, "EURJPY": -1, "GBPJPY": -1, "CHFJPY": -1, "AUDNZD": 1}
    assert backtest.scoreboard_board(rows) == {"CHFJPY": 1}
    assert "CHFJPY" not in backtest.markets_with_trend(rows) and "AUDNZD" not in backtest.markets_with_trend(rows)
    assert backtest.trend_only(rows) == {"USDJPY": -1, "EURJPY": -1, "GBPJPY": -1, "CHFJPY": 1, "EURUSD": 1}
    # At most two pairs per currency: the third yen pair is left out.
    assert backtest.watchlist(rows) == {"USDJPY": -1, "EURJPY": -1}
    assert backtest.legs("XAUUSD") == ("XAU", "USD")


def test_saved_results_feed_the_evidence_tab(tmp_path):
    rows_by_day = {D0 + timedelta(days=i): {"EURUSD": {"final": 3, "board": 0, "direction": 3, "daily_trend": 1, "regime": 3}} for i in range(20)}
    values = [100 + i for i in range(40)]
    prices = backtest.Prices({"EURUSD": list(zip(days(len(values)), values, strict=True))})
    result = backtest.report(rows_by_day, prices, held_out_from=D0 + timedelta(days=10), tune=(D0, D0 + timedelta(days=9)))
    path = tmp_path / "backtest.json"
    backtest.save(result, path)
    ev = backtest.evidence(path)
    assert list(ev["strategies"]) == list(backtest.EVIDENCE_STRATEGIES)  # the variants the tab doesn't show are dropped
    assert ev["periods"]["held_out"]["results"]["direction"]["3"]["hit_rate"] == 1.0  # a rising price, a bullish direction
    assert ev["run_on"] and backtest.evidence(tmp_path / "missing.json") is None
    assert backtest.evidence()["periods"]["held_out"]["results"]["direction"]["3"]["signals"] > 1000  # the shipped results are there
