"""FlashAlpha SDK quick start - runs on a Free API key and makes 4 requests."""

from datetime import date

from flashalpha import FlashAlpha

SYMBOL = "AAPL"  # Free covers single stocks. ETFs such as SPY need Basic or higher.


def flip(payload):
    """Format ``gamma_flip``, which is ``None`` for most chains.

    When no level is published the API returns ``gamma_flip: null`` and a
    ``gamma_flip_status`` reason code (e.g. ``"no_boundary"``). Anything
    other than ``"available"`` means there is no flip to show.
    """
    level = payload.get("gamma_flip")
    if level is None:
        return f"n/a ({payload.get('gamma_flip_status') or 'unavailable'})"
    return f"{level:.2f}"


# 1. Initialize with your API key
fa = FlashAlpha("YOUR_API_KEY")

# 2. Pick the next listed expiration (request 1)
listed = [e["expiration"] for e in fa.options(SYMBOL)["expirations"]]
expiry = next(e for e in sorted(listed) if e > date.today().isoformat())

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
