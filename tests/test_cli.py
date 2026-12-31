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
    assert flashalpha.__version__ == "1.6.0"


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
