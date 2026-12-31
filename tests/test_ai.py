"""Offline tests for ``flashalpha.ai``: LLM tool schemas and the tool runner.

Every response here is Sample data: synthetic values with 2030 dates, not
market data. Most tests use a fake client that records its calls; the HTTP
tests use the real SDK client with an in-memory ``requests.Session.get``. Any
attempt to open a socket fails the test.
"""

import ast
import json
import math
import re
import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

import flashalpha
from flashalpha import ai
from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas
from flashalpha.exceptions import FlashAlphaError, TierRestrictedError

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://lab.flashalpha.com"
SENTINEL_KEY = "fa_test_AI_SENTINEL_7c2e90d1"

FREE_TOOLS = [
    "flashalpha_key_levels",
    "flashalpha_option_expirations",
    "flashalpha_gex",
    "flashalpha_stock_quote",
    "flashalpha_bsm_greeks",
    "flashalpha_implied_volatility",
]

# Fixed clock: 2030-01-07 15:00 UTC is 10:00 on 2030-01-07 in New York.
NOW = datetime(2030, 1, 7, 15, 0, tzinfo=timezone.utc)
PAST = "2030-01-04"
TODAY = "2030-01-07"
NEXT = "2030-01-11"
LATER = "2030-01-18"

# Sample data: synthetic option chain metadata, expirations deliberately unsorted.
SAMPLE_CHAIN = {
    "symbol": "AAPL",
    "expirations": [
        {"expiration": LATER, "strikes": [240.0, 250.0]},
        {"expiration": TODAY, "strikes": [240.0, 250.0]},
        {"expiration": PAST, "strikes": [240.0]},
        {"expiration": NEXT, "strikes": [240.0, 245.0, 250.0, 255.0, 260.0]},
    ],
    "expiration_count": 4,
}

# Sample data: synthetic GEX by strike, strikes deliberately unsorted.
SAMPLE_GEX = {
    "symbol": "AAPL",
    "underlying_price": 250.0,
    "as_of": "2030-01-07T15:00:00Z",
    "gamma_flip": 246.5,
    "gamma_flip_status": "available",
    "net_gex": 400000000,
    "net_gex_label": "positive",
    "strikes": [
        {"strike": 260.0, "call_gex": 5000000, "put_gex": 0, "net_gex": 5000000},
        {"strike": 240.0, "call_gex": 1000000, "put_gex": -91000000, "net_gex": -90000000},
        {"strike": 255.0, "call_gex": 60000000, "put_gex": -2000000, "net_gex": 58000000},
        {"strike": 245.0, "call_gex": 2000000, "put_gex": -3000000, "net_gex": -1000000},
        {"strike": 250.0, "call_gex": 80000000, "put_gex": -10000000, "net_gex": 70000000},
    ],
}

