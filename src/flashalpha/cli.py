"""``flashalpha`` command line: options analytics from the FlashAlpha API in one command.

Usage::

    export FLASHALPHA_API_KEY=YOUR_API_KEY
    flashalpha levels AAPL                         # call wall, put wall, gamma flip, ...
    flashalpha gex AAPL --expiration next          # GEX by strike for the next expiry
    flashalpha gex AAPL --expiration 2027-01-15 --top 5
    flashalpha levels AAPL --json                  # the API response as JSON
    flashalpha quote AAPL                          # stock quote: bid, ask, mid, spread
    flashalpha expirations AAPL                    # listed option expirations, next one first
    flashalpha expirations AAPL --all              # every listed expiration
    flashalpha greeks --spot 100 --strike 105 --dte 30 --sigma 0.25   # Black-Scholes Greeks
    flashalpha iv --spot 100 --strike 105 --dte 30 --price 2.5        # implied volatility
    flashalpha account                             # plan and today's request quota
    flashalpha maxpain AAPL                        # max pain (Basic plan)
    flashalpha flow AAPL                           # unusual options flow signals (Alpha plan)
    flashalpha flow AAPL --summary                 # flow direction and live GEX (Growth plan)
    flashalpha --version

Plans: ``levels``, ``gex``, ``quote``, ``expirations``, ``greeks``, ``iv`` and
``account`` run on a Free key (the commands with a SYMBOL for single stocks
such as AAPL). ``maxpain`` needs Basic, ``flow`` needs Alpha and
``flow --summary`` needs Growth.

Requests: ``levels`` (``GET /v1/exposure/levels/{symbol}``), ``quote``
(``GET /stockquote/{ticker}``), ``expirations`` (``GET /v1/options/{ticker}``), ``greeks``
(``GET /v1/pricing/greeks``), ``iv`` (``GET /v1/pricing/iv``), ``account``
(``GET /v1/account``), ``maxpain`` (``GET /v1/maxpain/{symbol}``), ``flow``
(``GET /v1/flow/signals/{symbol}``) and ``flow --summary``
(``GET /v1/flow/summary/{symbol}``) use 1 request each. ``gex --expiration next``
uses 2 requests (``GET /v1/options/{ticker}`` to find the expiry, then
``GET /v1/exposure/gex/{symbol}?expiration=``), or 1 with an explicit date.

The API key is read only from the ``FLASHALPHA_API_KEY`` environment variable,
with surrounding whitespace removed. There is no ``--api-key`` flag, and the key
is removed from every message before it is printed. ``account`` never prints
the account's ``email`` or ``user_id``, not even with ``--json``.

Exit codes: 0 success, 1 API or network error (401, 403, 404, 422, 429, ...)
or no expiration listed at all for ``expirations``, 2 usage error (including a
number out of range or a malformed SYMBOL, before any request), missing key, or
no listed expiry after today for ``gex --expiration next``.

Docs: https://flashalpha.com/docs
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import date, datetime, timezone
from typing import Any, Iterable, Sequence, TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from .client import FlashAlpha
from .exceptions import (
    AuthenticationError,
    FlashAlphaError,
    NotFoundError,
    RateLimitError,
    TierRestrictedError,
)

__all__ = [
    "main",
    "next_expiration",
    "next_expiry",
    "format_gex",
    "format_levels",
    "format_quote",
    "format_expirations",
    "format_greeks",
    "format_iv",
    "format_account",
    "format_max_pain",
    "format_flow_signals",
    "format_flow_summary",
]

ENV_KEY = "FLASHALPHA_API_KEY"
SIGNUP_URL = "https://flashalpha.com"
DOCS_URL = "https://flashalpha.com/docs"
MARKET_TZ = "America/New_York"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2

NULL_TEXT = "n/a"
NEXT = "next"

MISSING_KEY_TEXT = f"Set {ENV_KEY} (get a free key at {SIGNUP_URL})"
AUTH_FAILED_TEXT = f"Authentication failed: check {ENV_KEY}"
IV_422_TEXT = "error: the API could not determine IV: the price is outside the arbitrage-free range (422)"
NO_SIGNALS_TEXT = "No signals in the window."
# What the stock quote fields mean on GET /stockquote/{ticker}; ``quote`` prints it under the numbers.
QUOTE_NOTE = (
    "Note: lastPrice equals mid on this path; it is not a last-trade price. "
    "Outside trading hours the quote can be from an earlier session."
)

COMMANDS = ("account", "expirations", "flow", "gex", "greeks", "iv", "levels", "maxpain", "quote")

# A SYMBOL that ``quote`` and ``expirations`` accept: 1 to 12 letters, digits or . ^ = -
# (AAPL, BRK.B, ^SPX, ES=F). ``flashalpha.ai`` validates tool arguments with the same pattern.
SYMBOL_PATTERN = r"^[A-Za-z0-9.^=-]{1,12}$"
_SYMBOL = re.compile(SYMBOL_PATTERN)
BAD_SYMBOL_TEXT = "error: SYMBOL must be 1 to 12 letters, digits or . ^ = - (e.g. AAPL)"

# Rows of ``max_pain_by_expiration`` that ``maxpain`` prints, and the signals ``flow`` asks for.
MAX_PAIN_ROWS = 5
FLOW_LIMIT = 10
# Expirations that ``expirations`` lists without --all.
EXPIRATION_ROWS = 10

# Account fields that identify a person: never printed, not even with --json.
_PRIVATE_ACCOUNT_FIELDS = frozenset({"email", "user_id"})

# (field, label) in the order ``levels`` prints them after the header.
_LEVEL_FIELDS = (
    ("call_wall", "Call wall"),
    ("put_wall", "Put wall"),
    ("gamma_flip", "Gamma flip"),
    ("max_positive_gamma", "Max positive gamma"),
    ("max_negative_gamma", "Max negative gamma"),
    ("highest_oi_strike", "Highest OI strike"),
    ("zero_dte_magnet", "0DTE magnet"),
)


# ── pure helpers (no network) ───────────────────────────────────────


def _parse_date(text: Any) -> date | None:
    """``yyyy-MM-dd`` text as a date, or None when it is not one."""
    if not isinstance(text, str):
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    return parsed if parsed.isoformat() == text else None


def _expiration_dates(expirations: Any) -> Iterable[Any]:
    """The expiry values of a list of dates, of expiration rows, or of a whole chain."""
    if isinstance(expirations, dict):
        expirations = expirations.get("expirations")
    if not isinstance(expirations, (list, tuple)):
        return []
    return [row.get("expiration") if isinstance(row, dict) else row for row in expirations]


def next_expiry(expirations: Any, today: str) -> str | None:
    """Earliest listed expiration strictly after the date ``today``.

    Parameters
    ----------
    expirations : list or dict
        The listed expirations: a list of ``yyyy-MM-dd`` strings, the
        ``expirations`` list of a ``GET /v1/options/{ticker}`` response (rows
        with an ``expiration`` field), or that whole response
        (``FlashAlpha.options``). The order does not matter.
    today : str
        The reference date as ``yyyy-MM-dd``. ``next_expiration`` passes
        today's date in New York.

    Returns
    -------
    str or None
        The earliest expiration after ``today`` as ``yyyy-MM-dd``, or None when
        none is listed. An expiry on ``today`` itself is skipped. Malformed
        dates are ignored.
    """
    day = _parse_date(today)
    if day is None:
        raise ValueError("today must be a yyyy-MM-dd date")
    later = [d for d in map(_parse_date, _expiration_dates(expirations)) if d is not None and d > day]
    return min(later).isoformat() if later else None


def _market_today(now: datetime | None = None) -> str:
    """Today's date in New York (``America/New_York``) as ``yyyy-MM-dd``.

    ``now`` defaults to the current time. A naive ``now`` is read as UTC.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(ZoneInfo(MARKET_TZ)).date().isoformat()


