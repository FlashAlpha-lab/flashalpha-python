# FlashAlpha Python SDK

[![PyPI](https://img.shields.io/pypi/v/flashalpha)](https://pypi.org/project/flashalpha/)
[![Python](https://img.shields.io/pypi/pyversions/flashalpha)](https://pypi.org/project/flashalpha/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![CI](https://github.com/FlashAlpha-lab/flashalpha-python/actions/workflows/ci.yml/badge.svg)](https://github.com/FlashAlpha-lab/flashalpha-python/actions/workflows/ci.yml)

Python client for the [FlashAlpha options analytics API](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=intro). Access a **live options screener** (filter/rank symbols by gamma exposure, VRP, IV, greeks, harvest scores, and custom formulas), real-time gamma exposure (GEX), delta exposure (DEX), vanna exposure (VEX), charm exposure (CHEX), 0DTE analytics, Black-Scholes greeks, implied volatility, volatility surfaces, dealer positioning, Kelly criterion sizing, GEX by strike and the options chain with Greeks as pandas DataFrames, and more, from Python or from the `flashalpha` command line (a GEX CLI: gamma exposure command line for key levels such as the call wall, put wall and gamma flip; a stock quote CLI for bid, ask, mid and spread; a command to list option expirations with the next expiry; a Black-Scholes Greeks and implied volatility CLI; a max pain command line; and an options flow CLI for unusual options flow). For LLM tools, `flashalpha.ai` gives OpenAI function calling and Anthropic tool use schemas for GEX, key levels, options Greeks and implied volatility, with a runner that keeps your API key out of every prompt.

> 🔑 **[Get a free API key at flashalpha.com →](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=intro)** · 📚 [API documentation](https://flashalpha.com/docs/lab-api-overview?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=intro) · 💹 [FlashAlpha options analytics API](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=intro)

```bash
pip install flashalpha
```

## Quick Start

```python
from flashalpha import FlashAlpha
from flashalpha.cli import next_expiration

fa = FlashAlpha("YOUR_API_KEY")  # Get a free key at flashalpha.com

# A Free key covers stocks such as AAPL, with one later expiry per GEX call.
# The first AAPL expiry after today's New York date (a same-day expiry needs Growth).
expiry = next_expiration(fa.options("AAPL"))
if expiry is None:
    raise SystemExit("No AAPL expiration is listed after today")

gex = fa.gex("AAPL", expiration=expiry)  # gamma exposure by strike for that expiry
print(f"Net GEX: ${gex['net_gex']:,.0f}")
# Use gamma_flip as a level only when gamma_flip_status is "available".
print(f"Gamma flip: {gex.get('gamma_flip')} ({gex.get('gamma_flip_status')})")
for strike in gex["strikes"][:5]:
    print(f"  {strike['strike']}: net ${strike['net_gex']:,.0f}")
```

> Sample data, trimmed: synthetic values, not market data. Your key returns the same shape, with delayed data on a Free key and live data on paid plans (upstream data age still applies).

```json
{
  "symbol": "AAPL",
  "underlying_price": 250.0,
  "as_of": "2026-12-11T15:30:00Z",
  "gamma_flip": 246.5,
  "gamma_flip_status": "available",
  "net_gex": 412500000,
  "net_gex_label": "positive",
  "strikes": [
    {
      "strike": 245.0,
      "call_gex": 38200000,
      "put_gex": -51700000,
      "net_gex": -13500000,
      "call_oi": 8400,
      "put_oi": 11300,
      "call_volume": 1920,
      "put_volume": 2610,
      "call_oi_change": 350,
      "put_oi_change": -120
    },
    {
      "strike": 250.0,
      "call_gex": 96400000,
      "put_gex": -42100000,
      "net_gex": 54300000,
      "call_oi": 21500,
      "put_oi": 9200,
      "call_volume": 5480,
      "put_volume": 2050,
      "call_oi_change": 1210,
      "put_oi_change": 40
    },
    {
      "strike": 255.0,
      "call_gex": 71800000,
      "put_gex": -9600000,
      "net_gex": 62200000,
      "call_oi": 16900,
      "put_oi": 2300,
      "call_volume": 3870,
      "put_volume": 640,
      "call_oi_change": 880,
      "put_oi_change": -15
    }
  ],
  "endpoint_version": "2026.12.04",
  "data_as_of": {
    "equity_feed": "2026-12-11T15:30:00Z",
    "equity_options_feed": "2026-12-11T15:30:00Z"
  }
}
```

`fa.gex()` returns this JSON as a plain `dict`, typed as `GexResponse` for editor completion. With the sample data above, the Quick Start prints:

```text
Net GEX: $412,500,000
Gamma flip: 246.5 (available)
  245.0: net $-13,500,000
  250.0: net $54,300,000
  255.0: net $62,200,000
```

Get your free API key at [flashalpha.com](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=quick-start). No credit card required.

> **Check `gamma_flip_status` before using `gamma_flip`.** Use `gamma_flip` as a
> level only when `gamma_flip_status` is `"available"`. Any other status means the
> level is unverified or missing: `gamma_flip` can still hold a number, or it can
> be `null`. Other status values are reason codes (`no_boundary`,
> `insufficient_local_coverage`, `insufficient_quote_quality`, `sensitive_root`,
> `uncertain_root_path`, `stored_sign_mismatch`, `search_budget`,
> `quality_budget`). Treat codes added in future the same way.

## Command line

The package installs a `flashalpha` command: a gamma exposure (GEX) command line tool that prints the key dealer positioning levels (call wall, put wall, gamma flip, max gamma strikes, highest OI strike, 0DTE magnet) and GEX by strike for one expiry, as text or JSON. Use it as a GEX CLI to look up the call wall and put wall from the shell. It also prints a stock quote (bid, ask, mid, spread), lists option expirations with the next expiry, and prints Black-Scholes options Greeks, implied volatility and your request quota (Free), max pain (Basic plan) and unusual options flow (Alpha plan). It is built on this SDK.

```bash
pip install flashalpha
export FLASHALPHA_API_KEY=YOUR_API_KEY
flashalpha levels AAPL
flashalpha gex AAPL --expiration next
```

Both commands run on a Free key for single stocks such as AAPL. The output below is Sample data: synthetic numbers, not market data. Your key prints values in the same layout.

```text
$ flashalpha levels AAPL
Symbol:             AAPL
Underlying price:   250.00
As of:              2026-12-11T15:30:00Z
Call wall:          260.00
Put wall:           240.00
Gamma flip:         247.25 (unverified: sensitive_root)
Max positive gamma: 255.00
Max negative gamma: 245.00
Highest OI strike:  250.00
0DTE magnet:        n/a
```

```text
$ flashalpha gex AAPL --expiration next --top 3
Symbol:           AAPL
Expiration:       2026-12-18
Underlying price: 250.00
Net GEX:          $412,500,000
Gamma flip:       246.50 (available)
As of:            2026-12-11T15:30:00Z

3 of 41 strikes with the largest absolute net GEX, in strike order:
      Strike         Call GEX          Put GEX          Net GEX
      245.00      $38,200,000     -$51,700,000     -$13,500,000
      250.00      $96,400,000     -$42,100,000      $54,300,000
      255.00      $71,800,000      -$9,600,000      $62,200,000
```

`gamma_flip` is a certified level only when `gamma_flip_status` is `available`. A number with any other status prints as `<value> (unverified: <status>)`, and the CLI derives no gamma regime from it.

- `flashalpha levels SYMBOL [--json]` calls `GET /v1/exposure/levels/{symbol}` (1 request). It prints the symbol, `underlying_price` and `as_of`, then `call_wall`, `put_wall`, `gamma_flip` with `gamma_flip_status`, `max_positive_gamma`, `max_negative_gamma`, `highest_oi_strike` and `zero_dte_magnet`. A null prints as `n/a`.
- `flashalpha gex SYMBOL --expiration next|YYYY-MM-DD [--top N] [--json]` calls `GET /v1/exposure/gex/{symbol}?expiration=` for one expiry. With `next` (the default), it first calls `GET /v1/options/{ticker}` and takes the earliest listed expiration strictly after today's date in New York (2 requests in all). A date is sent unchanged (1 request). It prints `net_gex`, `gamma_flip` with `gamma_flip_status` when the response has them, `as_of`, and the N strikes (default 10) with the largest absolute `net_gex`, in strike order, with `call_gex`, `put_gex` and `net_gex`. GEX values are dollars per 1% move in the underlying.
- `--json` prints the raw API response as JSON. `flashalpha --version` prints the version, and `python -m flashalpha` works the same way.
- In Python, `flashalpha.cli.main(argv)` returns the exit code, and `flashalpha.cli.next_expiration(fa.options("AAPL"))` returns the expiry that `gex --expiration next` uses.

The Free plan has 5 requests a day. A same-day expiry and full-chain GEX (no expiry filter) need Growth, and ETFs such as SPY, and index symbols, need Basic or higher.

### Stock quote and option expirations (Free)

`quote` is a stock quote CLI and `expirations` lists option expirations. Both run on a Free key for single stocks such as AAPL, 1 request each. `expirations` shows the valid expiry that `flashalpha gex AAPL --expiration YYYY-MM-DD` needs on a Free key.

```bash
flashalpha quote AAPL
flashalpha expirations AAPL
```

The output below is Sample data: synthetic round numbers and dates, not market data, with `expirations` run on 2026-12-11 (New York date). Your key prints values in the same layout.

```text
$ flashalpha quote AAPL
Symbol:      AAPL
Bid:         250.00
Ask:         250.10
Mid:         250.05
Spread:      0.10
Last update: 2026-12-11T15:30:00Z
Note: lastPrice equals mid on this path; it is not a last-trade price. Outside trading hours the quote can be from an earlier session.
```

```text
$ flashalpha expirations AAPL
Symbol:          AAPL
Next expiration: 2026-12-18

12 expirations listed, earliest first:
2026-12-11    40 strikes
2026-12-18    40 strikes
2027-01-15    60 strikes
2027-02-19    60 strikes
2027-03-19    80 strikes
2027-04-16    60 strikes
2027-05-21    60 strikes
2027-06-17    80 strikes
2027-09-17    80 strikes
2027-12-17   100 strikes
... 2 more (use --all)
```

- `flashalpha quote SYMBOL [--json]` calls `GET /stockquote/{ticker}` and prints `ticker`, `bid`, `ask`, `mid`, the spread (`ask` minus `bid`, `n/a` when a side is null) and `lastUpdate`, the quote timestamp. `lastPrice` equals `mid` on this path, so the text output leaves it out. `--json` prints the API object as returned, `endpoint_version` and `data_as_of` included.
- `flashalpha expirations SYMBOL [--all] [--json]` calls `GET /v1/options/{ticker}`. `Next expiration` is the earliest listed expiry strictly after today's New York date, the same one `gex --expiration next` picks (`none after today` when there is none). Then the first 10 listed expirations in ascending order, each with its strike count; `--all` lists every one. `--json` prints the API object as returned. With no expiration listed it prints `No expirations listed for SYMBOL` and exits 1.
- A SYMBOL must be 1 to 12 letters, digits or `. ^ = -` (AAPL, BRK.B). Anything else, a space inside included, exits 2 before any request.
- In Python, the same lines come back as lists of strings. The second argument of `format_expirations` is a `yyyy-MM-dd` New York date, a `date`, or a `datetime` (read in New York):

```python
from datetime import datetime, timezone

from flashalpha import FlashAlpha
from flashalpha.cli import format_expirations, format_quote

fa = FlashAlpha("YOUR_API_KEY")
print("\n".join(format_quote(fa.stock_quote("AAPL"))))
print("\n".join(format_expirations(fa.options("AAPL"), datetime.now(timezone.utc))))
```

### Black-Scholes Greeks, implied volatility and your quota (Free)

`greeks`, `iv` and `account` take no SYMBOL and run on a Free key, 1 request each. Every command shares the same daily quota (5 requests on Free), so run these examples on their own or on another day from the ones above.

```bash
flashalpha greeks --spot 100 --strike 105 --dte 30 --sigma 0.25
flashalpha iv --spot 100 --strike 105 --dte 30 --price 2.5
flashalpha account
```

The output below is Sample data: round illustrative numbers, not the computed result for these inputs and not market data. Your key prints values in the same layout.

```text
$ flashalpha greeks --spot 100 --strike 105 --dte 30 --sigma 0.25
Theoretical price: 1.5

First order:
  delta:      0.3
  gamma:      0.05
  theta:      -0.04
  vega:       0.1
  rho:        0.02

Second order:
  vanna:      0.6
  charm:      0.003
  vomma:      0.2
  dual_delta: -0.25

Third order:
  speed:      -0.002
  zomma:      0.07
  color:      -0.001
  ultima:     -1.5
```

```text
$ flashalpha iv --spot 100 --strike 105 --dte 30 --price 2.5
Implied volatility:   0.5
Implied volatility %: 50.0
```

```text
$ flashalpha account
Plan:        free
Daily limit: 5
Usage today: 2
Remaining:   3
Resets at:   2026-12-12T00:00:00Z
```

- `flashalpha greeks --spot S --strike K --dte D --sigma V [--type call|put] [--r R] [--q Q] [--json]` calls `GET /v1/pricing/greeks`: the Black-Scholes-Merton theoretical price, then first order (delta, gamma, theta, vega, rho), second order (vanna, charm, vomma, dual_delta) and third order (speed, zomma, color, ultima) Greeks. `--sigma` is annualised (`0.25` is 25%). Without `--r` and `--q` the API uses its defaults (0.045 and 0.013).
- `flashalpha iv --spot S --strike K --dte D --price P [--type call|put] [--r R] [--q Q] [--json]` calls `GET /v1/pricing/iv` and prints `implied_volatility` and `implied_volatility_pct`. A price outside the arbitrage-free range exits 1 with `error: the API could not determine IV: the price is outside the arbitrage-free range (422)`.
- `flashalpha account [--json]` calls `GET /v1/account` and prints `plan`, `daily_limit`, `usage_today`, `remaining` and `resets_at`. It never prints your `email` or `user_id`; `--json` leaves both out too.
- Every number is checked before any request: spot, strike, sigma and price must be finite and greater than 0, dte 0 or more. A bad one exits 2.

### Max pain (Basic plan)

`flashalpha maxpain SYMBOL [--expiration YYYY-MM-DD] [--json]` calls `GET /v1/maxpain/{symbol}` (1 request) and needs the Basic plan or higher. Max pain is the strike where the total intrinsic value of open options at expiry is lowest.

```text
$ flashalpha maxpain AAPL
Symbol:            AAPL
Underlying price:  250.00
Max pain strike:   245.00
Distance:          5.00 (2.00%), spot above max pain
Expiration:        2026-12-18
Put/call OI ratio: 1.25
Pin probability:   60 (0-100 score)
Dealer alignment:  converging
Gamma flip:        247.50
Call wall:         260.00
Put wall:          240.00
As of:             2026-12-11T15:30:00Z

Max pain by expiration, 5 of 6, earliest first:
Expiration    Max pain   DTE      Total OI
2026-12-18      245.00     7       520,000
2027-01-15      240.00    35       980,000
2027-02-19      240.00    70       410,000
2027-03-19      235.00    98       365,000
2027-06-17      230.00   188       290,000
```

> Sample data: synthetic values, not market data.

- It prints `max_pain_strike`, `distance` (absolute, percent, and whether spot is above, below or at max pain), `expiration`, `put_call_oi_ratio`, `pin_probability` (a 0-100 score), `dealer_alignment.alignment` with its `gamma_flip`, `call_wall` and `put_wall`, and up to 5 rows of `max_pain_by_expiration` (present only without `--expiration`).
- The text output describes the numbers only: it leaves out the API's `signal` field and the `dealer_alignment.description` text. `--json` prints the whole response. This `gamma_flip` carries no `gamma_flip_status`; `flashalpha levels` shows the status.

### Unusual options flow (Alpha plan) and flow summary (Growth plan)

`flashalpha flow SYMBOL [--min-score N] [--structure block|sweep] [--window-minutes N] [--limit N] [--expiry YYYY-MM-DD] [--json]` calls `GET /v1/flow/signals/{symbol}` (1 request) and needs the Alpha plan. It lists scored unusual options flow (blocks and sweeps), highest score first, 10 signals unless `--limit` says otherwise (1-500). The API looks back 240 minutes unless `--window-minutes` (1-10080) says otherwise.

```text
$ flashalpha flow AAPL --limit 2
Symbol:  AAPL
Window:  240 minutes
Expiry:  all
Signals: 2, highest score first
As of:   2026-12-11T16:30:00Z

ts                   expiry        strike right side    size       premium structure aggressor open_close_bias score
2026-12-11T15:58:12Z 2026-12-18    260.00 C     buy    1,200      $300,000 sweep     at_ask    opening_bias       80
2026-12-11T15:41:05Z 2027-01-15    240.00 P     sell     500      $200,000 block     at_bid    unknown            60
```

> Sample data: synthetic values, not market data.

`flashalpha flow SYMBOL --summary [--expiry YYYY-MM-DD] [--json]` calls `GET /v1/flow/summary/{symbol}` (1 request) and needs the Growth plan or higher.

```text
$ flashalpha flow AAPL --summary
Symbol:              AAPL
Expiry:              all
Flow direction:      amplifying
Live GEX:            $450,000,000
Flow GEX pct shift:  0.05 (5.00%)
Contracts with flow: 640
Contracts total:     2,100
As of:               2026-12-11T16:30:00Z
```

> Sample data: synthetic values, not market data.

- The signal table shows `ts`, `expiry`, `strike`, `right`, `side`, `size`, `premium` (dollars), `structure`, `aggressor` (NBBO at the trade), `open_close_bias` and `score` (0-100). `intent`, `conviction` and `tags` are only in `--json`. An empty window prints `No signals in the window.`
- The summary prints `flow_direction` (`no_flow`, `neutral`, `amplifying`, `dampening` or `regime_flip`), `live_gex`, `flow_gex_pct_shift` as the API sends it, a fraction, then the same value in percent (`0.05 (5.00%)`; `n/a` when it is null, because settled GEX was zero), `contracts_with_flow` and `contracts_total`.
- A key on a lower plan exits 1 with one line that names the plan, for example `error: this request needs the Alpha plan or higher (403). Your plan: Free. Plans: https://flashalpha.com`.

The key is read only from `FLASHALPHA_API_KEY`. There is no `--api-key` flag, and the key is never printed. Exit codes: `0` success; `1` API or network error, with one line on stderr (`Authentication failed: check FLASHALPHA_API_KEY` for a 401, the plan for a 403 with the API's `try_instead` hint when it sends one, the IV text above for an `iv` 422, the API message for 404 and 429, `No expirations listed for SYMBOL` for `expirations`); `2` usage error (including a number out of range or a malformed SYMBOL for `quote` and `expirations`), missing key (`Set FLASHALPHA_API_KEY (get a free key at https://flashalpha.com)`), or no listed expiration after today for `--expiration next`. Docs: [flashalpha.com/docs](https://flashalpha.com/docs).

## LLM function calling without a framework (OpenAI, Anthropic)

`flashalpha.ai` gives raw OpenAI function calling and Anthropic tool use the FlashAlpha options analytics tools: key levels (call wall, put wall, gamma flip), option expirations, gamma exposure (GEX) by strike, stock quote, Black-Scholes options Greeks and implied volatility. `get_tool_schemas()` returns them as JSON Schema tool definitions, and `FlashAlphaToolRunner` runs the tool call the model sends back. No agent framework and no extra dependency: it ships in `pip install flashalpha` and uses only the standard library and this SDK.

This first example runs on a Free key and needs no LLM key:

```python
from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas

# The six Free-plan tools as OpenAI Chat Completions tool definitions (no API key inside).
tools = get_tool_schemas("openai")
print([t["function"]["name"] for t in tools])

# Run a tool call the way a model sends it: a name and a JSON arguments string.
runner = FlashAlphaToolRunner()  # reads FLASHALPHA_API_KEY
print(runner.run("flashalpha_key_levels", '{"symbol": "AAPL"}'))
```

> Sample data, trimmed: synthetic values, not market data (`data_as_of` shows two of its feeds). Your key returns the same shape.

```text
['flashalpha_key_levels', 'flashalpha_option_expirations', 'flashalpha_gex', 'flashalpha_stock_quote', 'flashalpha_bsm_greeks', 'flashalpha_implied_volatility']
{'symbol': 'AAPL', 'underlying_price': 250.0, 'as_of': '2026-12-11T15:30:00Z', 'levels': {'gamma_flip': 247.25, 'gamma_flip_status': 'sensitive_root', 'max_positive_gamma': 255.0, 'max_negative_gamma': 245.0, 'call_wall': 260.0, 'put_wall': 240.0, 'highest_oi_strike': 250.0, 'zero_dte_magnet': None}, 'endpoint_version': '2026.12.04', 'data_as_of': {'equity_feed': '2026-12-11T15:30:00Z', 'equity_options_feed': '2026-12-11T15:30:00Z'}}
```

**Your FlashAlpha key stays in your process.** No schema has an API key property and the key is never a tool argument, so the model provider never receives it. The runner holds the key, `repr(runner)` does not show it, and every error result has it replaced by `***`.

An OpenAI Chat Completions loop (`pip install openai`, `OPENAI_API_KEY` set). The model's arguments go to `runner.run` and the result goes back as `json.dumps(result)`:

```python
import json

from openai import OpenAI

from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas

client = OpenAI()  # reads OPENAI_API_KEY
runner = FlashAlphaToolRunner()  # reads FLASHALPHA_API_KEY
tools = get_tool_schemas("openai")
messages = [{"role": "user", "content": "What are the call wall and put wall for AAPL?"}]

while True:
    reply = client.chat.completions.create(model="gpt-4.1-mini", messages=messages, tools=tools)
    message = reply.choices[0].message
    if not message.tool_calls:
        print(message.content)
        break
    messages.append(message.model_dump(exclude_none=True))
    for call in message.tool_calls:
        result = runner.run(call.function.name, call.function.arguments)
        messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})
```

For the OpenAI Responses API use `get_tool_schemas("openai_responses")`: the same tools in its flat shape, with `"strict": False` because some arguments are optional.

An Anthropic tool use loop (`pip install anthropic`, `ANTHROPIC_API_KEY` set):

```python
import json

import anthropic

from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
runner = FlashAlphaToolRunner()  # reads FLASHALPHA_API_KEY
tools = get_tool_schemas("anthropic")
messages = [{"role": "user", "content": "What are the call wall and put wall for AAPL?"}]

while True:
    reply = client.messages.create(
        model="claude-sonnet-4-5", max_tokens=1024, messages=messages, tools=tools
    )
    messages.append({"role": "assistant", "content": reply.content})
    if reply.stop_reason != "tool_use":
        print("".join(block.text for block in reply.content if block.type == "text"))
        break
    results = [
        {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(runner.run(block.name, block.input))}
        for block in reply.content
        if block.type == "tool_use"
    ]
    messages.append({"role": "user", "content": results})
```

The tools and their plans:

| Tool | SDK call and endpoint | Plan |
|---|---|---|
| `flashalpha_key_levels(symbol)` | `exposure_levels`, `GET /v1/exposure/levels/{symbol}` | Free |
| `flashalpha_option_expirations(symbol)` | `options`, `GET /v1/options/{ticker}`: `symbol`, `expirations` (ascending), `next_expiration`, `expiration_count` | Free |
| `flashalpha_gex(symbol, expiration="next")` | `gex`, `GET /v1/exposure/gex/{symbol}?expiration=`: `symbol`, `underlying_price`, `as_of`, `expiration`, `net_gex`, `gamma_flip`, `gamma_flip_status`, `strikes_total` and the `max_strikes` (default 20) strikes with the largest absolute `net_gex`, in strike order | Free |
| `flashalpha_stock_quote(symbol)` | `stock_quote`, `GET /stockquote/{ticker}` | Free |
| `flashalpha_bsm_greeks(spot, strike, dte, sigma, type="call", r?, q?)` | `greeks`, `GET /v1/pricing/greeks` | Free |
| `flashalpha_implied_volatility(spot, strike, dte, price, type="call", r?, q?)` | `iv`, `GET /v1/pricing/iv` | Free |
| `flashalpha_max_pain(symbol, expiration?)` | `max_pain`, `GET /v1/maxpain/{symbol}` | Basic: `tier="basic"` |
| `flashalpha_exposure_summary(symbol)` | `exposure_summary`, `GET /v1/exposure/summary/{symbol}` | Growth: `tier="growth"` |

- `get_tool_schemas(format="openai", tier="free")`: `format` is `"openai"` (Chat Completions, `{"type": "function", "function": {...}}`), `"openai_responses"` or `"anthropic"` (`{"name", "description", "input_schema"}`). `tier="free"` gives 6 tools, `"basic"` 7, `"growth"` 8. Every parameters object is JSON Schema with `"type": "object"`, a `required` list and `"additionalProperties": false`.
- `FlashAlphaToolRunner(client=None, *, api_key=None, tier="free", max_strikes=20)` reads `FLASHALPHA_API_KEY` when neither `client` nor `api_key` is given. `runner.tool_names` lists the tools of its tier. Only a bad `tier` or `max_strikes` raises `ValueError`.
- `runner.run(name, arguments)` takes a dict or a JSON string (parsed with `json.loads` only) and checks it before any request: a known tool within the runner's tier, an object with no unknown keys, a symbol of 1 to 12 letters, digits or `. ^ = -` with at least one letter or digit, finite numbers (spot, strike, sigma and price greater than 0, dte 0 or more) and dates as `YYYY-MM-DD`.
- Every validation or API error is returned, not raised, as `{"error": {"type", "message", "status_code", "required_plan", "current_plan", "try_instead"}}`, so the model can read it and correct its call. A tool above the runner's tier returns an error naming the plan without a request; a 403 from the API fills `required_plan`, `current_plan` and, on Free, `try_instead`.
- The tool descriptions name each tool's plan, say that `gamma_flip` is a level only when `gamma_flip_status` is `"available"`, and say that on Free, ETFs and indexes (SPY, QQQ, SPX) need Basic, so the model asks for single stocks such as AAPL.
- `flashalpha_gex` with `expiration="next"` uses 2 requests (the first listed expiry after today's New York date, then GEX for it); every other tool uses 1. The Free plan has 5 requests a day, so a long agent conversation can reach it.

## Options data as pandas DataFrames

`fa.gex_frame()` returns gamma exposure (GEX) by strike as a pandas DataFrame, and `fa.option_chain_frame()` returns the options chain with bid/ask, implied volatility and Greeks as a DataFrame: one call each, ready for filtering, plotting or joining. Install the optional pandas extra:

```bash
pip install "flashalpha[pandas]"
```

GEX by strike on a Free key:

```python
from flashalpha import FlashAlpha
from flashalpha.cli import next_expiration

fa = FlashAlpha("YOUR_API_KEY")  # a Free key covers stocks such as AAPL, one expiry after today

expiry = next_expiration(fa.options("AAPL"))  # first AAPL expiry after today (New York date)
if expiry is None:
    raise SystemExit("No AAPL expiration is listed after today")

df = fa.gex_frame("AAPL", expiration=expiry)  # one row per strike, indexed by strike
print(df.head())
print(df.attrs["gamma_flip"], df.attrs["gamma_flip_status"])
```

> Sample data: synthetic values, not market data. Your key prints the same layout.

```text
          call_gex     put_gex  ...  call_oi_change  put_oi_change
strike                          ...
240.0    9100000.0 -30400000.0  ...           120.0          -60.0
242.5   24600000.0 -41800000.0  ...           210.0          -90.0
245.0   38200000.0 -51700000.0  ...           350.0         -120.0
247.5   57900000.0 -49300000.0  ...           610.0           75.0
250.0   96400000.0 -42100000.0  ...          1210.0           40.0

[5 rows x 9 columns]
246.5 available
```

- Columns, in order: `call_gex`, `put_gex`, `net_gex`, `call_oi`, `put_oi`, `call_volume`, `put_volume`, `call_oi_change`, `put_oi_change`. All are float64 and a missing field is `NaN`. The index is `strike` (float), sorted ascending. GEX values are dollars per 1% move in the underlying.
- `df.attrs` holds `symbol`, `underlying_price`, `as_of`, `expiration` (the argument), `gamma_flip`, `gamma_flip_status`, `net_gex` and `net_gex_label`.
- `gamma_flip` is a certified level only when `gamma_flip_status` is `"available"`. With any other status it is an unverified number or `None`.
- Same request as `fa.gex()`: `GET /v1/exposure/gex/{symbol}?expiration=` (1 request, 2 with `fa.options()`). Full-chain GEX (no `expiration`) needs Growth.

**Growth plan:** the options chain with quotes and Greeks, one row per contract.

```python
chain = fa.option_chain_frame("AAPL", expiry=expiry)  # Growth+
print(chain[["type", "expiry", "strike", "bid", "ask", "implied_vol", "delta", "gamma", "svi_vol"]])
```

> Sample data: synthetic values, not market data.

```text
  type     expiry  strike   bid   ask  implied_vol  delta  gamma  svi_vol
0    C 2026-12-18   250.0  4.10  4.30        0.241   0.52  0.031      NaN
1    P 2026-12-18   250.0  3.95  4.15        0.247  -0.48  0.031      NaN
2    C 2026-12-18   255.0  2.05  2.20        0.236   0.31  0.026      NaN
```

- Columns, in order: `underlying`, `type` (`"C"` or `"P"`), `expiry` (datetime64), `strike`, `bid`, `ask`, `mid`, `bid_size`, `ask_size`, `implied_vol`, `delta`, `gamma`, `theta`, `vega`, `rho`, `vanna`, `charm`, `svi_vol`, `open_interest`, `volume`, `last_update` (UTC datetime64). Rows are sorted by expiry, strike and type.
- `svi_vol` (SVI-smoothed implied volatility) needs the Alpha plan. Below Alpha it is null, so the column is `NaN`. A null `implied_vol` also stays `NaN`.
- Same request as `fa.option_quote()`: `GET /optionquote/{ticker}`. Filter the frame call with `expiry=`, `strike=` and `option_type=` (`"C"` or `"P"`), for example `fa.option_chain_frame("AAPL", expiry=expiry, option_type="C")`; it sends them as the `expiry`, `strike` and `type` query parameters. With all three it returns one contract, and the frame has one row.

The functions also live in `flashalpha.frames` (`gex_frame(fa, "AAPL", expiration=...)`, `option_chain_frame(fa, "AAPL", ...)`). pandas is imported only when you call them, so `import flashalpha` works without pandas. Without it they raise `ImportError: pandas is required: pip install "flashalpha[pandas]"`. Docs: [flashalpha.com/docs](https://flashalpha.com/docs).

## sell-window: sell or skip per expiry (SPY, QQQ, IWM)

`fa.sell_window(symbol)` calls `GET /v1/strategies/sell-window/{symbol}` and returns one answer per session for SPY, QQQ and IWM. For each of four expiry windows it gives an `action` of `sell`, `skip` or `unavailable`. On `sell` the window also lists the candidate structures, with strikes from the option chain, each contract's delta and quote, the credit at mid and the exit rule.

**Growth plan or higher** (Basic or higher applied only through November 2026).

```python
from flashalpha import FlashAlpha

fa = FlashAlpha("YOUR_API_KEY")
answer = fa.sell_window("SPY")

for window in answer["windows"]:
    print(window.get("expiry"), window["action"])  # sell, skip or unavailable
    for trade in window.get("candidates", []):
        print(" ", trade["structure"], trade.get("mid_credit"), trade["exit"])
```

- `windows` always has four entries, in this order: the same-day expiry, then the expiries closest to one week, two weeks and one month out. `expiry` is absent when no listed expiry falls in that window's range.
- `action` is `sell`, `skip` (no new trade at that expiry) or `unavailable` (no answer, for example a symbol outside coverage); `unavailable` reads like a skip.
- `candidates` is present only on `sell`. Each one has a `structure` (`short_put`, `short_call`, `short_strangle`, `short_straddle`, `tail_hedged_put`, `put_credit_spread` or `put_bwb`), its `legs` (side, quantity, type, strike, delta, bid, ask), `mid_credit` (net credit per share at mid) and `exit` (`expiry`, or `tp50`: close at half of the credit or less, otherwise hold to expiration).
- The answer is set from the previous session's close and stays fixed for the session. Any symbol other than SPY, QQQ or IWM returns every window as `unavailable`.
- Past sessions come from the historical API with `?at=`: Growth for the last 12 months, Alpha for any past session ([flashalpha-historical-python](https://github.com/FlashAlpha-lab/flashalpha-historical-python)).

The response describes the rule's output for each expiry. It is data, not investment advice, and it says nothing about positions already open. Short options can lose more than the premium collected.

**Read more:** [API docs](https://flashalpha.com/docs/lab-api-strategies-sell-window?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=sell-window) | [sell-window in depth](https://github.com/FlashAlpha-lab/flashalpha-python/blob/main/docs/sell-window.md) | [backtest method](https://flashalpha.com/articles/sell-window-backtest-every-trade-2018-2026?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=sell-window) | [plans](https://flashalpha.com/pricing?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=sell-window)

## Data provenance: `data_as_of`

Every successful JSON-object response carries `data_as_of`, reporting when each upstream
feed last delivered to the node that answered, plus `endpoint_version` identifying the
deployment that produced it. That is every method on this client except the handful that
return a bare JSON array - see the note at the end of this section.

```python
# GEX across all expiries needs Growth. ETFs such as SPY need Basic or higher.
gex = fa.gex("SPY")

print(gex["data_as_of"]["equity_options_feed"])  # 2026-08-25T18:48:58.204Z
print(gex["data_as_of"]["oi_feed"])              # 2026-08-24T20:00:00.000Z  (prior session)
print(gex["data_as_of"]["node"])                 # api-1
print(gex["endpoint_version"])                   # 2026.08.25

# Typed: DataAsOf is exported for annotation and editor completion.
from flashalpha import DataAsOf
stamps: DataAsOf = gex["data_as_of"]
```

| Field | Feed | Expected cadence |
|---|---|---|
| `node` | Which node answered | Nodes hydrate independently |
| `equity_feed` | Equity and ETF spot quotes | seconds, during market hours |
| `equity_options_feed` | Equity and ETF option quotes | seconds, during market hours |
| `index_feed` | Index spot (SPX, RUT, VIX and the other index roots) | seconds, during market hours |
| `index_options_feed` | Index option quotes | seconds, during market hours |
| `futures_feed` | Futures prices | seconds, during the futures session |
| `futures_options_feed` | Futures option quotes | seconds, during the futures session |
| `flow_feed` | Classified options and stock trade tape | seconds, during market hours |
| `oi_feed` | Settled open interest | daily, dated to the prior 16:00 ET close |
| `macro_feed` | VIX, VVIX, SKEW, MOVE, SPX, Fear & Greed | minutes; reports its OLDEST component |

### How to read it

- **Check the feeds your call depends on.** A GEX call on an equity is answered from
  `equity_feed`, `equity_options_feed` and `oi_feed`. `futures_feed` being `null` in that
  response says nothing about the answer.
- **Compare against the cadence, not the clock.** `oi_feed` at the previous session's
  close is correct: settled open interest is published once per session, so on a Monday
  the newest figure that exists is Friday's. An options feed an hour behind during the
  regular session is not correct.
- **`null` means "no usable timestamp observed", not "broken".** Live quote and chain
  requests report the feeds read during that request, so a feed the request did not read,
  or one without a usable timestamp, is `null` (live quote and chain responses currently
  report `oi_feed` and `macro_feed` as `null`). Other routes report the background feed clock.
- **Spot and options are separate on purpose.** They arrive over different pipes and can
  fail independently.
- **It evidences feed activity, not per-contract freshness.** An illiquid strike may not
  have quoted for hours while its feed is healthy.
- **`data_as_of` is not `as_of`.** `as_of` is response-generation time or the newest
  contract in the payload, depending on the endpoint. `data_as_of` describes the feeds
  behind it.

### Bare-array endpoints

A few endpoints return a bare JSON array, which has nowhere to put an envelope in the
body. The API sends the same information in the `X-Data-As-Of` and `X-Endpoint-Version`
response headers instead - but this client returns the parsed body only and does not
surface response headers, so the envelope is **not reachable through those methods**.
Call the HTTP endpoint directly if you need provenance for one of them.

Full reference: [flashalpha.com/docs/lab-api-overview#response-envelope](https://flashalpha.com/docs/lab-api-overview?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=data-as-of#response-envelope) and the
methodology whitepaper at [flashalpha.com/methodology#freshness-reporting](https://flashalpha.com/methodology?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=data-as-of#freshness-reporting).

## Features

### Live Options Screener

Filter and rank symbols in real time across your universe by gamma exposure,
VRP, implied volatility, greeks, harvest scores, dealer flow risk, and custom
formulas. The screener computes results on demand.

```python
# Harvestable VRP setups with low dealer flow risk
result = fa.screener(
    filters={
        "op": "and",
        "conditions": [
            {"field": "regime", "operator": "eq", "value": "positive_gamma"},
            {"field": "vrp_regime", "operator": "eq", "value": "harvestable"},
            {"field": "dealer_flow_risk", "operator": "lte", "value": 40},
            {"field": "harvest_score", "operator": "gte", "value": 65},
        ],
    },
    sort=[{"field": "harvest_score", "direction": "desc"}],
    select=["symbol", "price", "harvest_score", "dealer_flow_risk"],
)
for row in result["data"]:
    print(f"{row['symbol']}: score={row['harvest_score']} risk={row['dealer_flow_risk']}")

# Custom formula - rank by IV premium over realized vol
result = fa.screener(
    formulas=[{"alias": "iv_premium", "expression": "atm_iv - rv_20d"}],
    sort=[{"formula": "iv_premium", "direction": "desc"}],
    select=["symbol", "atm_iv", "rv_20d", "iv_premium"],
    limit=20,
)
```

Cascading filters on expiries, strikes, and contracts (e.g. `expiries.days_to_expiry`,
`strikes.call_oi`, `contracts.delta`) trim the tree at each level and return only the
matching subtree. See the [Screener spec](https://flashalpha.com/docs/lab-api-screener?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=screener)
and [cookbook](https://flashalpha.com/docs/lab-api-screener-cookbook?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=screener) for all fields,
operators, and recipes.

### Options Exposure Analytics

Gamma exposure, delta exposure, vanna exposure, and charm exposure by strike. See where dealers are positioned and how they need to hedge.

```python
# ETFs such as SPY need Basic or higher. GEX across all expiries needs Growth.
gex = fa.gex("SPY")                                        # Gamma exposure (Growth+)
dex = fa.dex("AAPL")                                       # Delta exposure (Basic+)
vex = fa.vex("QQQ")                                        # Vanna exposure (Basic+)
chex = fa.chex("NVDA")                                     # Charm exposure (Basic+)

levels = fa.exposure_levels("SPY")                          # Key levels (Basic+)
print(f"Call wall: {levels['levels']['call_wall']}")
print(f"Put wall: {levels['levels']['put_wall']}")
print(f"Gamma flip: {levels['levels']['gamma_flip']} "
      f"({levels['levels'].get('gamma_flip_status')})")

summary = fa.exposure_summary("SPY")                        # Full summary (Growth+)
narrative = fa.narrative("SPY")                              # AI narrative (Growth+)
print(narrative["narrative"]["outlook"])
```

### Expiry impact and strike dependency (SPY, QQQ)

Two Growth+ views of how much of the current gamma concentration rests on one expiry.

- **Expiry impact** compares the current SPY or QQQ gamma distribution with the same
  captured inputs after excluding one expiry. Spot, Greeks and open interest are held
  fixed, so it measures how much of today's concentration depends on one maturity. It is
  not a forecast of post-expiry prices, dealer hedging or the next session's chain.
- **Strike dependency** attributes the gamma at one exact observed strike to its
  expiries, and names the dominant expiry. It reports concentration at that strike, not
  a support/resistance probability.

```python
from flashalpha import ExpiryImpactResponse, StrikeDependencyResponse

impact: ExpiryImpactResponse = fa.expiry_impact("SPY", limit=5)
print(impact["selected_expiry"], impact["impact"]["removed_gross_share_pct"])
print(impact["impact"]["net_sign_changed"])

dependency: StrikeDependencyResponse = fa.strike_dependency("SPY", strike=670)
print(dependency["dominant_expiry"], dependency["dominant_expiry_share_pct"])
```

`data_status` is `partial` in normal operation (the open-interest vintage is unknown),
`stale` when an input predates the market-session freshness cutoff, and `unavailable`
when no contract qualifies. `reasons` carries machine codes.

### 0DTE Analytics

Real-time zero-days-to-expiration analysis: gamma regime, expected move, pin risk scoring, dealer hedging estimates, theta decay acceleration, and per-strike breakdown.

```python
dte = fa.zero_dte("SPY")                                    # Growth+
print(f"Pin score: {dte['pin_risk']['pin_score']}/100")
print(f"Expected move: ±{dte['expected_move']['remaining_1sd_pct']:.2f}%")
print(f"Theta/hr: ${dte['decay']['theta_per_hour_remaining']:,.0f}")
print(f"Gamma acceleration: {dte['decay']['gamma_acceleration']}x vs 7DTE")
```

### Black-Scholes Greeks and Implied Volatility

Full BSM greeks - first order (delta, gamma, theta, vega, rho), second order (vanna, charm, vomma), and third order (speed, zomma, color, ultima).

```python
g = fa.greeks(spot=580, strike=580, dte=30, sigma=0.18, type="call")
print(f"Delta: {g['first_order']['delta']}")
print(f"Vanna: {g['second_order']['vanna']}")
print(f"Speed: {g['third_order']['speed']}")

iv = fa.iv(spot=580, strike=580, dte=30, price=12.69)
print(f"IV: {iv['implied_volatility_pct']}%")
```

### Volatility Analytics

Realized vol, IV-RV spreads, skew profiles, term structure, GEX by DTE, theta decay, put/call breakdowns, OI concentration, hedging scenarios, and liquidity analysis.

```python
vol = fa.volatility("TSLA")                                 # Growth+
print(f"ATM IV: {vol['atm_iv']}%")
print(f"RV 20d: {vol['realized_vol']['rv_20d']}%")
print(f"VRP: {vol['iv_rv_spreads']['assessment']}")
print(f"Skew 25d: {vol['skew_profiles'][0]['skew_25d']}")
```

### Advanced Volatility (SVI, Variance Surfaces, Arbitrage Detection)

Raw SVI parameters per expiry, total variance surface grids, butterfly and calendar arbitrage flags, higher-order greeks surfaces (vanna, charm, volga, speed), and variance swap fair values.

```python
adv = fa.adv_volatility("SPY")                              # Alpha+
print(f"SVI params: {adv['svi_parameters'][0]}")
print(f"Arbitrage flags: {len(adv['arbitrage_flags'])}")
print(f"Var swap fair vol: {adv['variance_swap_fair_values'][0]['fair_vol']}%")
```

### Strategy Signals (decision envelope)

Ten decision-support endpoints that score a single trading idea 0-100, classify a regime, and return ranked tradeable structures (legs, credit/debit, breakevens) in one uniform `StrategyDecisionResponse`: flow anomaly, expiry positioning, 0DTE range compression, dealer gamma regime, vol-carry (VRP), yield enhancement (covered call / cash-secured put), surface anomaly, skew, term structure, and tail pricing.

```python
carry = fa.strategy_vol_carry("SPY", target_short_delta=0.20)  # Alpha+
print(carry["decision"], carry["score"], carry["regime"])
for s in carry["best_structures"]:
    print(s["structure"], s["expiry"], s.get("credit"))
```

### Earnings Analytics

Earnings calendar, implied-move decomposition (earnings jump vs baseline diffusion), historical earnings surprises and realized moves, expected IV crush and its historical distribution, earnings VRP richness, dealer positioning into the event, strategy-suitability scores, and a cross-sectional earnings screener.

```python
em = fa.earnings_expected_move("AAPL")                          # Growth+
move = em.get("expected_move") or {}  # null when the term structure cannot be decomposed
print(em["earnings_date"], move.get("earnings_implied_pct"))
events = fa.earnings_screener(sort="vrp_richest", days=14)      # Alpha+
```

### Multi-Leg Structures (pure math)

Deterministic at-expiry P&L diagrams, breakevens, and aggregate Black-Scholes greeks for arbitrary multi-leg option structures - no market-data lookup, you supply the legs.

```python
pnl = fa.structure_pnl(                                         # Basic+
    legs=[
        {"action": "buy",  "type": "call", "strike": 100, "premium": 3.20},
        {"action": "sell", "type": "call", "strike": 110, "premium": 1.10},
    ],
)
print(pnl["max_profit"], pnl["max_loss"], pnl["breakevens"])
```

### Zero-DTE Flow, Dispersion & Macro

Intraday simulation-aware 0DTE flow (snapshot, series, dealer hedge-flow, per-strike heatmap and strike-flow), full-tape Net Dealer Premium, multi-resolution OHLCV+flow bars, implied-vs-realized correlation for dispersion / vol-arb, VIX-state over/under-vixing regime, liquidity scores, skew term structure, spot-vol correlation, expected move, VRP history, and the curated symbol universe.

```python
snap = fa.flow_zero_dte_snapshot("SPY")                         # Growth+
disp = fa.dispersion(index="SPX", symbols=["AAPL", "MSFT", "NVDA"])  # Alpha+
vix = fa.vix_state()                                            # Growth+
```

### Kelly Criterion Position Sizing

Optimal position sizing using numerical integration over the full lognormal distribution - not the simplified gambling formula.

```python
kelly = fa.kelly(                                            # Growth+
    spot=580, strike=580, dte=30,
    sigma=0.18, premium=12.69, mu=0.12,
)
print(kelly["recommendation"])
print(f"Half-Kelly: {kelly['sizing']['half_kelly_pct']}%")
```

### Market Data

```python
quote = fa.stock_quote("AAPL")                              # Live stock quote
opt = fa.option_quote("AAPL", expiry=expiry,                # Option quote (Growth+),
                       strike=250, type="C")                # expiry from the Quick Start
summary = fa.stock_summary("SPY")                           # Comprehensive summary
surface = fa.surface("SPY")                                  # Vol surface (public)
```

### Historical data

Minute-by-minute stock and option quotes.

```python
hist = fa.historical_stock_quote("SPY", date="2026-03-05", time="10:30")
hist_opt = fa.historical_option_quote(
    "SPY", date="2026-03-05", expiry="2026-03-20", strike=580, type="C"
)
```

### Reference Data and Account

```python
tickers = fa.tickers()                # All available stock tickers
chain = fa.options("SPY")             # Option chain metadata
symbols = fa.symbols()                # Symbols with live data
account = fa.account()                # Plan, usage, quota
health = fa.health()                  # API health check (public)
```

## Error Handling

```python
from flashalpha import (
    FlashAlpha,
    AuthenticationError,
    TierRestrictedError,
    NotFoundError,
    RateLimitError,
)

fa = FlashAlpha("YOUR_API_KEY")

try:
    data = fa.exposure_summary("SPY")
except AuthenticationError:
    print("Invalid API key")
except TierRestrictedError as e:
    print(f"Need {e.required_plan} plan (you have {e.current_plan})")
except NotFoundError:
    print("Symbol not found")
except RateLimitError as e:
    print(f"Rate limited - retry after {e.retry_after}s")
```

## API Plans

| Plan | Daily Requests | Access |
|------|---------------|--------|
| **Free** | 5 | Stock quotes, single-expiry GEX (equities), key levels, BSM greeks, IV, IV surface, stock summary, tickers, options meta |
| **Basic** | 250 | + DEX/VEX/CHEX by strike, max pain, ETF & index symbols (SPX, VIX, RUT, etc.) |
| **Growth** | 10,000 | + Exposure summary, narrative, 0DTE analytics, volatility analytics, option quotes, full-chain GEX, Kelly sizing, historical quotes, Historical API for the last 12 months |
| **Alpha** | Unlimited | + Advanced volatility (SVI, variance surfaces, arbitrage detection, greeks surfaces, variance swap), full historical archive since 2017 |

Get your API key at **[flashalpha.com](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=api-plans)**

## All Methods

| Method | Endpoint | Plan |
|--------|----------|------|
| `fa.gex(symbol, expiration="YYYY-MM-DD")` | Gamma exposure by strike for one expiry (full chain without `expiration` needs Growth) | Free+ |
| `fa.gex_frame(symbol, expiration="YYYY-MM-DD")` | GEX by strike as a pandas DataFrame (`flashalpha[pandas]`; full chain without `expiration` needs Growth) | Free+ |
| `fa.dex(symbol)` | Delta exposure by strike | Basic+ |
| `fa.vex(symbol)` | Vanna exposure by strike | Basic+ |
| `fa.chex(symbol)` | Charm exposure by strike | Basic+ |
| `fa.exposure_levels(symbol)` | Key levels (gamma flip, call and put walls, max positive and negative gamma, highest OI, 0DTE magnet) | Free+ |
| `fa.exposure_summary(symbol)` | Full exposure summary with hedging | Growth+ |
| `fa.narrative(symbol)` | AI narrative analysis | Growth+ |
| `fa.zero_dte(symbol)` | 0DTE analytics (regime, pin risk, decay) | Growth+ |
| `fa.stock_quote(ticker)` | Live stock quote | Free+ |
| `fa.option_quote(ticker)` | Option quotes with greeks | Growth+ |
| `fa.option_chain_frame(symbol, expiry=...)` | Options chain with quotes and Greeks as a pandas DataFrame (`flashalpha[pandas]`; `svi_vol` needs Alpha) | Growth+ |
| `fa.stock_summary(symbol)` | Comprehensive stock summary | Public/Free+ |
| `fa.surface(symbol)` | Volatility surface grid | Public |
| `fa.historical_stock_quote(ticker)` | Historical stock quotes | Growth+ |
| `fa.historical_option_quote(ticker)` | Historical option quotes | Growth+ |
| `fa.greeks(...)` | BSM greeks (1st, 2nd, 3rd order) | Free+ |
| `fa.iv(...)` | Implied volatility solver | Free+ |
| `fa.kelly(...)` | Kelly criterion sizing | Growth+ |
| `fa.max_pain(symbol)` | Max pain analysis with dealer alignment, pain curve, pin probability | Basic+ |
| `fa.screener(...)` | **Live options screener** - filter/rank by GEX, VRP, IV, greeks, formulas | Growth+ |
| `fa.volatility(symbol)` | Comprehensive volatility analytics | Growth+ |
| `fa.adv_volatility(symbol)` | SVI, variance surface, arb detection | Alpha+ |
| `fa.tickers()` | All available stock tickers | Free+ |
| `fa.options(ticker)` | Option chain metadata | Free+ |
| `fa.symbols()` | Symbols with live data | Free+ |
| `fa.account()` | Account info and quota | Free+ |
| `fa.health()` | Health check | Public |
| `fa.surface_svi(symbol)` | Live SVI surface params per expiry slice | Alpha+ |
| `fa.exposure_sheet(symbol)` | Unified per-strike GEX/DEX/VEX/CHEX/DAG + Line-in-the-Sand + peaks | Growth+ |
| `fa.exposure_term_structure(symbol)` | Exposure aggregated by DTE bucket and expiry | Growth+ |
| `fa.exposure_basket(symbols)` | Weighted cross-symbol exposure aggregate | Growth+ |
| `fa.exposure_oi_diff(symbol)` | Day-over-day open-interest deltas, top-N | Growth+ |
| `fa.expiry_impact(symbol, expiry=, limit=)` | Gamma concentration with one expiry excluded (SPY/QQQ) | Growth+ |
| `fa.strike_dependency(symbol, strike=)` | One exact strike's gamma attributed to its expiries (SPY/QQQ) | Growth+ |
| `fa.liquidity(symbol)` | Per-expiry execution score and bid-ask spreads | Growth+ |
| `fa.skew_term(symbol)` | 25-delta skew and risk-reversal term structure | Growth+ |
| `fa.spot_vol_correlation(symbol)` | Spot-vol correlation (20d/60d) | Growth+ |
| `fa.dispersion(index, symbols, ...)` | Implied-vs-realized correlation / dispersion vol-arb | Alpha+ |
| `fa.expected_move(symbol)` | Straddle-implied expected move per expiry | Basic+ |
| `fa.realized_volatility(symbol)` | Range-based realized vol estimators (10d/20d/30d) | Alpha+ |
| `fa.volatility_forecast(symbol, dist=...)` | Conditional vol forecasts (EWMA / HAR-RV / GARCH) | Alpha+ |
| `fa.vrp_history(symbol)` | Daily VRP time series for charting/backtesting | Alpha+ |
| `fa.vix_state()` | Over/under-vixing regime (VIX vs SPX realized vol) | Growth+ |
| `fa.universe(...)` | Curated tier-1/tier-2 symbol directory | Public |
| `fa.screener_fields()` | List screener-referenceable fields and types | Growth+ |
| `fa.flow_dealer_premium(symbol)` | Full-tape Net Dealer Premium roll-up | Alpha+ |
| `fa.flow_stock_bars(symbol, resolution=...)` | Multi-resolution OHLCV+flow bars | Alpha+ |
| `fa.flow_zero_dte_snapshot(symbol)` | Live intraday 0DTE shape + flow direction | Growth+ |
| `fa.flow_zero_dte_series(symbol)` | Intraday 0DTE metric time series | Growth+ |
| `fa.flow_zero_dte_hedge_flow(symbol)` | Dealer hedge-flow time series (0DTE) | Growth+ |
| `fa.flow_zero_dte_heatmap(symbol)` | Per-strike 0DTE intraday heatmap | Alpha+ |
| `fa.flow_zero_dte_strike_flow(symbol)` | Per-strike signed aggressor 0DTE flow | Alpha+ |
| `fa.flow_zero_dte_leaderboard()` | Cross-symbol 0DTE leaderboard | Alpha+ |
| `fa.strategy_flow_anomaly(symbol)` | Strategy signal: directional flow imbalance | Growth+ |
| `fa.strategy_expiry_positioning(symbol)` | Strategy signal: OPEX pin / iron fly | Basic+ |
| `fa.strategy_zero_dte(symbol)` | Strategy signal: same-day 0DTE range compression | Growth+ (+0DTE) |
| `fa.strategy_dealer_regime(symbol)` | Strategy signal: dealer gamma regime | Growth+ |
| `fa.strategy_vol_carry(symbol)` | Strategy signal: VRP carry / short vol | Alpha+ |
| `fa.strategy_yield_enhancement(symbol)` | Strategy signal: covered call / cash-secured put | Growth+ |
| `fa.strategy_surface_anomaly(symbol)` | Strategy signal: rich/cheap wings vs SVI fit | Alpha+ |
| `fa.strategy_skew(symbol)` | Strategy signal: skew richness | Growth+ |
| `fa.strategy_term_structure(symbol)` | Strategy signal: IV term-structure slope | Growth+ |
| `fa.strategy_tail_pricing(symbol)` | Strategy signal: tail (deep-wing) pricing | Growth+ |
| `fa.sell_window(symbol)` | sell-window: sell, skip or unavailable per expiry, with candidate structures, strikes and exit rules on a sell (SPY, QQQ, IWM) | Growth+ (Basic+ only through Nov 2026) |
| `fa.earnings_calendar(...)` | Upcoming earnings calendar | Growth+ |
| `fa.earnings_expected_move(symbol)` | Earnings implied-move decomposition | Growth+ |
| `fa.earnings_history(symbol)` | Past earnings: surprises, moves, IV crush | Growth+ |
| `fa.earnings_iv_crush(symbol)` | Expected IV crush + historical distribution | Growth+ |
| `fa.earnings_vrp(symbol)` | Earnings VRP richness assessment | Alpha+ |
| `fa.earnings_dealer_positioning(symbol)` | Dealer positioning into the earnings event | Alpha+ |
| `fa.earnings_strategies(symbol)` | Earnings strategy-suitability scores | Alpha+ |
| `fa.earnings_screener(...)` | Cross-sectional earnings screener | Alpha+ |
| `fa.structure_pnl(legs, ...)` | Multi-leg at-expiry P&L, breakevens, max P/L | Basic+ |
| `fa.structure_greeks(legs, spot=...)` | Aggregate multi-leg Black-Scholes greeks | Basic+ |

## Futures (CME)

FlashAlpha serves the full options-analytics stack for **CME futures** across six complexes - equity index (`ES=F`, `NQ=F`, `RTY=F`, `YM=F`, `MES=F`, `MNQ=F`), metals (`GC=F` gold, `SI=F` silver), energy (`CL=F` crude oil, `NG=F` natural gas), the Treasury curve (`ZT=F`, `ZF=F`, `ZN=F`, `TN=F`, `ZB=F`, `UB=F`), grains (`ZC=F` corn, `ZS=F` soybeans, `ZW=F` wheat) and crypto (`BTC=F` bitcoin). Options-on-futures are priced with **Black-76** (forward-priced) and each root carries its own CME contract multiplier, so notionals and dollar gamma are in real dollars. Note the quote conventions: Treasuries are quoted in points of par and grains in cents, so their multipliers are the contract size divided by 100. Everything that works for an equity works for futures: gamma exposure (GEX), DEX, VEX, CHEX, key levels, max pain, the IV surface, exposure summary, narrative, and live flow.

```python
gex = fa.gex("ES=F")                                        # Gamma exposure for the E-mini S&P 500 future
print(f"Net GEX: ${gex['net_gex']:,.0f}")
```

Use the `=F` suffix - bare `ES`/`NQ` are equities, not futures. In raw REST paths URL-encode the `=` as `%3D` (e.g. `GET /v1/exposure/gex/GC%3DF`); SDK methods take the plain string `"GC=F"`. Futures symbols require the Growth plan or higher. Historical replay for futures is coming; live analytics are available now.

## Other SDKs

| Language | Package | Repository |
|----------|---------|------------|
| JavaScript | `npm i flashalpha` | [flashalpha-js](https://github.com/FlashAlpha-lab/flashalpha-js) |
| .NET | `dotnet add package FlashAlpha` | [flashalpha-dotnet](https://github.com/FlashAlpha-lab/flashalpha-dotnet) |
| Java | Maven Central | [flashalpha-java](https://github.com/FlashAlpha-lab/flashalpha-java) |
| Go | `go get github.com/FlashAlpha-lab/flashalpha-go` | [flashalpha-go](https://github.com/FlashAlpha-lab/flashalpha-go) |
| MCP | Claude / LLM tool server | [flashalpha-mcp](https://github.com/FlashAlpha-lab/flashalpha-mcp) |

## Links

- [FlashAlpha](https://flashalpha.com/?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=links) - API keys, docs, pricing
- [API Documentation](https://flashalpha.com/docs/lab-api-overview?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python&utm_content=links)
- [Examples](https://github.com/FlashAlpha-lab/flashalpha-examples) - runnable tutorials
- [GEX Explained](https://github.com/FlashAlpha-lab/gex-explained) - gamma exposure theory and code
- [TradingView GEX by FlashAlpha](https://github.com/FlashAlpha-lab/tradingview-gex-flashalpha) - call wall, put wall, gamma flip and max pain on a live candlestick chart
- [0DTE Options Analytics](https://github.com/FlashAlpha-lab/0dte-options-analytics) - 0DTE pin risk, expected move, dealer hedging
- [Volatility Surface Python](https://github.com/FlashAlpha-lab/volatility-surface-python) - SVI calibration, variance swap, skew analysis
- [Awesome Options Analytics](https://github.com/FlashAlpha-lab/awesome-options-analytics) - curated resource list

## License

MIT

## What the paid tiers unlock

A Free key covers single-expiry GEX on stocks such as AAPL. It also covers key levels,
the BSM Greeks/IV calculator and stock quotes. Paid tiers add:

- **DEX, VEX (vanna) and CHEX (charm) exposure, plus max pain** - from the **Basic tier**,
  with ETF and index symbols.
- **Full-chain GEX, 0DTE, flow analytics and the last 12 months of historical replay** - from the **Growth tier**.
- **The full point-in-time archive since 2017, SVI vol surfaces, VRP analytics, higher-order Greeks**,
  unlimited - the **Alpha tier**. FlashAlpha is one of the only
  public APIs publishing aggregate vanna and charm exposure across the full universe, with
  no look-ahead and no training-serving skew.

Built for quants, prop desks, and vol funds. See the full picture and get a key:
**[flashalpha.com/for-quant-teams](https://flashalpha.com/for-quant-teams?utm_source=github&utm_medium=readme&utm_campaign=repo-flashalpha-python)**