# Sample data: synthetic key levels.
SAMPLE_LEVELS = {
    "symbol": "AAPL",
    "underlying_price": 250.0,
    "as_of": "2030-01-07T15:00:00Z",
    "levels": {"gamma_flip": None, "gamma_flip_status": "no_boundary", "call_wall": 260.0, "put_wall": 240.0},
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an ai test tried to open a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    monkeypatch.setattr(ai, "_now", lambda: NOW)


class FakeClient:
    """Records every SDK call; returns Sample data or raises ``raise_exc``."""

    def __init__(self, api_key=SENTINEL_KEY):
        self.api_key = api_key
        self.calls = []
        self.raise_exc = None
        self.chain = SAMPLE_CHAIN
        self.gex_response = SAMPLE_GEX

    def _record(self, method, *args, **kwargs):
        self.calls.append((method, args, kwargs))
        if self.raise_exc is not None:
            raise self.raise_exc

    def exposure_levels(self, symbol):
        self._record("exposure_levels", symbol)
        return SAMPLE_LEVELS

    def options(self, ticker):
        self._record("options", ticker)
        return self.chain

    def gex(self, symbol, **kwargs):
        self._record("gex", symbol, **kwargs)
        return self.gex_response

    def stock_quote(self, ticker):
        self._record("stock_quote", ticker)
        return {"ticker": ticker, "bid": 249.9, "ask": 250.1, "mid": 250.0, "lastPrice": 250.0}

    def greeks(self, **kwargs):
        self._record("greeks", **kwargs)
        return {"theoretical_price": 1.5, "first_order": {"delta": 0.3}}

    def iv(self, **kwargs):
        self._record("iv", **kwargs)
        return {"implied_volatility": 0.5, "implied_volatility_pct": 50.0}

    def max_pain(self, symbol, **kwargs):
        self._record("max_pain", symbol, **kwargs)
        return {"symbol": symbol, "max_pain_strike": 245.0}

    def exposure_summary(self, symbol):
        self._record("exposure_summary", symbol)
        return {"symbol": symbol, "exposures": {"net_gex": 400000000}}


@pytest.fixture
def fake():
    return FakeClient()


def _assert_error(result, type_=None):
    assert set(result) == {"error"}
    err = result["error"]
    assert set(err) == {"type", "message", "status_code", "required_plan", "current_plan", "try_instead"}
    assert isinstance(err["message"], str) and err["message"]
    if type_ is not None:
        assert err["type"] == type_
    return err


# ── schemas ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("tier,count", [("free", 6), ("basic", 7), ("growth", 8)])
@pytest.mark.parametrize("fmt", ["openai", "openai_responses", "anthropic"])
def test_schema_counts_per_tier(fmt, tier, count):
    assert len(get_tool_schemas(fmt, tier)) == count


def _name_and_parameters(schema, fmt):
    if fmt == "openai":
        assert set(schema) == {"type", "function"}
        assert schema["type"] == "function"
        assert set(schema["function"]) == {"name", "description", "parameters"}
        return schema["function"]["name"], schema["function"]["description"], schema["function"]["parameters"]
    if fmt == "openai_responses":
        assert schema["type"] == "function"
        assert {"name", "description", "parameters"} <= set(schema)
        assert "function" not in schema
        assert schema.get("strict") is False  # strict mode would need every property required
        return schema["name"], schema["description"], schema["parameters"]
    assert set(schema) == {"name", "description", "input_schema"}
    return schema["name"], schema["description"], schema["input_schema"]


@pytest.mark.parametrize("fmt", ["openai", "openai_responses", "anthropic"])
def test_schema_shape(fmt):
    names = []
    for schema in get_tool_schemas(fmt, "growth"):
        name, description, params = _name_and_parameters(schema, fmt)
        names.append(name)
        assert re.fullmatch(r"^[a-zA-Z0-9_-]{1,64}$", name)
        assert isinstance(description, str) and description
        assert params["type"] == "object"
        assert isinstance(params["required"], list)
        assert params["additionalProperties"] is False
        assert set(params["required"]) <= set(params["properties"])
        for prop in params["properties"].values():
            assert prop["type"] in ("string", "number")
    assert len(names) == len(set(names))


def test_free_tool_names_and_order():
    assert [s["function"]["name"] for s in get_tool_schemas()] == FREE_TOOLS
    assert [s["name"] for s in get_tool_schemas("anthropic", "basic")][-1] == "flashalpha_max_pain"
    assert [s["name"] for s in get_tool_schemas("anthropic", "growth")][-1] == "flashalpha_exposure_summary"


def test_no_schema_has_an_api_key_property():
    text = json.dumps([get_tool_schemas(f, t) for f in ai.TOOL_FORMATS for t in ai.TIERS])
    assert "api_key" not in text
    assert "apiKey" not in text


def test_descriptions_name_the_plan_and_the_flip_rule():
    by_name = {s["name"]: s["description"] for s in get_tool_schemas("anthropic", "growth")}
    for name in FREE_TOOLS:
        assert by_name[name].startswith("Free plan.")
    assert by_name["flashalpha_max_pain"].startswith("Basic plan")
    assert by_name["flashalpha_exposure_summary"].startswith("Growth plan")
    for name in ("flashalpha_key_levels", "flashalpha_gex", "flashalpha_exposure_summary"):
        assert "gamma_flip is a level only when gamma_flip_status is 'available'" in by_name[name]
    for name in ("flashalpha_key_levels", "flashalpha_gex", "flashalpha_option_expirations", "flashalpha_stock_quote"):
        assert "ETFs and indexes (SPY, QQQ, SPX) need Basic" in by_name[name]
        assert "AAPL" in by_name[name]


def test_schemas_are_fresh_copies():
    first = get_tool_schemas("anthropic")
    first[0]["input_schema"]["properties"].clear()
    assert get_tool_schemas("anthropic")[0]["input_schema"]["properties"]


@pytest.mark.parametrize("kwargs", [{"format": "gemini"}, {"tier": "alpha"}, {"tier": SENTINEL_KEY}])
def test_bad_format_or_tier_raises_without_echo(kwargs):
    with pytest.raises(ValueError) as info:
        get_tool_schemas(**kwargs)
    assert SENTINEL_KEY not in str(info.value)


def test_import_flashalpha_does_not_import_ai():
    assert "ai" not in flashalpha.__all__
    tree = ast.parse((ROOT / "src" / "flashalpha" / "__init__.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module != "ai" and not (node.module is None and any(a.name == "ai" for a in node.names))


# ── constructor and repr ────────────────────────────────────────────


@pytest.mark.parametrize("kwargs", [
    {"tier": "alpha"}, {"tier": SENTINEL_KEY}, {"tier": None},
    {"max_strikes": 0}, {"max_strikes": 501}, {"max_strikes": 2.5}, {"max_strikes": True}, {"max_strikes": "20"},
])
def test_constructor_rejects_bad_tier_or_max_strikes(fake, kwargs):
    with pytest.raises(ValueError) as info:
        FlashAlphaToolRunner(fake, **kwargs)
    assert SENTINEL_KEY not in str(info.value)


def test_repr_has_no_key(monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", SENTINEL_KEY)
    for runner in (FlashAlphaToolRunner(), FlashAlphaToolRunner(api_key=SENTINEL_KEY), FlashAlphaToolRunner(FakeClient())):
        assert SENTINEL_KEY not in repr(runner)
        assert SENTINEL_KEY not in str(runner)
        assert "tier='free'" in repr(runner)


def test_runner_reads_the_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", f"  {SENTINEL_KEY}\n")
    runner = FlashAlphaToolRunner()
    assert runner._client.api_key == SENTINEL_KEY


def test_explicit_key_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("FLASHALPHA_API_KEY", "fa_test_env_key_000")
    runner = FlashAlphaToolRunner(api_key=SENTINEL_KEY)
    assert runner._client.api_key == SENTINEL_KEY


def test_missing_key_is_an_error_result_not_an_exception(monkeypatch):
    monkeypatch.delenv("FLASHALPHA_API_KEY", raising=False)
    runner = FlashAlphaToolRunner()
    err = _assert_error(runner.run("flashalpha_key_levels", {"symbol": "AAPL"}), "missing_api_key")
    assert "FLASHALPHA_API_KEY" in err["message"]


def test_a_blank_key_is_not_masked_into_every_space(monkeypatch, fake):
    monkeypatch.setenv("FLASHALPHA_API_KEY", "   ")
    err = _assert_error(FlashAlphaToolRunner().run("flashalpha_key_levels", {"symbol": "AAPL"}), "missing_api_key")
    assert "***" not in err["message"]
    assert err["message"].startswith("No FlashAlpha API key: set FLASHALPHA_API_KEY")
    err = _assert_error(FlashAlphaToolRunner(fake, api_key=" ").run("flashalpha_nope", {}), "unknown_tool")
    assert "***" not in err["message"]
    assert "Unknown tool. Available tools:" in err["message"]


def test_tool_names_follow_the_tier(fake):
    assert FlashAlphaToolRunner(fake).tool_names == FREE_TOOLS
    assert len(FlashAlphaToolRunner(fake, tier="basic").tool_names) == 7
    assert len(FlashAlphaToolRunner(fake, tier="growth").tool_names) == 8


# ── dispatch ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name,arguments,call", [
    ("flashalpha_key_levels", {"symbol": "aapl"}, ("exposure_levels", ("AAPL",), {})),
    ("flashalpha_stock_quote", {"symbol": "AAPL"}, ("stock_quote", ("AAPL",), {})),
    ("flashalpha_gex", {"symbol": "AAPL", "expiration": LATER}, ("gex", ("AAPL",), {"expiration": LATER})),
    ("flashalpha_bsm_greeks", {"spot": 100, "strike": 105, "dte": 30, "sigma": 0.25},
     ("greeks", (), {"spot": 100, "strike": 105, "dte": 30, "sigma": 0.25, "type": "call"})),
    ("flashalpha_bsm_greeks", {"spot": 100.0, "strike": 95, "dte": 0, "sigma": 0.3, "type": "PUT", "r": 0.04, "q": 0.0},
     ("greeks", (), {"spot": 100.0, "strike": 95, "dte": 0, "sigma": 0.3, "type": "put", "r": 0.04, "q": 0.0})),
    ("flashalpha_implied_volatility", {"spot": 100, "strike": 105, "dte": 30, "price": 2.5},
     ("iv", (), {"spot": 100, "strike": 105, "dte": 30, "price": 2.5, "type": "call"})),
    ("flashalpha_implied_volatility", {"spot": 100, "strike": 105, "dte": 30, "price": 2.5, "r": None},
     ("iv", (), {"spot": 100, "strike": 105, "dte": 30, "price": 2.5, "type": "call"})),
])
def test_each_free_tool_dispatches_the_right_sdk_call(fake, name, arguments, call):
    result = FlashAlphaToolRunner(fake).run(name, arguments)
    assert "error" not in result
    assert fake.calls == [call]


def test_basic_and_growth_tools_dispatch(fake):
    runner = FlashAlphaToolRunner(fake, tier="growth")
    assert runner.run("flashalpha_max_pain", {"symbol": "AAPL"})["max_pain_strike"] == 245.0
    runner.run("flashalpha_max_pain", {"symbol": "AAPL", "expiration": NEXT})
    runner.run("flashalpha_exposure_summary", {"symbol": "AAPL"})
    assert fake.calls == [
        ("max_pain", ("AAPL",), {}),
        ("max_pain", ("AAPL",), {"expiration": NEXT}),
        ("exposure_summary", ("AAPL",), {}),
    ]


def test_json_string_arguments_work(fake):
    result = FlashAlphaToolRunner(fake).run("flashalpha_key_levels", '{"symbol": "AAPL"}')
    assert result == SAMPLE_LEVELS
    assert fake.calls == [("exposure_levels", ("AAPL",), {})]


def test_results_are_json_serialisable(fake):
    runner = FlashAlphaToolRunner(fake)
    for name, args in [("flashalpha_gex", {"symbol": "AAPL"}), ("flashalpha_option_expirations", {"symbol": "AAPL"})]:
        json.dumps(runner.run(name, args))


def test_option_expirations_summary(fake):
    result = FlashAlphaToolRunner(fake).run("flashalpha_option_expirations", {"symbol": "AAPL"})
    assert result == {
        "symbol": "AAPL",
        "expirations": [PAST, TODAY, NEXT, LATER],
        "next_expiration": NEXT,
        "expiration_count": 4,
    }
    assert fake.calls == [("options", ("AAPL",), {})]


# ── gex: next expiry and trimming ───────────────────────────────────


def test_gex_next_skips_a_same_day_expiry(fake):
    result = FlashAlphaToolRunner(fake).run("flashalpha_gex", {"symbol": "AAPL"})
    assert fake.calls == [("options", ("AAPL",), {}), ("gex", ("AAPL",), {"expiration": NEXT})]
    assert result["expiration"] == NEXT


def test_gex_next_uses_the_new_york_date(fake, monkeypatch):
    # 02:00 UTC on 2030-01-08 is still 2030-01-07 in New York, so 2030-01-08 is the next expiry.
    monkeypatch.setattr(ai, "_now", lambda: datetime(2030, 1, 8, 2, 0, tzinfo=timezone.utc))
    fake.chain = {"symbol": "AAPL", "expirations": [{"expiration": "2030-01-08"}, {"expiration": TODAY}]}
    FlashAlphaToolRunner(fake).run("flashalpha_gex", {"symbol": "AAPL", "expiration": "NEXT"})
    assert fake.calls[-1] == ("gex", ("AAPL",), {"expiration": "2030-01-08"})


def test_gex_without_a_later_expiry_returns_an_error_and_no_gex_call(fake):
    fake.chain = {"symbol": "AAPL", "expirations": [{"expiration": PAST}, {"expiration": TODAY}]}
    _assert_error(FlashAlphaToolRunner(fake).run("flashalpha_gex", {"symbol": "AAPL"}), "no_expiration")
    assert [c[0] for c in fake.calls] == ["options"]


def test_gex_keeps_the_largest_rows_in_strike_order(fake):
    result = FlashAlphaToolRunner(fake, max_strikes=3).run("flashalpha_gex", {"symbol": "AAPL", "expiration": NEXT})
    assert [row["strike"] for row in result["strikes"]] == [240.0, 250.0, 255.0]
    assert result["strikes_total"] == 5
    assert {k: result[k] for k in ("symbol", "underlying_price", "net_gex", "gamma_flip", "gamma_flip_status")} == {
        "symbol": "AAPL", "underlying_price": 250.0, "net_gex": 400000000,
        "gamma_flip": 246.5, "gamma_flip_status": "available",
    }


def test_gex_default_max_strikes_is_20(fake):
    fake.gex_response = dict(SAMPLE_GEX, strikes=[
        {"strike": 200.0 + i, "net_gex": i * 1000} for i in range(30)
    ])
    result = FlashAlphaToolRunner(fake).run("flashalpha_gex", {"symbol": "AAPL", "expiration": NEXT})
    assert result["strikes_total"] == 30
    assert [r["strike"] for r in result["strikes"]] == [200.0 + i for i in range(10, 30)]


# ── validation: no request ──────────────────────────────────────────


@pytest.mark.parametrize("name,arguments,expected", [
    ("flashalpha_unknown", {"symbol": "AAPL"}, "unknown_tool"),
    (None, {"symbol": "AAPL"}, "unknown_tool"),
    ("flashalpha_key_levels", {"symbol": "AAPL;rm"}, "invalid_arguments"),
    ("flashalpha_key_levels", {"symbol": "A" * 13}, "invalid_arguments"),
    ("flashalpha_key_levels", {"symbol": ""}, "invalid_arguments"),
    ("flashalpha_key_levels", {"symbol": 123}, "invalid_arguments"),
    ("flashalpha_key_levels", {"symbol": "AAPL/../x"}, "invalid_arguments"),
    ("flashalpha_key_levels", {"symbol": "AAPL", "extra": 1}, "invalid_arguments"),
    ("flashalpha_key_levels", {}, "invalid_arguments"),
    ("flashalpha_key_levels", None, "invalid_arguments"),
    ("flashalpha_key_levels", "[1, 2]", "invalid_arguments"),
    ("flashalpha_key_levels", "{not json", "invalid_arguments"),
    ("flashalpha_key_levels", ["AAPL"], "invalid_arguments"),
    ("flashalpha_bsm_greeks", '{"spot": NaN, "strike": 105, "dte": 30, "sigma": 0.25}', "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": math.inf, "strike": 105, "dte": 30, "sigma": 0.25}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": 100, "strike": 105, "dte": 30, "sigma": 0}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": -1, "strike": 105, "dte": 30, "sigma": 0.25}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": 100, "strike": 105, "dte": -1, "sigma": 0.25}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": "100", "strike": 105, "dte": 30, "sigma": 0.25}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": True, "strike": 105, "dte": 30, "sigma": 0.25}, "invalid_arguments"),
    ("flashalpha_bsm_greeks", {"spot": 100, "strike": 105, "dte": 30, "sigma": 0.25, "type": "straddle"},
     "invalid_arguments"),
    ("flashalpha_implied_volatility", {"spot": 100, "strike": 105, "dte": 30, "price": 2.5, "r": math.nan},
     "invalid_arguments"),
    ("flashalpha_gex", {"symbol": "AAPL", "expiration": "2030-13-01"}, "invalid_arguments"),
    ("flashalpha_gex", {"symbol": "AAPL", "expiration": "01/11/2030"}, "invalid_arguments"),
    ("flashalpha_gex", {"symbol": "AAPL", "expiration": "2030-1-11"}, "invalid_arguments"),
])
def test_invalid_calls_return_an_error_with_zero_client_calls(fake, name, arguments, expected):
    runner = FlashAlphaToolRunner(fake, tier="growth")
    _assert_error(runner.run(name, arguments), expected)
    assert fake.calls == []