def next_expiration(meta: dict, now: datetime | None = None) -> str | None:
    """Earliest listed expiration strictly after today's date in New York.

    US equity options expire on New York dates, so "today" is the
    ``America/New_York`` date of ``now``, not the UTC date: at 21:30 in New
    York the UTC date is already the next day, and the next day's expiry is
    still the one to pick.

    Parameters
    ----------
    meta : dict
        A ``GET /v1/options/{ticker}`` response, as returned by
        ``FlashAlpha.options(ticker)``. Its ``expirations`` rows each carry an
        ``expiration`` date (``yyyy-MM-dd``) and may come in any order. A bare
        list of rows or of date strings is accepted too.
    now : datetime, optional
        The moment to use. Defaults to the current time. A naive datetime is
        read as UTC.

    Returns
    -------
    str or None
        The earliest ``expiration`` after today's New York date, as
        ``yyyy-MM-dd``. Today's own (same-day, 0DTE) expiry is skipped: a
        same-day expiry filter needs the Growth plan. None when every listed
        expiry is today or earlier, or none is listed. Malformed dates are
        ignored.
    """
    return next_expiry(meta, _market_today(now))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _num(value: Any) -> str:
    """A price or strike with at least 2 and at most 4 decimals, ``n/a`` for null."""
    if value is None:
        return NULL_TEXT
    if _is_number(value):
        text = f"{value:,.4f}".rstrip("0")
        whole, _, frac = text.partition(".")
        return f"{whole}.{frac.ljust(2, '0')}"
    return str(value)


def _usd(value: Any) -> str:
    """Whole dollars with a leading sign: ``$1,250,000`` or ``-$9,600,000``; ``n/a`` for null."""
    if value is None:
        return NULL_TEXT
    if _is_number(value):
        sign = "-" if value < 0 else ""
        return f"{sign}${abs(value):,.0f}"
    return str(value)


def _flip(value: Any, status: Any) -> str:
    """Gamma flip with its ``gamma_flip_status``.

    ``gamma_flip`` is a certified level only when ``gamma_flip_status`` is
    ``"available"``: ``595.25 (available)``. A number with any other status is
    an unverified level: ``595.25 (unverified: sensitive_root)``. A null value
    prints as ``n/a`` with the status that explains it. No gamma regime is
    derived from the level.
    """
    status_text = status if isinstance(status, str) and status else None
    if value is None:
        return f"{NULL_TEXT} ({status_text})" if status_text else NULL_TEXT
    if status_text == "available":
        return f"{_num(value)} (available)"
    return f"{_num(value)} (unverified: {status_text or NULL_TEXT})"


def _largest(rows: list[dict], top: int) -> list[dict]:
    """The ``top`` rows with the largest absolute ``net_gex``, in ascending strike order.

    Rows without a numeric strike are left out. Rows whose ``net_gex`` is not a
    number rank last. Equal sizes keep the lower strike first.
    """
    priced = [r for r in rows if _is_number(r.get("strike"))]
    if top <= 0 or not priced:
        return []

    def size(row: dict) -> float:
        value = row.get("net_gex")
        return abs(value) if _is_number(value) else -1.0

    chosen = sorted(priced, key=lambda r: (-size(r), r["strike"]))[:top]
    return sorted(chosen, key=lambda r: r["strike"])


def _lines(pairs: Sequence[tuple[str, str]]) -> list[str]:
    width = max(len(label) for label, _ in pairs) + 2
    return [f"{(label + ':'):<{width}}{value}" for label, value in pairs]


def format_gex(resp: dict, expiry: str, top: int = 10) -> str:
    """Text report of a ``GET /v1/exposure/gex/{symbol}`` response for one expiry.

    Shows the symbol, the expiration, ``underlying_price``, ``net_gex`` in
    dollars, ``gamma_flip`` with ``gamma_flip_status`` when the response has
    them, and ``as_of``. Then the ``top`` strikes with the largest absolute
    ``net_gex``, listed in strike order with ``call_gex``, ``put_gex`` and
    ``net_gex``. GEX values are dollars per 1% move in the underlying. Null
    values print as ``n/a``.
    """
    top = max(int(top), 0)
    pairs = [
        ("Symbol", str(resp.get("symbol") or NULL_TEXT)),
        ("Expiration", expiry),
        ("Underlying price", _num(resp.get("underlying_price"))),
        ("Net GEX", _usd(resp.get("net_gex"))),
    ]
    if "gamma_flip" in resp or "gamma_flip_status" in resp:
        pairs.append(("Gamma flip", _flip(resp.get("gamma_flip"), resp.get("gamma_flip_status"))))
    pairs.append(("As of", str(resp.get("as_of") or NULL_TEXT)))
    lines = _lines(pairs)

    strikes = resp.get("strikes")
    rows = [r for r in strikes if isinstance(r, dict)] if isinstance(strikes, list) else []
    lines.append("")
    if not rows:
        lines.append("No strikes returned for this expiration.")
        return "\n".join(lines)
    chosen = _largest(rows, top)
    lines.append(f"{len(chosen)} of {len(rows)} strikes with the largest absolute net GEX, in strike order:")
    lines.append(f"{'Strike':>12} {'Call GEX':>16} {'Put GEX':>16} {'Net GEX':>16}")
    for row in chosen:
        lines.append(
            f"{_num(row.get('strike')):>12} {_usd(row.get('call_gex')):>16} "
            f"{_usd(row.get('put_gex')):>16} {_usd(row.get('net_gex')):>16}"
        )
    return "\n".join(lines)


