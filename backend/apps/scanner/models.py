"""
Fundamental Bias Scanner data (docs/scanner/fundamental-bias-scanner.md,
spec "Architecture and data model"). Data moves one way: ingest raw
observations, score them in a run, serve the stored results.
"""

from django.db import models

from apps.core.models import BaseModel

from .reference import FACTORS_CURRENCY, FACTORS_PAIR  # noqa: F401 (re-exported)


class Currency(BaseModel):
    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=40)
    central_bank = models.CharField(max_length=60)
    cot_contract_code = models.CharField(max_length=10)
    inflation_target = models.FloatField(default=2.0)

    class Meta(BaseModel.Meta):
        ordering = ["code"]

    def __str__(self):
        return self.code


class Pair(BaseModel):
    """
    Anything the scanner ranks: an FX pair ("EURUSD"), gold, or an index, stock or coin
    ("SPX500", "AAPL", "BTCUSD"). Indices, stocks and coins have no base or quote currency;
    their name, market and home economy live in reference.INSTRUMENTS.
    """

    symbol = models.CharField(max_length=10, unique=True)
    base = models.ForeignKey(Currency, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    quote = models.ForeignKey(Currency, null=True, blank=True, on_delete=models.CASCADE, related_name="+")

    class Meta(BaseModel.Meta):
        ordering = ["symbol"]

    def __str__(self):
        return self.symbol


class DataSource(BaseModel):
    """Health of each feed (spec: data_source)."""

    name = models.CharField(max_length=40, unique=True)
    base_url = models.URLField(blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)


class RawObservation(BaseModel):
    """Every fetched data point; unique on factor + subject + period (+ series)."""

    factor = models.CharField(max_length=16, db_index=True)
    series = models.CharField(max_length=40, default="")  # e.g. "close", "cpi_yoy", "net_long"
    currency = models.ForeignKey(Currency, null=True, blank=True, on_delete=models.CASCADE)
    pair = models.ForeignKey(Pair, null=True, blank=True, on_delete=models.CASCADE)
    period_date = models.DateField()
    value = models.FloatField()
    extra = models.JSONField(default=dict, blank=True)  # e.g. sentiment sample size, COT long/short
    released_at = models.DateField(null=True, blank=True)  # when the market could know it (actual or estimated)
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT)

    class Meta(BaseModel.Meta):
        ordering = ["period_date"]
        constraints = [
            models.UniqueConstraint(fields=["factor", "series", "currency", "period_date"], condition=models.Q(currency__isnull=False), name="obs_currency_unique"),
            models.UniqueConstraint(fields=["factor", "series", "pair", "period_date"], condition=models.Q(pair__isnull=False), name="obs_pair_unique"),
        ]
        indexes = [models.Index(fields=["factor", "currency", "period_date"]), models.Index(fields=["factor", "pair", "period_date"])]


class FactorConfig(BaseModel):
    """Tunable weights and cut-offs; a change is a new config version (spec: factor_config)."""

    version = models.PositiveIntegerField(default=1)
    factor = models.CharField(max_length=16)
    weight = models.FloatField()
    thresholds = models.JSONField(default=dict, blank=True)
    refresh_window_days = models.PositiveIntegerField()
    active = models.BooleanField(default=True)

    class Meta(BaseModel.Meta):
        ordering = ["version", "factor"]
        constraints = [models.UniqueConstraint(fields=["version", "factor"], name="factorconfig_version_factor")]


class ScoringRun(BaseModel):
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    as_of = models.DateField()  # data released on or before this date only
    is_weekly_snapshot = models.BooleanField(default=False, db_index=True)
    is_replay = models.BooleanField(default=False)  # built from history, not live
    config_version = models.PositiveIntegerField(default=1)
    notes = models.JSONField(default=dict, blank=True)

    class Meta(BaseModel.Meta):
        ordering = ["-as_of", "-started_at"]