def test_max_pain_rejects_next(fake):
    _assert_error(FlashAlphaToolRunner(fake, tier="basic").run(
        "flashalpha_max_pain", {"symbol": "AAPL", "expiration": "next"}), "invalid_arguments")
    assert fake.calls == []


@pytest.mark.parametrize("name,plan", [("flashalpha_max_pain", "Basic"), ("flashalpha_exposure_summary", "Growth")])
def test_a_tool_above_the_tier_names_the_plan_without_a_request(fake, name, plan):
    err = _assert_error(FlashAlphaToolRunner(fake).run(name, {"symbol": "AAPL"}), "plan_required")
    assert err["required_plan"] == plan
    assert err["current_plan"] == "Free"
    assert plan in err["message"]
    assert fake.calls == []


def test_growth_tool_on_a_basic_runner(fake):
    err = _assert_error(FlashAlphaToolRunner(fake, tier="basic").run(
        "flashalpha_exposure_summary", {"symbol": "AAPL"}), "plan_required")
    assert err["required_plan"] == "Growth"
    assert fake.calls == []


@pytest.mark.parametrize("name,arguments", [
    ("flashalpha_key_levels", {"symbol": "."}),
    ("flashalpha_key_levels", {"symbol": ".."}),
    ("flashalpha_key_levels", {"symbol": "^=-"}),
    ("flashalpha_bsm_greeks", {"spot": 10 ** 400, "strike": 105, "dte": 30, "sigma": 0.25}),
    ("flashalpha_bsm_greeks", '{"spot": 1' + "0" * 400 + ', "strike": 105, "dte": 30, "sigma": 0.25}'),
    ("flashalpha_key_levels", "[" * 100000 + "]" * 100000),
])
def test_edge_inputs_return_an_error_not_an_exception(fake, name, arguments):
    _assert_error(FlashAlphaToolRunner(fake).run(name, arguments), "invalid_arguments")
    assert fake.calls == []


