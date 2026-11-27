"""
Daily 2-year government bond yields: the rate-expectations input (docs/scanner/watchlist.md §3.1).
One official, free source per currency. The US series is in providers.fred_us (FRED, with the
existing key). New Zealand has none: the RBNZ refuses automated downloads, so NZD falls back
to the 3-month interbank rate (OECD, monthly).

Each source has a parser (pure, tested on fixtures) and a fetcher. Every row is
Row("yield2y", currency, day, percent, "D", "2y").
"""

import calendar
import csv
import io
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta

from django.utils import timezone

from . import Row, SourceError, get, get_text, number

TENOR = 2.0  # years


def next_day(day: date) -> date:
    """A market close is known by the next morning (the jobs run at 06:00 WAT)."""
    return day + timedelta(days=1)


def _rows(currency: str, points: list[tuple[date, float]], start: date, released=next_day) -> list[Row]:
    """Each row carries its publication date, so a first fetch of old history isn't dated today."""
    out = [Row("yield2y", currency, d, v, "D", "2y", released=released(d)) for d, v in points if d >= start]
    if not out:
        raise SourceError(f"no {currency} 2-year yields since {start.isoformat()}")
    return out


# --- Bank of Canada (Valet API) --------------------------------------------------------------

BOC_SERIES = "BD.CDN.2YR.DQ.YLD"  # Government of Canada 2-year benchmark bond yield


def parse_boc(text: str) -> list[tuple[date, float]]:
    """The CSV after the "OBSERVATIONS" marker: "date","BD.CDN.2YR.DQ.YLD"."""
    _, _, body = text.partition('"OBSERVATIONS"')
    out = []
    for row in csv.reader(io.StringIO(body)):
        if len(row) >= 2 and row[0][:2] == "20" and number(row[1]) is not None:
            out.append((date.fromisoformat(row[0]), number(row[1])))
    return out


def boc(start: date) -> list[Row]:
    text = get_text(f"https://www.bankofcanada.ca/valet/observations/{BOC_SERIES}/csv?start_date={start.isoformat()}")
    return _rows("CAD", parse_boc(text), start)


# --- European Central Bank (euro area AAA yield curve) ---------------------------------------

ECB_SERIES = "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y"  # AAA-rated euro area governments, 2-year spot rate


def parse_ecb(text: str) -> list[tuple[date, float]]:
    return [(date.fromisoformat(r["TIME_PERIOD"]), number(r["OBS_VALUE"]))
            for r in csv.DictReader(io.StringIO(text)) if number(r.get("OBS_VALUE")) is not None]


def ecb(start: date) -> list[Row]:
    text = get_text(f"https://data-api.ecb.europa.eu/service/data/{ECB_SERIES}?format=csvdata&startPeriod={start.isoformat()}", timeout=120)
    return _rows("EUR", parse_ecb(text), start)


# --- Japan Ministry of Finance (JGB benchmark yields) ----------------------------------------

MOF = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"


def parse_mof(text: str) -> list[tuple[date, float]]:
    """Rows like "2026/11/26,1.606,1.747,…" under a "Date,1Y,2Y,…" header; "-" for no value."""
    out, col = [], None
    for row in csv.reader(io.StringIO(text)):
        if row and row[0] == "Date":
            col = row.index("2Y")
            continue
        if col is None or not row or row[0].count("/") != 2:
            continue
        y, m, d = (int(x) for x in row[0].split("/"))
        v = number(row[col]) if len(row) > col else None
        if v is not None:
            out.append((date(y, m, d), v))
    return out


def mof(start: date) -> list[Row]:
    """History up to last month (updated monthly), then this month's file (updated daily)."""
    points = dict(parse_mof(get_text(MOF + "historical/jgbcme_all.csv", timeout=120)))
    points.update(parse_mof(get_text(MOF + "jgbcme.csv")))
    return _rows("JPY", sorted(points.items()), start)


# --- Reserve Bank of Australia (table F2, daily) ---------------------------------------------

RBA_SERIES = "FCMYGBAG2D"  # Australian Government 2-year bond, interpolated


def parse_rba(text: str) -> list[tuple[date, float]]:
    out, col = [], None
    for row in csv.reader(io.StringIO(text.lstrip("﻿"))):
        if row and row[0] == "Series ID":
            col = row.index(RBA_SERIES)
            continue
        if col is None or not row or len(row) <= col:
            continue
        try:
            day = date(*time.strptime(row[0], "%d-%b-%Y")[:3])  # "25-Nov-2026"
        except ValueError:
            continue
        if number(row[col]) is not None:
            out.append((day, number(row[col])))
    return out


def rba(start: date) -> list[Row]:
    return _rows("AUD", parse_rba(get_text("https://www.rba.gov.au/statistics/tables/csv/f2-data.csv", timeout=120)), start)


# --- Bank of England (fitted nominal spot curve) ---------------------------------------------

BOE = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/"