class FactorScore(BaseModel):
    run = models.ForeignKey(ScoringRun, on_delete=models.CASCADE, related_name="factor_scores")
    factor = models.CharField(max_length=16)
    currency = models.ForeignKey(Currency, null=True, blank=True, on_delete=models.CASCADE)
    pair = models.ForeignKey(Pair, null=True, blank=True, on_delete=models.CASCADE)
    raw_value = models.FloatField(null=True, blank=True)
    score = models.IntegerField(null=True, blank=True)  # −2..+2; null when missing
    is_stale = models.BooleanField(default=False)
    detail = models.JSONField(default=dict, blank=True)  # inputs behind the score: dates, comparisons, sources


class CurrencyScore(BaseModel):
    run = models.ForeignKey(ScoringRun, on_delete=models.CASCADE, related_name="currency_scores")
    currency = models.ForeignKey(Currency, on_delete=models.CASCADE)
    score = models.FloatField(null=True, blank=True)  # −10..+10; null when insufficient data
    label = models.CharField(max_length=16)
    factors_used = models.PositiveSmallIntegerField(default=0)
    # Currency strength, the watchlist's direction (docs/scanner/watchlist.md §3; strength.py). Nullable so
    # older app versions, which don't set them, can still save scores.
    strength = models.FloatField(null=True, blank=True)  # −10…+10; null when insufficient data
    strength_detail = models.JSONField(null=True, blank=True)  # factor scores, each factor's share, the rate inputs


class PairScore(BaseModel):
    run = models.ForeignKey(ScoringRun, on_delete=models.CASCADE, related_name="pair_scores")
    pair = models.ForeignKey(Pair, on_delete=models.CASCADE)
    score = models.FloatField(null=True, blank=True)
    label = models.CharField(max_length=16)
    rank = models.PositiveSmallIntegerField(null=True, blank=True)
    change_wow = models.FloatField(null=True, blank=True)
    close = models.FloatField(null=True, blank=True)  # the pair's latest close at as_of, for history
    detail = models.JSONField(default=dict, blank=True)  # difference term, trend, retail, agreement, board columns
    # The scoreboard (docs/scanner/scoreboard.md): the 18-column sum, its label, rank and change on the day.
    board_score = models.IntegerField(null=True, blank=True)
    # Database defaults keep older app versions, which don't set these, able to save scores.
    board_label = models.CharField(max_length=16, blank=True, default="", db_default="")
    board_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    change_1d = models.IntegerField(null=True, blank=True)
    # Final bias: the regime score (`score`) blended with the momentum score.
    momentum = models.FloatField(null=True, blank=True)  # −10…+10; null when too few macro columns have data
    final_score = models.FloatField(null=True, blank=True)
    final_label = models.CharField(max_length=16, blank=True, default="", db_default="")
    final_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    mixed = models.BooleanField(default=False, db_default=False)  # regime and momentum point opposite ways
    # The watchlist (docs/scanner/watchlist.md §4): (S_base − S_quote) / 2 for FX, −S_USD / 2 for gold.
    direction = models.FloatField(null=True, blank=True)
    direction_label = models.CharField(max_length=16, blank=True, default="", db_default="")
    direction_since = models.DateField(null=True, blank=True)  # the first day of the current label
    daily_trend = models.SmallIntegerField(null=True, blank=True)  # +1, 0, −1 (shown, not a filter)
    watch_rank = models.PositiveSmallIntegerField(null=True, blank=True)  # 1…6 on the watchlist, else null


class Publication(BaseModel):
    """A central bank press release or speech that backs a factor (evidence panel, AI explanation input)."""

    currency = models.ForeignKey(Currency, on_delete=models.CASCADE, related_name="publications")
    title = models.CharField(max_length=300)
    url = models.URLField(max_length=500, unique=True)
    published_at = models.DateTimeField(db_index=True)
    summary = models.TextField(blank=True)  # plain text, trimmed
    topics = models.JSONField(default=list)  # factor names from reference.NEWS_TOPICS (may be empty for News headlines)
    source = models.CharField(max_length=60)  # central bank or statistics agency name
    # News headlines (docs/news.md): decision, minutes, speech, report, data or press; and who published it.
    kind = models.CharField(max_length=12, blank=True, default="", db_default="")
    publisher = models.CharField(max_length=12, default="bank", db_default="bank")  # bank | statistics

    class Meta(BaseModel.Meta):
        ordering = ["-published_at"]