def test_a_long_unknown_argument_list_does_not_leak_a_key_prefix(fake):
    # Shortening the message must not cut the key in half before it is masked.
    args = {"symbol": "AAPL", "a" * 100: 1, SENTINEL_KEY: 1}
    result = FlashAlphaToolRunner(fake).run("flashalpha_key_levels", args)
    _assert_error(result, "invalid_arguments")
    assert SENTINEL_KEY[:12] not in json.dumps(result)
    assert fake.calls == []


def test_validation_errors_never_echo_the_key(fake):
    runner = FlashAlphaToolRunner(fake, tier="growth")
    for name, args in [
        (SENTINEL_KEY, {"symbol": "AAPL"}),
        ("flashalpha_key_levels", {"symbol": SENTINEL_KEY}),
        ("flashalpha_key_levels", {"symbol": "AAPL", SENTINEL_KEY: 1}),
        ("flashalpha_gex", {"symbol": "AAPL", "expiration": SENTINEL_KEY}),
    ]:
        assert SENTINEL_KEY not in json.dumps(runner.run(name, args))
    assert fake.calls == []


# ── API errors ──────────────────────────────────────────────────────


def test_tier_restricted_maps_to_required_plan(fake):
    fake.raise_exc = TierRestrictedError(
        "Symbol SPY needs the Basic plan.", status_code=403, current_plan="Free", required_plan="Basic",
        response={"try_instead": "/v1/exposure/levels/AAPL"},
    )
    err = _assert_error(FlashAlphaToolRunner(fake).run("flashalpha_key_levels", {"symbol": "SPY"}), "tier_restricted")
    assert err["status_code"] == 403
    assert err["required_plan"] == "Basic"
    assert err["current_plan"] == "Free"
    assert err["try_instead"] == "/v1/exposure/levels/AAPL"


