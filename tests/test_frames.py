"""Tests for the pandas extra (flashalpha.frames). Offline: Sample data, synthetic values, no network."""

import importlib
import sys
from urllib.parse import parse_qs, urlsplit

import pandas as pd  # the [pandas] extra: pip install -e ".[dev,pandas]"
import pytest
import responses

import flashalpha
import flashalpha.frames
from flashalpha import FlashAlpha
from flashalpha.frames import (
    GEX_COLUMNS,
    OPTION_CHAIN_COLUMNS,
    gex_frame,
    option_chain_frame,
)

BASE = "https://lab.flashalpha.com"
HINT = 'pandas is required: pip install "flashalpha[pandas]"'


def _query(call):
    """The parsed query string of a recorded request."""
    return parse_qs(urlsplit(call.request.url).query)

# Sample data: synthetic values, not market data. Strikes are out of order on purpose.
SAMPLE_GEX = {
    "symbol": "AAPL",
    "underlying_price": 250.0,
    "as_of": "2026-12-11T15:30:00Z",
    "gamma_flip": 246.5,
    "gamma_flip_status": "available",
    "net_gex": 412500000,
    "net_gex_label": "positive",
    "strikes": [
        {"strike": 255.0, "call_gex": 71800000, "put_gex": -9600000, "net_gex": 62200000,
         "call_oi": 16900, "put_oi": 2300, "call_volume": 3870, "put_volume": 640,
         "call_oi_change": 880, "put_oi_change": -15},
        {"strike": 245.0, "call_gex": 38200000, "put_gex": -51700000, "net_gex": -13500000,
         "call_oi": 8400, "put_oi": 11300, "call_volume": 1920, "put_volume": 2610,
         "call_oi_change": None, "put_oi_change": -120},
        {"strike": 250.0, "call_gex": 96400000, "put_gex": -42100000, "net_gex": 54300000,
         "call_oi": 21500, "put_oi": 9200, "call_volume": 5480},
    ],
    "endpoint_version": "2026.12.04",
    "data_as_of": {"equity_feed": "2026-12-11T15:30:00Z"},
}


# Sample data: synthetic option quotes.
def _quote(type_, expiry, strike, **extra):
    row = {
        "underlying": "AAPL", "type": type_, "expiry": expiry, "strike": strike,
        "bid": 4.1, "ask": 4.3, "mid": 4.2, "bidSize": 120, "askSize": 150,
        "lastUpdate": "2026-12-11T15:30:00Z", "implied_vol": 0.24, "delta": 0.52,
        "gamma": 0.031, "theta": -0.11, "vega": 0.19, "rho": 0.05, "vanna": 0.004,
        "charm": -0.002, "svi_vol": None, "svi_vol_gated": "requires_alpha_tier",
        "open_interest": 5400, "volume": 830,
    }
    row.update(extra)
    return row


SAMPLE_CHAIN = [
    _quote("Put", "2027-01-15", 250.0, delta=-0.47),
    _quote("C", "2027-01-15", 245.0, implied_vol=None),
    _quote("call", "2026-12-18", 255.0),
    _quote("P", "2026-12-18", 245.0, delta=-0.38),
    _quote("Call", "2027-01-15", 250.0),
]

SAMPLE_SINGLE = _quote("C", "2026-12-18", 250.0, svi_vol=0.238, svi_vol_gated="open")
del SAMPLE_SINGLE["underlying"]


class FakeClient:
    """Records calls and returns a canned response, like FlashAlpha.gex / option_quote."""

    def __init__(self, gex=None, quote=None):
        self._gex, self._quote, self.calls = gex, quote, []

    def gex(self, symbol, *, expiration=None, min_oi=None):
        self.calls.append(("gex", symbol, expiration, min_oi))
        return self._gex

    def option_quote(self, symbol, *, expiry=None, strike=None, type=None):
        self.calls.append(("option_quote", symbol, expiry, strike, type))
        return self._quote


# ── gex_frame ───────────────────────────────────────────────────────