def format_levels(resp: dict) -> str:
    """Text report of a ``GET /v1/exposure/levels/{symbol}`` response.

    Shows the symbol, ``underlying_price`` and ``as_of``, then ``call_wall``,
    ``put_wall``, ``gamma_flip`` with ``gamma_flip_status``,
    ``max_positive_gamma``, ``max_negative_gamma``, ``highest_oi_strike`` and
    ``zero_dte_magnet``. Null values print as ``n/a``. A numeric flip whose
    status is not ``available`` prints as ``<value> (unverified: <status>)``.
    """
    levels = resp.get("levels")
    if not isinstance(levels, dict):
        levels = {}
    status = levels.get("gamma_flip_status", resp.get("gamma_flip_status"))
    pairs = [
        ("Symbol", str(resp.get("symbol") or NULL_TEXT)),
        ("Underlying price", _num(resp.get("underlying_price"))),
        ("As of", str(resp.get("as_of") or NULL_TEXT)),
    ]
    for field, label in _LEVEL_FIELDS:
        if field == "gamma_flip":
            pairs.append((label, _flip(levels.get(field), status)))
        else:
            pairs.append((label, _num(levels.get(field))))
    return "\n".join(_lines(pairs))


def _raw(value: Any) -> str:
    """A number or text as the API sent it, on one line; ``n/a`` for null."""
    if value is None:
        return NULL_TEXT
    if isinstance(value, bool):
        return "true" if value else "false"
    if _is_number(value):
        return str(value)
    return _one_line(value, 80)


def _count(value: Any) -> str:
    """A whole number with thousands separators (``1,842``); other values as sent, ``n/a`` for null."""
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return f"{int(value):,}"
    return _raw(value)


def _section(resp: dict, field: str) -> dict:
    value = resp.get(field)
    return value if isinstance(value, dict) else {}


# (field, title, Greeks) in the order ``greeks`` prints them.
_GREEK_SECTIONS = (
    ("first_order", "First order", ("delta", "gamma", "theta", "vega", "rho")),
    ("second_order", "Second order", ("vanna", "charm", "vomma", "dual_delta")),
    ("third_order", "Third order", ("speed", "zomma", "color", "ultima")),
)


def format_greeks(resp: dict) -> str:
    """Text report of a ``GET /v1/pricing/greeks`` response (Black-Scholes-Merton).

    Shows ``theoretical_price``, then ``first_order`` (delta, gamma, theta,
    vega, rho), ``second_order`` (vanna, charm, vomma, dual_delta) and
    ``third_order`` (speed, zomma, color, ultima). Values print as the API sent
    them; a missing or null value prints as ``n/a``. Theta, charm and color are
    per day; vega is per 1 percentage point of volatility.
    """
    width = max(len(name) for _, _, names in _GREEK_SECTIONS for name in names) + 2
    lines = [f"Theoretical price: {_raw(resp.get('theoretical_price'))}"]
    for field, title, names in _GREEK_SECTIONS:
        section = _section(resp, field)
        lines.append("")
        lines.append(f"{title}:")
        lines.extend(f"  {(name + ':'):<{width}}{_raw(section.get(name))}" for name in names)
    return "\n".join(lines)


def format_iv(resp: dict) -> str:
    """Text report of a ``GET /v1/pricing/iv`` response.

    Shows ``implied_volatility`` (annualised, ``0.18`` is 18%) and
    ``implied_volatility_pct`` (the same value in percent). Null prints as ``n/a``.
    """
    return "\n".join(_lines([
        ("Implied volatility", _raw(resp.get("implied_volatility"))),
        ("Implied volatility %", _raw(resp.get("implied_volatility_pct"))),
    ]))


def _public_account(value: Any) -> Any:
    """``value`` without the ``email`` and ``user_id`` fields, at any depth."""
    if isinstance(value, dict):
        return {k: _public_account(v) for k, v in value.items() if k not in _PRIVATE_ACCOUNT_FIELDS}
    if isinstance(value, list):
        return [_public_account(v) for v in value]
    return value


_ACCOUNT_FIELDS = (
    ("plan", "Plan"),
    ("daily_limit", "Daily limit"),
    ("usage_today", "Usage today"),
    ("remaining", "Remaining"),
    ("resets_at", "Resets at"),
)


def format_account(resp: dict) -> str:
    """Text report of a ``GET /v1/account`` response.

    Shows ``plan``, ``daily_limit``, ``usage_today``, ``remaining`` and
    ``resets_at`` (when the daily quota resets, midnight UTC). It never shows
    ``email`` or ``user_id``. Null prints as ``n/a``.
    """
    return "\n".join(_lines([(label, _raw(resp.get(field))) for field, label in _ACCOUNT_FIELDS]))


def _distance(distance: dict) -> str:
    """``<absolute> (<percent>%), spot <direction> max pain`` from a max pain ``distance`` object.

    Sample data: ``5.00 (2.00%), spot above max pain``.
    """
    if not distance:
        return NULL_TEXT
    text = f"{_num(distance.get('absolute'))} ({_num(distance.get('percent'))}%)"
    direction = distance.get("direction")
    if direction in ("above", "below", "at"):
        text += f", spot {direction} max pain"
    elif direction is not None:
        text += f", direction: {_raw(direction)}"
    return text


def _expiry_key(row: dict) -> tuple[int, str]:
    value = row.get("expiration")
    return (0, value) if isinstance(value, str) else (1, "")


