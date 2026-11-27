# Watchlist and one-board scanner: plan

*Status: steps 1–5 built 27 Nov 2026 (not yet committed or deployed). Founder decision, 27 Nov 2026. The Markets and Scoreboard tabs gave opposite answers for the same pair (CHFJPY: Markets bearish −2.29, Scoreboard bullish +4, Currencies ranking JPY above CHF). Decided: drop the Scoreboard tab, rebuild the model around the major macro drivers with rate expectations weighted heaviest, and turn Markets into a watchlist. This replaces the 50/50 blend in [scoreboard.md](scoreboard.md).*

---

## 1. Who it's for and what it must do

The trader works the **4h chart**, taking break-and-retest entries in the direction the scanner gives, and holds from a few hours to 2+ days. So the scanner has three jobs, and entry timing is not one of them:

| Layer | Question | Time span | Answered by |
| --- | --- | --- | --- |
| Direction | Which way should I trade this pair? | Weeks | Currency strength (§3.1) |
| Confirmation | Does price agree right now? | Days | Daily trend filter, recent major surprises (§3.2, §3.3) |
| Risk ahead | Will a big release hit during my hold? | Next 48 hours | Calendar flag (§4) |
| Entry | Where's the break and retest? | Hours | **The trader, on the 4h.** Not the scanner. |

## 2. Why the tabs disagreed (27 Nov 2026 run)

- **Currencies** and **Markets** share one model. CHFJPY = (CHF 3.93 − JPY 8.33) / 2 × 0.7, plus a daily trend of −1. Its momentum half was empty (2 of the 5 macro columns needed), so the final score was the regime alone: −2.29.
- **Scoreboard +4** = 3-day vs 14-day trend +1, November seasonality +1, one week's COT change +2, a Swiss retail sales beat +1, Japan's rate outlook −1. Only 2 of its 14 macro columns had data.
- 14 of 59 instruments were "mixed" the same day.

## 3. The new model (one score per currency, pair = base − quote)

### 3.1 Direction: currency strength

Starting weights. The test in §6 sets the final ones.

| Driver | Measure | Starting weight | Replaces |
| --- | --- | --- | --- |
| **Rate expectations** | The 2-year government yield: its level against the other currencies, and its 4- and 8-week change | **heaviest (≈ 40%)** | The "hiked recently" cycle score. On 27 Nov, 7 of 8 currencies scored +2, so it separated nothing. |
| Inflation | Headline/core CPI vs target, and its direction | ≈ 20% | Same factor, kept |
| Jobs | Unemployment trend (payrolls for the US) | ≈ 15% | Same factor, kept |
| Growth | GDP, plus business confidence until a free PMI exists | ≈ 15% | Merges growth and business |
| Risk mood | For JPY and CHF (safe havens) and AUD, NZD and CAD (risk-on): the S&P 500 trend and VIX level (FRED, free) | ≈ 10%, **kept only if §6 shows it helps** | New |

**Kept out of the score:** COT becomes a warning, not a vote. It shows "crowded" at the ≥ 90th or ≤ 10th 52-week percentile, and the weekly change is dropped. Also out: the retail crowd, seasonality, and the minor releases (JOLTS, ADP, PPI, consumer confidence).

**Gold:** the USD strength reversed, plus the change in the US 2-year yield and gold's own COT warning.
**Indices, stocks and coins** keep their current scoring until the FX version passes §6. Then they move to the same structure, read the stock-market way ([markets.md](markets.md)).

### 3.2 Recent surprises (the useful part of the Scoreboard)

- **Major releases only:** CPI, core CPI, the jobs report, GDP, retail sales, and rate decisions against forecast.
- Per currency: actual vs forecast, +1 / 0 / −1, **fading to zero over about 14 days**, capped at about 20% of the currency score.
- Release ingestion stays, since News uses it too. Only the board built on top of it goes.

### 3.3 Daily trend filter (not part of the score)

Price above or below the 20- and 50-day averages, and the 50-day slope. The 200-day average is dropped, because it's too slow for a few-day hold.

- **Agrees** with the direction → can go on the watchlist.
- **Flat** → shown, marked "trend unclear".
- **Disagrees** → **"Conflict, skip"**. It isn't averaged away. CHFJPY on 27 Nov would land here.

This replaces the "mixed" flag.

## 4. The Markets tab becomes a watchlist

**Top of the page: 3–6 pairs to watch this week.**

- **Which pairs qualify:** the direction is at least Bullish or Bearish (the cut-off is set by §6), and the daily trend agrees.
- **Order:** the size of the direction score.
- **At most 2 pairs per currency.** Five yen pairs would be one trade taken five times. When a currency fills both of its slots, the row says so.