def test_gex_frame_columns_dtypes_and_sorted_strike_index():
    client = FakeClient(gex=SAMPLE_GEX)
    df = gex_frame(client, "AAPL", expiration="2026-12-18", min_oi=100)

    assert client.calls == [("gex", "AAPL", "2026-12-18", 100)]
    assert list(df.columns) == list(GEX_COLUMNS) == [
        "call_gex", "put_gex", "net_gex", "call_oi", "put_oi",
        "call_volume", "put_volume", "call_oi_change", "put_oi_change",
    ]
    assert all(pd.api.types.is_numeric_dtype(df[c]) for c in df.columns)
    assert df.index.name == "strike"
    assert df.index.dtype == "float64"
    assert list(df.index) == [245.0, 250.0, 255.0]
    assert df.index.is_monotonic_increasing
    assert df.loc[245.0, "net_gex"] == -13500000
    assert df.loc[255.0, "call_oi"] == 16900


def test_gex_frame_missing_and_null_fields_are_nan():
    df = gex_frame(FakeClient(gex=SAMPLE_GEX), "AAPL", expiration="2026-12-18")
    assert pd.isna(df.loc[245.0, "call_oi_change"])  # null
    assert pd.isna(df.loc[250.0, "put_volume"])  # absent
    assert pd.isna(df.loc[250.0, "put_oi_change"])
    assert df.loc[245.0, "put_oi_change"] == -120


def test_gex_frame_attrs_carry_the_headline_fields():
    df = gex_frame(FakeClient(gex=SAMPLE_GEX), "AAPL", expiration="2026-12-18")
    assert df.attrs == {
        "symbol": "AAPL",
        "underlying_price": 250.0,
        "as_of": "2026-12-11T15:30:00Z",
        "expiration": "2026-12-18",
        "gamma_flip": 246.5,
        "gamma_flip_status": "available",
        "net_gex": 412500000,
        "net_gex_label": "positive",
    }


def test_gex_frame_keeps_null_flip_and_reason_code_as_is():
    resp = dict(SAMPLE_GEX, gamma_flip=None, gamma_flip_status="no_boundary")
    df = gex_frame(FakeClient(gex=resp), "AAPL", expiration="2026-12-18")
    assert df.attrs["gamma_flip"] is None
    assert df.attrs["gamma_flip_status"] == "no_boundary"


def test_gex_frame_keeps_an_unverified_flip_number_with_its_status():
    resp = dict(SAMPLE_GEX, gamma_flip=247.25, gamma_flip_status="sensitive_root")
    df = gex_frame(FakeClient(gex=resp), "AAPL", expiration="2026-12-18")
    assert df.attrs["gamma_flip"] == 247.25
    assert df.attrs["gamma_flip_status"] == "sensitive_root"


def test_gex_frame_absent_status_is_none():
    resp = {k: v for k, v in SAMPLE_GEX.items() if k not in ("gamma_flip", "gamma_flip_status")}
    df = gex_frame(FakeClient(gex=resp), "AAPL")
    assert df.attrs["gamma_flip"] is None
    assert df.attrs["gamma_flip_status"] is None
    assert df.attrs["expiration"] is None


@pytest.mark.parametrize("strikes", [[], None])
def test_gex_frame_empty_strikes_gives_an_empty_frame_with_the_columns(strikes):
    resp = dict(SAMPLE_GEX, strikes=strikes)
    df = gex_frame(FakeClient(gex=resp), "AAPL", expiration="2026-12-18")
    assert df.empty
    assert list(df.columns) == list(GEX_COLUMNS)
    assert df.index.name == "strike"
    assert all(pd.api.types.is_numeric_dtype(df[c]) for c in df.columns)
    assert df.attrs["symbol"] == "AAPL"


# ── option_chain_frame ──────────────────────────────────────────────


def test_option_chain_frame_list_response_columns_and_dtypes():
    client = FakeClient(quote=SAMPLE_CHAIN)
    df = option_chain_frame(client, "AAPL")

    assert client.calls == [("option_quote", "AAPL", None, None, None)]
    assert list(df.columns) == list(OPTION_CHAIN_COLUMNS) == [
        "underlying", "type", "expiry", "strike", "bid", "ask", "mid", "bid_size",
        "ask_size", "implied_vol", "delta", "gamma", "theta", "vega", "rho", "vanna",
        "charm", "svi_vol", "open_interest", "volume", "last_update",
    ]
    assert len(df) == 5
    assert pd.api.types.is_datetime64_any_dtype(df["expiry"])
    assert pd.api.types.is_datetime64_any_dtype(df["last_update"])
    assert str(df["last_update"].dt.tz) == "UTC"
    for col in OPTION_CHAIN_COLUMNS:
        if col not in ("underlying", "type", "expiry", "last_update"):
            assert pd.api.types.is_numeric_dtype(df[col]), col
    assert (df["bid_size"] == 120).all()
    assert (df["ask_size"] == 150).all()
    assert df["last_update"].iloc[0] == pd.Timestamp("2026-12-11T15:30:00Z")