def format_max_pain(resp: dict, rows: int = MAX_PAIN_ROWS) -> str:
    """Text report of a ``GET /v1/maxpain/{symbol}`` response.

    Shows the symbol, ``underlying_price``, ``max_pain_strike`` (the strike
    where the total intrinsic value of open options is lowest), ``distance``
    (absolute, percent, and whether spot is above, below or at max pain),
    ``expiration``, ``put_call_oi_ratio``, ``pin_probability`` (a 0-100 score),
    ``dealer_alignment.alignment`` with its ``gamma_flip``, ``call_wall`` and
    ``put_wall``, and ``as_of``. Then up to ``rows`` (default 5) rows of
    ``max_pain_by_expiration``, earliest expiration first, when the response
    has them (only without an expiration filter).

    The API's ``signal`` field and ``dealer_alignment.description`` are not
    printed: they read as a market view, and this tool describes numbers only.
    Use ``--json`` for the whole response.
    """
    alignment = _section(resp, "dealer_alignment")
    pin = resp.get("pin_probability")
    pairs = [
        ("Symbol", _raw(resp.get("symbol"))),
        ("Underlying price", _num(resp.get("underlying_price"))),
        ("Max pain strike", _num(resp.get("max_pain_strike"))),
        ("Distance", _distance(_section(resp, "distance"))),
        ("Expiration", _raw(resp.get("expiration"))),
        ("Put/call OI ratio", _num(resp.get("put_call_oi_ratio"))),
        ("Pin probability", f"{_raw(pin)} (0-100 score)" if _is_number(pin) else _raw(pin)),
        ("Dealer alignment", _raw(alignment.get("alignment"))),
        ("Gamma flip", _num(alignment.get("gamma_flip"))),
        ("Call wall", _num(alignment.get("call_wall"))),
        ("Put wall", _num(alignment.get("put_wall"))),
        ("As of", _raw(resp.get("as_of"))),
    ]
    lines = _lines(pairs)

    listed = resp.get("max_pain_by_expiration")
    expiries = [r for r in listed if isinstance(r, dict)] if isinstance(listed, list) else []
    chosen = sorted(expiries, key=_expiry_key)[: max(int(rows), 0)]
    if chosen:
        lines.append("")
        lines.append(f"Max pain by expiration, {len(chosen)} of {len(expiries)}, earliest first:")
        lines.append(f"{'Expiration':<12}{'Max pain':>10}{'DTE':>6}{'Total OI':>14}")
        for row in chosen:
            lines.append(
                f"{_raw(row.get('expiration')):<12}{_num(row.get('max_pain_strike')):>10}"
                f"{_raw(row.get('dte')):>6}{_count(row.get('total_oi')):>14}"
            )
    return "\n".join(lines)


# (field, width, align) of the ``flow`` table, in order. Headers are the API field names.
_SIGNAL_COLUMNS = (
    ("ts", 20, "<"),
    ("expiry", 10, "<"),
    ("strike", 9, ">"),
    ("right", 5, "<"),
    ("side", 4, "<"),
    ("size", 7, ">"),
    ("premium", 13, ">"),
    ("structure", 9, "<"),
    ("aggressor", 9, "<"),
    ("open_close_bias", 15, "<"),
    ("score", 5, ">"),
)


def _signal_cell(field: str, value: Any) -> str:
    if field == "strike":
        return _num(value)
    if field == "size":
        return _count(value)
    if field == "premium":
        return _usd(value)
    return _raw(value)


def format_flow_signals(resp: dict) -> str:
    """Text report of a ``GET /v1/flow/signals/{symbol}`` response (unusual options flow).

    Shows the symbol, the look-back window, the expiry filter (``all`` when
    none), the number of signals and ``as_of``, then one row per signal in the
    API's order (highest score first) with ``ts``, ``expiry``, ``strike``,
    ``right``, ``side``, ``size``, ``premium`` (dollars), ``structure``
    (block or sweep), ``aggressor`` (NBBO at the trade), ``open_close_bias``
    and ``score`` (0-100). ``intent``, ``conviction`` and ``tags`` are not in
    the table; ``--json`` has them. An empty list prints
    ``No signals in the window.``
    """
    signals = resp.get("signals")
    listed = isinstance(signals, list)
    rows = [s for s in signals if isinstance(s, dict)] if listed else []
    window = resp.get("window_minutes")
    expiry = resp.get("expiry")
    if not listed:
        count = NULL_TEXT
    elif rows:
        count = f"{len(rows)}, highest score first"
    else:
        count = str(len(signals))
    pairs = [
        ("Symbol", _raw(resp.get("symbol"))),
        ("Window", f"{_raw(window)} minutes" if _is_number(window) else _raw(window)),
        ("Expiry", "all" if expiry is None else _raw(expiry)),
        ("Signals", count),
        ("As of", _raw(resp.get("as_of"))),
    ]
    lines = _lines(pairs)
    lines.append("")
    if not listed:
        lines.append("The response has no signals list; use --json to see it.")
        return "\n".join(lines)
    if not signals:
        lines.append(NO_SIGNALS_TEXT)
        return "\n".join(lines)
    if not rows:
        lines.append("The signals list has no signal objects; use --json to see it.")
        return "\n".join(lines)
    lines.append(" ".join(f"{field:{align}{width}}" for field, width, align in _SIGNAL_COLUMNS).rstrip())
    for row in rows:
        cells = (f"{_signal_cell(f, row.get(f)):{align}{width}}" for f, width, align in _SIGNAL_COLUMNS)
        lines.append(" ".join(cells).rstrip())
    return "\n".join(lines)


def format_flow_summary(resp: dict) -> str:
    """Text report of a ``GET /v1/flow/summary/{symbol}`` response.

    Shows the symbol, the expiry filter (``all`` when none), ``flow_direction``
    (``no_flow``, ``neutral``, ``amplifying``, ``dampening`` or
    ``regime_flip``), ``live_gex`` in dollars, ``flow_gex_pct_shift`` as the
    API sent it, a fraction, followed by the same value in percent
    (``0.05 (5.00%)``; ``n/a`` when null: settled GEX was zero),
    ``contracts_with_flow``, ``contracts_total`` and ``as_of``.
    """
    expiry = resp.get("expiry")
    shift = resp.get("flow_gex_pct_shift")
    shift_text = _raw(shift)
    if _is_number(shift) and math.isfinite(shift):
        shift_text += f" ({shift * 100:.2f}%)"
    return "\n".join(_lines([
        ("Symbol", _raw(resp.get("symbol"))),
        ("Expiry", "all" if expiry is None else _raw(expiry)),
        ("Flow direction", _raw(resp.get("flow_direction"))),
        ("Live GEX", _usd(resp.get("live_gex"))),
        ("Flow GEX pct shift", shift_text),
        ("Contracts with flow", _count(resp.get("contracts_with_flow"))),
        ("Contracts total", _count(resp.get("contracts_total"))),
        ("As of", _raw(resp.get("as_of"))),
    ]))


def _finite(value: Any) -> bool:
    return _is_number(value) and math.isfinite(value)


def _quote_price(value: Any) -> str:
    """A quote price with 2 to 4 decimals; ``n/a`` for null, text, non-finite or other non-number values."""
    return _num(value) if _finite(value) else NULL_TEXT


