"""The quick start must run on a Free key: a covered symbol, one expiration, at most 5 requests a day."""

import runpy
from datetime import date, timedelta
from pathlib import Path

import responses

BASE = "https://lab.flashalpha.com"
QUICKSTART = Path(__file__).parents[1] / "examples" / "quickstart.py"


@responses.activate
def test_quickstart_fits_the_free_plan(capsys):
    today = date.today()
    expiry = (today + timedelta(days=4)).isoformat()
    responses.get(f"{BASE}/v1/options/AAPL", json={"symbol": "AAPL", "expirations": [
        {"expiration": today.isoformat(), "strikes": [230.0]},
        {"expiration": expiry, "strikes": [230.0]},
    ]})
    responses.get(f"{BASE}/v1/exposure/gex/AAPL", json={
        "symbol": "AAPL", "underlying_price": 231.4, "net_gex": -1500000, "net_gex_label": "negative", "strikes": [],
    })
    responses.get(f"{BASE}/v1/exposure/levels/AAPL", json={"symbol": "AAPL", "levels": {
        "gamma_flip": None, "gamma_flip_status": "no_boundary", "call_wall": 240.0, "put_wall": None,
    }})
    responses.get(f"{BASE}/v1/pricing/greeks", json={
        "theoretical_price": 8.1, "first_order": {"delta": 0.53, "gamma": 0.02, "theta": -0.12, "vega": 0.26},
        "second_order": {"vanna": -0.02},
    })

    runpy.run_path(str(QUICKSTART))

    urls = [call.request.url for call in responses.calls]
    assert len(urls) <= 5
    assert f"expiration={expiry}" in next(u for u in urls if "/exposure/gex/" in u)
    out = capsys.readouterr().out
    assert "Net GEX: $-1,500,000 (negative)" in out
    assert "Gamma flip: n/a (no_boundary)" in out