def parse_boe(xlsx: bytes) -> list[tuple[date, float]]:
    """Sheet "4. spot curve": a "years:" row of maturities (0.5, 1, 1.5, 2…), then one row per day."""
    import openpyxl  # only this source needs it

    ws = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)["4. spot curve"]
    out, col = [], None
    for row in ws.iter_rows(values_only=True):
        if col is None:
            if row and row[0] == "years:":
                col = next(i for i, v in enumerate(row) if isinstance(v, (int, float)) and abs(v - TENOR) < 1e-6)
            continue
        if row and isinstance(row[0], datetime) and len(row) > col and isinstance(row[col], (int, float)):
            out.append((row[0].date(), float(row[col])))
    return out


def _boe_files(blob: bytes, since: date | None = None) -> list[tuple[date, float]]:
    """Every "GLC Nominal daily data…" workbook in a BoE zip; with `since`, only those whose years reach it."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    points = []
    for name in z.namelist():
        if not name.startswith("GLC Nominal daily data"):
            continue
        years = [int(t) for t in name.replace(".xlsx", "").replace("_", " ").split() if t.isdigit() and len(t) == 4]
        if since and years and max(years) < since.year and "present" not in name:
            continue
        points += parse_boe(z.read(name))
    return points


def boe(start: date) -> list[Row]:
    """This month's workbook daily; the archive (about 40 MB) only when the history is needed."""
    points = dict(_boe_files(get(BOE + "latest-yield-curve-data.zip", timeout=120)))
    if start < timezone.localdate().replace(day=1) - timedelta(days=45):
        points = dict(_boe_files(get(BOE + "glcnominalddata.zip", timeout=300), since=start)) | points
    return _rows("GBP", sorted(points.items()), start)


# --- Swiss National Bank (individual Confederation bond yields) ------------------------------
# The SNB's own 2-year spot rate (cube rendoblid) stopped at July 2025. Cube rendoeid still
# gives each Confederation bond's daily yield (R1) and years to maturity (LZ), published once
# a month for the month just ended, so the 2-year point is interpolated from the bonds either
# side of it and only counts from the publication date.

SNB_PUBLISH_DAYS = 3  # the October data appeared on 2 November; a day's margin


def snb_released(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1]) + timedelta(days=SNB_PUBLISH_DAYS)


def interpolate(points: list[tuple[float, float]], at: float = TENOR) -> float | None:
    """Linear between the nearest bonds below and above `at` (maturity, yield); None without a bond on each side within 1.5 years."""
    below = [p for p in points if p[0] <= at]
    above = [p for p in points if p[0] >= at]
    if not below or not above:
        return None
    (m1, y1), (m2, y2) = max(below), min(above)
    if at - m1 > 1.5 or m2 - at > 1.5:
        return None
    return y1 if m2 == m1 else y1 + (y2 - y1) * (at - m1) / (m2 - m1)


def parse_snb_bonds(text: str) -> list[tuple[date, float]]:
    """Rows "date";"bond";"R1|LZ";"value" → one interpolated 2-year yield per day."""
    by_day: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for row in csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";"):
        if len(row) == 4 and row[0][:2] == "20" and number(row[3]) is not None:
            by_day[row[0]][row[1]][row[2]] = number(row[3])
    out = []
    for day, bonds in sorted(by_day.items()):
        v = interpolate([(b["LZ"], b["R1"]) for b in bonds.values() if "LZ" in b and "R1" in b])
        if v is not None:
            out.append((date.fromisoformat(day), round(v, 4)))
    return out


def parse_snb_spot(text: str) -> list[tuple[date, float]]:
    """Cube rendoblid ("date";"maturity";"value"): the SNB's own 2-year spot rate, which ends at July 2025."""
    return [(date.fromisoformat(r[0]), number(r[2])) for r in csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";")
            if len(r) == 3 and r[1] == "2J" and r[0][:2] == "20" and number(r[2]) is not None]


def snb_bonds(start: date) -> list[Row]:
    """
    The SNB's 2-year spot rate up to its last day (July 2025), then the 2-year point interpolated
    from individual bonds. Before mid-2025 no bond had less than 2 years left, so the interpolation
    can't reach back; over the 25 days both exist it ran about 0.02 points below the spot rate.
    """
    spot = []
    if start <= SNB_SPOT_LAST:
        spot = parse_snb_spot(get_text(f"https://data.snb.ch/api/cube/rendoblid/data/csv/en?fromDate={start.isoformat()}", timeout=120))
    last = max((d for d, _ in spot), default=SNB_SPOT_LAST)
    text = get_text(f"https://data.snb.ch/api/cube/rendoeid/data/csv/en?fromDate={max(start, last).isoformat()}", timeout=120)
    points = spot + [(d, v) for d, v in parse_snb_bonds(text) if d > last]
    return _rows("CHF", points, start, released=snb_released)


SNB_SPOT_LAST = date(2025, 7, 31)  # the last day of cube rendoblid