def _spread(bid: Any, ask: Any) -> str:
    """``ask - bid``; ``n/a`` when either side is null or not a number."""
    if not (_finite(bid) and _finite(ask)):
        return NULL_TEXT
    return _num(round(ask - bid, 6))


def format_quote(payload: dict) -> list[str]:
    """Text lines for a ``GET /stockquote/{ticker}`` response (``FlashAlpha.stock_quote``).

    One line each for the symbol (``ticker``), ``bid``, ``ask``, ``mid``, the
    spread (``ask`` minus ``bid``, ``n/a`` when a side is null) and
    ``lastUpdate`` (the quote timestamp), then a note: ``lastPrice`` equals
    ``mid`` on this path and is not a last-trade price, and outside trading
    hours the quote can be from an earlier session. ``lastPrice`` itself is not
    printed; ``--json`` shows the whole response. Null values print as ``n/a``.

    Sample data::

        Symbol:      AAPL
        Bid:         250.00
        Ask:         250.10
        Mid:         250.05
        Spread:      0.10
        Last update: 2026-12-11T15:30:00Z
        Note: lastPrice equals mid on this path; ...
    """
    if not isinstance(payload, dict):
        payload = {}
    symbol = _plain(payload.get("ticker"), 40) or _plain(payload.get("symbol"), 40) or NULL_TEXT
    bid, ask = payload.get("bid"), payload.get("ask")
    lines = _lines([
        ("Symbol", symbol),
        ("Bid", _quote_price(bid)),
        ("Ask", _quote_price(ask)),
        ("Mid", _quote_price(payload.get("mid"))),
        ("Spread", _spread(bid, ask)),
        ("Last update", _plain(payload.get("lastUpdate"), 80) or NULL_TEXT),
    ])
    lines.append(QUOTE_NOTE)
    return lines


def _listed_expirations(payload: Any) -> list[tuple[str, Any]]:
    """``(expiration, strikes)`` of every row with a real ``yyyy-MM-dd`` date, earliest first."""
    rows = payload.get("expirations") if isinstance(payload, dict) else payload
    if not isinstance(rows, (list, tuple)):
        return []
    listed = []
    for row in rows:
        value = row.get("expiration") if isinstance(row, dict) else row
        if _parse_date(value) is None:
            continue
        listed.append((value, row.get("strikes") if isinstance(row, dict) else None))
    return sorted(listed, key=lambda item: item[0])


def _strike_count(strikes: Any) -> str:
    """``  42 strikes``: the number of listed strikes, right-aligned; ``n/a`` when there is no list."""
    if not isinstance(strikes, (list, tuple)):
        return f"{NULL_TEXT:>4} strikes"
    return f"{len(strikes):>4} {'strike' if len(strikes) == 1 else 'strikes'}"


def format_expirations(payload: dict, today: Any, show_all: bool = False) -> list[str]:
    """Text lines for a ``GET /v1/options/{ticker}`` response (``FlashAlpha.options``).

    Parameters
    ----------
    payload : dict
        The option chain metadata: ``expirations`` rows with an ``expiration``
        date (``yyyy-MM-dd``) and the ``strikes`` listed for it, in any order.
    today : str, date or datetime
        Today's New York date as ``yyyy-MM-dd`` or a ``date``, or a moment as a
        ``datetime`` (read in New York by ``next_expiration``; a naive one is
        UTC). The command line passes the current time.
    show_all : bool
        List every expiration. By default the first 10 are listed, then a line
        ``... N more (use --all)``.

    Returns
    -------
    list of str
        ``Symbol:``, then ``Next expiration:`` with the earliest listed expiry
        strictly after today's New York date (as ``next_expiration`` picks it,
        so a same-day expiry is skipped) or ``none after today``, then the
        listed expirations in ascending order, each with its strike count.
        Rows without a real date are left out. With none left, the single line
        ``No expirations listed for <symbol>``.
    """
    symbol = (_plain(payload.get("symbol"), 40) if isinstance(payload, dict) else None) or NULL_TEXT
    listed = _listed_expirations(payload)
    if not listed:
        return [f"No expirations listed for {symbol}"]
    dates = [value for value, _ in listed]
    if isinstance(today, str):
        nxt = next_expiry(dates, today)
    elif hasattr(today, "astimezone"):  # a datetime: the moment whose New York date counts
        nxt = next_expiration(dates, today)
    elif isinstance(today, date):
        nxt = next_expiry(dates, today.isoformat())
    else:
        raise TypeError("today must be a yyyy-MM-dd string, a date or a datetime")
    lines = _lines([("Symbol", symbol), ("Next expiration", nxt or "none after today")])
    lines.append("")
    noun = "expiration" if len(listed) == 1 else "expirations"
    lines.append(f"{len(listed)} {noun} listed, earliest first:")
    shown = listed if show_all else listed[:EXPIRATION_ROWS]
    lines.extend(f"{value}  {_strike_count(strikes)}" for value, strikes in shown)
    if len(listed) > len(shown):
        lines.append(f"... {len(listed) - len(shown)} more (use --all)")
    return lines


def _symbol_arg(text: Any) -> str | None:
    """``text`` as an upper-case SYMBOL, or None when it does not match ``SYMBOL_PATTERN``.

    Surrounding whitespace is removed; a space inside, an empty value or one
    without a letter or digit ("." or "..") is rejected.
    """
    if not isinstance(text, str):
        return None
    value = text.strip()
    if not _SYMBOL.fullmatch(value) or not any(ch.isalnum() for ch in value):
        return None
    return value.upper()


# ── command line ────────────────────────────────────────────────────


def _version() -> str:
    from . import __version__

    return __version__


def _expiration_arg(text: str) -> str:
    # The rejected value is not echoed: a key pasted by mistake must not be printed.
    if text.strip().lower() == NEXT:
        return NEXT
    if _parse_date(text) is None:
        raise argparse.ArgumentTypeError("expected next or YYYY-MM-DD")
    return text