def test_option_chain_frame_normalises_type_and_sorts_by_expiry_strike_type():
    df = option_chain_frame(FakeClient(quote=SAMPLE_CHAIN), "AAPL")
    assert set(df["type"]) == {"C", "P"}
    got = [(e.strftime("%Y-%m-%d"), s, t) for e, s, t in zip(df["expiry"], df["strike"], df["type"])]
    assert got == [
        ("2026-12-18", 245.0, "P"),
        ("2026-12-18", 255.0, "C"),
        ("2027-01-15", 245.0, "C"),
        ("2027-01-15", 250.0, "C"),
        ("2027-01-15", 250.0, "P"),
    ]
    assert list(df.index) == [0, 1, 2, 3, 4]
    assert df.loc[4, "delta"] == -0.47


def test_option_chain_frame_parses_mixed_timestamp_precision():
    # Sample data: one quote time without fractional seconds, one with, one with an offset.
    rows = [
        _quote("C", "2026-12-18", 245.0, lastUpdate="2026-12-11T15:30:00Z"),
        _quote("C", "2026-12-18", 250.0, lastUpdate="2026-12-11T15:30:01.25Z"),
        _quote("C", "2026-12-18", 255.0, lastUpdate="2026-12-11T10:30:02-05:00"),
        _quote("C", "2026-12-18", 260.0, lastUpdate=None),
    ]
    df = option_chain_frame(FakeClient(quote=rows), "AAPL")
    assert str(df["last_update"].dt.tz) == "UTC"
    assert list(df["last_update"].iloc[:3]) == [
        pd.Timestamp("2026-12-11T15:30:00Z"),
        pd.Timestamp("2026-12-11T15:30:01.25Z"),
        pd.Timestamp("2026-12-11T15:30:02Z"),
    ]
    assert pd.isna(df["last_update"].iloc[3])


def test_option_chain_frame_null_implied_vol_and_svi_vol_stay_nan():
    df = option_chain_frame(FakeClient(quote=SAMPLE_CHAIN), "AAPL")
    assert df["svi_vol"].isna().all()
    row = df[(df["strike"] == 245.0) & (df["type"] == "C")].iloc[0]
    assert pd.isna(row["implied_vol"])
    assert df["implied_vol"].notna().sum() == 4


def test_option_chain_frame_single_object_response_is_one_row():
    client = FakeClient(quote=SAMPLE_SINGLE)
    df = option_chain_frame(client, "AAPL", expiry="2026-12-18", strike=250.0, option_type="C")
    assert client.calls == [("option_quote", "AAPL", "2026-12-18", 250.0, "C")]
    assert len(df) == 1
    assert list(df.columns) == list(OPTION_CHAIN_COLUMNS)
    row = df.iloc[0]
    assert row["underlying"] == "AAPL"  # absent in the object: the requested symbol
    assert row["type"] == "C"
    assert row["expiry"] == pd.Timestamp("2026-12-18")
    assert row["svi_vol"] == 0.238


def test_option_chain_frame_empty_list_gives_an_empty_frame_with_the_columns():
    df = option_chain_frame(FakeClient(quote=[]), "AAPL", expiry="2026-12-18")
    assert df.empty
    assert list(df.columns) == list(OPTION_CHAIN_COLUMNS)
    assert pd.api.types.is_datetime64_any_dtype(df["expiry"])
    assert pd.api.types.is_datetime64_any_dtype(df["last_update"])
    assert pd.api.types.is_numeric_dtype(df["delta"])


# ── client methods, through a fake transport ────────────────────────