**Each row shows:**
- The bias and **how long it has held** ("Bearish since 12 Nov"), plus a one-line **what changed** when it flips.
- The daily trend state.
- **The next big release for either currency in the next 48 hours:** a rate decision, CPI, the jobs report or GDP, from the calendar already stored for News. It shows a time and a warning, for example "US jobs report Fri 13:30 — inside a 2-day hold".
- The COT "crowded" warning, where it applies.

**Below that:** every other instrument, grouped as "Conflict, skip", "No clear lean" and "Not enough data". The market filter stays as it is.

**Currencies tab:** stays as the explanation behind the watchlist ("why is JPY strong?"). It reads the same scores, so the two tabs can't disagree.

**As built (27 Nov 2026, step 4).** These points change the plan above, following §6.2:
- **No trend filter.** The watchlist is the top 6 by direction (|direction| ≥ 2, at most 2 per currency; `strength.pick_watchlist`). The daily trend is shown relative to the bias: "Trend agrees", "Trend unclear", or "Price against the bias: wait for the break and retest". "Conflict, skip" isn't used.
- **Stored per run:**
  - `PairScore`: `direction`, `direction_label`, `direction_since`, `daily_trend`, `watch_rank`.
  - `CurrencyScore`: `strength`, `strength_detail` (migration 0010, nullable columns only).
  - "Since" carries over from the previous live run. The first run walks back up to 60 days in memory to seed it, so a date about 60 days back means "at least since".
  - A flip records `direction_change` ({from, on, text}), with text such as "JPY rate expectations rose".
- **Release warnings.** High-impact calendar events for either currency (the dollar for gold) in the next 48 hours. They're added after the response cache, since they change by the hour.
- **Crowded warning.** A currency's COT net position at or above the 90th, or at or below the 10th, 52-week percentile.
- **Ranking.** FX and gold rank on the direction. Indices, stocks and coins keep their older final bias, marked "Older model", until their scoring moves over.
- **The pair page** for FX and gold leads with the direction, a plain summary and a currency-strength table. The published factor readings stay below as "The data behind it", without the old regime effect column or the "Price and crowd" section.
- **The Currencies tab** ranks on strength and shows each strength factor, with the 2-year-yield inputs.

## 5. Removing the Scoreboard

- Remove the Scoreboard tab, its API endpoint and page, and the `scanner compare` command and its benchmark fixtures.
- The `board_*`, `momentum`, `final_*` and `mixed` fields on `PairScore` stay until the new model ships. A migration drops them afterwards.
- Update [scoreboard.md](scoreboard.md) to say it's retired, and point to this note.

**Done 27 Nov 2026:**
- Removed the tab (old `/scanner/scoreboard` links redirect to Markets), the page, the API endpoint, `scanner compare`, the benchmark fixture and its tests, and the column text.
- Kept the engine (`scoreboard.py`, `compute_board`). Indices, stocks and coins still blend its momentum into their final bias, and `strength.surprises` uses its release rule. The stored `board_*`, `momentum`, `final_*` and `mixed` fields therefore stay until those markets move to the new model.
- **Evidence tab.** It now opens with this backtest (§6.2): the current model, its watchlist, the older model, the retired Scoreboard and the trend alone, at 1/2/3/5 days, held-out period first. `manage.py scanner backtest --save` writes `apps/scanner/data/backtest.json`, which ships with the app. A run takes about 10 minutes, so it isn't run per request; rerun it after model changes. The older model's weekly record follows, labelled as such.

## 6. Testing: measured on the trader's horizon

The 4h entries themselves can't be replayed (we store daily closes only). So the test checks the part the scanner owns: **did the bias point the right way over the next 1, 2, 3 and 5 trading days, and did the daily-trend filter improve that?** A weeks-long hit rate isn't the goal.

**What's measured, from every daily close with a non-neutral bias:**
- **Hit rate:** the share of times price closed in the bias direction after 1, 2, 3 and 5 days.
- **Average move in the bias direction, in units of the pair's 14-day ATR**, so that a 50-pip move on EURCHF and on GBPJPY count fairly.
- Both of the above **for the watchlist picks only**, the pairs the trader would actually see.
- **Release risk:** the adverse move on days with a big release inside the hold, against days without one. This only runs from Oct 2026, the start of the stored calendar.

**What's compared:**
1. **Today's model**, measured first, so we know where we stand before changing anything.
2. The new direction score alone.
3. The new direction score with the daily-trend filter (the proposed watchlist).
4. **The daily trend alone, with no fundamentals.** The key baseline: if the fundamentals don't beat it, the Evidence tab says so.
5. A coin flip (50%).

