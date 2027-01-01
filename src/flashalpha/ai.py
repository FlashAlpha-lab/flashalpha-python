"""LLM function calling without a framework: OpenAI and Anthropic tool schemas plus a safe runner.

``get_tool_schemas()`` returns FlashAlpha options analytics tools (key levels,
option expirations, gamma exposure (GEX) by strike, stock quote, Black-Scholes
Greeks, implied volatility, and on higher plans max pain and the exposure
summary) as JSON Schema in the shape OpenAI Chat Completions, the OpenAI
Responses API or the Anthropic Messages API expects. ``FlashAlphaToolRunner``
runs the tool call the model asks for through this SDK and returns a plain,
JSON-serialisable ``dict``.

Usage::

    from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas

    tools = get_tool_schemas("openai")       # pass as tools=... to the model
    runner = FlashAlphaToolRunner()          # reads FLASHALPHA_API_KEY
    result = runner.run("flashalpha_key_levels", '{"symbol": "AAPL"}')

The API key is never part of a schema or of a tool argument, so the model
provider never receives it. ``run()`` checks the tool name and the arguments
before any request, and returns every validation or API error as
``{"error": {...}}`` with the key masked, so a tool loop never breaks on an
exception.

Plans: six tools run on a Free key (single stocks such as AAPL; ETFs and
indexes such as SPY, QQQ and SPX need Basic). ``tier="basic"`` adds max pain,
``tier="growth"`` adds the exposure summary.

This module uses only the standard library and the SDK. ``import flashalpha``
does not import it.

Docs: https://flashalpha.com/docs
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfoNotFoundError

import requests

from .cli import SYMBOL_PATTERN as _CLI_SYMBOL_PATTERN
from .cli import _largest, _parse_date, _plain, _redact, _redact_json, next_expiration
from .client import FlashAlpha
from .exceptions import (
    AuthenticationError,
    FlashAlphaError,
    NotFoundError,
    RateLimitError,
    ServerError,
    TierRestrictedError,
)

__all__ = ["FlashAlphaToolRunner", "get_tool_schemas", "TOOL_FORMATS", "TIERS"]

ENV_KEY = "FLASHALPHA_API_KEY"
SIGNUP_URL = "https://flashalpha.com"

TOOL_FORMATS = ("openai", "openai_responses", "anthropic")
TIERS = ("free", "basic", "growth")
_PLAN_NAMES = {"free": "Free", "basic": "Basic", "growth": "Growth"}
_RANK = {tier: i for i, tier in enumerate(TIERS)}

ToolFormat = Literal["openai", "openai_responses", "anthropic"]
Tier = Literal["free", "basic", "growth"]

# The same symbol check as the ``quote`` and ``expirations`` commands of ``flashalpha.cli``.
SYMBOL_PATTERN = _CLI_SYMBOL_PATTERN
_SYMBOL = re.compile(SYMBOL_PATTERN)
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
NEXT = "next"
MAX_STRIKES_LIMIT = 500

# ── descriptions ────────────────────────────────────────────────────

_FREE_NOTE = (
    " On the Free plan (5 requests a day), ETFs and indexes (SPY, QQQ, SPX) need Basic, "
    "so use single stocks such as AAPL."
)
_FLIP_NOTE = (
    " gamma_flip is a level only when gamma_flip_status is 'available'; with any other "
    "status it is null or an unverified number, so do not report it as a level."
)

_SYMBOL_PROPERTY = {
    "type": "string",
    "description": "Underlying ticker symbol, e.g. AAPL.",
    "pattern": SYMBOL_PATTERN,
}


def _number(description: str, *, minimum: float | None = None, exclusive: bool = True) -> dict:
    prop: dict[str, Any] = {"type": "number", "description": description}
    if minimum is not None:
        prop["exclusiveMinimum" if exclusive else "minimum"] = minimum
    return prop


def _contract_properties(last: str, last_description: str) -> dict:
    return {
        "spot": _number("Underlying spot price, greater than 0.", minimum=0),
        "strike": _number("Strike price, greater than 0.", minimum=0),
        "dte": _number("Days to expiration, 0 or more.", minimum=0, exclusive=False),
        last: _number(last_description, minimum=0),
        "type": {"type": "string", "enum": ["call", "put"], "default": "call",
                 "description": "Option type: call or put. Default call."},
        "r": _number("Risk-free rate, annualised decimal (0.045 is 4.5%). Optional; the API has a default."),
        "q": _number("Dividend yield, annualised decimal (0.013 is 1.3%). Optional; the API has a default."),
    }


def _object(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


class _Tool:
    """One tool: its name, plan, description, JSON Schema and the runner method that runs it."""

    def __init__(self, name: str, plan: str, description: str, parameters: dict, handler: str):
        self.name = name
        self.plan = plan
        self.description = description
        self.parameters = parameters
        self.handler = handler


_TOOLS: tuple[_Tool, ...] = (
    _Tool(
        "flashalpha_key_levels",
        "free",
        "Free plan. Key options exposure levels for one symbol (GET /v1/exposure/levels/{symbol}): "
        "call wall, put wall, gamma flip with gamma_flip_status, max positive and max negative gamma "
        "strikes, highest open interest strike and 0DTE magnet, plus underlying_price and as_of."
        + _FLIP_NOTE + _FREE_NOTE,
        _object({"symbol": _SYMBOL_PROPERTY}, ["symbol"]),
        "_key_levels",
    ),
    _Tool(
        "flashalpha_option_expirations",
        "free",
        "Free plan. Listed option expirations for one symbol (GET /v1/options/{ticker}): the dates "
        "in ascending order, next_expiration (the first listed expiry after today's New York date) "
        "and expiration_count. Use it to pick an expiration for flashalpha_gex." + _FREE_NOTE,
        _object({"symbol": _SYMBOL_PROPERTY}, ["symbol"]),
        "_option_expirations",
    ),
    _Tool(
        "flashalpha_gex",
        "free",
        "Free plan. Gamma exposure (GEX) by strike for one expiration (GET /v1/exposure/gex/{symbol}). "
        "expiration 'next' (the default) uses the first listed expiry after today's New York date "
        "(2 requests); a YYYY-MM-DD date uses 1 request. Returns net_gex, gamma_flip, "
        "gamma_flip_status, underlying_price, strikes_total and the strikes with the largest "
        "absolute net_gex, in strike order. GEX values are dollars per 1% move in the underlying. "
        "A same-day expiry needs Growth." + _FLIP_NOTE + _FREE_NOTE,
        _object({
            "symbol": _SYMBOL_PROPERTY,
            "expiration": {
                "type": "string",
                "description": "'next' or an expiration date as YYYY-MM-DD. Default 'next'.",
                "default": NEXT,
            },
        }, ["symbol"]),
        "_gex",
    ),
    _Tool(
        "flashalpha_stock_quote",
        "free",
        "Free plan. Latest stock quote for one ticker (GET /stockquote/{ticker}): bid, ask, mid, "
        "lastPrice and lastUpdate. lastPrice equals mid on this path; it is not a last-trade print. "
        "Outside trading hours the quote can be from an earlier session." + _FREE_NOTE,
        _object({"symbol": _SYMBOL_PROPERTY}, ["symbol"]),
        "_stock_quote",
    ),
    _Tool(
        "flashalpha_bsm_greeks",
        "free",
        "Free plan. Black-Scholes-Merton theoretical price and options Greeks (first order delta, "
        "gamma, theta, vega, rho; second and third order) for the inputs given (GET "
        "/v1/pricing/greeks). No market data and no symbol: it prices the contract described.",
        _object(_contract_properties("sigma", "Implied volatility, annualised decimal (0.25 is 25%), greater than 0."),
                ["spot", "strike", "dte", "sigma"]),
        "_bsm_greeks",
    ),
    _Tool(
        "flashalpha_implied_volatility",
        "free",
        "Free plan. Implied volatility solved from an option price and the inputs given (GET "
        "/v1/pricing/iv): implied_volatility as a decimal and implied_volatility_pct in percent. "
        "No symbol. A price outside the arbitrage-free range returns an error with status 422.",
        _object(_contract_properties("price", "Option price, e.g. the mid, greater than 0."),
                ["spot", "strike", "dte", "price"]),
        "_implied_volatility",
    ),
    _Tool(
        "flashalpha_max_pain",
        "basic",
        "Basic plan or higher. Max pain for one symbol (GET /v1/maxpain/{symbol}): the strike where "
        "the total intrinsic value of open options at expiry is lowest, its distance from spot, "
        "put/call open interest ratio, pin probability (a 0-100 score), dealer alignment and, "
        "without an expiration, max pain by expiration.",
        _object({
            "symbol": _SYMBOL_PROPERTY,
            "expiration": {
                "type": "string",
                "description": "One expiration as YYYY-MM-DD. Omit for the full chain.",
                "pattern": DATE_PATTERN,
            },
        }, ["symbol"]),
        "_max_pain",
    ),
    _Tool(
        "flashalpha_exposure_summary",
        "growth",
        "Growth plan or higher. Full dealer exposure summary for one symbol (GET "
        "/v1/exposure/summary/{symbol}): net GEX, DEX, VEX and CHEX totals, the gamma regime, "
        "gamma flip with gamma_flip_status, estimated dealer hedging for +/-1% spot moves and the "
        "0DTE share of GEX." + _FLIP_NOTE,
        _object({"symbol": _SYMBOL_PROPERTY}, ["symbol"]),
        "_exposure_summary",
    ),
)

_BY_NAME = {tool.name: tool for tool in _TOOLS}


def _check_tier(tier: Any) -> str:
    # The value is not echoed: a key passed by mistake must not appear in the message.
    if not isinstance(tier, str) or tier not in _RANK:
        raise ValueError("tier must be 'free', 'basic' or 'growth'")
    return tier


def _tools_for(tier: str) -> list[_Tool]:
    return [tool for tool in _TOOLS if _RANK[tool.plan] <= _RANK[tier]]


def _schema(tool: _Tool, format: str) -> dict:
    parameters = copy.deepcopy(tool.parameters)
    if format == "openai":
        return {"type": "function", "function": {
            "name": tool.name, "description": tool.description, "parameters": parameters,
        }}
    if format == "openai_responses":
        # strict is set to False explicitly: strict mode needs every property to be required,
        # and these tools have optional arguments.
        return {"type": "function", "name": tool.name, "description": tool.description,
                "parameters": parameters, "strict": False}
    return {"name": tool.name, "description": tool.description, "input_schema": parameters}


def get_tool_schemas(format: ToolFormat = "openai", tier: Tier = "free") -> list[dict]:
    """FlashAlpha tools as JSON Schema tool definitions for an LLM API.

    Parameters
    ----------
    format : {"openai", "openai_responses", "anthropic"}
        ``"openai"``: the Chat Completions shape
        ``{"type": "function", "function": {"name", "description", "parameters"}}``.
        ``"openai_responses"``: the Responses API shape
        ``{"type": "function", "name", "description", "parameters", "strict": False}``.
        ``"anthropic"``: the Messages API shape ``{"name", "description", "input_schema"}``.
    tier : {"free", "basic", "growth"}
        The plan of your FlashAlpha key. ``"free"`` gives 6 tools, ``"basic"`` adds
        ``flashalpha_max_pain`` (7), ``"growth"`` adds ``flashalpha_exposure_summary`` (8).

    Returns
    -------
    list of dict
        A new list on every call. Each parameters object is JSON Schema with
        ``"type": "object"``, a ``required`` list and ``"additionalProperties": False``.
        No schema has an API key property: the key stays in your process.

    Raises
    ------
    ValueError
        For an unknown ``format`` or ``tier``.
    """
    if not isinstance(format, str) or format not in TOOL_FORMATS:
        raise ValueError("format must be 'openai', 'openai_responses' or 'anthropic'")
    return [_schema(tool, format) for tool in _tools_for(_check_tier(tier))]


# ── runner ──────────────────────────────────────────────────────────


def _now() -> datetime:
    """The current moment in UTC (tests replace this to freeze the clock)."""
    return datetime.now(timezone.utc)


class _ToolError(Exception):
    """A validation failure inside ``run()``: turned into an ``{"error": ...}`` result."""

    def __init__(self, type: str, message: str, **fields: Any):
        super().__init__(message)
        self.type = type
        self.message = message
        self.fields = fields


def _error(type: str, message: str, *, status_code: int | None = None, required_plan: str | None = None,
           current_plan: str | None = None, try_instead: str | None = None) -> dict:
    return {"error": {
        "type": type,
        "message": message,
        "status_code": status_code,
        "required_plan": required_plan,
        "current_plan": current_plan,
        "try_instead": try_instead,
    }}


def _one_line(text: Any, limit: int = 300) -> str:
    flat = " ".join(str(text).split())
    flat = "".join(ch for ch in flat if ch.isprintable())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class FlashAlphaToolRunner:
    """Runs FlashAlpha tool calls from an LLM and returns JSON-serialisable dicts.

    Parameters
    ----------
    client : FlashAlpha, optional
        An SDK client to use. When omitted, one is made from ``api_key``.
    api_key : str, optional
        Your FlashAlpha API key. When neither ``client`` nor ``api_key`` is given,
        it is read from the ``FLASHALPHA_API_KEY`` environment variable. A missing
        key does not raise here: ``run()`` returns an error naming the variable.
    tier : {"free", "basic", "growth"}
        The plan of the key. Tools above it return an error naming the plan,
        without a request. Default ``"free"``.
    max_strikes : int
        How many strikes ``flashalpha_gex`` returns at most: the ones with the
        largest absolute ``net_gex``, in strike order. 1 to 500, default 20.

    Raises
    ------
    ValueError
        Only for a bad ``tier`` or ``max_strikes``. The message does not repeat the value.

    Notes
    -----
    The key is never part of a schema, a tool argument, a result, an error
    message or ``repr(runner)``. Every string in an error result has the key
    replaced by ``***``.
    """

    def __init__(
        self,
        client: FlashAlpha | None = None,
        *,
        api_key: str | None = None,
        tier: Tier = "free",
        max_strikes: int = 20,
    ):
        self._tier = _check_tier(tier)
        if isinstance(max_strikes, bool) or not isinstance(max_strikes, int) or not (
            1 <= max_strikes <= MAX_STRIKES_LIMIT
        ):
            raise ValueError(f"max_strikes must be a whole number from 1 to {MAX_STRIKES_LIMIT}")
        self._max_strikes = max_strikes
        self._key_problem: str | None = None

        secrets: list[str] = []
        if isinstance(api_key, str):
            secrets.extend({api_key, api_key.strip()})
        if client is not None:
            client_key = getattr(client, "api_key", None)
            if isinstance(client_key, str):
                secrets.append(client_key)
            self._client: Any = client
        else:
            raw = api_key if isinstance(api_key, str) else os.environ.get(ENV_KEY, "")
            if isinstance(raw, str) and raw not in secrets:
                secrets.extend({raw, raw.strip()})
            key = raw.strip() if isinstance(raw, str) else ""
            self._client = None
            if not key:
                self._key_problem = f"No FlashAlpha API key: set {ENV_KEY} (get a free key at {SIGNUP_URL})"
            elif not (key.isascii() and key.isprintable()):
                self._key_problem = f"The API key holds characters an API key cannot contain: check {ENV_KEY}"
            else:
                self._client = FlashAlpha(key)
        # Longest first, so a key that contains another secret is masked whole.
        # A blank value is not a key: masking it would replace every space in every result.
        self._secrets = tuple(sorted({s for s in secrets if s.strip()}, key=len, reverse=True))

    def __repr__(self) -> str:
        return (
            f"FlashAlphaToolRunner(tier={self._tier!r}, max_strikes={self._max_strikes}, "
            f"tools={len(self.tool_names)})"
        )

    @property
    def tier(self) -> str:
        """The plan this runner was created for: ``"free"``, ``"basic"`` or ``"growth"``."""
        return self._tier

    @property
    def tool_names(self) -> list[str]:
        """Names of the tools this runner's tier allows, in schema order."""
        return [tool.name for tool in _tools_for(self._tier)]

    # ── public entry point ──────────────────────────────────────────

    def run(self, name: str, arguments: dict | str | None = None) -> dict:
        """Run one tool call and return its result as a dict.

        Parameters
        ----------
        name : str
            The tool name the model chose, e.g. ``"flashalpha_key_levels"``.
        arguments : dict, str or None
            The model's arguments: a dict (Anthropic ``tool_use.input``) or a JSON
            object string (OpenAI ``function.arguments``), parsed with ``json.loads``
            only. None means no arguments.

        Returns
        -------
        dict
            The tool result on success. On any failure
            ``{"error": {"type", "message", "status_code", "required_plan",
            "current_plan", "try_instead"}}``; fields that do not apply are None.
            Validation runs before any request: an unknown tool, a tool above the
            runner's tier, arguments that are not an object, an unknown argument,
            a bad symbol, a number that is not finite or out of range, or a date
            that is not YYYY-MM-DD returns an error without calling the API.
        """
        try:
            tool, args = self._validate(name, arguments)
            if self._client is None:
                return self._masked(_error("missing_api_key", self._key_problem or "No FlashAlpha API key"))
            result = getattr(self, tool.handler)(**args)
            if not isinstance(result, dict):
                raise _ToolError("unexpected_response",
                                 f"Unexpected response from the FlashAlpha API ({type(result).__name__})")
            return self._masked(result)
        except _ToolError as exc:
            return self._masked(_error(exc.type, exc.message, **exc.fields))
        except FlashAlphaError as exc:
            return self._masked(self._api_error(exc, name))
        except ZoneInfoNotFoundError:
            return _error("missing_time_zone_data",
                          "No time zone data for America/New_York; run: pip install tzdata")
        except requests.RequestException as exc:
            return self._masked(_error(
                "network_error",
                f"Could not reach the FlashAlpha API: {type(exc).__name__}: {self._mask(_one_line(self._mask(exc)))}",
            ))

    # ── masking ─────────────────────────────────────────────────────

    def _mask(self, text: Any) -> str:
        out = str(text)
        for secret in self._secrets:
            out = _redact(out, secret)
        return out

    def _masked(self, value: Any) -> Any:
        for secret in self._secrets:
            value = _redact_json(value, secret)
        return value

    # ── validation (no request) ─────────────────────────────────────

    def _validate(self, name: Any, arguments: Any) -> tuple[_Tool, dict]:
        tool = _BY_NAME.get(name) if isinstance(name, str) else None
        if tool is None:
            # The requested name is not echoed back.
            raise _ToolError("unknown_tool", f"Unknown tool. Available tools: {', '.join(self.tool_names)}")
        if _RANK[tool.plan] > _RANK[self._tier]:
            plan = _PLAN_NAMES[tool.plan]
            raise _ToolError(
                "plan_required",
                f"{tool.name} needs the {plan} plan or higher; this runner was created for the "
                f"{_PLAN_NAMES[self._tier]} plan (tier={self._tier!r}). Plans: {SIGNUP_URL}",
                required_plan=plan,
                current_plan=_PLAN_NAMES[self._tier],
            )

        if arguments is None:
            args: Any = {}
        elif isinstance(arguments, str):
            if not arguments.strip():
                args = {}
            else:
                try:
                    args = json.loads(arguments)
                except (ValueError, RecursionError):
                    # RecursionError: JSON nested too deeply to parse.
                    raise _ToolError("invalid_arguments", "arguments are not valid JSON") from None
        else:
            args = arguments
        if not isinstance(args, dict):
            raise _ToolError("invalid_arguments", "arguments must be a JSON object")

        schema = tool.parameters
        allowed = schema["properties"]
        unknown = sorted(str(k) for k in args if k not in allowed)
        if unknown:
            # Mask before shortening: a cut could leave a prefix of the key that no longer matches.
            raise _ToolError(
                "invalid_arguments",
                f"Unknown argument(s): {_one_line(self._mask(', '.join(unknown)), 120)}. "
                f"{tool.name} takes: {', '.join(allowed)}",
            )
        # A null optional argument counts as absent.
        present = {k: v for k, v in args.items() if v is not None}
        missing = [k for k in schema["required"] if k not in present]
        if missing:
            raise _ToolError("invalid_arguments", f"Missing required argument(s): {', '.join(missing)}")
        return tool, {k: self._check(k, v, tool) for k, v in present.items()}

    def _check(self, field: str, value: Any, tool: _Tool) -> Any:
        if field == "symbol":
            # A letter or digit is required too: "." or ".." would change the request path.
            if (not isinstance(value, str) or not _SYMBOL.fullmatch(value.strip())
                    or not any(ch.isalnum() for ch in value)):
                raise _ToolError("invalid_arguments",
                                 "symbol must be 1 to 12 letters, digits or . ^ = - (e.g. AAPL)")
            return value.strip().upper()
        if field == "expiration":
            if tool.name == "flashalpha_gex" and isinstance(value, str) and value.strip().lower() == NEXT:
                return NEXT
            if _parse_date(value) is None:
                expected = "'next' or a date as YYYY-MM-DD" if tool.name == "flashalpha_gex" else "a date as YYYY-MM-DD"
                raise _ToolError("invalid_arguments", f"expiration must be {expected}")
            return value
        if field == "type":
            if not isinstance(value, str) or value.strip().lower() not in ("call", "put"):
                raise _ToolError("invalid_arguments", "type must be 'call' or 'put'")
            return value.strip().lower()
        # Numbers: spot, strike, dte, sigma, price, r, q.
        if not _is_number(value):
            raise _ToolError("invalid_arguments", f"{field} must be a finite number")
        try:
            finite = math.isfinite(value)
        except OverflowError:  # an int too large for a float
            finite = False
        if not finite:
            raise _ToolError("invalid_arguments", f"{field} must be a finite number")
        if field == "dte":
            if value < 0:
                raise _ToolError("invalid_arguments", "dte must be 0 or more")
        elif field in ("spot", "strike", "sigma", "price") and value <= 0:
            raise _ToolError("invalid_arguments", f"{field} must be greater than 0")
        return value

    # ── API errors ──────────────────────────────────────────────────

    def _api_error(self, exc: FlashAlphaError, name: str) -> dict:
        text = _one_line(self._mask(exc))
        status = exc.status_code
        if isinstance(exc, AuthenticationError):
            return _error("authentication_error",
                          f"Authentication failed: the API refused the key; check {ENV_KEY}",
                          status_code=401 if status is None else status)
        if isinstance(exc, TierRestrictedError):
            tool = _BY_NAME.get(name)
            required = _plain(exc.required_plan, 40)
            if required is None and tool is not None and tool.plan != "free":
                required = _PLAN_NAMES[tool.plan]
            body = exc.response if isinstance(exc.response, dict) else {}
            hint = _plain(body.get("try_instead"))
            # The same call on a Free single stock: a /v1/ path, or /stockquote/ for the quote tool.
            hint = hint if hint and hint.startswith(("/v1/", "/stockquote/")) else None
            message = text or "This request needs a higher plan"
            if required:
                message += f" (needs the {required} plan or higher)"
            return _error("tier_restricted", f"{message}. Plans: {SIGNUP_URL}", status_code=status,
                          required_plan=required, current_plan=_plain(exc.current_plan, 40), try_instead=hint)
        if isinstance(exc, RateLimitError):
            message = text or "Rate limit or daily quota exceeded"
            if exc.retry_after:
                message += f" Retry after {exc.retry_after} seconds."
            body = exc.response if isinstance(exc.response, dict) else {}
            return _error("rate_limited", message, status_code=status, current_plan=_plain(body.get("current_plan"), 40))
        if isinstance(exc, NotFoundError):
            return _error("not_found", text or "Not found", status_code=status)
        if isinstance(exc, ServerError):
            return _error("server_error", text or "FlashAlpha API server error", status_code=status)
        if name == "flashalpha_implied_volatility" and status == 422:
            return _error("api_error", "The API could not determine IV: the price is outside the "
                          "arbitrage-free range (422)", status_code=422)
        return _error("api_error", text or "FlashAlpha API error", status_code=status)

    # ── tools (each makes the SDK call) ─────────────────────────────

    def _key_levels(self, symbol: str) -> Any:
        return self._client.exposure_levels(symbol)

    def _meta(self, symbol: str) -> dict:
        meta = self._client.options(symbol)
        if not isinstance(meta, dict):
            raise _ToolError("unexpected_response",
                             f"Unexpected response from the FlashAlpha API ({type(meta).__name__})")
        return meta

    def _option_expirations(self, symbol: str) -> dict:
        meta = self._meta(symbol)
        rows = meta.get("expirations")
        listed = rows if isinstance(rows, list) else []
        values = [row.get("expiration") if isinstance(row, dict) else row for row in listed]
        dates = sorted({value for value in values if _parse_date(value) is not None})
        return {
            "symbol": meta.get("symbol") or symbol,
            "expirations": dates,
            "next_expiration": next_expiration(meta, _now()),
            "expiration_count": len(dates),
        }

    def _gex(self, symbol: str, expiration: str = NEXT) -> dict:
        if expiration == NEXT:
            expiration = next_expiration(self._meta(symbol), _now())
            if expiration is None:
                raise _ToolError(
                    "no_expiration",
                    f"{symbol} lists no option expiration after today's New York date. "
                    "Pass expiration as YYYY-MM-DD (a same-day expiry needs Growth).",
                )
        resp = self._client.gex(symbol, expiration=expiration)
        if not isinstance(resp, dict):
            raise _ToolError("unexpected_response",
                             f"Unexpected response from the FlashAlpha API ({type(resp).__name__})")
        strikes = resp.get("strikes")
        rows = [row for row in strikes if isinstance(row, dict)] if isinstance(strikes, list) else []
        return {
            "symbol": resp.get("symbol") or symbol,
            "underlying_price": resp.get("underlying_price"),
            "as_of": resp.get("as_of"),
            "expiration": expiration,
            "net_gex": resp.get("net_gex"),
            "gamma_flip": resp.get("gamma_flip"),
            "gamma_flip_status": resp.get("gamma_flip_status"),
            "strikes_total": len(rows),
            "strikes": _largest(rows, self._max_strikes),
        }

    def _stock_quote(self, symbol: str) -> Any:
        return self._client.stock_quote(symbol)

    def _bsm_greeks(self, **kwargs: Any) -> Any:
        kwargs.setdefault("type", "call")
        return self._client.greeks(**kwargs)

    def _implied_volatility(self, **kwargs: Any) -> Any:
        kwargs.setdefault("type", "call")
        return self._client.iv(**kwargs)

    def _max_pain(self, symbol: str, expiration: str | None = None) -> Any:
        if expiration is None:
            return self._client.max_pain(symbol)
        return self._client.max_pain(symbol, expiration=expiration)

    def _exposure_summary(self, symbol: str) -> Any:
        return self._client.exposure_summary(symbol)