@responses.activate
def test_client_gex_frame_sends_the_gex_request():
    responses.get(f"{BASE}/v1/exposure/gex/AAPL", json=SAMPLE_GEX)
    df = FlashAlpha("test-key").gex_frame("AAPL", expiration="2026-12-18", min_oi=10)
    assert len(responses.calls) == 1
    assert _query(responses.calls[0]) == {"expiration": ["2026-12-18"], "min_oi": ["10"]}
    assert list(df.index) == [245.0, 250.0, 255.0]
    assert df.attrs["symbol"] == "AAPL"
    assert df.attrs["expiration"] == "2026-12-18"


@responses.activate
def test_client_option_chain_frame_sends_the_optionquote_request():
    # Sample data: the partial filter returns a list with the one matching call.
    filtered = [_quote("C", "2026-12-18", 255.0)]
    responses.get(f"{BASE}/optionquote/AAPL", json=filtered)
    df = FlashAlpha("test-key").option_chain_frame("AAPL", expiry="2026-12-18", option_type="C")
    assert len(responses.calls) == 1
    assert _query(responses.calls[0]) == {"expiry": ["2026-12-18"], "type": ["C"]}
    assert "delta" in df.columns
    assert len(df) == 1
    assert df.loc[0, "type"] == "C" and df.loc[0, "strike"] == 255.0


@responses.activate
def test_client_option_chain_frame_single_contract():
    responses.get(f"{BASE}/optionquote/AAPL", json=SAMPLE_SINGLE)
    df = FlashAlpha("test-key").option_chain_frame(
        "AAPL", expiry="2026-12-18", strike=250.0, option_type="C"
    )
    assert _query(responses.calls[0]) == {
        "expiry": ["2026-12-18"], "strike": ["250.0"], "type": ["C"],
    }
    assert len(df) == 1


@responses.activate
def test_client_gex_frame_raises_on_a_bad_key():
    responses.get(f"{BASE}/v1/exposure/gex/AAPL", json={"detail": "Invalid API key."}, status=401)
    with pytest.raises(flashalpha.AuthenticationError) as exc_info:
        FlashAlpha("test-key").gex_frame("AAPL", expiration="2026-12-18")
    assert "test-key" not in str(exc_info.value)


def test_frames_are_not_exported_from_the_package_root():
    assert not hasattr(flashalpha, "gex_frame")
    assert not hasattr(flashalpha, "option_chain_frame")
    assert "gex_frame" not in flashalpha.__all__


def test_docstrings_name_the_plans():
    assert "Free" in FlashAlpha.gex_frame.__doc__ and "Growth" in FlashAlpha.gex_frame.__doc__
    assert "Growth" in FlashAlpha.option_chain_frame.__doc__
    assert "Alpha" in FlashAlpha.option_chain_frame.__doc__
    assert "Basic+" in FlashAlpha.max_pain.__doc__
    assert "Growth+" not in FlashAlpha.max_pain.__doc__


# ── without pandas ──────────────────────────────────────────────────


@pytest.fixture
def no_pandas(monkeypatch):
    """Make ``import pandas`` fail and drop flashalpha from the module cache.

    monkeypatch restores every entry afterwards, so later tests see the original modules.
    """
    monkeypatch.setitem(sys.modules, "pandas", None)
    for name in [m for m in sys.modules if m == "flashalpha" or m.startswith("flashalpha.")]:
        monkeypatch.delitem(sys.modules, name)


def test_import_flashalpha_works_without_pandas(no_pandas):
    fresh = importlib.import_module("flashalpha")
    assert fresh.FlashAlpha is not None
    assert "flashalpha.frames" not in sys.modules


def test_gex_frame_without_pandas_raises_the_install_hint_before_any_request(no_pandas):
    frames = importlib.import_module("flashalpha.frames")
    client = FakeClient(gex=SAMPLE_GEX)
    with pytest.raises(ImportError) as exc_info:
        frames.gex_frame(client, "AAPL", expiration="2026-12-18")
    assert str(exc_info.value) == HINT
    with pytest.raises(ImportError, match="flashalpha\\[pandas\\]"):
        frames.option_chain_frame(FakeClient(quote=[]), "AAPL")
    assert client.calls == []


@responses.activate
def test_client_method_without_pandas_raises_the_install_hint(no_pandas):
    fresh = importlib.import_module("flashalpha")
    with pytest.raises(ImportError) as exc_info:
        fresh.FlashAlpha("test-key").gex_frame("AAPL", expiration="2026-12-18")
    assert str(exc_info.value) == HINT
    assert len(responses.calls) == 0