def test_tier_restricted_stock_quote_keeps_its_try_instead(fake):
    fake.raise_exc = TierRestrictedError(
        "Symbol SPY needs the Basic plan.", status_code=403, current_plan="Free", required_plan="Basic",
        response={"try_instead": "/stockquote/AAPL"},
    )
    err = _assert_error(FlashAlphaToolRunner(fake).run("flashalpha_stock_quote", {"symbol": "SPY"}), "tier_restricted")
    assert err["try_instead"] == "/stockquote/AAPL"
    fake.raise_exc = TierRestrictedError(
        "Symbol SPY needs the Basic plan.", status_code=403, current_plan="Free", required_plan="Basic",
        response={"try_instead": "https://elsewhere.example/x"},
    )
    err = _assert_error(FlashAlphaToolRunner(fake).run("flashalpha_stock_quote", {"symbol": "SPY"}), "tier_restricted")
    assert err["try_instead"] is None


def test_sdk_exception_text_with_the_key_comes_back_masked(fake):
    fake.raise_exc = FlashAlphaError(f"bad request for key {SENTINEL_KEY} and {SENTINEL_KEY!r}", status_code=400)
    result = FlashAlphaToolRunner(fake).run("flashalpha_key_levels", {"symbol": "AAPL"})
    err = _assert_error(result, "api_error")
    assert err["status_code"] == 400
    assert SENTINEL_KEY not in json.dumps(result)
    assert "***" in err["message"]


