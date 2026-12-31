"""The quick start must run on a Free key: a covered symbol, one expiration, at most 5 requests a day."""

import runpy
from datetime import date, timedelta
from pathlib import Path

import pytest
import responses

from flashalpha.cli import _market_today

BASE = "https://lab.flashalpha.com"
QUICKSTART = Path(__file__).parents[1] / "examples" / "quickstart.py"


def _mock(expirations, levels):
    responses.get(f"{BASE}/v1/options/AAPL", json={"symbol": "AAPL", "expirations": [
        {"expiration": e, "strikes": [230.0]} for e in expirations
    ]})
    responses.get(f"{BASE}/v1/exposure/gex/AAPL", json={
        "symbol": "AAPL", "underlying_price": 231.4, "net_gex": -1500000, "net_gex_label": "negative", "strikes": [],
    })
    responses.get(f"{BASE}/v1/exposure/levels/AAPL", json={"symbol": "AAPL", "levels": levels})
    responses.get(f"{BASE}/v1/pricing/greeks", json={
        "theoretical_price": 8.1, "first_order": {"delta": 0.53, "gamma": 0.02, "theta": -0.12, "vega": 0.26},
        "second_order": {"vanna": -0.02},
    })


def _new_york_dates():
    """Today's New York date (the date expiries are listed in) and a date four days later."""
    today = date.fromisoformat(_market_today())
    return today.isoformat(), (today + timedelta(days=4)).isoformat()


@responses.activate
def test_quickstart_fits_the_free_plan(capsys):
    today, expiry = _new_york_dates()
    _mock([today, expiry], {"gamma_flip": None, "gamma_flip_status": "no_boundary", "call_wall": 240.0, "put_wall": None})

    runpy.run_path(str(QUICKSTART))

    urls = [call.request.url for call in responses.calls]
    assert len(urls) <= 5
    assert f"expiration={expiry}" in next(u for u in urls if "/exposure/gex/" in u)
    out = capsys.readouterr().out
    assert "Net GEX: $-1,500,000 (negative)" in out
    assert "Gamma flip: n/a (no_boundary)" in out


@responses.activate
def test_quickstart_does_not_show_an_unverified_root_as_a_level(capsys):
    today, expiry = _new_york_dates()
    _mock([expiry], {"gamma_flip": 228.75, "gamma_flip_status": "sensitive_root", "call_wall": 240.0, "put_wall": 220.0})

    runpy.run_path(str(QUICKSTART))

    out = capsys.readouterr().out
    assert "Gamma flip: unverified (sensitive_root)" in out
    assert "228.75" not in out


@responses.activate
def test_quickstart_shows_an_available_flip(capsys):
    today, expiry = _new_york_dates()
    _mock([expiry], {"gamma_flip": 228.75, "gamma_flip_status": "available", "call_wall": 240.0, "put_wall": 220.0})

    runpy.run_path(str(QUICKSTART))

    assert "Gamma flip: 228.75" in capsys.readouterr().out


@responses.activate
def test_quickstart_stops_when_no_later_expiry_is_listed():
    today, _ = _new_york_dates()
    _mock([today], {"gamma_flip": None, "gamma_flip_status": "no_boundary", "call_wall": None, "put_wall": None})

    with pytest.raises(SystemExit, match="No AAPL expiration is listed after today"):
        runpy.run_path(str(QUICKSTART))
    assert not any("/exposure/gex/" in call.request.url for call in responses.calls)


def test_readme_first_python_block_is_the_free_quick_start():
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert readme.index("## Quick Start") < readme.index("```python")
    start = readme.index("```python\n") + len("```python\n")
    first = readme[start:readme.index("\n```", start)]
    assert readme.index("## Quick Start") < start < readme.index("## Command line")
    assert 'next_expiration(fa.options("AAPL"))' in first
    assert 'fa.gex("AAPL", expiration=expiry)' in first
    assert "SPY" not in first
    assert "gamma_flip_status" in first
