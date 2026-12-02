"""
What the journal knows about a market symbol. Trades can be on any market the
trader names (forex, metals, indices, crypto, stocks), as in the Strategy Lab
(apps.strategy.vocabulary.INSTRUMENT_PATTERN). Money and pips are computed
only where the contract is standard; elsewhere the trader enters money figures
from their platform and R comes from prices. Pure: no Django imports. Mirrored
in src/features/journal/calc.ts.
"""

import re
from decimal import Decimal

from apps.strategy.vocabulary import INSTRUMENT_PATTERN

INSTRUMENT = re.compile(INSTRUMENT_PATTERN)

# ISO codes of currencies traded as forex pairs.
FIAT = {
    "USD", "EUR", "GBP", "JPY", "CHF", "AUD", "CAD", "NZD", "SEK", "NOK", "DKK", "PLN", "HUF", "CZK", "TRY", "ZAR",
    "MXN", "SGD", "HKD", "CNH", "CNY", "ILS", "RUB", "INR", "KRW", "THB", "BRL", "NGN", "KES", "GHS", "EGP", "SAR",
    "AED", "IDR", "MYR", "PHP", "TWD", "CLP", "COP", "ARS", "RON",
}
# Units in one standard lot, for symbols quoted per unit of a standard contract.
METAL_CONTRACT = {"XAU": Decimal(100), "XAG": Decimal(5000)}  # ounces
FOREX_CONTRACT = Decimal(100_000)


def normalize(value: str) -> str:
    """Upper case without spaces; six letters become a pair ("eurusd" → "EUR/USD", "XAUUSD" → "XAU/USD")."""
    v = value.strip().upper().replace(" ", "")
    return f"{v[:3]}/{v[3:]}" if re.fullmatch(r"[A-Z]{6}", v) else v


def parts(instrument: str) -> tuple[str, str] | None:
    """(base, quote) for symbols written as a pair, else None."""
    base, sep, quote = instrument.upper().partition("/")
    return (base, quote) if sep and base and quote else None


def quote_currency(instrument: str) -> str:
    p = parts(instrument)
    return p[1] if p else ""


def is_forex(instrument: str) -> bool:
    p = parts(instrument)
    return bool(p) and p[0] in FIAT and p[1] in FIAT


def contract_size(instrument: str) -> Decimal | None:
    """Units per lot when it's standard (forex, gold, silver), else None."""
    if is_forex(instrument):
        return FOREX_CONTRACT
    p = parts(instrument)
    return METAL_CONTRACT.get(p[0]) if p else None


def pip_size(instrument: str) -> Decimal | None:
    """Forex pips only; other markets have no agreed pip."""
    if not is_forex(instrument):
        return None
    return Decimal("0.01") if quote_currency(instrument) == "JPY" else Decimal("0.0001")


def exposures(instrument: str) -> set[str]:
    """What a trade is a bet on, for overlap and per-currency risk: both sides of a pair, else the symbol itself."""
    p = parts(instrument)
    return set(p) if p else {instrument.upper()}