**Guarding against a fit to the past:**
- Weights are chosen on **May 2023 – Jun 2025** and checked on **Jul 2025 – now**. Both results are reported.
- The 28 pairs share 8 currencies, so they overlap heavily. Results are also reported per currency so that one currency's run doesn't flatter the whole board.
- Every replay uses only data released by that date (the existing `as_of` replay).

**Pass bar (proposed):** on the held-out period, watchlist picks are right **≥ 55% at 3 days** and **beat the trend-alone baseline**. If they don't, the new weights don't ship and we report why.

**Data coverage:**

| Input | History available | Gap |
| --- | --- | --- |
| Daily closes | May 2023 → now | none |
| Policy rates, CPI, unemployment, GDP, business confidence, COT | 2022 → now | none |
| 2-year yields | 7 of 8 currencies, Sep 2022 → now, daily (§7, step 1) | NZD has none (falls back to the 3-month interbank rate); CHF arrives monthly |
| Actual-vs-forecast surprises | Apr 2026 → now (111 releases) | Too short to tune. It's tested on what exists and capped until more builds up. |
| Calendar (release-risk test) | Oct 2026 → now | Recent only |

The results appear on the Evidence tab at the 1/2/3/5-day horizons, with the coverage stated.

### Baseline: today's model (run 27 Nov 2026, `manage.py scanner backtest`)

The 28 FX pairs and gold. Entry at the daily close of the signal day. Hit rate after h trading days:

| Strategy | Tune (Aug 2023 – Jun 2025): 1d / 3d / 5d | Held out (Jul 2025 – Nov 2026): 1d / 3d / 5d | 3d 95% interval (held out) |
| --- | --- | --- | --- |
| Markets tab (final bias ±2) | 49.6% / 48.7% / 47.3% | 48.3% / 48.2% / 48.2% | 45–53% |
| Scoreboard tab (±4) | 49.4% / 49.9% / 48.7% | 48.3% / 46.6% / 47.5% | 41–52% |
| Daily trend alone | 48.8% / 48.2% / 46.6% | 48.4% / 47.5% / 47.4% | 46–52% |
| Markets + daily-trend filter | 48.6% / 47.6% / 45.4% | 47.1% / 46.2% / 46.1% | 42–51% |
| Watchlist picks (top 6) | 48.1% / 47.1% / 46.5% | 46.5% / 45.2% / 45.6% | 40–49% |

- **No strategy beats a coin flip at the trader's horizon.** Today's model fails the pass bar (≥ 55% at 3 days) on both periods.
- **The harness was checked:** a perfect-foresight signal scores 100%, a reversed signal mirrors each result, and 51.9% of all 3-day moves were up, so a one-way drift doesn't explain it.
- **Following the daily trend lost slightly at every horizon tested**: 48.5% at 1 day, 47.8% at 3 days, 45.5% at 10 days, 46.1% at 20 days, over Aug 2023 – Nov 2026. Price tended to pull back after a trending close. Most intervals include 50%, so this reads as "no edge, leaning wrong", not a reliable reversal signal.
- **Why this matters for the design:** entering at the close of a day that already agrees with the trend is not how the trader enters. A break and retest waits for the pullback. The next test should measure the bias **after a pullback** (§6.1), not at an extended close.

### 6.2 Step 3 result: the new model (run 27 Nov 2026)

`strength.py`: weights are rates 40%, inflation 20%, jobs 15%, growth 15%, and recent surprises 15% where any exist (only from Oct 2026, so barely in the test). Same data, same days. Hit rate after h trading days:

| Strategy | Tune: 1d / 3d / 5d | Held out: 1d / 3d / 5d | 3d move, held out |
| --- | --- | --- | --- |
| Markets tab today | 49.6% / 48.7% / 47.3% | 48.6% / 48.5% / 48.6% | −0.09 |
| **New model (direction ±2)** | 50.9% / **52.5%** / 50.8% | 52.9% / **54.7%** / 55.5% | **+0.18** |
| New model with risk mood (10%) | 51.4% / 52.4% / 50.7% | 52.7% / 54.8% / 56.2% | +0.19 |
| Rate expectations alone | 50.2% / 51.2% / 50.2% | 52.2% / 54.2% / 54.9% | +0.12 |
| New model + daily-trend filter | 49.1% / 50.2% / 47.6% | 50.0% / 51.4% / 52.9% | −0.00 |
| New watchlist (top 6, max 2 per currency), trend filter | 48.4% / 50.9% / 48.3% | 50.6% / 52.2% / 52.6% | +0.04 |
| **New watchlist, no trend filter** | 51.4% / **52.5%** / 51.1% | 52.6% / **54.5%** / 56.1% | **+0.18** |

