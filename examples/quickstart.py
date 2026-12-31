"""FlashAlpha SDK quick start - runs on a Free API key and makes 4 requests."""

from flashalpha import FlashAlpha
from flashalpha.cli import next_expiration

SYMBOL = "AAPL"  # Free covers single stocks. ETFs such as SPY need Basic or higher.


def flip(payload):
    """Format ``gamma_flip`` together with ``gamma_flip_status``.

    ``gamma_flip`` is a certified level only when ``gamma_flip_status`` is
    ``"available"``. Any other status is a reason code: ``gamma_flip`` is then
    ``None`` (no level) or a number that failed certification (an unverified
    level), and neither is shown as a level.
    """
    level = payload.get("gamma_flip")
    status = payload.get("gamma_flip_status") or "unavailable"
    if status == "available" and level is not None:
        return f"{level:.2f}"
    if level is None:
        return f"n/a ({status})"
    return f"unverified ({status})"


# 1. Initialize with your API key
fa = FlashAlpha("YOUR_API_KEY")

# 2. Pick the first expiration after today's New York date (request 1).
# A same-day expiry needs Growth, so it is skipped.
expiry = next_expiration(fa.options(SYMBOL))
if expiry is None:
    raise SystemExit(f"No {SYMBOL} expiration is listed after today")

# 3. Get gamma exposure for that expiration (request 2)
# GEX across all expirations at once needs Growth or higher.
gex = fa.gex(SYMBOL, expiration=expiry)
spot = gex["underlying_price"]
print(f"{SYMBOL} at ${spot:.2f}, {expiry} expiration")
print(f"Net GEX: ${gex['net_gex']:,.0f} ({gex['net_gex_label']})")
print()

# 4. Key levels across the chain (request 3)
levels = fa.exposure_levels(SYMBOL)["levels"]
print(f"Call wall:  {levels['call_wall']}")
print(f"Put wall:   {levels['put_wall']}")
print(f"Gamma flip: {flip(levels)}")
print()

# 5. BSM greeks for an at-the-money call at 30% volatility (request 4)
strike = round(spot)
greeks = fa.greeks(spot=spot, strike=strike, dte=30, sigma=0.30)
print(f"BSM greeks ({strike} call, 30 days, 30% vol):")
print(f"  Price: ${greeks['theoretical_price']:.2f}")
print(f"  Delta: {greeks['first_order']['delta']:.4f}")
print(f"  Gamma: {greeks['first_order']['gamma']:.6f}")
print(f"  Theta: {greeks['first_order']['theta']:.4f}")
print(f"  Vega:  {greeks['first_order']['vega']:.4f}")
print(f"  Vanna: {greeks['second_order']['vanna']:.6f}")
