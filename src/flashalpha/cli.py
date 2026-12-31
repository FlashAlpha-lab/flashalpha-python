"""``flashalpha`` command line: gamma exposure (GEX) and key levels in one command.

Usage::

    export FLASHALPHA_API_KEY=YOUR_API_KEY
    flashalpha levels AAPL                         # call wall, put wall, gamma flip, ...
    flashalpha gex AAPL --expiration next          # GEX by strike for the next expiry
    flashalpha gex AAPL --expiration 2027-01-15 --top 5
    flashalpha levels AAPL --json                  # the API response as JSON
    flashalpha --version

Both commands run on a Free key for single stocks such as AAPL. ``levels`` uses
1 request (``GET /v1/exposure/levels/{symbol}``). ``gex --expiration next`` uses
2 requests (``GET /v1/options/{ticker}`` to find the expiry, then
``GET /v1/exposure/gex/{symbol}?expiration=``), or 1 with an explicit date.

The API key is read only from the ``FLASHALPHA_API_KEY`` environment variable,
with surrounding whitespace removed. There is no ``--api-key`` flag, and the key
is removed from every message before it is printed.

Exit codes: 0 success, 1 API or network error (401, 403, 404, 429, ...),
2 usage error, missing key, or no listed expiry after today.

Docs: https://flashalpha.com/docs
"""

from __future__ import annotations

import argparse
import json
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

__all__ = ["main", "next_expiration", "next_expiry", "format_gex", "format_levels"]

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
            message = "invalid command (choose from gex, levels)"
        elif message.startswith("ambiguous option"):
            message = "ambiguous option (use --expiration, --top or --json in full)"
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
            "Options gamma exposure (GEX) and key levels (call wall, put wall, gamma flip) "
            f"from the FlashAlpha API. Set {ENV_KEY} to your API key (free key at {SIGNUP_URL})."
        ),
        epilog=f"Docs: {DOCS_URL}",
    )
    parser.add_argument("--version", action="version", version=f"flashalpha {_version()}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    gex = sub.add_parser(
        "gex",
        help="gamma exposure by strike for one expiration",
        description=(
            "Gamma exposure (GEX) by strike for one expiration. --expiration next uses the "
            "first listed expiry after today's New York date: 2 requests. A date uses 1 request. "
            "A same-day expiry and full-chain GEX need Growth."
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
        help="call wall, put wall, gamma flip and other key levels",
        description=(
            "Key levels from options exposure: call and put walls, gamma flip with its status, "
            "max gamma strikes, highest OI strike, 0DTE magnet. 1 request."
        ),
    )
    levels.add_argument("symbol", help="underlying symbol, e.g. AAPL")
    levels.add_argument("--json", action="store_true", help="print the raw API response as JSON")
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
    """The ``try_instead`` path of a Free-plan 403, when it is a plain API path."""
    body = exc.response if isinstance(exc.response, dict) else {}
    hint = _plain(body.get("try_instead"))
    return hint if hint and hint.startswith("/v1/") else None


def _tier_message(exc: TierRestrictedError) -> str:
    plan = _plain(exc.required_plan, 40)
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


def _run(args: argparse.Namespace, client: FlashAlpha, out: TextIO, err: TextIO, key: str = "") -> int:
    symbol = args.symbol.strip().upper()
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

    ``argv`` defaults to ``sys.argv[1:]``. Exit codes: 0 success, 1 API or
    network error, 2 usage error, missing ``FLASHALPHA_API_KEY``, or no listed
    expiration after today for ``gex --expiration next``.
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
    if not args.symbol.strip():
        print("error: SYMBOL must not be empty", file=err)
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
        _print(err, _tier_message(exc), key)
    except (NotFoundError, RateLimitError) as exc:
        _print(err, f"error: {_one_line(_redact(exc, key))} ({exc.status_code})", key)
    except FlashAlphaError as exc:
        status = f" (HTTP {exc.status_code})" if exc.status_code else ""
        _print(err, f"error: FlashAlpha API error{status}: {_one_line(_redact(exc, key))}", key)
    except ZoneInfoNotFoundError:
        print(f"error: no time zone data for {MARKET_TZ}; run: pip install tzdata", file=err)
    except requests.RequestException as exc:
        # Messages of some requests errors repeat header values; redact the key.
        detail = _redact(exc, raw_key) if raw_key else str(exc)
        _print(err, f"error: could not reach the FlashAlpha API: {type(exc).__name__}: {_one_line(detail)}", key)
    except KeyboardInterrupt:
        return 130
    return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
