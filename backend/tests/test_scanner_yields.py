"""Daily 2-year government yields (docs/scanner/watchlist.md §3.1): parsers, the Swiss interpolation and release dates. No network."""

import io
from datetime import date

import openpyxl
import pytest
from django.utils import timezone

from apps.scanner import ingest
from apps.scanner.models import RawObservation
from apps.scanner.sources import Row, providers, yields
from tests.test_scanner_api import seeded  # noqa: F401 (fixture)

pytestmark = pytest.mark.django_db

BOC = '''﻿"TERMS AND CONDITIONS"
"https://www.bankofcanada.ca/terms/"

"SERIES"
"id","label","description","date_format"
"BD.CDN.2YR.DQ.YLD","Benchmark bond yield, 2-year","The yield...","daily"

"OBSERVATIONS"
"date","BD.CDN.2YR.DQ.YLD"
"2026-11-24","3.24"
"2026-11-25",""
"2026-11-26","3.21"
'''

ECB = """KEY,FREQ,TIME_PERIOD,OBS_VALUE,OBS_STATUS
YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y,B,2026-11-16,3.1090750626,A
YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y,B,2026-11-17,3.12,A
"""

MOF = """Interest Rate (November 2026),,,,,,,,,,,,,,,(Unit : %)
Date,1Y,2Y,3Y,4Y,5Y,6Y,7Y,8Y,9Y,10Y,15Y,20Y,25Y,30Y,40Y
2026/11/2,1.671,1.88,1.982,2.136,2.243,2.326,2.429,2.569,2.692,2.817,3.362,3.669,3.972,3.94,3.96
2026/11/4,1.676,-,1.997,2.159,2.269,2.358,2.465,2.603,2.728,2.855,3.393,3.693,4.004,3.979,3.99
,,,,,,,,,,,,,,,
"If you cannot download the latest csv data, please clear the browser's cache and download again.",,,,,,,,,,,,,,,
"""

RBA = """﻿F2 CAPITAL MARKET YIELDS – GOVERNMENT BONDS
Title,Australian Government 2 year bond,Australian Government 3 year bond,Australian Government 10 year bond
Frequency,Daily,Daily,Daily
Series ID,FCMYGBAG2D,FCMYGBAG3D,FCMYGBAG10D
20-May-2013,,,3.229
25-Nov-2026,4.586,4.474,4.823
"""

SNB = '''﻿"CubeId";"rendoeid"
"PublishingDate";"2026-11-02 14:30"

"Date";"d0";"d1";"Value"
"2026-10-30";"V07_1";"R1";"0.058"
"2026-10-30";"V07_1";"LZ";"0.65833333"
"2026-10-30";"V98_2";"R1";"0.2"
"2026-10-30";"V98_2";"LZ";"1.5"
"2026-10-30";"V16_1";"R1";"0.3"
"2026-10-30";"V16_1";"LZ";"2.5"
"2026-10-30";"V14_2";"R1";"0.466"
"2026-10-30";"V14_2";"LZ";"37.65277778"
"2026-09-30";"V14_2";"R1";"0.466"
"2026-09-30";"V14_2";"LZ";"37.7"
'''


def boe_workbook() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "4. spot curve"
    ws.append([None, "UK nominal spot curve"])
    ws.append(["Maturity"])
    ws.append(["years:", 0.5, 1, 1.5, 2, 2.5])
    ws.append(["#VALUE!"])  # dates are written as dates; the workbook reads them back as datetimes, as in the real file
    ws.append([date(2026, 11, 2), 4.20, 4.39, 4.53, 4.6159, 4.66])
    ws.append([date(2026, 11, 3), 4.20, 4.40, 4.55, None, 4.70])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parsers_read_each_official_format():
    assert yields.parse_boc(BOC) == [(date(2026, 11, 24), 3.24), (date(2026, 11, 26), 3.21)]
    assert yields.parse_ecb(ECB) == [(date(2026, 11, 16), 3.1090750626), (date(2026, 11, 17), 3.12)]
    assert yields.parse_mof(MOF) == [(date(2026, 11, 2), 1.88)]  # "-" is skipped
    assert yields.parse_rba(RBA) == [(date(2026, 11, 25), 4.586)]  # rows before the 2-year series began are skipped
    assert yields.parse_boe(boe_workbook()) == [(date(2026, 11, 2), 4.6159)]


