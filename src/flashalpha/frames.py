"""Options data as pandas DataFrames: GEX by strike and the options chain with Greeks.

Install the extra first::

    pip install "flashalpha[pandas]"

pandas is imported inside each function, so ``import flashalpha`` keeps working
without it. The module is named ``frames`` (not ``pandas``) so it never shadows
the pandas package.

- :func:`gex_frame` - gamma exposure (GEX) by strike from
  ``GET /v1/exposure/gex/{symbol}``, one row per strike. Free plan: single stocks
  such as AAPL with one expiry after today; full-chain GEX needs Growth.
- :func:`option_chain_frame` - the options chain with bid/ask, implied volatility
  and Greeks from ``GET /optionquote/{ticker}``, one row per contract. Growth plan;
  ``svi_vol`` needs Alpha and is null (NaN) below it.

Docs: https://flashalpha.com/docs
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    import pandas

    from .client import FlashAlpha

__all__ = ["gex_frame", "option_chain_frame", "GEX_COLUMNS", "OPTION_CHAIN_COLUMNS"]

PANDAS_REQUIRED = 'pandas is required: pip install "flashalpha[pandas]"'

#: Columns of :func:`gex_frame`, in order. The index is ``strike``.
GEX_COLUMNS: tuple[str, ...] = (
    "call_gex",
    "put_gex",
    "net_gex",
    "call_oi",
    "put_oi",
    "call_volume",
    "put_volume",
    "call_oi_change",
    "put_oi_change",
)

#: Keys of the GEX response copied into ``DataFrame.attrs`` by :func:`gex_frame`.
GEX_ATTRS: tuple[str, ...] = (
    "symbol",
    "underlying_price",
    "as_of",
    "expiration",
    "gamma_flip",
    "gamma_flip_status",
    "net_gex",
    "net_gex_label",
)

#: Columns of :func:`option_chain_frame`, in order.
OPTION_CHAIN_COLUMNS: tuple[str, ...] = (
    "underlying",
    "type",
    "expiry",
    "strike",
    "bid",
    "ask",
    "mid",
    "bid_size",
    "ask_size",
    "implied_vol",
    "delta",
    "gamma",
    "theta",
    "vega",
    "rho",
    "vanna",
    "charm",
    "svi_vol",
    "open_interest",
    "volume",
    "last_update",
)

# Column name -> the wire keys it is read from (the API sends these three in camelCase).
_CHAIN_SOURCE: dict[str, tuple[str, ...]] = {
    "bid_size": ("bidSize", "bid_size"),
    "ask_size": ("askSize", "ask_size"),
    "last_update": ("lastUpdate", "last_update"),
}

_CHAIN_NUMERIC: tuple[str, ...] = tuple(
    c for c in OPTION_CHAIN_COLUMNS if c not in ("underlying", "type", "expiry", "last_update")
)


def _pandas():
    """Import pandas, or raise ImportError with the install hint."""
    try:
        import pandas as pd
    except ImportError as exc:
        raise ImportError(PANDAS_REQUIRED) from exc
    return pd


def _numeric(pd, values: Iterable[Any]) -> "pandas.Series":
    """float64 Series: None and anything that is not a number become NaN."""
    series = pd.Series(list(values), dtype=object)
    return pd.to_numeric(series, errors="coerce").astype("float64")


def _datetimes(pd, values: Iterable[Any], *, utc: bool = False) -> "pandas.Series":
    """datetime64 Series from ISO 8601 text: None and unreadable text become NaT.

    pandas 2 infers one format from the first value, so with ``errors="coerce"``
    a later ``...:45.123Z`` after a ``...:45Z`` would silently become NaT.
    ``format="ISO8601"`` reads each value as ISO 8601. pandas 1.x does not know
    that format and already parses each value on its own.
    """
    series = pd.Series(list(values), dtype=object)
    kwargs: dict[str, Any] = {"errors": "coerce", "utc": utc}
    if int(str(pd.__version__).split(".")[0]) >= 2:
        kwargs["format"] = "ISO8601"
    return pd.to_datetime(series, **kwargs)


def _option_type(value: Any) -> str | None:
    """``"C"``/``"Call"``/``"call"`` -> ``"C"``; ``"P"``/``"Put"``/``"put"`` -> ``"P"``; else None."""
    if not isinstance(value, str):
        return None
    text = value.strip().upper()
    if text in ("C", "CALL"):
        return "C"
    if text in ("P", "PUT"):
        return "P"
    return None


def _first(row: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        if row.get(key) is not None:
            return row[key]
    return None


def gex_frame(
    client: "FlashAlpha",
    symbol: str,
    *,
    expiration: str | None = None,
    min_oi: int | None = None,
) -> "pandas.DataFrame":
    """Gamma exposure (GEX) by strike as a pandas DataFrame.

    Calls ``client.gex(symbol, expiration=..., min_oi=...)``, which is
    ``GET /v1/exposure/gex/{symbol}`` (one request).

    Plan: Free for single stocks such as AAPL with one expiry after today
    (pass ``expiration="YYYY-MM-DD"``). Full-chain GEX (no ``expiration``), a
    same-day expiry, and ETFs or indexes need a higher plan (Growth for the full
    chain).

    Returns
    -------
    pandas.DataFrame
        One row per strike, indexed by ``strike`` (float64), sorted ascending.
        Columns, in order: ``call_gex``, ``put_gex``, ``net_gex``, ``call_oi``,
        ``put_oi``, ``call_volume``, ``put_volume``, ``call_oi_change``,
        ``put_oi_change``. All are float64; a missing or null field is NaN.
        GEX values are dollars per 1% move in the underlying.

        ``df.attrs`` holds ``symbol``, ``underlying_price``, ``as_of``,
        ``expiration`` (the argument you passed), ``gamma_flip``,
        ``gamma_flip_status``, ``net_gex`` and ``net_gex_label`` from the
        response, each None when absent (``symbol`` falls back to the symbol
        you passed when the response has none). ``gamma_flip`` is a certified level
        only when ``gamma_flip_status`` is ``"available"``; any other status
        means it is unverified or null.

        When the response has no strikes, the frame is empty with the same
        columns.

    Raises
    ------
    ImportError
        When pandas is not installed (``pip install "flashalpha[pandas]"``).
        No request is sent in that case.
    """
    pd = _pandas()
    resp = client.gex(symbol, expiration=expiration, min_oi=min_oi)

    rows = [r for r in (resp.get("strikes") or []) if isinstance(r, dict)]
    strikes = _numeric(pd, (r.get("strike") for r in rows))
    keep = strikes.notna().to_numpy()
    rows = [r for r, k in zip(rows, keep) if k]
    index = pd.Index(strikes[keep].to_numpy(), dtype="float64", name="strike")

    df = pd.DataFrame(
        {col: _numeric(pd, (r.get(col) for r in rows)).to_numpy() for col in GEX_COLUMNS},
        index=index,
        columns=list(GEX_COLUMNS),
    )
    df = df.sort_index(kind="mergesort")

    attrs = {key: resp.get(key) for key in GEX_ATTRS}
    attrs["symbol"] = resp.get("symbol") or symbol
    attrs["expiration"] = expiration
    df.attrs.update(attrs)
    return df


def option_chain_frame(
    client: "FlashAlpha",
    symbol: str,
    *,
    expiry: str | None = None,
    strike: float | None = None,
    option_type: str | None = None,
) -> "pandas.DataFrame":
    """Options chain with quotes, implied volatility and Greeks as a pandas DataFrame.

    Calls ``client.option_quote(symbol, expiry=..., strike=..., type=option_type)``,
    which is ``GET /optionquote/{ticker}`` (one request). With all three filters
    the API returns one contract (an object); otherwise a list. Both become rows.

    Plan: Growth or higher. ``svi_vol`` needs Alpha; below Alpha it is NaN.

    Parameters
    ----------
    expiry : str, optional
        ``"YYYY-MM-DD"``. Omit for every expiry.
    strike : float, optional
        One strike.
    option_type : str, optional
        ``"C"``/``"Call"`` or ``"P"``/``"Put"``.

    Returns
    -------
    pandas.DataFrame
        One row per contract, sorted by ``expiry``, ``strike`` and ``type``, with a
        fresh 0..n-1 index. Columns, in order: ``underlying``, ``type`` (``"C"`` or
        ``"P"``), ``expiry`` (datetime64), ``strike``, ``bid``, ``ask``, ``mid``,
        ``bid_size`` (from ``bidSize``), ``ask_size`` (from ``askSize``),
        ``implied_vol``, ``delta``, ``gamma``, ``theta``, ``vega``, ``rho``,
        ``vanna``, ``charm``, ``svi_vol``, ``open_interest``, ``volume``,
        ``last_update`` (from ``lastUpdate``, UTC datetime64; a time without an
        offset is read as UTC). Numeric columns are float64, and a null
        ``implied_vol`` or ``svi_vol`` stays NaN. An empty list gives an empty
        frame with the same columns.

    Raises
    ------
    ImportError
        When pandas is not installed (``pip install "flashalpha[pandas]"``).
        No request is sent in that case.
    """
    pd = _pandas()
    resp = client.option_quote(symbol, expiry=expiry, strike=strike, type=option_type)

    if isinstance(resp, dict):
        rows = [resp]
    else:
        rows = [r for r in (resp or []) if isinstance(r, dict)]

    data: dict[str, Any] = {
        "underlying": pd.Series([r.get("underlying") or symbol for r in rows], dtype=object),
        "type": pd.Series([_option_type(r.get("type")) for r in rows], dtype=object),
        "expiry": _datetimes(pd, (r.get("expiry") for r in rows)),
        "last_update": _datetimes(
            pd, (_first(r, _CHAIN_SOURCE["last_update"]) for r in rows), utc=True
        ),
    }
    for col in _CHAIN_NUMERIC:
        keys = _CHAIN_SOURCE.get(col, (col,))
        data[col] = _numeric(pd, (_first(r, keys) for r in rows))

    df = pd.DataFrame(data, columns=list(OPTION_CHAIN_COLUMNS))
    df = df.sort_values(["expiry", "strike", "type"], kind="mergesort", na_position="last")
    return df.reset_index(drop=True)