class Explanation(BaseModel):
    """
    A cached plain-language AI explanation of one subject (pair or currency) and
    optional factor for one scoring run. Built only from public data, so it's
    shared by every learner who asks for it.
    """

    key = models.CharField(max_length=64, unique=True)  # sha256 of run + subject + factor
    run = models.ForeignKey(ScoringRun, on_delete=models.CASCADE, related_name="explanations")
    subject = models.CharField(max_length=10)
    factor = models.CharField(max_length=16, blank=True)
    answer = models.TextField()
    provider = models.CharField(max_length=16)
    model = models.CharField(max_length=60)
    hits = models.PositiveIntegerField(default=0)


class CalendarEvent(BaseModel):
    """
    A scheduled economic release from the Forex Factory weekly calendar feed (forecast
    and previous only; actual figures come from the official data). Cached here, shown
    with a link back to Forex Factory, never redistributed as a feed.
    """

    currency = models.ForeignKey(Currency, on_delete=models.CASCADE, related_name="events")
    title = models.CharField(max_length=200)
    at = models.DateTimeField(db_index=True)
    impact = models.CharField(max_length=10)  # High, Medium, Low or Holiday (the scanner shows High and Medium)
    forecast = models.CharField(max_length=40, blank=True)
    previous = models.CharField(max_length=40, blank=True)
    factor = models.CharField(max_length=16, blank=True)  # the scanner factor it feeds, if any
    # News calendar (docs/news.md): the feed has no actuals. An official first print where the scoreboard
    # fetches one, else the "previous" the next release of the same series lists; text as the calendar prints it.
    actual = models.CharField(max_length=40, blank=True, default="", db_default="")
    actual_source = models.CharField(max_length=80, blank=True, default="", db_default="")
    indicator = models.CharField(max_length=16, blank=True, default="", db_default="")  # the scoreboard column it feeds, if any

    class Meta(BaseModel.Meta):
        ordering = ["at"]
        constraints = [models.UniqueConstraint(fields=["currency", "title", "at"], name="calendar_event_unique")]


class Release(BaseModel):
    """
    One data release behind a scoreboard cell. The consensus forecast is the calendar's
    last figure before the release time (then frozen); the actual is the official first
    print where we fetch one (FRED for the US), otherwise the "previous" the calendar lists
    on the next release of the same series. Surveys with no forecast are scored on change.
    """

    currency = models.ForeignKey(Currency, on_delete=models.CASCADE, related_name="releases")
    indicator = models.CharField(max_length=16, db_index=True)
    title = models.CharField(max_length=120)
    at = models.DateTimeField(db_index=True)
    forecast = models.FloatField(null=True, blank=True)
    forecast_text = models.CharField(max_length=40, blank=True)  # as the calendar printed it ("200K", "0.3%")
    previous = models.FloatField(null=True, blank=True)
    actual = models.FloatField(null=True, blank=True)
    actual_source = models.CharField(max_length=60, blank=True)  # "FRED PAYEMS first print", "next release's previous"
    forecast_source = models.CharField(max_length=40, blank=True)

    class Meta(BaseModel.Meta):
        ordering = ["at"]
        constraints = [models.UniqueConstraint(fields=["currency", "title", "at"], name="release_unique")]


class CentralBankOutlook(BaseModel):
    """
    A house view of the next quarter's rate move (+1 raise, 0 hold, −1 cut), set in the admin.
    It outranks the market-rate proxy for the scoreboard's rates column until it's older than
    BOARD_CONFIG["rates"]["outlook_days"].
    """

    currency = models.OneToOneField(Currency, on_delete=models.CASCADE, related_name="outlook")
    direction = models.SmallIntegerField(choices=[(1, "Raise"), (0, "Hold"), (-1, "Cut")])
    note = models.CharField(max_length=300, blank=True)
    set_on = models.DateField()