def test_network_error_text_with_the_key_comes_back_masked(fake):
    fake.raise_exc = requests.ConnectionError("x" * 400 + SENTINEL_KEY)
    result = FlashAlphaToolRunner(fake).run("flashalpha_stock_quote", {"symbol": "AAPL"})
    _assert_error(result, "network_error")
    assert SENTINEL_KEY not in json.dumps(result)


def test_a_successful_result_holding_the_key_is_masked(fake, monkeypatch):
    monkeypatch.setattr(FakeClient, "exposure_levels", lambda self, s: {"symbol": s, "note": SENTINEL_KEY})
    result = FlashAlphaToolRunner(fake).run("flashalpha_key_levels", {"symbol": "AAPL"})
    assert result == {"symbol": "AAPL", "note": "***"}


# ── the real SDK with an in-memory Session.get ──────────────────────


def _response(status, body):
    resp = requests.Response()
    resp.status_code = status
    resp._content = json.dumps(body).encode()
    resp.headers["Content-Type"] = "application/json"
    return resp


class MemoryGet:
    """Stands in for ``requests.Session.get``: answers from a dict of path -> (status, body)."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def __call__(self, url, params=None, timeout=None):
        assert url.startswith(BASE + "/")
        path = url[len(BASE):]
        self.requests.append((path, params))
        status, body = self.routes[path]
        return _response(status, body)


def _real_runner(monkeypatch, routes, **kwargs):
    monkeypatch.setenv("FLASHALPHA_API_KEY", SENTINEL_KEY)
    runner = FlashAlphaToolRunner(**kwargs)
    get = MemoryGet(routes)
    monkeypatch.setattr(runner._client._session, "get", get)
    return runner, get


def test_real_sdk_key_levels_like_the_readme(monkeypatch):
    runner, get = _real_runner(monkeypatch, {"/v1/exposure/levels/AAPL": (200, SAMPLE_LEVELS)})
    result = runner.run("flashalpha_key_levels", '{"symbol": "AAPL"}')
    assert result["levels"]["call_wall"] == 260.0
    assert get.requests == [("/v1/exposure/levels/AAPL", None)]


def test_real_sdk_gex_next_makes_two_requests(monkeypatch):
    runner, get = _real_runner(monkeypatch, {
        "/v1/options/AAPL": (200, SAMPLE_CHAIN),
        "/v1/exposure/gex/AAPL": (200, SAMPLE_GEX),
    }, max_strikes=2)
    result = runner.run("flashalpha_gex", {"symbol": "AAPL"})
    assert get.requests == [("/v1/options/AAPL", None), ("/v1/exposure/gex/AAPL", {"expiration": NEXT})]
    assert [r["strike"] for r in result["strikes"]] == [240.0, 250.0]


def test_real_sdk_greeks_query(monkeypatch):
    runner, get = _real_runner(monkeypatch, {"/v1/pricing/greeks": (200, {"theoretical_price": 1.5})})
    runner.run("flashalpha_bsm_greeks", {"spot": 100, "strike": 105, "dte": 30, "sigma": 0.25})
    assert get.requests == [("/v1/pricing/greeks", {"spot": 100, "strike": 105, "dte": 30, "sigma": 0.25, "type": "call"})]


def test_real_sdk_401_maps_to_authentication_error_without_the_key(monkeypatch):
    runner, _ = _real_runner(monkeypatch, {
        "/v1/exposure/levels/AAPL": (401, {"title": "Unauthorized", "status": 401, "detail": "Invalid API key."}),
    })
    result = runner.run("flashalpha_key_levels", {"symbol": "AAPL"})
    err = _assert_error(result, "authentication_error")
    assert err["status_code"] == 401
    assert SENTINEL_KEY not in json.dumps(result)


def test_real_sdk_403_body_maps_plans(monkeypatch):
    runner, _ = _real_runner(monkeypatch, {"/v1/exposure/summary/AAPL": (403, {
        "status": "ERROR", "error": "tier_restricted",
        "message": "This endpoint requires the Growth plan or higher.",
        "current_plan": "Basic", "required_plan": "Growth",
    })}, tier="growth")
    err = _assert_error(runner.run("flashalpha_exposure_summary", {"symbol": "AAPL"}), "tier_restricted")
    assert (err["required_plan"], err["current_plan"], err["status_code"]) == ("Growth", "Basic", 403)


def test_real_sdk_error_echoing_the_key_is_masked(monkeypatch):
    runner, _ = _real_runner(monkeypatch, {
        "/stockquote/AAPL": (400, {"message": f"key {SENTINEL_KEY} is malformed"}),
    })
    result = runner.run("flashalpha_stock_quote", {"symbol": "AAPL"})
    assert _assert_error(result, "api_error")["status_code"] == 400
    assert SENTINEL_KEY not in json.dumps(result)


def test_real_sdk_iv_422(monkeypatch):
    runner, _ = _real_runner(monkeypatch, {"/v1/pricing/iv": (422, {"message": "no solution"})})
    err = _assert_error(runner.run("flashalpha_implied_volatility",
                                   {"spot": 100, "strike": 105, "dte": 30, "price": 99}), "api_error")
    assert err["status_code"] == 422
    assert "arbitrage-free range" in err["message"]


def test_real_sdk_429(monkeypatch):
    runner, _ = _real_runner(monkeypatch, {"/v1/exposure/levels/AAPL": (429, {
        "message": "You have exceeded your daily API quota.", "current_plan": "Free",
    })})
    err = _assert_error(runner.run("flashalpha_key_levels", {"symbol": "AAPL"}), "rate_limited")
    assert (err["status_code"], err["current_plan"]) == (429, "Free")


# ── README and example ──────────────────────────────────────────────

SECTION = "## LLM function calling without a framework (OpenAI, Anthropic)"
EXAMPLE = ROOT / "examples" / "ai_function_calling.py"


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _section(text):
    start = text.index(SECTION)
    end = text.find("\n## ", start + len(SECTION))
    return text[start:end if end != -1 else len(text)]


def test_readme_section_follows_the_cli_section():
    readme = _read("README.md")
    assert readme.index("## Command line") < readme.index(SECTION) < readme.index("## Options data as pandas DataFrames")


def test_readme_first_block_equals_the_example_file():
    section = _section(_read("README.md"))
    blocks = re.findall(r"```python\n(.*?)```", section, re.DOTALL)
    example = EXAMPLE.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert blocks[0] == example
    ast.parse(example)
    for line in (
        "from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas",
        'tools = get_tool_schemas("openai")',
        'print([t["function"]["name"] for t in tools])',
        "runner = FlashAlphaToolRunner()  # reads FLASHALPHA_API_KEY",
        """print(runner.run("flashalpha_key_levels", '{"symbol": "AAPL"}'))""",
    ):
        assert line in example
    assert "SPY" not in example


def test_readme_loops_parse_and_pass_arguments_to_the_runner():
    section = _section(_read("README.md"))
    blocks = re.findall(r"```python\n(.*?)```", section, re.DOTALL)
    assert len(blocks) >= 3
    for block in blocks:
        ast.parse(block)
    openai_loop = next(b for b in blocks if "chat.completions.create" in b)
    anthropic_loop = next(b for b in blocks if "messages.create" in b)
    assert "runner.run(call.function.name, call.function.arguments)" in openai_loop
    assert "json.dumps(result)" in openai_loop
    assert "runner.run(block.name, block.input)" in anthropic_loop
    assert "json.dumps(" in anthropic_loop


def test_readme_output_is_labelled_sample_data_and_names_the_key_rule():
    section = _section(_read("README.md"))
    assert "Sample data" in section
    assert "the model provider never receives it" in section


def test_readme_printed_names_match_the_schemas():
    section = _section(_read("README.md"))
    assert str(FREE_TOOLS) in section


def test_llms_txt_mirrors_the_section():
    llms = _read("llms.txt")
    assert "flashalpha.ai" in llms
    assert "get_tool_schemas" in llms and "FlashAlphaToolRunner" in llms
    assert "the model provider never receives it" in llms


def test_pyproject_keywords():
    pyproject = _read("pyproject.toml")
    for word in ("openai function calling", "anthropic tool use", "llm tools", "gamma exposure"):
        assert f'"{word}"' in pyproject
