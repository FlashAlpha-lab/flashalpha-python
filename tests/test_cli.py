"""Offline tests for the ``flashalpha`` command line.

Every response here is Sample data: synthetic values, not market data. Most
tests replace the client with a fake in ``flashalpha.cli``; the HTTP tests use
the real client with ``responses``. Any attempt to open a socket fails the test.
"""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import responses

import flashalpha
from flashalpha import cli
from flashalpha.exceptions import (
    AuthenticationError,
    FlashAlphaError,
    NotFoundError,
    RateLimitError,
    ServerError,
    TierRestrictedError,
)

BASE = "https://lab.flashalpha.com"
SENTINEL_KEY = "fa_test_SENTINEL_9f3c1e7b"
WRONG_KEY = "fa_test_WRONG_51d0c2aa"

# Fixed dates: the CLI clock is frozen to TODAY at 12:00 UTC (07:00 in New York).
YESTERDAY = "2027-01-05"
TODAY = "2027-01-06"
TOMORROW = "2027-01-07"
NEXT_WEEK = "2027-01-13"

# Sample data: synthetic option chain metadata, expirations deliberately unsorted.
SAMPLE_CHAIN = {
    "symbol": "AAPL",
    "expirations": [
        {"expiration": YESTERDAY, "strikes": [240.0, 250.0]},
        {"expiration": NEXT_WEEK, "strikes": [240.0, 250.0]},
        {"expiration": TODAY, "strikes": [240.0, 250.0]},
        {"expiration": TOMORROW, "strikes": [240.0, 245.0, 250.0, 255.0]},
    ],
    "expiration_count": 4,
}

# Sample data: synthetic GEX response for one expiry.
SAMPLE_GEX = {
    "symbol": "AAPL",
    "underlying_price": 251.375,
    "as_of": "2027-01-06T15:30:00Z",
    "gamma_flip": 246.5,
    "gamma_flip_status": "available",
    "net_gex": 412500000,
    "net_gex_label": "positive",
    "strikes": [
        {"strike": 230.0, "call_gex": 500000, "put_gex": -900000, "net_gex": -400000},
        {"strike": 240.0, "call_gex": 1000000, "put_gex": -3000000, "net_gex": -2000000},
        {"strike": 245.0, "call_gex": 38200000, "put_gex": -51700000, "net_gex": -13500000},
        {"strike": 250.0, "call_gex": 96400000, "put_gex": -42100000, "net_gex": 54300000},
        {"strike": 252.5, "call_gex": 71800000, "put_gex": -9600000, "net_gex": 62200000},
        {"strike": 260.0, "call_gex": None, "put_gex": None, "net_gex": None},
        {"strike": 300.0, "call_gex": 900000000, "put_gex": -1000000, "net_gex": 899000000},
    ],
}

# Sample data: synthetic key levels with null walls and no flip.
SAMPLE_LEVELS = {
    "symbol": "AAPL",
    "underlying_price": 251.375,
    "as_of": "2027-01-06T15:30:00Z",
    "levels": {
        "gamma_flip": None,
        "gamma_flip_status": "no_boundary",
        "call_wall": None,
        "put_wall": None,
        "max_positive_gamma": 255.0,
        "max_negative_gamma": 245.0,
        "highest_oi_strike": 250.0,
        "zero_dte_magnet": None,
    },
}


# Sample data: synthetic Black-Scholes Greeks (round numbers, not a computed result).
SAMPLE_GREEKS = {
    "inputs": {"spot": 90.0, "strike": 95.0, "dte": 20.0, "sigma": 0.3, "type": "put",
               "risk_free_rate": 0.01, "dividend_yield": 0.0},
    "theoretical_price": 6.25,
    "first_order": {"delta": -0.7, "gamma": 0.04, "theta": -0.03, "vega": 0.09, "rho": -0.06},
    "second_order": {"vanna": 0.5, "charm": -0.002, "vomma": 0.3, "dual_delta": 0.8},
    "third_order": {"speed": -0.001, "zomma": 0.02, "color": 0.004, "ultima": -2.0},
    "additional": {"lambda": -10.0, "veta": 0.5},
}

# Sample data: synthetic implied volatility.
SAMPLE_IV = {
    "inputs": {"spot": 90.0, "strike": 95.0, "dte": 20.0, "price": 6.25, "type": "put",
               "risk_free_rate": 0.045, "dividend_yield": 0.013},
    "implied_volatility": 0.3125,
    "implied_volatility_pct": 31.25,
}

# Sample data: a synthetic account, with the personal fields the CLI must never print.
SAMPLE_EMAIL = "sample.person@example.com"
SAMPLE_USER_ID = "00000000-0000-4000-8000-000000000042"
SAMPLE_ACCOUNT = {
    "user_id": SAMPLE_USER_ID,
    "email": SAMPLE_EMAIL,
    "plan": "basic",
    "chart_plan": "basic",
    "daily_limit": "250",
    "usage_today": 17,
    "remaining": "233",
    "resets_at": "2027-01-07T00:00:00Z",
}

# Sample data: synthetic max pain, 7 expirations listed out of order.
SAMPLE_MAX_PAIN = {
    "symbol": "AAPL",
    "underlying_price": 251.375,
    "as_of": "2027-01-06T15:30:00Z",
    "max_pain_strike": 247.5,
    "distance": {"absolute": 3.875, "percent": 1.54, "direction": "above"},
    "signal": "neutral",
    "expiration": "2027-01-08",
    "put_call_oi_ratio": 0.875,
    "pain_curve": [{"strike": 247.5, "call_pain": 1, "put_pain": 2, "total_pain": 3}],
    "max_pain_by_expiration": [
        {"expiration": "2027-03-19", "max_pain_strike": 240.0, "dte": 72, "total_oi": 400000},
        {"expiration": "2027-01-08", "max_pain_strike": 247.5, "dte": 2, "total_oi": 1250000},
        {"expiration": "2027-06-18", "max_pain_strike": 235.0, "dte": 163, "total_oi": 300000},
        {"expiration": "2027-01-15", "max_pain_strike": 245.0, "dte": 9, "total_oi": 800000},
        {"expiration": "2027-02-19", "max_pain_strike": 242.5, "dte": 44, "total_oi": 600000},
        {"expiration": "2028-01-21", "max_pain_strike": 230.0, "dte": 380, "total_oi": 200000},
        {"expiration": "2027-01-22", "max_pain_strike": 245.0, "dte": 16, "total_oi": 500000},
    ],
    "dealer_alignment": {
        "alignment": "converging",
        "description": "Sample description with a bullish and bearish word that must not print.",
        "gamma_flip": 248.0,
        "call_wall": 260.0,
        "put_wall": 240.0,
    },
    "regime": "positive_gamma",
    "pin_probability": 64,
}

# Sample data: synthetic unusual-flow signals.
SAMPLE_SIGNALS = {
    "symbol": "AAPL",
    "as_of": "2027-01-06T16:30:00Z",
    "window_minutes": 240,
    "expiry": None,
    "underlying_price": 251.375,
    "chain": {"call_wall": 260.0, "put_wall": 240.0, "max_pain": 247.5, "gamma_flip": 248.0},
    "count": 2,
    "signals": [
        {"ts": "2027-01-06T15:58:12Z", "expiry": "2027-01-15", "strike": 255.0, "right": "C",
         "side": "buy", "price": 3.5, "size": 1500, "premium": 525000.0, "dte": 9,
         "structure": "sweep", "aggressor": "above_ask", "open_close_bias": "opening_bias",
         "intent": "bullish", "score": 91, "conviction": "high", "tags": ["sweep", "opening", "golden"]},
        {"ts": "2027-01-06T15:12:40Z", "expiry": "2027-02-19", "strike": 240.0, "right": "P",
         "side": "mid", "price": 4.25, "size": 800, "premium": 340000.0, "dte": 44,
         "structure": "block", "aggressor": "mid", "open_close_bias": "unknown",
         "intent": "neutral", "score": 55, "conviction": "medium", "tags": ["block"]},
    ],
}

# Sample data: synthetic flow summary whose shift is null (settled GEX was zero).
SAMPLE_FLOW_SUMMARY = {
    "symbol": "AAPL",
    "as_of": "2027-01-06T16:30:00Z",
    "underlying_price": 251.375,
    "expiry": None,
    "flow_direction": "regime_flip",
    "intraday_oi_delta": 4100,
    "contracts_with_flow": 912,
    "contracts_total": 3456,
    "live_gex": -125000000,
    "flow_gex_pct_shift": None,
}


# Sample data: a synthetic stock quote with the response envelope every JSON answer carries.
SAMPLE_QUOTE = {
    "ticker": "AAPL",
    "bid": 240.0,
    "ask": 240.2,
    "mid": 240.1,
    "lastPrice": 240.1,
    "lastUpdate": "2027-01-06T15:30:00Z",
    "endpoint_version": "2030.01.01",
    "data_as_of": {"node": "sample", "equity_feed": "2027-01-06T15:30:00Z", "oi_feed": None},
}


class FakeClient:
    """Stands in for ``FlashAlpha``: records calls, returns Sample data or raises."""

    instances: list = []
    raise_exc: Exception | None = None

    def __init__(self, api_key, **kwargs):
        self.api_key = api_key
        self.calls = []
        FakeClient.instances.append(self)

    def _answer(self, name, value, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if FakeClient.raise_exc is not None:
            raise FakeClient.raise_exc
        return value

    def options(self, ticker):
        return self._answer("options", SAMPLE_CHAIN, ticker)

    def gex(self, symbol, *, expiration=None, min_oi=None):
        return self._answer("gex", SAMPLE_GEX, symbol, expiration=expiration)

    def exposure_levels(self, symbol):
        return self._answer("exposure_levels", SAMPLE_LEVELS, symbol)

    def stock_quote(self, ticker):
        return self._answer("stock_quote", SAMPLE_QUOTE, ticker)

    def greeks(self, *, spot, strike, dte, sigma, type="call", r=None, q=None):
        return self._answer("greeks", SAMPLE_GREEKS, spot=spot, strike=strike, dte=dte, sigma=sigma,
                            type=type, r=r, q=q)

    def iv(self, *, spot, strike, dte, price, type="call", r=None, q=None):
        return self._answer("iv", SAMPLE_IV, spot=spot, strike=strike, dte=dte, price=price,
                            type=type, r=r, q=q)

    def account(self):
        return self._answer("account", dict(SAMPLE_ACCOUNT))

    def max_pain(self, symbol, *, expiration=None):
        return self._answer("max_pain", SAMPLE_MAX_PAIN, symbol, expiration=expiration)

    def flow_signals(self, symbol, *, min_score=None, intent=None, structure=None,
                     window_minutes=None, limit=None, expiry=None):
        return self._answer("flow_signals", SAMPLE_SIGNALS, symbol, min_score=min_score, structure=structure,
                            window_minutes=window_minutes, limit=limit, expiry=expiry)

    def flow_summary(self, symbol, *, expiry=None):
        return self._answer("flow_summary", SAMPLE_FLOW_SUMMARY, symbol, expiry=expiry)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a CLI test tried to open a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _frozen_clock(moment):
    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    return _FrozenDatetime


@pytest.fixture
def clock(monkeypatch):
    """Freeze the CLI clock; call it with a UTC datetime to move it."""

    def set_to(moment):
        monkeypatch.setattr(cli, "datetime", _frozen_clock(moment))

    set_to(datetime(2027, 1, 6, 12, 0, tzinfo=timezone.utc))
    return set_to


@pytest.fixture
def fake(monkeypatch, clock):
    FakeClient.instances = []
    FakeClient.raise_exc = None
    monkeypatch.setattr(cli, "FlashAlpha", FakeClient)
    monkeypatch.setenv("FLASHALPHA_API_KEY", SENTINEL_KEY)
    yield FakeClient
    FakeClient.raise_exc = None


def run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _table_rows(text):
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith("Strike")) + 1
    return [line.split() for line in lines[start:] if line.strip()]


def _value(text, label):
    """The value printed after ``label:`` in a report."""
    for line in text.splitlines():
        if line.startswith(label + ":"):
            return line[len(label) + 1:].strip()
    raise AssertionError(f"no {label!r} line in:\n{text}")


# ── next_expiration ─────────────────────────────────────────────────