def _top_arg(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a whole number") from None
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


# The type functions below never echo the rejected text: a key pasted by mistake must not be printed.


def _finite_arg(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a number") from None
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError("expected a finite number")
    return value


def _positive_arg(text: str) -> float:
    value = _finite_arg(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def _non_negative_arg(text: str) -> float:
    value = _finite_arg(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _whole_arg(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"expected a whole number from {low} to {high}") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be from {low} to {high}")
        return value

    return parse


def _words_arg(*words: str):
    def parse(text: str) -> str:
        value = text.strip().lower()
        if value not in words:
            raise argparse.ArgumentTypeError(f"expected {' or '.join(words)}")
        return value

    return parse


def _date_arg(text: str) -> str:
    if _parse_date(text) is None:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return text


class _Parser(argparse.ArgumentParser):
    """An argument parser whose errors never repeat the rejected values.

    argparse quotes unknown arguments and invalid choices back to the user, so
    ``flashalpha levels AAPL --api-key SECRET`` would print the key. These
    messages are replaced by fixed text.
    """

    def error(self, message: str) -> Any:  # type: ignore[override]
        if message.startswith("unrecognized arguments"):
            message = f"unrecognized arguments (there is no --api-key flag; the key is read from {ENV_KEY})"
        elif "invalid choice" in message:
            message = f"invalid command (choose from {', '.join(COMMANDS)})"
        elif message.startswith("ambiguous option"):
            message = "ambiguous option (write the option name in full, e.g. --expiration, --strike, --json)"
        elif "ignored explicit argument" in message:
            # ``--json=VALUE`` or ``--version=VALUE``: argparse would quote VALUE.
            message = f"{message.split(':', 1)[0]}: takes no value"
        # Any other message that quotes a value has the value removed.
        message = re.sub(r"'[^']*'", "'***'", message)
        return super().error(message)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="flashalpha",
        description=(
            "Options analytics from the FlashAlpha API: gamma exposure (GEX) and key levels "
            "(call wall, put wall, gamma flip), stock quotes, listed option expirations, "
            "Black-Scholes Greeks, implied volatility and your account quota on a Free key; max pain on the Basic plan; the unusual options "
            "flow feed on the Alpha plan (flow --summary on Growth). "
            f"Set {ENV_KEY} to your API key (free key at {SIGNUP_URL})."
        ),
        epilog=f"Docs: {DOCS_URL}",
    )
    parser.add_argument("--version", action="version", version=f"flashalpha {_version()}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    gex = sub.add_parser(
        "gex",
        help="gamma exposure by strike for one expiration (Free)",
        description=(
            "Gamma exposure (GEX) by strike for one expiration. --expiration next uses the "
            "first listed expiry after today's New York date: 2 requests. A date uses 1 request. "
            "Free for single stocks such as AAPL. A same-day expiry and full-chain GEX need Growth."
        ),
    )
    gex.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    gex.add_argument(
        "--expiration", "--expiry", dest="expiration", type=_expiration_arg, default=NEXT,
        metavar="next|YYYY-MM-DD", help="expiration to show (default: next)",
    )
    gex.add_argument("--top", type=_top_arg, default=10, metavar="N",
                     help="strikes with the largest absolute net GEX to list (default 10)")
    gex.add_argument("--json", action="store_true", help="print the raw API response as JSON")

    levels = sub.add_parser(
        "levels",
        help="call wall, put wall, gamma flip and other key levels (Free)",
        description=(
            "Key levels from options exposure: call and put walls, gamma flip with its status, "
            "max gamma strikes, highest OI strike, 0DTE magnet. 1 request. Free for single "
            "stocks such as AAPL; ETFs and indexes need Basic."
        ),
    )
    levels.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    levels.add_argument("--json", action="store_true", help="print the raw API response as JSON")

    quote = sub.add_parser(
        "quote",
        help="stock quote: bid, ask, mid and spread (Free)",
        description=(
            "Latest stock quote from GET /stockquote/{ticker}: bid, ask, mid, the spread (ask "
            "minus bid) and the quote time. lastPrice equals mid on this path; it is not a "
            "last-trade price. 1 request. Free for single stocks such as AAPL; ETFs and "
            "indexes need Basic."
        ),
    )
    quote.add_argument("symbol", help="stock symbol, e.g. AAPL")
    quote.add_argument("--json", action="store_true",
                       help="print the API response as JSON, endpoint_version and data_as_of included")

    expirations = sub.add_parser(
        "expirations",
        help="listed option expirations and the next one (Free)",
        description=(
            "Listed option expirations from GET /v1/options/{ticker}, earliest first, with the "
            "strike count of each, and the next expiration: the first listed expiry after "
            "today's New York date, the one the Free gex command can use. 1 request. Free for "
            "single stocks such as AAPL; ETFs and indexes need Basic."
        ),
    )
    expirations.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    expirations.add_argument("--all", action="store_true",
                             help=f"list every expiration (default: the first {EXPIRATION_ROWS})")
    expirations.add_argument("--json", action="store_true", help="print the API response as JSON")

    def contract(cmd: argparse.ArgumentParser, last: str, metavar: str, last_help: str) -> None:
        cmd.add_argument("--spot", type=_positive_arg, required=True, metavar="S",
                         help="underlying spot price (> 0)")
        cmd.add_argument("--strike", type=_positive_arg, required=True, metavar="K",
                         help="strike price (> 0)")
        cmd.add_argument("--dte", type=_non_negative_arg, required=True, metavar="D",
                         help="days to expiration (0 or more)")
        cmd.add_argument(f"--{last}", type=_positive_arg, required=True, metavar=metavar,
                         help=last_help)
        cmd.add_argument("--type", type=_words_arg("call", "put"), default="call", metavar="call|put",
                         help="option type (default call)")
        cmd.add_argument("--r", type=_finite_arg, default=None, metavar="R",
                         help="risk-free rate, annualised (API default 0.045)")
        cmd.add_argument("--q", type=_finite_arg, default=None, metavar="Q",
                         help="dividend yield, annualised (API default 0.013)")
        cmd.add_argument("--json", action="store_true", help="print the raw API response as JSON")

    greeks = sub.add_parser(
        "greeks",
        help="Black-Scholes Greeks of one option (Free)",
        description=(
            "Black-Scholes-Merton theoretical price and Greeks (first, second and third order) "
            "for the inputs you give. No market data, no SYMBOL. 1 request. Free."
        ),
    )
    contract(greeks, "sigma", "V", "implied volatility, annualised (> 0, 0.25 is 25%%)")

    iv = sub.add_parser(
        "iv",
        help="implied volatility from an option price (Free)",
        description=(
            "Implied volatility solved from an option price and the inputs you give. No SYMBOL. "
            "1 request. Free. Exits 1 when the price is outside the arbitrage-free range (422)."
        ),
    )
    contract(iv, "price", "P", "option price, e.g. the mid (> 0)")

    account = sub.add_parser(
        "account",
        help="your plan and today's request quota (Free)",
        description=(
            "Your plan, daily request limit, requests used today, requests remaining and when "
            "the quota resets. Never prints email or user_id. No SYMBOL. 1 request. Free."
        ),
    )
    account.add_argument("--json", action="store_true",
                         help="print the API response as JSON, without email and user_id")

    maxpain = sub.add_parser(
        "maxpain",
        help="max pain, pin probability and dealer alignment (Basic plan)",
        description=(
            "Max pain strike, distance from spot, put/call OI ratio, pin probability, dealer "
            "alignment with gamma flip and walls, and max pain by expiration. 1 request. "
            "Needs the Basic plan or higher."
        ),
    )
    maxpain.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    maxpain.add_argument("--expiration", "--expiry", dest="expiration", type=_date_arg, default=None,
                         metavar="YYYY-MM-DD", help="one expiration (default: the full chain)")
    maxpain.add_argument("--json", action="store_true", help="print the raw API response as JSON")

    flow = sub.add_parser(
        "flow",
        help="unusual options flow signals (Alpha plan; --summary Growth)",
        description=(
            "Scored unusual options flow (blocks and sweeps) for one underlying, highest score "
            "first: GET /v1/flow/signals/{symbol}, needs the Alpha plan. --summary prints flow "
            "direction and live GEX instead: GET /v1/flow/summary/{symbol}, needs the Growth "
            "plan. 1 request."
        ),
    )
    flow.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    flow.add_argument("--summary", action="store_true",
                      help="flow direction, live GEX and its shift (Growth plan)")
    flow.add_argument("--min-score", type=_whole_arg(0, 100), default=None, metavar="N",
                      help="drop signals scored below N (0-100)")
    flow.add_argument("--structure", type=_words_arg("block", "sweep"), default=None,
                      metavar="block|sweep", help="only blocks or only sweeps")
    flow.add_argument("--window-minutes", type=_whole_arg(1, 10080), default=None, metavar="N",
                      help="look-back window in minutes (1-10080, API default 240)")
    flow.add_argument("--limit", type=_whole_arg(1, 500), default=None, metavar="N",
                      help=f"signals to list (1-500, default {FLOW_LIMIT})")
    flow.add_argument("--expiry", "--expiration", dest="expiry", type=_date_arg, default=None,
                      metavar="YYYY-MM-DD", help="one expiration (default: all)")
    flow.add_argument("--json", action="store_true",
                      help="print the raw API response as JSON (the signals feed adds intent, "
                           "conviction and tags)")
    return parser


def _redact(text: Any, key: str) -> str:
    """``text`` with the API key (and its escaped form) replaced by ``***``."""
    out = str(text)
    if key:
        for form in {key, repr(key)[1:-1]}:
            out = out.replace(form, "***")
    return out


def _redact_json(value: Any, key: str) -> Any:
    """``value`` with the API key replaced by ``***`` in every string and field name."""
    if isinstance(value, str):
        return _redact(value, key)
    if isinstance(value, dict):
        return {_redact(k, key) if isinstance(k, str) else k: _redact_json(v, key) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_json(v, key) for v in value]
    return value


def _json_text(resp: Any, key: str) -> str:
    """The response as JSON, redacted before serialisation so the output stays valid JSON."""
    return json.dumps(_redact_json(resp, key), indent=2)


def _print(stream: TextIO, text: str, key: str) -> None:
    print(_redact(text, key), file=stream)


def _one_line(text: Any, limit: int = 300) -> str:
    """API text as one bounded line: line breaks become spaces, other control characters are dropped."""
    flat = " ".join(str(text).split())
    flat = "".join(ch for ch in flat if ch.isprintable())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _unexpected(resp: Any, err: TextIO) -> bool:
    """True (and an error printed) when a response is not a JSON object."""
    if isinstance(resp, dict):
        return False
    print(f"error: unexpected response from the FlashAlpha API ({type(resp).__name__})", file=err)
    return True


def _plain(value: Any, limit: int = 200) -> str | None:
    """``value`` when it is short printable text, else None."""
    if isinstance(value, str) and value and value.isprintable() and len(value) <= limit:
        return value
    return None


def _try_instead(exc: TierRestrictedError) -> str | None:
    """The ``try_instead`` path of a Free-plan 403, when it is a plain API path.

    The same call on a Free single stock: a ``/v1/`` path, or ``/stockquote/``
    for ``quote``. Anything else (a full URL, another host) is left out.
    """
    body = exc.response if isinstance(exc.response, dict) else {}
    hint = _plain(body.get("try_instead"))
    return hint if hint and hint.startswith(("/v1/", "/stockquote/")) else None


def _tier_message(exc: TierRestrictedError, plan: str | None = None) -> str:
    """One line for a 403: the plan the API names, else ``plan`` (the command's own plan)."""
    plan = _plain(exc.required_plan, 40) or plan
    current = _plain(exc.current_plan, 40)
    text = f"error: this request needs the {plan} plan or higher (403)." if plan else (
        "error: this request needs a higher plan (403)."
    )
    if current:
        text += f" Your plan: {current}."
    hint = _try_instead(exc)
    if hint:
        text += f" Try instead: {hint}"
    return f"{text} Plans: {SIGNUP_URL}"


def _command_plan(args: argparse.Namespace) -> str | None:
    """The plan a command needs, for a 403 whose body names none."""
    if args.command == "maxpain":
        return "Basic"
    if args.command == "flow":
        return "Growth" if args.summary else "Alpha"
    if args.command in ("quote", "expirations"):
        # Free endpoints: a 403 comes from the symbol. Futures (=F) need Growth;
        # ETFs and indexes need Basic. The API's own required_plan wins.
        symbol = _symbol_arg(args.symbol) or ""
        return "Growth" if symbol.endswith("=F") else "Basic"
    return None


def _emit(resp: Any, args: argparse.Namespace, formatter: Any, out: TextIO, err: TextIO, key: str) -> int:
    """Print a response as text, or as redacted JSON with ``--json``."""
    if _unexpected(resp, err):
        return EXIT_ERROR
    # Redact before formatting: the formatters shorten long values, and a key cut in
    # two by that would no longer match when the printed text is redacted.
    resp = _redact_json(resp, key)
    if args.json:
        print(_json_text(resp, key), file=out)
    else:
        _print(out, formatter(resp), key)
    return EXIT_OK


def _run_contract(args: argparse.Namespace, client: FlashAlpha, out: TextIO, err: TextIO, key: str) -> int:
    """``greeks``, ``iv`` and ``account``: commands without a SYMBOL."""
    if args.command == "account":
        resp = client.account()
        if isinstance(resp, dict):
            resp = _public_account(resp)
        return _emit(resp, args, format_account, out, err, key)
    common = {"spot": args.spot, "strike": args.strike, "dte": args.dte, "type": args.type,
              "r": args.r, "q": args.q}
    if args.command == "greeks":
        return _emit(client.greeks(sigma=args.sigma, **common), args, format_greeks, out, err, key)
    return _emit(client.iv(price=args.price, **common), args, format_iv, out, err, key)


def _run_expirations(
    args: argparse.Namespace, client: FlashAlpha, symbol: str, out: TextIO, err: TextIO, key: str
) -> int:
    """``expirations``: 1 request. No listed expiration at all exits 1, also with ``--json``."""
    meta = client.options(symbol)
    if _unexpected(meta, err):
        return EXIT_ERROR
    meta = _redact_json(meta, key)
    if args.json:
        print(_json_text(meta, key), file=out)
    if not _listed_expirations(meta):
        _print(err, f"No expirations listed for {symbol}", key)
        return EXIT_ERROR
    if not args.json:
        lines = format_expirations(meta, datetime.now(timezone.utc), show_all=args.all)
        _print(out, "\n".join(lines), key)
    return EXIT_OK


def _run(args: argparse.Namespace, client: FlashAlpha, out: TextIO, err: TextIO, key: str = "") -> int:
    if args.command in ("greeks", "iv", "account"):
        return _run_contract(args, client, out, err, key)
    symbol = args.symbol.strip().upper()
    if args.command == "quote":
        return _emit(client.stock_quote(symbol), args, lambda r: "\n".join(format_quote(r)), out, err, key)
    if args.command == "expirations":
        return _run_expirations(args, client, symbol, out, err, key)
    if args.command == "maxpain":
        resp = client.max_pain(symbol, expiration=args.expiration)
        return _emit(resp, args, format_max_pain, out, err, key)
    if args.command == "flow":
        if args.summary:
            resp = client.flow_summary(symbol, expiry=args.expiry)
            return _emit(resp, args, format_flow_summary, out, err, key)
        resp = client.flow_signals(
            symbol,
            min_score=args.min_score,
            structure=args.structure,
            window_minutes=args.window_minutes,
            limit=FLOW_LIMIT if args.limit is None else args.limit,
            expiry=args.expiry,
        )
        return _emit(resp, args, format_flow_signals, out, err, key)
    if args.command == "levels":
        resp = client.exposure_levels(symbol)
        if _unexpected(resp, err):
            return EXIT_ERROR
        if args.json:
            print(_json_text(resp, key), file=out)
        else:
            _print(out, format_levels(resp), key)
        return EXIT_OK

    expiry = args.expiration
    if expiry == NEXT:
        today = _market_today(datetime.now(timezone.utc))
        meta = client.options(symbol)
        if _unexpected(meta, err):
            return EXIT_ERROR
        expiry = next_expiry(meta, today)
        if expiry is None:
            _print(
                err,
                f"error: GET /v1/options/{symbol} lists no expiration after {today} (New York date), "
                "so there is no next expiration. Pass --expiration YYYY-MM-DD to choose one.",
                key,
            )
            return EXIT_USAGE
    resp = client.gex(symbol, expiration=expiry)
    if _unexpected(resp, err):
        return EXIT_ERROR
    if args.json:
        print(_json_text(resp, key), file=out)
    else:
        _print(out, format_gex(resp, expiry, args.top), key)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Run the ``flashalpha`` command line and return its exit code.

    ``argv`` defaults to ``sys.argv[1:]``. Commands: ``levels``, ``gex``,
    ``quote``, ``expirations``, ``greeks``, ``iv``, ``account`` (Free),
    ``maxpain`` (Basic), ``flow`` (Alpha; ``flow --summary`` Growth). Exit
    codes: 0 success, 1 API or network error (a 403 names the plan the
    command needs) or no expiration listed for ``expirations``, 2 usage error
    (including a number out of range or, for ``quote`` and ``expirations``, a
    SYMBOL that does not match ``SYMBOL_PATTERN``, before any request), missing
    ``FLASHALPHA_API_KEY``, or no listed expiration after today for
    ``gex --expiration next``.
    """
    out, err = sys.stdout, sys.stderr
    parser = _parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:  # --help, --version and usage errors
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    if not args.command:
        parser.print_help(err)
        return EXIT_USAGE
    symbol = getattr(args, "symbol", None)
    if symbol is not None and not symbol.strip():
        print("error: SYMBOL must not be empty", file=err)
        return EXIT_USAGE
    if args.command in ("quote", "expirations") and _symbol_arg(symbol) is None:
        # The rejected value is not echoed: a key pasted by mistake must not be printed.
        print(BAD_SYMBOL_TEXT, file=err)
        return EXIT_USAGE
    if args.command == "flow" and args.summary and any(
        getattr(args, name) is not None for name in ("min_score", "structure", "window_minutes", "limit")
    ):
        print("error: flow --summary takes only --expiry and --json", file=err)
        return EXIT_USAGE

    raw_key = os.environ.get(ENV_KEY, "")
    key = raw_key.strip()
    if not key:
        print(MISSING_KEY_TEXT, file=err)
        return EXIT_USAGE
    if not (key.isascii() and key.isprintable()):
        # Such a key cannot be sent in an HTTP header; fail before any request
        # instead of showing a traceback.
        print(f"error: {ENV_KEY} holds characters an API key cannot contain", file=err)
        return EXIT_USAGE

    try:
        return _run(args, FlashAlpha(key), out, err, key)
    except AuthenticationError:
        print(AUTH_FAILED_TEXT, file=err)
    except TierRestrictedError as exc:
        _print(err, _tier_message(exc, _command_plan(args)), key)
    except (NotFoundError, RateLimitError) as exc:
        _print(err, f"error: {_one_line(_redact(exc, key))} ({exc.status_code})", key)
    except FlashAlphaError as exc:
        if args.command == "iv" and exc.status_code == 422:
            _print(err, IV_422_TEXT, key)
            return EXIT_ERROR
        status = f" (HTTP {exc.status_code})" if exc.status_code else ""
        _print(err, f"error: FlashAlpha API error{status}: {_one_line(_redact(exc, key))}", key)
    except ZoneInfoNotFoundError:
        print(f"error: no time zone data for {MARKET_TZ}; run: pip install tzdata", file=err)
    except requests.RequestException as exc:
        # Messages of some requests errors repeat header values; redact the key (the
        # stripped one sent in the header, and the raw one) before the line is cut short.
        detail = _redact(_redact(exc, raw_key), key)
        _print(err, f"error: could not reach the FlashAlpha API: {type(exc).__name__}: {_one_line(detail)}", key)
    except KeyboardInterrupt:
        return 130
    return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