- **Better than today's model on both periods:** about +4 points on the tuning period and +6 on the held-out one at 3 days, and the average move turns positive.
- **The 55% pass bar is not met** (54.5–54.8% held out). The founder decided on 27 Nov 2026 that the bar informs, not blocks. The day-level 95% interval is 48–59%, so this is a small edge, not a proven one.
- **Rate expectations carry most of it**: alone they reach 54.2%.
- **Risk mood is switched off.** It moved the result by under a point either way.
- **The daily-trend filter is dropped as a filter.** It cost 2–3 points in every version, as in the baseline: trend-agreeing closes tend to pull back. The watchlist shows the trend as information instead (§4 change below).
- **The data fixes behind this run:**
  - Rows first fetched live long after their period (3-month rates, some policy rates, gold and index COT, older US yields) now fall back to the estimated publication lag in memory (`services._trusted_release`), instead of looking published on the day they were first seen.
  - The S&P 500 index from FRED replaces the SPY price for risk mood, since SPY history only starts in Nov 2025.

**§4 change (proposed for step 4):** the watchlist takes the top 6 by direction (at most 2 per currency) without requiring the daily trend to agree. Each row shows the trend state: "trend agrees", or "price against the bias — wait for the break and retest". "Conflict, skip" is not used.

### 6.1 Proposed for step 3 (founder to confirm)

- **A pullback entry** in place of "trend agrees at the close": the bias direction holds, the daily trend agrees, and price has pulled back (for example, closed against the bias that day, or is back near its 20-day average). This is the closest proxy for a break-and-retest entry that daily closes allow.
- **A longer history.** 3.3 years covers one market regime. Twelve Data's free plan returns up to 5,000 daily bars per request (a one-time cost of about 60 of the 800 daily credits). The official macro, COT and yield sources publish long histories (the Japanese, UK and euro yields go back decades), though each would be checked to 2016 before use. Extending to 2016 would give about three times the sample and more than one regime.

## 7. Build order

1. **Data (built 27 Nov 2026, `apps/scanner/sources/yields.py`).** Daily 2-year government yields from official, free sources, checked back to 1 Sep 2022, plus the VIX:

   | Currency | Source | Series | Notes |
   | --- | --- | --- | --- |
   | USD | FRED (existing key) | DGS2 | The 120-day fetch limit is gone. VIX from FRED VIXCLS. |
   | EUR | ECB data portal | YC AAA curve, 2-year spot rate | |
   | GBP | Bank of England | Fitted nominal spot curve, 2 years | Excel workbooks (adds `openpyxl`). The ~40 MB archive is fetched only for history. |
   | JPY | Ministry of Finance | JGB 2-year | History file updated monthly, current-month file daily |
   | AUD | RBA | Table F2, FCMYGBAG2D | |
   | CAD | Bank of Canada Valet | BD.CDN.2YR.DQ.YLD | |
   | CHF | SNB | `rendoblid` 2-year spot rate to 31 Jul 2025, then interpolated from individual Confederation bonds (`rendoeid`) | The SNB stopped its own 2-year series in July 2025. Before mid-2025 no bond had under 2 years left, so the interpolation can't replace the history. On the 25 days both exist, the interpolation ran ~0.02 points lower (at most 0.06). **Published once a month**, so each day only counts from about the 3rd of the next month. |
   | NZD | none | | The RBNZ refuses automated downloads (HTTP 403), so NZD falls back to the OECD 3-month interbank rate (monthly). |

   Every row carries its publication date: the next morning for daily closes, the monthly publication for Swiss yields. A first fetch of old history therefore isn't dated today, and the replay sees each value only when it was really known.
2. **Test harness** (§6), then a **baseline run of today's model.**
3. **The new model** (§3): tune on the first period, check on the held-out one, report.
4. **The watchlist page** (§4): the per-currency limit, bias-since, the 48-hour release flags and the COT warning.
5. **Remove the Scoreboard** (§5), update the docs, and put the Evidence tab on the new horizons.

Each step ends with its tests passing. The founder reviews the result of step 3 before steps 4–5 go out.

## 8. Known limits

- PMIs are licensed (S&P Global, ISM), so growth relies on GDP and business confidence.
- Non-US actuals still arrive late (via the next release's "previous") until the same-day national feeds from the News plan land. Until then, non-US surprises lag.
- Over 1–3 days, fundamentals are a weak predictor. The scanner's value is keeping the trader on the right side and out of the way of big releases, and §6 says honestly how much it adds over the trend alone.