# Sample data: expirations around a New York evening.
EVENING_META = {
    "symbol": "AAPL",
    "expirations": [
        {"expiration": "2027-01-15"},
        {"expiration": "2027-01-07"},
        {"expiration": "2027-01-08"},
    ],
}


def test_next_expiration_uses_the_new_york_date_not_the_utc_date():
    # 2027-01-08 02:30 UTC is 2027-01-07 21:30 in New York (EST, UTC-5).
    now = datetime(2027, 1, 8, 2, 30, tzinfo=timezone.utc)
    assert now.date().isoformat() == "2027-01-08"
    # The expiry after the New York date (01-07) is 01-08; after the UTC date it would be 01-15.
    assert cli.next_expiration(EVENING_META, now) == "2027-01-08"


def test_next_expiration_new_york_evening_in_summer_time():
    # 2027-07-09 01:30 UTC is 2027-07-08 21:30 in New York (EDT, UTC-4).
    meta = {"expirations": [{"expiration": "2027-07-16"}, {"expiration": "2027-07-09"}, {"expiration": "2027-07-08"}]}
    assert cli.next_expiration(meta, datetime(2027, 7, 9, 1, 30, tzinfo=timezone.utc)) == "2027-07-09"


def test_next_expiration_naive_now_is_utc():
    assert cli.next_expiration(EVENING_META, datetime(2027, 1, 8, 2, 30)) == "2027-01-08"


def test_next_expiration_skips_todays_expiry():
    # 12:00 UTC is 07:00 in New York on the same date.
    now = datetime(2027, 1, 6, 12, 0, tzinfo=timezone.utc)
    assert cli.next_expiration(SAMPLE_CHAIN, now) == TOMORROW


def test_next_expiration_only_past_or_today_is_none():
    now = datetime(2027, 1, 6, 12, 0, tzinfo=timezone.utc)
    meta = {"expirations": [{"expiration": YESTERDAY}, {"expiration": TODAY}]}
    assert cli.next_expiration(meta, now) is None
    assert cli.next_expiration({"expirations": []}, now) is None
    assert cli.next_expiration({}, now) is None


def test_next_expiration_handles_unsorted_input():
    now = datetime(2027, 1, 6, 12, 0, tzinfo=timezone.utc)
    meta = {"expirations": [{"expiration": d} for d in ("2027-03-19", "2027-01-08", "2027-02-19", "2027-01-15")]}
    assert cli.next_expiration(meta, now) == "2027-01-08"


def test_next_expiration_defaults_to_the_current_time(clock):
    clock(datetime(2027, 1, 8, 2, 30, tzinfo=timezone.utc))
    assert cli.next_expiration(EVENING_META) == "2027-01-08"


def test_next_expiration_is_public_and_documented():
    assert "next_expiration" in cli.__all__
    assert "New York" in cli.next_expiration.__doc__


# ── next_expiry (date-based helper) ─────────────────────────────────


def test_next_expiry_skips_today_and_past_dates():
    assert cli.next_expiry(SAMPLE_CHAIN["expirations"], TODAY) == TOMORROW
    assert cli.next_expiry([YESTERDAY, TODAY, NEXT_WEEK, TOMORROW], TODAY) == TOMORROW
    assert cli.next_expiry(SAMPLE_CHAIN, TODAY) == TOMORROW


def test_next_expiry_ignores_malformed_dates():
    rows = [
        {"expiration": "2027-01-15"}, {"expiration": "2027-01-08"},
        {"expiration": "2027-01-06"}, {"expiration": "2027-1-7"},
        {"expiration": "not-a-date"}, {"expiration": None}, 42,
    ]
    assert cli.next_expiry(rows, "2027-01-06") == "2027-01-08"
    assert cli.next_expiry(rows, "2027-01-15") is None
    assert cli.next_expiry({"expirations": 3}, TODAY) is None


def test_next_expiry_rejects_bad_today():
    with pytest.raises(ValueError):
        cli.next_expiry([TOMORROW], "06/01/2027")


# ── format_gex ──────────────────────────────────────────────────────


def test_format_gex_header_and_full_rows():
    text = cli.format_gex(SAMPLE_GEX, TOMORROW, top=3)
    assert _value(text, "Symbol") == "AAPL"
    assert _value(text, "Expiration") == TOMORROW
    assert _value(text, "Underlying price") == "251.375"
    assert _value(text, "Net GEX") == "$412,500,000"
    assert _value(text, "Gamma flip") == "246.50 (available)"
    assert _value(text, "As of") == "2027-01-06T15:30:00Z"
    # Strike, call GEX, put GEX, net GEX: each amount in its own column.
    assert _table_rows(text) == [
        ["250.00", "$96,400,000", "-$42,100,000", "$54,300,000"],
        ["252.50", "$71,800,000", "-$9,600,000", "$62,200,000"],
        ["300.00", "$900,000,000", "-$1,000,000", "$899,000,000"],
    ]


def test_format_gex_top_picks_largest_absolute_net_gex_in_strike_order():
    text = cli.format_gex(SAMPLE_GEX, TOMORROW, top=4)
    # |net|: 300 > 252.5 > 250 > 245 (negative, -13.5M) > 240 > 230; printed by strike.
    assert [row[0] for row in _table_rows(text)] == ["245.00", "250.00", "252.50", "300.00"]
    assert "4 of 7 strikes with the largest absolute net GEX, in strike order" in text


def test_format_gex_negative_net_gex_ranks_by_size():
    resp = dict(SAMPLE_GEX, strikes=[
        {"strike": 240.0, "call_gex": 1, "put_gex": -90000001, "net_gex": -90000000},
        {"strike": 250.0, "call_gex": 5000000, "put_gex": 0, "net_gex": 5000000},
        {"strike": 260.0, "call_gex": 7000000, "put_gex": 0, "net_gex": 7000000},
    ])
    assert [row[0] for row in _table_rows(cli.format_gex(resp, TOMORROW, top=2))] == ["240.00", "260.00"]


def test_format_gex_default_top_is_10_and_nulls_print_na():
    text = cli.format_gex(SAMPLE_GEX, TOMORROW)
    rows = _table_rows(text)
    assert [row[0] for row in rows] == ["230.00", "240.00", "245.00", "250.00", "252.50", "260.00", "300.00"]
    assert rows[5] == ["260.00", "n/a", "n/a", "n/a"]


def test_format_gex_default_top_keeps_the_10_largest_of_more_strikes():
    # Sample data: 13 strikes. The largest |net| is the negative 200; 201 and the two tiny top
    # strikes are the three smallest, so the default 10 leave them out.
    rows = [{"strike": float(s), "call_gex": s * 1000, "put_gex": 0, "net_gex": s * 1000} for s in range(201, 211)]
    rows += [
        {"strike": 212.0, "call_gex": 2, "put_gex": 0, "net_gex": 2},
        {"strike": 200.0, "call_gex": 0, "put_gex": -5000000, "net_gex": -5000000},
        {"strike": 211.0, "call_gex": 1, "put_gex": 0, "net_gex": 1},
    ]
    text = cli.format_gex(dict(SAMPLE_GEX, strikes=rows), TOMORROW)
    assert [row[0] for row in _table_rows(text)] == ["200.00"] + [f"{s:.2f}" for s in range(202, 211)]
    assert "10 of 13 strikes" in text


def test_format_gex_null_net_gex_ranks_last():
    text = cli.format_gex(SAMPLE_GEX, TOMORROW, top=6)
    assert "260.00" not in [row[0] for row in _table_rows(text)]


def test_format_gex_top_zero_lists_no_rows():
    assert _table_rows(cli.format_gex(SAMPLE_GEX, TOMORROW, top=0)) == []


def test_format_gex_flip_statuses():
    unverified = dict(SAMPLE_GEX, gamma_flip=246.5, gamma_flip_status="sensitive_root")
    assert _value(cli.format_gex(unverified, TOMORROW), "Gamma flip") == "246.50 (unverified: sensitive_root)"
    missing = dict(SAMPLE_GEX, gamma_flip=None, gamma_flip_status="no_boundary")
    assert _value(cli.format_gex(missing, TOMORROW), "Gamma flip") == "n/a (no_boundary)"


def test_format_gex_without_flip_fields_prints_no_flip_line():
    resp = {k: v for k, v in SAMPLE_GEX.items() if k not in ("gamma_flip", "gamma_flip_status")}
    assert "Gamma flip" not in cli.format_gex(resp, TOMORROW)


def test_format_gex_never_prints_a_regime():
    text = cli.format_gex(SAMPLE_GEX, TOMORROW).lower()
    assert "regime" not in text and "positive gamma" not in text and "negative gamma" not in text


def test_format_gex_without_strikes_or_malformed_strikes():
    assert "No strikes returned" in cli.format_gex(dict(SAMPLE_GEX, strikes=[]), TOMORROW)
    assert "No strikes returned" in cli.format_gex(dict(SAMPLE_GEX, strikes=7), TOMORROW)


# ── format_levels ───────────────────────────────────────────────────


def test_format_levels_order_and_nulls_print_na():
    text = cli.format_levels(SAMPLE_LEVELS)
    labels = [line.split(":")[0] for line in text.splitlines()]
    assert labels == [
        "Symbol", "Underlying price", "As of", "Call wall", "Put wall", "Gamma flip",
        "Max positive gamma", "Max negative gamma", "Highest OI strike", "0DTE magnet",
    ]
    assert _value(text, "Symbol") == "AAPL"
    assert _value(text, "Underlying price") == "251.375"
    assert _value(text, "As of") == "2027-01-06T15:30:00Z"
    assert _value(text, "Call wall") == "n/a"
    assert _value(text, "Put wall") == "n/a"
    assert _value(text, "Gamma flip") == "n/a (no_boundary)"
    assert _value(text, "Max positive gamma") == "255.00"
    assert _value(text, "Max negative gamma") == "245.00"
    assert _value(text, "Highest OI strike") == "250.00"
    assert _value(text, "0DTE magnet") == "n/a"


def test_format_levels_unverified_numeric_flip():
    levels = dict(SAMPLE_LEVELS["levels"], gamma_flip=248.125, gamma_flip_status="sensitive_root")
    text = cli.format_levels(dict(SAMPLE_LEVELS, levels=levels))
    assert _value(text, "Gamma flip") == "248.125 (unverified: sensitive_root)"
    assert "available" not in text


def test_format_levels_available_flip_and_numeric_walls():
    levels = dict(SAMPLE_LEVELS["levels"], gamma_flip=248.125, gamma_flip_status="available",
                  call_wall=260.0, put_wall=240.0, zero_dte_magnet=252.5)
    text = cli.format_levels(dict(SAMPLE_LEVELS, levels=levels))
    assert _value(text, "Gamma flip") == "248.125 (available)"
    assert _value(text, "Call wall") == "260.00"
    assert _value(text, "Put wall") == "240.00"
    assert _value(text, "0DTE magnet") == "252.50"
    assert "regime" not in text.lower()


def test_format_levels_numeric_flip_without_status_is_unverified():
    levels = dict(SAMPLE_LEVELS["levels"], gamma_flip=248.0)
    del levels["gamma_flip_status"]
    assert _value(cli.format_levels(dict(SAMPLE_LEVELS, levels=levels)), "Gamma flip") == "248.00 (unverified: n/a)"


def test_format_levels_all_null_or_malformed():
    assert cli.format_levels({"symbol": "AAPL", "underlying_price": None, "levels": {}}).count("n/a") == 9
    assert cli.format_levels({"symbol": "AAPL", "levels": [1, 2]}).count("n/a") == 9


# ── main: commands ──────────────────────────────────────────────────


def test_gex_expiration_next_calls_options_then_gex(fake, capsys):
    code, out, err = run(["gex", "aapl", "--expiration", "next", "--top", "3"], capsys)
    assert code == 0, err
    calls = fake.instances[0].calls
    assert [c[0] for c in calls] == ["options", "gex"]
    assert calls[0][1] == ("AAPL",)
    assert calls[1][1] == ("AAPL",) and calls[1][2] == {"expiration": TOMORROW}
    assert _value(out, "Expiration") == TOMORROW
    assert [row[0] for row in _table_rows(out)] == ["250.00", "252.50", "300.00"]


def test_gex_without_expiration_means_next(fake, capsys):
    code, _, err = run(["gex", "AAPL"], capsys)
    assert code == 0, err
    assert [c[0] for c in fake.instances[0].calls] == ["options", "gex"]