def test_swiss_two_year_is_interpolated_and_dated_by_publication():
    # 1.5 years at 0.2% and 2.5 years at 0.3% → 0.25% at 2 years; 30 Sep has no bond near 2 years.
    assert yields.parse_snb_bonds(SNB) == [(date(2026, 10, 30), 0.25)]
    assert yields.interpolate([(0.5, 0.1), (5.0, 0.4)]) is None  # neither bond within 1.5 years of the tenor
    assert yields.snb_released(date(2026, 10, 7)) == date(2026, 11, 3)  # October's data counts from early November
    spot = '﻿"CubeId";"rendoblid"\n\n"Date";"D0";"Value"\n"2025-07-31";"1J";"-0.096"\n"2025-07-31";"2J";"-0.083"\n"2025-07-30";"2J";""\n'
    assert yields.parse_snb_spot(spot) == [(date(2025, 7, 31), -0.083)]  # the official 2-year rate before the interpolation


def released_dates() -> dict:
    """The NZD yield and the CAD inflation rows these tests store (the API fixture seeds other currencies' yields)."""
    rows = RawObservation.objects.filter(period_date__in=[date(2020, 1, 1), date(2025, 7, 1), date(2026, 10, 30)])
    return {o.factor: o.released_at for o in rows.filter(factor="yield2y", currency__code="NZD") | rows.filter(factor="inflation", currency__code="CAD")}


def test_backfill_keeps_source_release_dates(monkeypatch, seeded):  # noqa: F811 (fixture)
    rows = [Row("yield2y", "NZD", date(2026, 10, 30), 0.25, "D", "2y", released=date(2026, 11, 3)),
            Row("inflation", "CAD", date(2020, 1, 1), 2.1, "M", "cpi_yoy")]
    monkeypatch.setitem(providers.SOURCES, "test_source", (lambda start: rows, "https://example.org", True))
    assert ingest.run_source("test_source", backfill=True)["ok"]
    stored = released_dates()
    assert stored == {"yield2y": date(2026, 11, 3), "inflation": None}  # inflation falls back to its usual lag


def test_live_fetch_of_old_history_keeps_source_dates(monkeypatch, seeded):  # noqa: F811 (fixture)
    """A first live fetch brings 500 days of yields; they must not all look published today."""
    rows = yields._rows("NZD", [(date(2025, 7, 1), 3.0)], date(2025, 1, 1)) + [Row("inflation", "CAD", date(2020, 1, 1), 2.1, "M", "cpi_yoy")]
    monkeypatch.setitem(providers.SOURCES, "test_source", (lambda start: rows, "https://example.org", True))
    assert ingest.run_source("test_source")["ok"]
    stored = released_dates()
    assert stored == {"yield2y": date(2025, 7, 2), "inflation": timezone.localdate()}  # the next morning; first sighting


def test_late_first_sightings_fall_back_to_the_estimated_lag():
    """A series first fetched live long after the fact must not look published on that day (services._trusted_release)."""
    from apps.scanner import services
    from apps.scanner.scoring import Obs

    late = Obs(date(2025, 9, 1), 3.1, "M", released=date(2026, 11, 10))  # September 2025, first seen November 2026
    assert services._trusted_release(late, "rate3m", "NZD").released is None
    assert services._trusted_release(late, "rate3m", "NZD").available("rate3m") == date(2025, 10, 20)  # month end + 20 days
    on_time = Obs(date(2026, 10, 1), 3.2, "M", released=date(2026, 11, 10))
    assert services._trusted_release(on_time, "rate3m", "NZD").released == date(2026, 11, 10)
    swiss = Obs(date(2026, 10, 1), 0.2, "D", released=date(2026, 11, 3))  # really published a month later
    assert services._trusted_release(swiss, "yield2y", "CHF").released == date(2026, 11, 3)
    assert services._trusted_release(swiss, "yield2y", "EUR").released is None