def test_gex_next_at_new_york_evening_picks_the_next_new_york_day(fake, capsys, clock, monkeypatch):
    # 2027-01-08 02:30 UTC is 2027-01-07 21:30 in New York.
    clock(datetime(2027, 1, 8, 2, 30, tzinfo=timezone.utc))
    monkeypatch.setattr(FakeClient, "options", lambda self, t: EVENING_META)
    code, _, err = run(["gex", "AAPL", "--expiration", "next"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls[-1][2]["expiration"] == "2027-01-08"


def test_gex_with_a_date_skips_options(fake, capsys):
    code, _, _ = run(["gex", "AAPL", "--expiration", NEXT_WEEK], capsys)
    assert code == 0
    calls = fake.instances[0].calls
    assert [c[0] for c in calls] == ["gex"]
    assert calls[0][2] == {"expiration": NEXT_WEEK}


def test_gex_expiry_alias_still_works(fake, capsys):
    code, _, _ = run(["gex", "AAPL", "--expiry", NEXT_WEEK], capsys)
    assert code == 0
    assert fake.instances[0].calls[0][2] == {"expiration": NEXT_WEEK}


@pytest.mark.parametrize("bad", ["01/08/2027", "2027-1-8", "2027-02-30", "later"])
def test_gex_bad_expiration_is_a_usage_error(fake, capsys, bad):
    code, _, err = run(["gex", "AAPL", "--expiration", bad], capsys)
    assert code == 2
    assert "YYYY-MM-DD" in err
    assert fake.instances == []


def test_gex_next_with_no_future_expiry_exits_2_before_any_gex_call(fake, capsys, monkeypatch):
    meta = {"symbol": "AAPL", "expirations": [{"expiration": YESTERDAY}, {"expiration": TODAY}]}
    monkeypatch.setattr(FakeClient, "options", lambda self, t: meta)
    code, out, err = run(["gex", "AAPL", "--expiration", "next"], capsys)
    assert code == 2
    assert f"no expiration after {TODAY} (New York date)" in err
    assert out == ""
    assert [c[0] for c in fake.instances[0].calls] == []


def test_gex_next_with_empty_expirations_exits_2(fake, capsys, monkeypatch):
    monkeypatch.setattr(FakeClient, "options", lambda self, t: {"symbol": "AAPL", "expirations": []})
    code, _, err = run(["gex", "AAPL", "--expiration", "next"], capsys)
    assert code == 2
    assert "no expiration after" in err


def test_gex_json_is_the_raw_response(fake, capsys):
    code, out, _ = run(["gex", "AAPL", "--expiration", "next", "--json"], capsys)
    assert code == 0
    assert json.loads(out) == SAMPLE_GEX


def test_levels_text(fake, capsys):
    code, out, _ = run(["levels", "AAPL"], capsys)
    assert code == 0
    assert [c[0] for c in fake.instances[0].calls] == ["exposure_levels"]
    assert _value(out, "Call wall") == "n/a"
    assert _value(out, "Gamma flip") == "n/a (no_boundary)"


def test_levels_json_is_the_raw_response(fake, capsys):
    code, out, _ = run(["levels", "AAPL", "--json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data == SAMPLE_LEVELS
    assert '"put_wall": null' in out


def test_version_matches_the_package(capsys):
    code, out, _ = run(["--version"], capsys)
    assert code == 0
    assert out.strip() == f"flashalpha {flashalpha.__version__}"
    assert flashalpha.__version__ == "1.10.0"


def test_no_command_prints_help(fake, capsys):
    code, _, err = run([], capsys)
    assert code == 2
    assert "gex" in err and "levels" in err


# ── main: key and errors (fake client) ──────────────────────────────


def test_missing_env_var_exits_2(fake, capsys, monkeypatch):
    monkeypatch.delenv("FLASHALPHA_API_KEY", raising=False)
    code, out, err = run(["levels", "AAPL"], capsys)
    assert code == 2
    assert err.strip() == "Set FLASHALPHA_API_KEY (get a free key at https://flashalpha.com)"
    assert out == ""
    assert fake.instances == []


def test_blank_env_var_exits_2(fake, capsys, monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", " \n ")
    code, _, err = run(["gex", "AAPL"], capsys)
    assert code == 2
    assert "Set FLASHALPHA_API_KEY" in err


def test_key_whitespace_is_stripped(fake, capsys, monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", f"  {SENTINEL_KEY}\n")
    code, _, _ = run(["levels", "AAPL"], capsys)
    assert code == 0
    assert fake.instances[0].api_key == SENTINEL_KEY


def test_no_api_key_flag(fake, capsys):
    code, out, err = run(["levels", "AAPL", "--api-key", SENTINEL_KEY], capsys)
    assert code == 2
    assert fake.instances == []
    assert "unrecognized arguments" in err
    assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("argv", [
    [SENTINEL_KEY],
    ["gex", "AAPL", "--expiration", SENTINEL_KEY],
    ["gex", "AAPL", "--top", SENTINEL_KEY],
    ["gex", "AAPL", f"--expir={SENTINEL_KEY}"],
    ["levels", "AAPL", f"--api-key={SENTINEL_KEY}"],
    ["levels", "AAPL", f"--json={SENTINEL_KEY}"],
    ["gex", "AAPL", f"--js={SENTINEL_KEY}"],
    [f"--version={SENTINEL_KEY}"],
])
def test_usage_errors_do_not_echo_rejected_values(fake, capsys, argv):
    code, out, err = run(argv, capsys)
    assert code == 2
    assert err.strip()
    assert SENTINEL_KEY not in out + err
    assert fake.instances == []


def test_key_echoed_in_a_response_is_not_printed(fake, capsys, monkeypatch):
    echoed = dict(SAMPLE_LEVELS, symbol=SENTINEL_KEY)
    monkeypatch.setattr(FakeClient, "exposure_levels", lambda self, s: echoed)
    for argv in (["levels", "AAPL"], ["levels", "AAPL", "--json"]):
        code, out, err = run(argv, capsys)
        assert code == 0
        assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("key", ['fa_test_"quote"_SENTINEL', "null"])
def test_json_output_is_redacted_and_stays_valid_json(fake, capsys, monkeypatch, key):
    monkeypatch.setenv("FLASHALPHA_API_KEY", key)
    echoed = dict(SAMPLE_LEVELS, symbol=key, note={key: [key, None]})
    monkeypatch.setattr(FakeClient, "exposure_levels", lambda self, s: echoed)
    code, out, err = run(["levels", "AAPL", "--json"], capsys)
    assert code == 0, err
    data = json.loads(out)
    assert data["symbol"] == "***" and data["note"] == {"***": ["***", None]}
    assert data["levels"]["put_wall"] is None
    if key != "null":  # "null" is also the JSON literal, which must survive
        assert key not in out and key not in str(data)


@pytest.mark.parametrize("exc", [
    NotFoundError("No data\nfor ZZZZ.\x1b[2J", status_code=404),
    FlashAlphaError("Bad\r\nrequest\x07", status_code=400),
])
def test_api_messages_print_as_one_line_without_control_characters(fake, capsys, exc):
    fake.raise_exc = exc
    code, _, err = run(["levels", "ZZZZ"], capsys)
    assert code == 1
    assert len(err.strip().splitlines()) == 1
    assert "\x1b" not in err and "\x07" not in err and "\r" not in err


def test_client_rejects_a_header_unsafe_key_without_quoting_it():
    for bad in (" " + SENTINEL_KEY, SENTINEL_KEY + "\n", "fa\r\nX-Other: 1"):
        with pytest.raises(ValueError) as info:
            flashalpha.FlashAlpha(bad)
        assert SENTINEL_KEY not in str(info.value) + repr(info.value)
        assert "X-Other" not in str(info.value)
    assert flashalpha.FlashAlpha("").api_key == ""


def test_authentication_error_exits_1_without_the_key(fake, capsys):
    fake.raise_exc = AuthenticationError(
        f"Invalid API key {SENTINEL_KEY}.", status_code=401, response={"detail": SENTINEL_KEY}
    )
    code, out, err = run(["levels", "AAPL"], capsys)
    assert code == 1
    assert err.strip() == "Authentication failed: check FLASHALPHA_API_KEY"
    assert SENTINEL_KEY not in out + err


def test_tier_restricted_names_the_plan_and_try_instead(fake, capsys):
    fake.raise_exc = TierRestrictedError(
        "Requires Basic plan.", status_code=403, current_plan="Free", required_plan="Basic",
        response={"try_instead": "/v1/exposure/gex/AAPL?expiration=YYYY-MM-DD"},
    )
    code, out, err = run(["gex", "SPY"], capsys)
    assert code == 1
    assert "needs the Basic plan or higher" in err
    assert "Your plan: Free." in err
    assert "Try instead: /v1/exposure/gex/AAPL?expiration=YYYY-MM-DD" in err
    assert len(err.strip().splitlines()) == 1
    assert SENTINEL_KEY not in out + err


def test_tier_restricted_without_plan_or_hint(fake, capsys):
    fake.raise_exc = TierRestrictedError("Forbidden", status_code=403, response={"try_instead": "x\ny"})
    code, _, err = run(["levels", "SPX"], capsys)
    assert code == 1
    assert "needs a higher plan" in err
    assert "Try instead" not in err


@pytest.mark.parametrize("exc,text", [
    (NotFoundError("No data for ZZZZ.", status_code=404), "No data for ZZZZ."),
    (RateLimitError("You have exceeded your daily API quota.", status_code=429), "exceeded your daily API quota"),
])
def test_not_found_and_rate_limit_print_their_message(fake, capsys, exc, text):
    fake.raise_exc = exc
    code, out, err = run(["levels", "ZZZZ"], capsys)
    assert code == 1
    assert text in err
    assert out == ""


def test_other_api_errors_exit_1_without_the_key(fake, capsys):
    fake.raise_exc = FlashAlphaError(f"Bad request for key {SENTINEL_KEY}", status_code=400)
    code, out, err = run(["gex", "AAPL"], capsys)
    assert code == 1
    assert err.startswith("error:")
    assert SENTINEL_KEY not in out + err


def test_requests_error_echoing_a_header_value_is_redacted(fake, capsys, monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", SENTINEL_KEY + "\n")
    fake.raise_exc = requests_invalid_header(SENTINEL_KEY + "\n")
    code, out, err = run(["levels", "AAPL"], capsys)
    assert code == 1
    assert "could not reach the FlashAlpha API" in err
    assert SENTINEL_KEY not in out + err


def test_requests_error_with_the_key_at_the_cut_is_redacted_before_shortening(fake, capsys, monkeypatch):
    import requests

    # The variable holds whitespace; the stripped key is what the client sends and an error can repeat.
    monkeypatch.setenv("FLASHALPHA_API_KEY", f"  {SENTINEL_KEY}\n")
    fake.raise_exc = requests.ConnectionError("x" * 285 + SENTINEL_KEY)
    code, out, err = run(["levels", "AAPL"], capsys)
    assert code == 1
    assert "could not reach the FlashAlpha API" in err
    assert SENTINEL_KEY[:12] not in out + err


def requests_invalid_header(value):
    import requests

    return requests.exceptions.InvalidHeader(
        f"Invalid leading whitespace, reserved character(s), or return character(s) in header value: {value!r}"
    )


def test_empty_symbol_is_a_usage_error(fake, capsys):
    code, _, err = run(["levels", "  "], capsys)
    assert code == 2
    assert "SYMBOL" in err
    assert fake.instances == []


def test_key_with_non_ascii_characters_exits_2_without_the_key(fake, capsys, monkeypatch):
    bad_key = "fa_test_’SENTINEL"
    monkeypatch.setenv("FLASHALPHA_API_KEY", bad_key)
    code, out, err = run(["levels", "AAPL"], capsys)
    assert code == 2
    assert "FLASHALPHA_API_KEY" in err
    assert bad_key not in out + err
    assert fake.instances == []


@pytest.mark.parametrize("argv,method", [
    (["levels", "AAPL"], "exposure_levels"),
    (["gex", "AAPL", "--expiration", "next"], "options"),
    (["gex", "AAPL", "--expiration", NEXT_WEEK], "gex"),
])
def test_non_object_response_exits_1(fake, capsys, monkeypatch, argv, method):
    monkeypatch.setattr(FakeClient, method, lambda self, *a, **k: [])
    code, out, err = run(argv, capsys)
    assert code == 1
    assert "unexpected response" in err
    assert out == ""


def test_client_repr_does_not_show_the_key():
    assert SENTINEL_KEY not in repr(flashalpha.FlashAlpha(SENTINEL_KEY))


# ── main over HTTP (real client, responses library, Sample data) ────


@pytest.fixture
def http(monkeypatch, clock):
    monkeypatch.setenv("FLASHALPHA_API_KEY", SENTINEL_KEY)
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


def test_http_gex_next_end_to_end(http, capsys):
    http.get(f"{BASE}/v1/options/AAPL", json=SAMPLE_CHAIN)
    http.get(f"{BASE}/v1/exposure/gex/AAPL", json=SAMPLE_GEX)
    code, out, err = run(["gex", "AAPL", "--expiration", "next", "--top", "2"], capsys)
    assert code == 0, err
    assert len(http.calls) == 2
    assert http.calls[1].request.url == f"{BASE}/v1/exposure/gex/AAPL?expiration={TOMORROW}"
    assert http.calls[1].request.headers["X-Api-Key"] == SENTINEL_KEY
    assert [row[0] for row in _table_rows(out)] == ["252.50", "300.00"]


def test_http_explicit_date_is_sent_unchanged(http, capsys):
    http.get(f"{BASE}/v1/exposure/gex/AAPL", json=SAMPLE_GEX)
    code, out, err = run(["gex", "AAPL", "--expiration", "2027-02-19"], capsys)
    assert code == 0, err
    assert len(http.calls) == 1
    assert http.calls[0].request.url == f"{BASE}/v1/exposure/gex/AAPL?expiration=2027-02-19"
    assert _value(out, "Expiration") == "2027-02-19"


def test_http_next_with_no_future_expiry_makes_no_gex_request(http, capsys):
    http.get(f"{BASE}/v1/options/AAPL", json={"symbol": "AAPL", "expirations": [{"expiration": TODAY}]})
    http.get(f"{BASE}/v1/exposure/gex/AAPL", json=SAMPLE_GEX)
    code, out, _ = run(["gex", "AAPL", "--expiration", "next"], capsys)
    assert code == 2
    assert out == ""
    assert [c.request.url for c in http.calls] == [f"{BASE}/v1/options/AAPL"]


def test_http_levels_json_keeps_nulls(http, capsys):
    http.get(f"{BASE}/v1/exposure/levels/AAPL", json=SAMPLE_LEVELS)
    code, out, _ = run(["levels", "AAPL", "--json"], capsys)
    assert code == 0
    levels = json.loads(out)["levels"]
    assert levels["put_wall"] is None and "put_wall" in levels
    assert levels["zero_dte_magnet"] is None and "zero_dte_magnet" in levels


@pytest.mark.parametrize("env_key", [WRONG_KEY, WRONG_KEY + "\n"])
@pytest.mark.parametrize("argv,path", [
    (["levels", "AAPL"], "/v1/exposure/levels/AAPL"),
    (["gex", "AAPL", "--expiration", "next"], "/v1/options/AAPL"),
])
def test_http_401_exits_1_without_the_key(http, capsys, monkeypatch, env_key, argv, path):
    monkeypatch.setenv("FLASHALPHA_API_KEY", env_key)
    http.get(f"{BASE}{path}", status=401,
             json={"title": "Unauthorized", "status": 401, "detail": f"Invalid API key {WRONG_KEY}."})
    code, out, err = run(argv, capsys)
    assert code == 1
    assert "Authentication failed: check FLASHALPHA_API_KEY" in err
    assert WRONG_KEY not in out + err
    assert http.calls[0].request.headers["X-Api-Key"] == WRONG_KEY


def test_http_403_prints_required_plan_and_try_instead(http, capsys):
    http.get(f"{BASE}/v1/options/SPY", status=403, json={
        "status": "ERROR", "error": "symbol_not_in_free_universe",
        "message": "This symbol needs the Basic plan or higher.",
        "current_plan": "Free", "required_plan": "Basic",
        "try_instead": "/v1/exposure/gex/AAPL?expiration=YYYY-MM-DD",
    })
    code, _, err = run(["gex", "SPY", "--expiration", "next"], capsys)
    assert code == 1
    assert "needs the Basic plan or higher" in err
    assert "Try instead: /v1/exposure/gex/AAPL?expiration=YYYY-MM-DD" in err


def test_http_error_body_that_is_a_json_array_still_maps_to_401(http, capsys):
    http.get(f"{BASE}/v1/exposure/levels/AAPL", status=401, json=["unauthorized"])
    code, _, err = run(["levels", "AAPL"], capsys)
    assert code == 1
    assert "Authentication failed" in err


def test_http_404_prints_the_message(http, capsys):
    http.get(f"{BASE}/v1/exposure/levels/ZZZZ", status=404,
             json={"error": "symbol_not_found", "message": "No data for ZZZZ."})
    code, _, err = run(["levels", "ZZZZ"], capsys)
    assert code == 1
    assert "No data for ZZZZ." in err


def test_http_429_prints_the_message(http, capsys):
    http.get(f"{BASE}/v1/exposure/levels/AAPL", status=429,
             json={"message": "You have exceeded your daily API quota."}, headers={"Retry-After": "60"})
    code, _, err = run(["levels", "AAPL"], capsys)
    assert code == 1
    assert "exceeded your daily API quota" in err


# ── greeks, iv, account (Free, no SYMBOL) ───────────────────────────


GREEKS_ARGV = ["greeks", "--spot", "90", "--strike", "95", "--dte", "20", "--sigma", "0.3"]
IV_ARGV = ["iv", "--spot", "90", "--strike", "95", "--dte", "20", "--price", "6.25"]


def test_greeks_text_lists_every_greek_in_order(fake, capsys):
    code, out, err = run(GREEKS_ARGV + ["--type", "put"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("greeks", (), {
        "spot": 90.0, "strike": 95.0, "dte": 20.0, "sigma": 0.3, "type": "put", "r": None, "q": None,
    })]
    names = [line.split(":")[0].strip() for line in out.splitlines() if ":" in line]
    assert names == [
        "Theoretical price",
        "First order", "delta", "gamma", "theta", "vega", "rho",
        "Second order", "vanna", "charm", "vomma", "dual_delta",
        "Third order", "speed", "zomma", "color", "ultima",
    ]
    assert _value(out, "Theoretical price") == "6.25"
    assert "  delta:      -0.7" in out.splitlines()
    assert "  speed:      -0.001" in out.splitlines()
    assert "lambda" not in out


def test_greeks_sends_r_and_q_including_negative_values(fake, capsys):
    code, _, err = run(GREEKS_ARGV + ["--r", "-0.005", "--q", "0", "--type", "CALL"], capsys)
    assert code == 0, err
    kwargs = fake.instances[0].calls[0][2]
    assert kwargs["r"] == -0.005 and kwargs["q"] == 0.0 and kwargs["type"] == "call"


def test_greeks_dte_zero_is_allowed(fake, capsys):
    argv = ["greeks", "--spot", "90", "--strike", "95", "--dte", "0", "--sigma", "0.3"]
    code, _, err = run(argv, capsys)
    assert code == 0, err
    assert fake.instances[0].calls[0][2]["dte"] == 0.0


def test_greeks_json_is_the_raw_response(fake, capsys):
    code, out, _ = run(GREEKS_ARGV + ["--json"], capsys)
    assert code == 0
    assert json.loads(out) == SAMPLE_GREEKS


def test_iv_text_and_json(fake, capsys):
    code, out, err = run(IV_ARGV, capsys)
    assert code == 0, err
    assert fake.instances[0].calls[0][0] == "iv"
    assert fake.instances[0].calls[0][2]["price"] == 6.25
    assert _value(out, "Implied volatility") == "0.3125"
    assert _value(out, "Implied volatility %") == "31.25"
    code, out, _ = run(IV_ARGV + ["--json"], capsys)
    assert code == 0
    assert json.loads(out) == SAMPLE_IV


def test_iv_422_exits_1_with_the_arbitrage_text(fake, capsys):
    fake.raise_exc = FlashAlphaError(f"Could not determine IV for {SENTINEL_KEY}", status_code=422)
    code, out, err = run(IV_ARGV, capsys)
    assert code == 1
    assert out == ""
    assert err.strip() == (
        "error: the API could not determine IV: the price is outside the arbitrage-free range (422)"
    )


def test_422_on_another_command_keeps_the_generic_text(fake, capsys):
    fake.raise_exc = FlashAlphaError("Unprocessable", status_code=422)
    code, _, err = run(GREEKS_ARGV, capsys)
    assert code == 1
    assert "FlashAlpha API error (HTTP 422)" in err


def test_account_text_shows_quota_and_never_email_or_user_id(fake, capsys):
    code, out, err = run(["account"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("account", (), {})]
    labels = [line.split(":")[0] for line in out.splitlines()]
    assert labels == ["Plan", "Daily limit", "Usage today", "Remaining", "Resets at"]
    assert _value(out, "Plan") == "basic"
    assert _value(out, "Daily limit") == "250"
    assert _value(out, "Usage today") == "17"
    assert _value(out, "Remaining") == "233"
    assert _value(out, "Resets at") == "2027-01-07T00:00:00Z"
    for private in (SAMPLE_EMAIL, SAMPLE_USER_ID, "email", "user_id", "example.com"):
        assert private not in out + err


def test_account_json_drops_email_and_user_id(fake, capsys):
    code, out, err = run(["account", "--json"], capsys)
    assert code == 0, err
    data = json.loads(out)
    assert "email" not in data and "user_id" not in data
    assert data == {k: v for k, v in SAMPLE_ACCOUNT.items() if k not in ("email", "user_id")}
    for private in (SAMPLE_EMAIL, SAMPLE_USER_ID, '"email"', '"user_id"'):
        assert private not in out + err


def test_account_json_drops_nested_private_fields(fake, capsys, monkeypatch):
    nested = dict(SAMPLE_ACCOUNT, owner={"email": SAMPLE_EMAIL, "user_id": SAMPLE_USER_ID, "role": "x"})
    monkeypatch.setattr(FakeClient, "account", lambda self: nested)
    code, out, _ = run(["account", "--json"], capsys)
    assert code == 0
    assert json.loads(out)["owner"] == {"role": "x"}
    assert SAMPLE_EMAIL not in out and SAMPLE_USER_ID not in out


@pytest.mark.parametrize("argv", [GREEKS_ARGV, IV_ARGV, ["account"]])
def test_commands_without_symbol_need_no_symbol(fake, capsys, argv):
    code, _, err = run(argv, capsys)
    assert code == 0, err
    assert len(fake.instances[0].calls) == 1


@pytest.mark.parametrize("argv", [["account", "AAPL"], GREEKS_ARGV + ["AAPL"]])
def test_commands_without_symbol_reject_one(fake, capsys, argv):
    code, _, err = run(argv, capsys)
    assert code == 2
    assert "unrecognized arguments" in err
    assert fake.instances == []


@pytest.mark.parametrize("argv", [
    ["greeks", "--spot", "0", "--strike", "95", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "-90", "--strike", "95", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "nan", "--strike", "95", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "inf", "--strike", "95", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "90", "--strike", "0", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "90", "--strike", "95", "--dte", "-1", "--sigma", "0.3"],
    ["greeks", "--spot", "90", "--strike", "95", "--dte", "20", "--sigma", "0"],
    ["greeks", "--spot", "90", "--strike", "95", "--dte", "20", "--sigma", "1e999"],
    ["greeks", "--spot", "ninety", "--strike", "95", "--dte", "20", "--sigma", "0.3"],
    ["greeks", "--spot", "90", "--strike", "95", "--dte", "20"],
    GREEKS_ARGV + ["--r", "nan"],
    GREEKS_ARGV + ["--q", "-inf"],
    GREEKS_ARGV + ["--type", "straddle"],
    ["iv", "--spot", "90", "--strike", "95", "--dte", "20", "--price", "0"],
    ["iv", "--spot", "90", "--strike", "95", "--dte", "20", "--price", "-1"],
    ["iv", "--spot", "90", "--strike", "95", "--dte", "nan", "--price", "6.25"],
    ["flow", "AAPL", "--limit", "0"],
    ["flow", "AAPL", "--limit", "501"],
    ["flow", "AAPL", "--min-score", "101"],
    ["flow", "AAPL", "--min-score", "7.5"],
    ["flow", "AAPL", "--window-minutes", "0"],
    ["flow", "AAPL", "--window-minutes", "10081"],
    ["flow", "AAPL", "--structure", "single"],
    ["flow", "AAPL", "--expiry", "2027-02-30"],
    ["maxpain", "AAPL", "--expiration", "next"],
])
def test_bad_numbers_and_values_exit_2_before_any_request(fake, capsys, argv):
    code, out, err = run(argv, capsys)
    assert code == 2
    assert out == ""
    assert err.strip()
    assert fake.instances == []


@pytest.mark.parametrize("flag", ["--spot", "--sigma", "--r", "--price"])
def test_bad_number_messages_do_not_echo_the_value(fake, capsys, flag):
    base = GREEKS_ARGV if flag != "--price" else IV_ARGV
    argv = list(base)
    if flag in argv:
        argv[argv.index(flag) + 1] = SENTINEL_KEY
    else:
        argv += [flag, SENTINEL_KEY]
    code, out, err = run(argv, capsys)
    assert code == 2
    assert SENTINEL_KEY not in out + err
    assert flag in err


# ── maxpain (Basic) ─────────────────────────────────────────────────


def test_maxpain_text(fake, capsys):
    code, out, err = run(["maxpain", "aapl"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("max_pain", ("AAPL",), {"expiration": None})]
    assert _value(out, "Symbol") == "AAPL"
    assert _value(out, "Underlying price") == "251.375"
    assert _value(out, "Max pain strike") == "247.50"
    assert _value(out, "Distance") == "3.875 (1.54%), spot above max pain"
    assert _value(out, "Expiration") == "2027-01-08"
    assert _value(out, "Put/call OI ratio") == "0.875"
    assert _value(out, "Pin probability") == "64 (0-100 score)"
    assert _value(out, "Dealer alignment") == "converging"
    assert _value(out, "Gamma flip") == "248.00"
    assert _value(out, "Call wall") == "260.00"
    assert _value(out, "Put wall") == "240.00"
    assert _value(out, "As of") == "2027-01-06T15:30:00Z"


def test_maxpain_lists_5_expirations_earliest_first(fake, capsys):
    code, out, _ = run(["maxpain", "AAPL"], capsys)
    assert code == 0
    lines = out.splitlines()
    start = lines.index("Max pain by expiration, 5 of 7, earliest first:")
    assert lines[start + 1].split() == ["Expiration", "Max", "pain", "DTE", "Total", "OI"]
    rows = [line.split() for line in lines[start + 2:]]
    assert rows == [
        ["2027-01-08", "247.50", "2", "1,250,000"],
        ["2027-01-15", "245.00", "9", "800,000"],
        ["2027-01-22", "245.00", "16", "500,000"],
        ["2027-02-19", "242.50", "44", "600,000"],
        ["2027-03-19", "240.00", "72", "400,000"],
    ]


def test_maxpain_text_has_no_signal_or_market_view(fake, capsys):
    code, out, err = run(["maxpain", "AAPL"], capsys)
    assert code == 0
    text = (out + err).lower()
    assert "signal" not in text
    assert "bullish" not in text and "bearish" not in text
    assert "neutral" not in text
    assert "description" not in text and "must not print" not in text
    assert "regime" not in text and "positive_gamma" not in text


def test_maxpain_text_never_prints_a_bullish_signal(fake, capsys, monkeypatch):
    resp = dict(SAMPLE_MAX_PAIN, signal="bullish", distance={"absolute": 20.0, "percent": 8.0, "direction": "below"})
    monkeypatch.setattr(FakeClient, "max_pain", lambda self, s, expiration=None: resp)
    code, out, _ = run(["maxpain", "AAPL"], capsys)
    assert code == 0
    assert _value(out, "Distance") == "20.00 (8.00%), spot below max pain"
    assert "bullish" not in out.lower() and "signal" not in out.lower()


def test_maxpain_with_expiration_and_null_calendar(fake, capsys, monkeypatch):
    resp = dict(SAMPLE_MAX_PAIN, max_pain_by_expiration=None, dealer_alignment={"alignment": "unknown",
                "gamma_flip": None, "call_wall": None, "put_wall": None}, pin_probability=None)
    seen = {}

    def max_pain(self, symbol, expiration=None):
        seen["args"] = (symbol, expiration)
        return resp

    monkeypatch.setattr(FakeClient, "max_pain", max_pain)
    code, out, err = run(["maxpain", "AAPL", "--expiration", NEXT_WEEK], capsys)
    assert code == 0, err
    assert seen["args"] == ("AAPL", NEXT_WEEK)
    assert "Max pain by expiration" not in out
    assert _value(out, "Gamma flip") == "n/a"
    assert _value(out, "Pin probability") == "n/a"


def test_maxpain_json_passes_the_response_through(fake, capsys):
    code, out, _ = run(["maxpain", "AAPL", "--json"], capsys)
    assert code == 0
    assert json.loads(out) == SAMPLE_MAX_PAIN


def test_format_max_pain_handles_an_empty_response():
    text = cli.format_max_pain({})
    assert _value(text, "Distance") == "n/a"
    assert _value(text, "Max pain strike") == "n/a"


# ── flow (Alpha; --summary Growth) ──────────────────────────────────


FLOW_COLUMNS = ["ts", "expiry", "strike", "right", "side", "size", "premium", "structure",
                "aggressor", "open_close_bias", "score"]


def _flow_rows(text):
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("ts "))
    return lines[start].split(), [line.split() for line in lines[start + 1:] if line.strip()]


def test_flow_table_columns_and_rows(fake, capsys):
    code, out, err = run(["flow", "aapl"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("flow_signals", ("AAPL",), {
        "min_score": None, "structure": None, "window_minutes": None, "limit": 10, "expiry": None,
    })]
    header, rows = _flow_rows(out)
    assert header == FLOW_COLUMNS
    assert rows == [
        ["2027-01-06T15:58:12Z", "2027-01-15", "255.00", "C", "buy", "1,500", "$525,000", "sweep",
         "above_ask", "opening_bias", "91"],
        ["2027-01-06T15:12:40Z", "2027-02-19", "240.00", "P", "mid", "800", "$340,000", "block",
         "mid", "unknown", "55"],
    ]
    assert _value(out, "Symbol") == "AAPL"
    assert _value(out, "Window") == "240 minutes"
    assert _value(out, "Expiry") == "all"
    assert _value(out, "Signals") == "2, highest score first"


def test_flow_text_leaves_intent_conviction_and_tags_to_json(fake, capsys):
    code, out, _ = run(["flow", "AAPL"], capsys)
    assert code == 0
    for word in ("intent", "bullish", "neutral", "conviction", "medium", "tags", "golden"):
        assert word not in out
    code, out, _ = run(["flow", "AAPL", "--json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data == SAMPLE_SIGNALS
    assert data["signals"][0]["intent"] == "bullish" and data["signals"][0]["tags"] == ["sweep", "opening", "golden"]


def test_flow_passes_every_filter(fake, capsys):
    argv = ["flow", "AAPL", "--min-score", "70", "--structure", "Sweep", "--window-minutes", "60",
            "--limit", "25", "--expiry", NEXT_WEEK]
    code, _, err = run(argv, capsys)
    assert code == 0, err
    assert fake.instances[0].calls[0][2] == {
        "min_score": 70, "structure": "sweep", "window_minutes": 60, "limit": 25, "expiry": NEXT_WEEK,
    }


def test_flow_empty_signals_list(fake, capsys, monkeypatch):
    empty = dict(SAMPLE_SIGNALS, count=0, signals=[])
    monkeypatch.setattr(FakeClient, "flow_signals", lambda self, s, **k: empty)
    code, out, err = run(["flow", "AAPL"], capsys)
    assert code == 0, err
    assert "no signals in the window" in out.lower()
    assert _value(out, "Signals") == "0"
    assert not any(line.startswith("ts ") for line in out.splitlines())


@pytest.mark.parametrize("signals", ["missing", None, {"ts": "x"}, ["x", 3]])
def test_flow_malformed_signals_are_not_an_empty_window(signals):
    resp = dict(SAMPLE_SIGNALS)
    if signals == "missing":
        del resp["signals"]
    else:
        resp["signals"] = signals
    text = cli.format_flow_signals(resp)
    assert cli.NO_SIGNALS_TEXT not in text
    assert "--json" in text
    assert not any(line.startswith("ts ") for line in text.splitlines())


def test_flow_summary_prints_the_headline_and_null_shift(fake, capsys):
    code, out, err = run(["flow", "aapl", "--summary"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("flow_summary", ("AAPL",), {"expiry": None})]
    assert _value(out, "Flow direction") == "regime_flip"
    assert _value(out, "Live GEX") == "-$125,000,000"
    assert _value(out, "Flow GEX pct shift") == "n/a"
    assert _value(out, "Contracts with flow") == "912"
    assert _value(out, "Contracts total") == "3,456"
    assert _value(out, "Expiry") == "all"


def test_flow_summary_with_expiry_and_numeric_shift(fake, capsys, monkeypatch):
    resp = dict(SAMPLE_FLOW_SUMMARY, expiry=NEXT_WEEK, flow_gex_pct_shift=0.042)
    seen = {}

    def flow_summary(self, symbol, expiry=None):
        seen["expiry"] = expiry
        return resp

    monkeypatch.setattr(FakeClient, "flow_summary", flow_summary)
    code, out, _ = run(["flow", "AAPL", "--summary", "--expiry", NEXT_WEEK], capsys)
    assert code == 0
    assert seen["expiry"] == NEXT_WEEK
    assert _value(out, "Flow GEX pct shift") == "0.042 (4.20%)"
    assert _value(out, "Expiry") == NEXT_WEEK


def test_flow_summary_json_keeps_the_null(fake, capsys):
    code, out, _ = run(["flow", "AAPL", "--summary", "--json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data == SAMPLE_FLOW_SUMMARY and data["flow_gex_pct_shift"] is None


@pytest.mark.parametrize("extra", [["--limit", "5"], ["--min-score", "50"], ["--structure", "block"],
                                   ["--window-minutes", "30"]])
def test_flow_summary_rejects_signal_filters(fake, capsys, extra):
    code, _, err = run(["flow", "AAPL", "--summary", *extra], capsys)
    assert code == 2
    assert "--summary takes only --expiry" in err
    assert fake.instances == []


# ── new commands: plans, errors and the key ─────────────────────────


@pytest.mark.parametrize("argv,plan", [
    (["maxpain", "AAPL"], "Basic"),
    (["flow", "AAPL"], "Alpha"),
    (["flow", "AAPL", "--summary"], "Growth"),
])
def test_403_names_the_plan(fake, capsys, argv, plan):
    fake.raise_exc = TierRestrictedError(
        "Upgrade required.", status_code=403, current_plan="Free", required_plan=plan,
    )
    code, out, err = run(argv, capsys)
    assert code == 1
    assert out == ""
    assert f"needs the {plan} plan or higher (403)" in err
    assert "Your plan: Free." in err
    assert len(err.strip().splitlines()) == 1


@pytest.mark.parametrize("argv,plan", [
    (["maxpain", "AAPL"], "Basic"),
    (["flow", "AAPL"], "Alpha"),
    (["flow", "AAPL", "--summary"], "Growth"),
])
def test_403_without_a_plan_in_the_body_names_the_command_plan(fake, capsys, argv, plan):
    fake.raise_exc = TierRestrictedError("Forbidden", status_code=403)
    code, _, err = run(argv, capsys)
    assert code == 1
    assert f"needs the {plan} plan or higher (403)" in err


NEW_COMMANDS = [GREEKS_ARGV, IV_ARGV, ["account"], ["maxpain", "AAPL"], ["flow", "AAPL"],
                ["flow", "AAPL", "--summary"]]


@pytest.mark.parametrize("argv", NEW_COMMANDS)
@pytest.mark.parametrize("exc", [
    ServerError(f"Internal error while serving key {SENTINEL_KEY}", status_code=500,
                response={"detail": SENTINEL_KEY}),
    FlashAlphaError(f"Bad request: {SENTINEL_KEY}", status_code=400),
    FlashAlphaError(f"Unprocessable {SENTINEL_KEY}", status_code=422),
    NotFoundError(f"No data for {SENTINEL_KEY}", status_code=404),
    RateLimitError(f"Quota exceeded for {SENTINEL_KEY}", status_code=429),
    TierRestrictedError(f"Plan {SENTINEL_KEY}", status_code=403, required_plan=SENTINEL_KEY,
                        current_plan=SENTINEL_KEY, response={"try_instead": f"/v1/{SENTINEL_KEY}"}),
    AuthenticationError(f"Invalid API key {SENTINEL_KEY}", status_code=401),
])
def test_a_key_in_a_server_error_never_reaches_stdout_or_stderr(fake, capsys, argv, exc):
    fake.raise_exc = exc
    code, out, err = run(argv, capsys)
    assert code == 1
    assert err.strip()
    assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("argv,method", [
    (["maxpain", "AAPL"], "max_pain"),
    (["flow", "AAPL"], "flow_signals"),
    (["flow", "AAPL", "--summary"], "flow_summary"),
])
def test_key_echoed_in_a_new_response_is_not_printed(fake, capsys, monkeypatch, argv, method):
    monkeypatch.setattr(FakeClient, method, lambda self, *a, **k: {"symbol": SENTINEL_KEY, "as_of": SENTINEL_KEY})
    for extra in ([], ["--json"]):
        code, out, err = run(argv + extra, capsys)
        assert code == 0, err
        assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("argv,method", [
    (["maxpain", "AAPL"], "max_pain"),
    (["flow", "AAPL"], "flow_signals"),
    (["flow", "AAPL", "--summary"], "flow_summary"),
    (["account"], "account"),
])
def test_key_cut_by_a_long_value_is_not_printed_in_part(fake, capsys, monkeypatch, argv, method):
    # The text output shortens long values to 80 characters; a key that straddles the cut
    # must still be redacted, so no prefix of it may appear.
    long_value = "x" * 66 + SENTINEL_KEY
    monkeypatch.setattr(FakeClient, method, lambda self, *a, **k: {
        "symbol": long_value, "as_of": long_value, "plan": long_value,
    })
    code, out, err = run(argv, capsys)
    assert code == 0, err
    assert SENTINEL_KEY[:11] not in out + err


@pytest.mark.parametrize("argv,method", [
    (GREEKS_ARGV, "greeks"), (IV_ARGV, "iv"), (["account"], "account"),
    (["maxpain", "AAPL"], "max_pain"), (["flow", "AAPL"], "flow_signals"),
    (["flow", "AAPL", "--summary"], "flow_summary"),
])
def test_new_commands_non_object_response_exits_1(fake, capsys, monkeypatch, argv, method):
    monkeypatch.setattr(FakeClient, method, lambda self, *a, **k: [])
    code, out, err = run(argv, capsys)
    assert code == 1
    assert "unexpected response" in err
    assert out == ""


@pytest.mark.parametrize("argv", [["maxpain", " "], ["flow", ""]])
def test_new_commands_empty_symbol_is_a_usage_error(fake, capsys, argv):
    code, _, err = run(argv, capsys)
    assert code == 2
    assert "SYMBOL" in err
    assert fake.instances == []


@pytest.mark.parametrize("argv", NEW_COMMANDS)
def test_new_commands_missing_key_exit_2(fake, capsys, monkeypatch, argv):
    monkeypatch.delenv("FLASHALPHA_API_KEY", raising=False)
    code, out, err = run(argv, capsys)
    assert code == 2
    assert "Set FLASHALPHA_API_KEY" in err
    assert fake.instances == []


def test_help_names_every_command_and_its_plan(capsys):
    code, out, _ = run(["--help"], capsys)
    assert code == 0
    text = " ".join(out.split())
    for command in ("levels", "gex", "greeks", "iv", "account", "maxpain", "flow"):
        assert command in text
    assert "Basic plan" in text and "Alpha plan" in text and "Growth" in text and "Free" in text


@pytest.mark.parametrize("command,plan", [
    ("greeks", "Free"), ("iv", "Free"), ("account", "Free"), ("maxpain", "Basic plan"),
    ("flow", "Alpha plan"),
])
def test_command_help_names_the_plan(capsys, command, plan):
    code, out, _ = run([command, "--help"], capsys)
    assert code == 0
    assert plan in " ".join(out.split())


def test_invalid_command_lists_all_commands(fake, capsys):
    code, _, err = run(["pain", "AAPL"], capsys)
    assert code == 2
    assert "account, expirations, flow, gex, greeks, iv, levels, maxpain, quote" in err


# ── new commands over HTTP (real client, responses library, Sample data) ──


def test_http_greeks_sends_the_query(http, capsys):
    http.get(f"{BASE}/v1/pricing/greeks", json=SAMPLE_GREEKS)
    code, out, err = run(GREEKS_ARGV + ["--type", "put", "--r", "0.01"], capsys)
    assert code == 0, err
    request = http.calls[0].request
    assert request.headers["X-Api-Key"] == SENTINEL_KEY
    assert request.url.startswith(f"{BASE}/v1/pricing/greeks?")
    query = dict(p.split("=") for p in request.url.split("?", 1)[1].split("&"))
    assert query == {"spot": "90.0", "strike": "95.0", "dte": "20.0", "sigma": "0.3", "type": "put", "r": "0.01"}
    assert _value(out, "Theoretical price") == "6.25"


def test_http_iv_422_exits_1(http, capsys):
    http.get(f"{BASE}/v1/pricing/iv", status=422,
             json={"error": "iv_not_found", "message": "Could not determine IV."})
    code, out, err = run(IV_ARGV, capsys)
    assert code == 1
    assert out == ""
    assert "could not determine IV: the price is outside the arbitrage-free range (422)" in err


def test_http_account_hides_private_fields(http, capsys):
    http.get(f"{BASE}/v1/account", json=SAMPLE_ACCOUNT)
    for argv in (["account"], ["account", "--json"]):
        code, out, err = run(argv, capsys)
        assert code == 0, err
        assert SAMPLE_EMAIL not in out and SAMPLE_USER_ID not in out


@pytest.mark.parametrize("argv,path,plan", [
    (["maxpain", "AAPL"], "/v1/maxpain/AAPL", "Basic"),
    (["flow", "AAPL"], "/v1/flow/signals/AAPL", "Alpha"),
    (["flow", "AAPL", "--summary"], "/v1/flow/summary/AAPL", "Growth"),
])
def test_http_403_names_the_plan(http, capsys, argv, path, plan):
    http.get(f"{BASE}{path}", status=403, json={
        "status": "ERROR", "error": "tier_restricted", "message": f"Requires {plan} plan or higher.",
        "current_plan": "Free", "required_plan": plan,
    })
    code, out, err = run(argv, capsys)
    assert code == 1
    assert f"needs the {plan} plan or higher (403)" in err
    assert out == ""


def test_http_flow_signals_query(http, capsys):
    http.get(f"{BASE}/v1/flow/signals/AAPL", json=SAMPLE_SIGNALS)
    code, _, err = run(["flow", "AAPL", "--min-score", "70", "--structure", "sweep"], capsys)
    assert code == 0, err
    assert http.calls[0].request.url == f"{BASE}/v1/flow/signals/AAPL?minScore=70&structure=sweep&limit=10"


def test_http_maxpain_expiration_query(http, capsys):
    http.get(f"{BASE}/v1/maxpain/AAPL", json=SAMPLE_MAX_PAIN)
    code, _, err = run(["maxpain", "AAPL", "--expiration", NEXT_WEEK], capsys)
    assert code == 0, err
    assert http.calls[0].request.url == f"{BASE}/v1/maxpain/AAPL?expiration={NEXT_WEEK}"


@pytest.mark.parametrize("argv,path", [
    (GREEKS_ARGV, "/v1/pricing/greeks"),
    (["account"], "/v1/account"),
    (["flow", "AAPL"], "/v1/flow/signals/AAPL"),
])
def test_http_401_new_commands_exit_1_without_the_key(http, capsys, monkeypatch, argv, path):
    monkeypatch.setenv("FLASHALPHA_API_KEY", WRONG_KEY)
    http.get(f"{BASE}{path}", status=401, json={"detail": f"Invalid API key {WRONG_KEY}."})
    code, out, err = run(argv, capsys)
    assert code == 1
    assert err.strip() == "Authentication failed: check FLASHALPHA_API_KEY"
    assert WRONG_KEY not in out + err


def test_http_500_echoing_the_key_is_redacted(http, capsys):
    http.get(f"{BASE}/v1/pricing/iv", status=500, json={"message": f"boom for {SENTINEL_KEY}"})
    code, out, err = run(IV_ARGV, capsys)
    assert code == 1
    assert "HTTP 500" in err
    assert SENTINEL_KEY not in out + err


# ── README and llms.txt sample output matches the formatter ─────────


def _doc(name):
    return (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8").replace("\r\n", "\n")


# Sample data: the README's synthetic AAPL levels.
README_LEVELS = {
    "symbol": "AAPL", "underlying_price": 250.0, "as_of": "2026-12-11T15:30:00Z",
    "levels": {
        "gamma_flip": 247.25, "gamma_flip_status": "sensitive_root", "call_wall": 260.0, "put_wall": 240.0,
        "max_positive_gamma": 255.0, "max_negative_gamma": 245.0, "highest_oi_strike": 250.0,
        "zero_dte_magnet": None,
    },
}


def _readme_gex():
    # Sample data: the README's synthetic AAPL chain, 41 strikes.
    # The 38 strikes not shown are each smaller than the 3 shown, and all 41 add up to net_gex.
    sizes = [8500000] * 35 + [4000000] * 3
    far = [{"strike": float(s), "call_gex": n, "put_gex": 0, "net_gex": n} for s, n in zip(range(100, 138), sizes)]
    shown = -13500000 + 54300000 + 62200000
    assert sum(sizes) + shown == 412500000
    return {
        "symbol": "AAPL", "underlying_price": 250.0, "as_of": "2026-12-11T15:30:00Z",
        "gamma_flip": 246.5, "gamma_flip_status": "available", "net_gex": 412500000,
        "strikes": far + [
            {"strike": 245.0, "call_gex": 38200000, "put_gex": -51700000, "net_gex": -13500000},
            {"strike": 250.0, "call_gex": 96400000, "put_gex": -42100000, "net_gex": 54300000},
            {"strike": 255.0, "call_gex": 71800000, "put_gex": -9600000, "net_gex": 62200000},
        ],
    }


@pytest.mark.parametrize("name", ["README.md", "llms.txt"])
def test_doc_levels_sample_is_what_the_cli_prints(name):
    assert "$ flashalpha levels AAPL\n" + cli.format_levels(README_LEVELS) + "\n```" in _doc(name)


@pytest.mark.parametrize("name", ["README.md", "llms.txt"])
def test_doc_gex_sample_is_what_the_cli_prints(name):
    sample = cli.format_gex(_readme_gex(), "2026-12-18", top=3)
    assert "$ flashalpha gex AAPL --expiration next --top 3\n" + sample + "\n```" in _doc(name)


# Sample data: the README's round illustrative Greeks and IV. They are deliberately NOT the
# Black-Scholes result for the README inputs (100, 105, 30 days, 25%, price 2.5).
README_GREEKS = {
    "theoretical_price": 1.5,
    "first_order": {"delta": 0.3, "gamma": 0.05, "theta": -0.04, "vega": 0.1, "rho": 0.02},
    "second_order": {"vanna": 0.6, "charm": 0.003, "vomma": 0.2, "dual_delta": -0.25},
    "third_order": {"speed": -0.002, "zomma": 0.07, "color": -0.001, "ultima": -1.5},
}
README_IV = {"implied_volatility": 0.5, "implied_volatility_pct": 50.0}

# Sample data: the README's synthetic Free account (personal fields are placeholders).
README_ACCOUNT = {
    "user_id": "00000000-0000-4000-8000-000000000000", "email": "user@example.com",
    "plan": "free", "chart_plan": "free", "daily_limit": "5", "usage_today": 2, "remaining": "3",
    "resets_at": "2026-12-12T00:00:00Z",
}

# Sample data: the README's synthetic AAPL max pain, 6 expirations.
README_MAX_PAIN = {
    "symbol": "AAPL", "underlying_price": 250.0, "as_of": "2026-12-11T15:30:00Z",
    "max_pain_strike": 245.0, "distance": {"absolute": 5.0, "percent": 2.0, "direction": "above"},
    "signal": "neutral", "expiration": "2026-12-18", "put_call_oi_ratio": 1.25, "pin_probability": 60,
    "dealer_alignment": {"alignment": "converging", "description": "Sample text.", "gamma_flip": 247.5,
                         "call_wall": 260.0, "put_wall": 240.0},
    "max_pain_by_expiration": [
        {"expiration": "2026-12-18", "max_pain_strike": 245.0, "dte": 7, "total_oi": 520000},
        {"expiration": "2027-01-15", "max_pain_strike": 240.0, "dte": 35, "total_oi": 980000},
        {"expiration": "2027-02-19", "max_pain_strike": 240.0, "dte": 70, "total_oi": 410000},
        {"expiration": "2027-03-19", "max_pain_strike": 235.0, "dte": 98, "total_oi": 365000},
        {"expiration": "2027-06-17", "max_pain_strike": 230.0, "dte": 188, "total_oi": 290000},
        {"expiration": "2028-01-21", "max_pain_strike": 220.0, "dte": 406, "total_oi": 640000},
    ],
}

# Sample data: the README's synthetic AAPL flow signals and flow summary.
README_FLOW = {
    "symbol": "AAPL", "as_of": "2026-12-11T16:30:00Z", "window_minutes": 240, "expiry": None,
    "underlying_price": 250.0, "count": 2,
    "signals": [
        {"ts": "2026-12-11T15:58:12Z", "expiry": "2026-12-18", "strike": 260.0, "right": "C", "side": "buy",
         "size": 1200, "premium": 300000.0, "structure": "sweep", "aggressor": "at_ask",
         "open_close_bias": "opening_bias", "intent": "bullish", "score": 80, "conviction": "high",
         "tags": ["sweep", "opening"]},
        {"ts": "2026-12-11T15:41:05Z", "expiry": "2027-01-15", "strike": 240.0, "right": "P", "side": "sell",
         "size": 500, "premium": 200000.0, "structure": "block", "aggressor": "at_bid",
         "open_close_bias": "unknown", "intent": "neutral", "score": 60, "conviction": "medium",
         "tags": ["block"]},
    ],
}
README_FLOW_SUMMARY = {
    "symbol": "AAPL", "as_of": "2026-12-11T16:30:00Z", "underlying_price": 250.0, "expiry": None,
    "flow_direction": "amplifying", "intraday_oi_delta": 3200, "contracts_with_flow": 640,
    "contracts_total": 2100, "live_gex": 450000000, "flow_gex_pct_shift": 0.05,
}


@pytest.mark.parametrize("command,text", [
    ("greeks --spot 100 --strike 105 --dte 30 --sigma 0.25", lambda: cli.format_greeks(README_GREEKS)),
    ("iv --spot 100 --strike 105 --dte 30 --price 2.5", lambda: cli.format_iv(README_IV)),
    ("account", lambda: cli.format_account(README_ACCOUNT)),
    ("maxpain AAPL", lambda: cli.format_max_pain(README_MAX_PAIN)),
    ("flow AAPL --limit 2", lambda: cli.format_flow_signals(README_FLOW)),
    ("flow AAPL --summary", lambda: cli.format_flow_summary(README_FLOW_SUMMARY)),
])
def test_readme_new_command_samples_are_what_the_cli_prints(command, text):
    assert f"$ flashalpha {command}\n" + text() + "\n```" in _doc("README.md")


def test_readme_new_command_samples_are_labelled_and_in_plan_order():
    readme = _doc("README.md")
    section = readme[readme.index("## Command line"):readme.index("## Options data as pandas")]
    assert section.index("flashalpha levels AAPL") < section.index("$ flashalpha greeks")
    assert section.index("### Black-Scholes Greeks, implied volatility and your quota (Free)") < (
        section.index("### Max pain (Basic plan)")) < section.index(
        "### Unusual options flow (Alpha plan) and flow summary (Growth plan)")
    assert "not the computed result for these inputs" in section
    assert section.count("Sample data") >= 5
    for private in ("user@example.com", "00000000-0000"):
        assert private not in section
    maxpain = section[section.index("$ flashalpha maxpain"):section.index("### Unusual options flow")]
    assert "signal:" not in maxpain.lower() and "bullish" not in maxpain and "bearish" not in maxpain


def test_readme_has_no_em_dash_in_the_command_line_section():
    readme = _doc("README.md")
    section = readme[readme.index("## Command line"):readme.index("## Options data as pandas")]
    assert chr(0x2014) not in section  # the em dash


def test_readme_command_line_section_opens_with_the_free_key_commands():
    readme = _doc("README.md")
    section = readme[readme.index("## Command line"):]
    start = section.index("```bash\n") + len("```bash\n")
    block = section[start:section.index("\n```", start)]
    assert block.splitlines() == [
        "pip install flashalpha",
        "export FLASHALPHA_API_KEY=YOUR_API_KEY",
        "flashalpha levels AAPL",
        "flashalpha gex AAPL --expiration next",
    ]
    assert readme.index("## Quick Start") < readme.index("## Command line")


# ── entry points ────────────────────────────────────────────────────


def test_importing_main_module_does_not_run_the_cli():
    import importlib

    module = importlib.import_module("flashalpha.__main__")
    assert module.main is cli.main


def _child_env(**extra):
    """A child environment built from named variables only, never the whole environment."""
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
    env["PYTHONPATH"] = str(Path(cli.__file__).resolve().parents[1])
    env.update(extra)
    return env


def _child(args, env):
    return subprocess.run(
        [sys.executable, "-m", "flashalpha", *args],
        capture_output=True, text=True, timeout=60, env=env,
    )


def test_python_dash_m_flashalpha_version():
    proc = _child(["--version"], _child_env())
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == f"flashalpha {flashalpha.__version__}"


def test_child_without_key_exits_2():
    proc = _child(["levels", "AAPL"], _child_env())
    assert proc.returncode == 2
    assert "Set FLASHALPHA_API_KEY" in proc.stderr


def test_child_with_unusable_key_exits_2_without_network():
    # A key that cannot be sent in a header fails before any request.
    proc = _child(["levels", "AAPL"], _child_env(FLASHALPHA_API_KEY="fa_test_é"))
    assert proc.returncode == 2
    assert "fa_test_" not in proc.stdout + proc.stderr


# ── quote and expirations (Free) ────────────────────────────────────


def _many_expirations(count):
    """Sample data: ``count`` synthetic weekly expirations after TODAY, listed latest first."""
    days = [datetime(2027, 1, 7) + (datetime(2027, 1, 14) - datetime(2027, 1, 7)) * i for i in range(count)]
    rows = [{"expiration": d.date().isoformat(), "strikes": [240.0, 245.0, 250.0]} for d in days]
    return {"symbol": "AAPL", "expirations": list(reversed(rows)), "expiration_count": count}


def _listed_dates(lines):
    return [line.split()[0] for line in lines if line[:4].isdigit()]


def test_format_quote_lines_and_note():
    lines = cli.format_quote(SAMPLE_QUOTE)
    assert lines == [
        "Symbol:      AAPL",
        "Bid:         240.00",
        "Ask:         240.20",
        "Mid:         240.10",
        "Spread:      0.20",
        "Last update: 2027-01-06T15:30:00Z",
        cli.QUOTE_NOTE,
    ]
    assert cli.QUOTE_NOTE == (
        "Note: lastPrice equals mid on this path; it is not a last-trade price. "
        "Outside trading hours the quote can be from an earlier session."
    )


@pytest.mark.parametrize("side", ["bid", "ask"])
def test_format_quote_null_side_prints_na_and_no_spread(side):
    text = "\n".join(cli.format_quote(dict(SAMPLE_QUOTE, **{side: None})))
    assert _value(text, side.capitalize()) == "n/a"
    assert _value(text, "Spread") == "n/a"
    assert _value(text, "Mid") == "240.10"


def test_format_quote_unreadable_values_print_na():
    lines = cli.format_quote({"ticker": "x" * 500, "bid": True, "ask": float("inf"), "lastUpdate": "a\nb"})
    text = "\n".join(lines)
    for label in ("Symbol", "Bid", "Ask", "Mid", "Spread", "Last update"):
        assert _value(text, label) == "n/a"
    assert cli.format_quote([])[-1] == cli.QUOTE_NOTE


def test_format_quote_text_prices_print_na():
    text = "\n".join(cli.format_quote(dict(SAMPLE_QUOTE, bid="unknown", mid="240.10")))
    assert _value(text, "Bid") == "n/a"
    assert _value(text, "Mid") == "n/a"
    assert _value(text, "Spread") == "n/a"
    assert _value(text, "Ask") == "240.20"


def test_format_expirations_sorts_unsorted_dates_and_skips_today():
    lines = cli.format_expirations(SAMPLE_CHAIN, TODAY)
    assert _value("\n".join(lines), "Next expiration") == TOMORROW
    assert _listed_dates(lines) == [YESTERDAY, TODAY, TOMORROW, NEXT_WEEK]
    assert f"{TOMORROW}     4 strikes" in lines
    assert "4 expirations listed, earliest first:" in lines
    assert not any("more (use --all)" in line for line in lines)


def test_format_expirations_accepts_a_date_or_a_moment():
    from datetime import date

    assert _value("\n".join(cli.format_expirations(SAMPLE_CHAIN, date(2027, 1, 6))), "Next expiration") == TOMORROW
    # 23:30 in New York on TODAY is already TOMORROW in UTC; the New York date counts.
    late = datetime(2027, 1, 7, 4, 30, tzinfo=timezone.utc)
    assert _value("\n".join(cli.format_expirations(SAMPLE_CHAIN, late)), "Next expiration") == TOMORROW
    with pytest.raises(TypeError):
        cli.format_expirations(SAMPLE_CHAIN, 20270106)


def test_format_expirations_more_than_ten_and_show_all():
    meta = _many_expirations(13)
    lines = cli.format_expirations(meta, TODAY)
    assert len(_listed_dates(lines)) == 10
    assert lines[-1] == "... 3 more (use --all)"
    assert _listed_dates(lines) == sorted(_listed_dates(lines))
    every = cli.format_expirations(meta, TODAY, show_all=True)
    assert len(_listed_dates(every)) == 13
    assert not any("more (use --all)" in line for line in every)
    assert _listed_dates(every)[:10] == _listed_dates(lines)


def test_format_expirations_exactly_ten_has_no_more_line():
    lines = cli.format_expirations(_many_expirations(10), TODAY)
    assert len(_listed_dates(lines)) == 10
    assert not any("more" in line for line in lines)


def test_format_expirations_none_after_today_and_malformed_rows():
    meta = {"symbol": "AAPL", "expirations": [
        {"expiration": TODAY, "strikes": [250.0]}, {"expiration": "2027-02-30"}, {"expiration": None},
        {"expiration": YESTERDAY}, "not-a-row",
    ]}
    lines = cli.format_expirations(meta, TODAY)
    assert _value("\n".join(lines), "Next expiration") == "none after today"
    assert _listed_dates(lines) == [YESTERDAY, TODAY]
    assert f"{TODAY}     1 strike" in lines
    assert f"{YESTERDAY}   n/a strikes" in lines


@pytest.mark.parametrize("meta", [{"symbol": "AAPL", "expirations": []}, {"symbol": "AAPL"},
                                  {"symbol": "AAPL", "expirations": [{"expiration": "soon"}]}])
def test_format_expirations_with_nothing_listed(meta):
    assert cli.format_expirations(meta, TODAY) == ["No expirations listed for AAPL"]


def test_quote_text(fake, capsys):
    code, out, err = run(["quote", "aapl"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("stock_quote", ("AAPL",), {})]
    assert out.splitlines() == cli.format_quote(SAMPLE_QUOTE)
    assert err == ""


def test_quote_json_passes_the_envelope_through(fake, capsys):
    code, out, err = run(["quote", "AAPL", "--json"], capsys)
    assert code == 0, err
    assert json.loads(out) == SAMPLE_QUOTE


def test_expirations_text_sorted_with_the_next_expiry(fake, capsys):
    code, out, err = run(["expirations", "AAPL"], capsys)
    assert code == 0, err
    assert fake.instances[0].calls == [("options", ("AAPL",), {})]
    lines = out.splitlines()
    assert _value(out, "Next expiration") == TOMORROW
    assert _listed_dates(lines) == [YESTERDAY, TODAY, TOMORROW, NEXT_WEEK]


def test_expirations_at_new_york_2330_picks_the_following_date_not_today(fake, capsys, clock):
    # 23:30 ET on TODAY (EST, UTC-5) is 04:30 UTC on TOMORROW.
    clock(datetime(2027, 1, 7, 4, 30, tzinfo=timezone.utc))
    code, out, err = run(["expirations", "AAPL"], capsys)
    assert code == 0, err
    assert _value(out, "Next expiration") == TOMORROW


def test_expirations_more_line_and_all(fake, capsys, monkeypatch):
    meta = _many_expirations(12)
    monkeypatch.setattr(FakeClient, "options", lambda self, ticker: meta)
    code, out, _ = run(["expirations", "AAPL"], capsys)
    assert code == 0
    assert out.splitlines()[-1] == "... 2 more (use --all)"
    assert len(_listed_dates(out.splitlines())) == 10
    code, out, _ = run(["expirations", "AAPL", "--all"], capsys)
    assert code == 0
    assert "more (use --all)" not in out
    assert len(_listed_dates(out.splitlines())) == 12


def test_expirations_json_passes_the_response_through(fake, capsys, monkeypatch):
    meta = dict(SAMPLE_CHAIN, endpoint_version="2030.01.01", data_as_of={"node": "sample", "oi_feed": None})
    monkeypatch.setattr(FakeClient, "options", lambda self, ticker: meta)
    code, out, err = run(["expirations", "AAPL", "--json"], capsys)
    assert code == 0, err
    assert json.loads(out) == meta


@pytest.mark.parametrize("meta", [{"symbol": "AAPL", "expirations": []}, {"symbol": "AAPL"}])
@pytest.mark.parametrize("extra", [[], ["--json"], ["--all"]])
def test_expirations_with_nothing_listed_exits_1(fake, capsys, monkeypatch, meta, extra):
    monkeypatch.setattr(FakeClient, "options", lambda self, ticker: meta)
    code, out, err = run(["expirations", "aapl"] + extra, capsys)
    assert code == 1
    assert err.strip() == "No expirations listed for AAPL"
    if "--json" in extra:
        assert json.loads(out) == meta
    else:
        assert out == ""


@pytest.mark.parametrize("command", ["quote", "expirations"])
@pytest.mark.parametrize("symbol", ["", "  ", "AA PL", "AAPL;", "..", "A" * 13, "AAPL/../x", SENTINEL_KEY, "ÄPFEL"])
def test_bad_symbol_exits_2_before_any_request(fake, capsys, command, symbol):
    code, out, err = run([command, symbol], capsys)
    assert code == 2
    assert "SYMBOL" in err
    assert out == ""
    assert fake.instances == []
    assert SENTINEL_KEY not in err


@pytest.mark.parametrize("symbol,sent", [(" aapl ", "AAPL"), ("BRK.B", "BRK.B"), ("es=f", "ES=F")])
def test_good_symbols_are_sent_upper_case(fake, capsys, symbol, sent):
    code, _, err = run(["quote", symbol], capsys)
    assert code == 0, err
    assert fake.instances[0].calls[0][1] == (sent,)


def test_ai_uses_the_same_symbol_pattern():
    from flashalpha import ai

    assert ai.SYMBOL_PATTERN is cli.SYMBOL_PATTERN


@pytest.mark.parametrize("argv", [["quote", "AAPL"], ["expirations", "AAPL"]])
def test_quote_and_expirations_401_prints_no_key(fake, capsys, argv):
    fake.raise_exc = AuthenticationError(f"Invalid API key {SENTINEL_KEY}.", status_code=401,
                                         response={"detail": SENTINEL_KEY})
    code, out, err = run(argv, capsys)
    assert code == 1
    assert err.strip() == "Authentication failed: check FLASHALPHA_API_KEY"
    assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("argv", [["quote", "SPY"], ["expirations", "SPY", "--json"]])
def test_quote_and_expirations_403_names_the_plan_and_try_instead(fake, capsys, argv):
    fake.raise_exc = TierRestrictedError(
        f"Symbol needs Basic ({SENTINEL_KEY}).", status_code=403, current_plan="Free", required_plan="Basic",
        response={"try_instead": "/v1/options/AAPL", "detail": SENTINEL_KEY},
    )
    code, out, err = run(argv, capsys)
    assert code == 1
    assert out == ""
    assert "needs the Basic plan or higher (403)" in err
    assert "Your plan: Free." in err
    assert "Try instead: /v1/options/AAPL" in err
    assert len(err.strip().splitlines()) == 1
    assert SENTINEL_KEY not in out + err


def test_quote_403_keeps_a_stockquote_try_instead(fake, capsys):
    # try_instead is the same call on a Free single stock, here /stockquote/AAPL.
    fake.raise_exc = TierRestrictedError("Forbidden", status_code=403, current_plan="Free",
                                         required_plan="Basic", response={"try_instead": "/stockquote/AAPL"})
    code, out, err = run(["quote", "SPY"], capsys)
    assert code == 1
    assert out == ""
    assert "Try instead: /stockquote/AAPL" in err


@pytest.mark.parametrize("hint", ["https://elsewhere.example/stockquote/AAPL", "//elsewhere.example/v1/x",
                                  "stockquote/AAPL"])
def test_quote_403_drops_a_try_instead_that_is_not_an_api_path(fake, capsys, hint):
    fake.raise_exc = TierRestrictedError("Forbidden", status_code=403, response={"try_instead": hint})
    code, _, err = run(["quote", "SPY"], capsys)
    assert code == 1
    assert "Try instead" not in err
    assert "elsewhere" not in err


@pytest.mark.parametrize("argv,plan", [(["quote", "SPY"], "Basic"), (["expirations", "QQQ"], "Basic"),
                                       (["quote", "ES=F"], "Growth"), (["expirations", "gc=f"], "Growth")])
def test_quote_and_expirations_403_without_a_plan_in_the_body(fake, capsys, argv, plan):
    fake.raise_exc = TierRestrictedError("Forbidden", status_code=403)
    code, _, err = run(argv, capsys)
    assert code == 1
    assert f"needs the {plan} plan or higher (403)" in err
    assert "Try instead" not in err


@pytest.mark.parametrize("argv,method", [(["quote", "AAPL"], "stock_quote"), (["expirations", "AAPL"], "options")])
def test_quote_and_expirations_never_print_an_echoed_key(fake, capsys, monkeypatch, argv, method):
    echoed = {"ticker": SENTINEL_KEY, "symbol": SENTINEL_KEY, "lastUpdate": SENTINEL_KEY,
              "expirations": [{"expiration": NEXT_WEEK, "strikes": [SENTINEL_KEY]}], "note": SENTINEL_KEY}
    monkeypatch.setattr(FakeClient, method, lambda self, ticker: echoed)
    for extra in ([], ["--json"]):
        code, out, err = run(argv + extra, capsys)
        assert code == 0, err
        assert SENTINEL_KEY not in out + err


@pytest.mark.parametrize("argv,method", [(["quote", "AAPL"], "stock_quote"), (["expirations", "AAPL"], "options")])
def test_quote_and_expirations_non_object_response_exits_1(fake, capsys, monkeypatch, argv, method):
    monkeypatch.setattr(FakeClient, method, lambda self, ticker: [])
    code, out, err = run(argv, capsys)
    assert code == 1
    assert "unexpected response" in err
    assert out == ""


@pytest.mark.parametrize("argv", [["quote", "AAPL"], ["expirations", "AAPL"]])
def test_quote_and_expirations_missing_key_exit_2(fake, capsys, monkeypatch, argv):
    monkeypatch.delenv("FLASHALPHA_API_KEY", raising=False)
    code, _, err = run(argv, capsys)
    assert code == 2
    assert "Set FLASHALPHA_API_KEY" in err
    assert fake.instances == []


@pytest.mark.parametrize("command", ["quote", "expirations"])
def test_quote_and_expirations_help_names_free(capsys, command):
    code, out, _ = run([command, "--help"], capsys)
    assert code == 0
    assert "Free" in " ".join(out.split())
    code, out, _ = run(["--help"], capsys)
    assert command in out


def test_http_quote_end_to_end(http, capsys):
    http.get(f"{BASE}/stockquote/AAPL", json=SAMPLE_QUOTE)
    code, out, err = run(["quote", "AAPL", "--json"], capsys)
    assert code == 0, err
    assert [c.request.url for c in http.calls] == [f"{BASE}/stockquote/AAPL"]
    assert http.calls[0].request.headers["X-Api-Key"] == SENTINEL_KEY
    data = json.loads(out)
    assert data["endpoint_version"] == "2030.01.01" and data["data_as_of"]["oi_feed"] is None


def test_http_expirations_end_to_end(http, capsys):
    http.get(f"{BASE}/v1/options/AAPL", json=SAMPLE_CHAIN)
    code, out, err = run(["expirations", "AAPL"], capsys)
    assert code == 0, err
    assert [c.request.url for c in http.calls] == [f"{BASE}/v1/options/AAPL"]
    assert _value(out, "Next expiration") == TOMORROW


@pytest.mark.parametrize("argv,path", [(["quote", "AAPL"], "/stockquote/AAPL"),
                                       (["expirations", "AAPL"], "/v1/options/AAPL")])
def test_http_quote_and_expirations_401_without_the_key(http, capsys, monkeypatch, argv, path):
    monkeypatch.setenv("FLASHALPHA_API_KEY", WRONG_KEY)
    http.get(f"{BASE}{path}", status=401, json={"detail": f"Invalid API key {WRONG_KEY}."})
    code, out, err = run(argv, capsys)
    assert code == 1
    assert err.strip() == "Authentication failed: check FLASHALPHA_API_KEY"
    assert WRONG_KEY not in out + err


@pytest.mark.parametrize("argv,path,hint", [(["quote", "SPY"], "/stockquote/SPY", "/stockquote/AAPL"),
                                            (["expirations", "SPY"], "/v1/options/SPY", "/v1/options/AAPL")])
def test_http_quote_and_expirations_403_without_the_key(http, capsys, argv, path, hint):
    http.get(f"{BASE}{path}", status=403, json={
        "status": "ERROR", "error": "symbol_not_in_free_universe",
        "message": f"This symbol needs the Basic plan or higher. {SENTINEL_KEY}",
        "current_plan": "Free", "required_plan": "Basic", "try_instead": hint,
    })
    code, out, err = run(argv, capsys)
    assert code == 1
    assert "needs the Basic plan or higher (403)" in err
    assert f"Try instead: {hint}" in err
    assert SENTINEL_KEY not in out + err


# Sample data: the README's synthetic AAPL quote and expirations (run on 2026-12-11, New York date).
README_QUOTE = {"ticker": "AAPL", "bid": 250.0, "ask": 250.1, "mid": 250.05, "lastPrice": 250.05,
                "lastUpdate": "2026-12-11T15:30:00Z"}
README_EXPIRATIONS = {
    "symbol": "AAPL",
    "expirations": [
        {"expiration": day, "strikes": [float(s) for s in range(count)]}
        for day, count in [
            ("2027-03-19", 80), ("2026-12-18", 40), ("2026-12-11", 40), ("2027-01-15", 60),
            ("2027-02-19", 60), ("2027-04-16", 60), ("2027-05-21", 60), ("2027-06-17", 80),
            ("2027-09-17", 80), ("2027-12-17", 100), ("2028-01-21", 100), ("2028-06-16", 100),
        ]
    ],
}


@pytest.mark.parametrize("name", ["README.md", "llms.txt"])
def test_doc_quote_and_expirations_samples_are_what_the_cli_prints(name):
    doc = _doc(name)
    assert "$ flashalpha quote AAPL\n" + "\n".join(cli.format_quote(README_QUOTE)) + "\n```" in doc
    sample = "\n".join(cli.format_expirations(README_EXPIRATIONS, "2026-12-11"))
    assert "$ flashalpha expirations AAPL\n" + sample + "\n```" in doc


def test_readme_quote_and_expirations_are_labelled_free_before_paid_commands():
    readme = _doc("README.md")
    section = readme[readme.index("## Command line"):readme.index("## Options data as pandas")]
    part = section[section.index("### Stock quote and option expirations (Free)"):
                   section.index("### Black-Scholes Greeks")]
    assert "Sample data" in part
    assert section.index("### Stock quote and option expirations (Free)") < section.index("### Max pain (Basic plan)")
    intro = readme[:readme.index("```")]
    assert "stock quote CLI" in intro and "list option expirations" in intro
