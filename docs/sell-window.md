# sell-window: sell or skip per expiry (SPY, QQQ, IWM)

`GET https://lab.flashalpha.com/v1/strategies/sell-window/{symbol}`

sell-window returns one answer per session for SPY, QQQ and IWM. For each of four expiry windows it gives an `action` of `sell`, `skip` or `unavailable`. On `sell` it also lists the candidate structures, with concrete strikes from the option chain, each contract's delta and quote, the credit at mid and the exit rule. On `skip` there are no candidates.

**Plan:** Growth or higher (Basic or higher applied only through November 2026).

## Call it

```python
from flashalpha import FlashAlpha

fa = FlashAlpha("YOUR_API_KEY")
answer = fa.sell_window("SPY")

for window in answer["windows"]:
    print(window.get("expiry"), window["action"])  # sell, skip or unavailable
    for trade in window.get("candidates", []):
        print(" ", trade["structure"], trade.get("mid_credit"), trade["exit"])
```

Runnable example: [`examples/sell_window.py`](https://github.com/FlashAlpha-lab/flashalpha-python/blob/main/examples/sell_window.py)

```bash
FLASHALPHA_API_KEY=... python examples/sell_window.py SPY
```

The answer is set from the previous session's close and stays fixed for the session. It switches at the close (16:00 ET, 13:00 ET on early-close days): before the close it is for the current session, after the close and on closed days it is for the next session.

Without an SDK:

```bash
curl "https://lab.flashalpha.com/v1/strategies/sell-window/SPY" \
  -H "X-Api-Key: YOUR_API_KEY"
```

## Read the answer

A skip day:

> Sample data, trimmed. Dates and values are invented, not market data. Your key returns live numbers in the same shape.

```json
{
  "symbol": "SPY",
  "session": "2031-03-10",
  "windows": [
    { "expiry": "2031-03-10", "days_to_expiry": 0, "action": "skip" },
    { "expiry": "2031-03-17", "days_to_expiry": 7, "action": "skip" },
    { "expiry": "2031-03-24", "days_to_expiry": 14, "action": "skip" },
    { "expiry": "2031-04-11", "days_to_expiry": 32, "action": "skip" }
  ]
}
```

A sell day (one window and one candidate shown):

> Sample data, trimmed. Dates and values are invented, not market data. Your key returns live numbers in the same shape.

```json
{
  "symbol": "SPY",
  "session": "2031-03-11",
  "spot": 700.0,
  "quoted_at": "2031-03-11T13:35:00Z",
  "legs_indicative": false,
  "windows": [
    { "expiry": "2031-03-11", "days_to_expiry": 0, "action": "sell",
      "candidates": [
        { "structure": "short_put", "exit": "expiry",
          "legs": [ { "side": "sell", "quantity": 1, "type": "put", "strike": 697, "delta": -0.2, "bid": 0.5, "ask": 0.6 } ],
          "mid_credit": 0.55 }
      ] }
  ]
}
```

| Field | Meaning |
|---|---|
| `symbol`, `session` | The symbol and the trading session the answer applies to (`yyyy-MM-dd`). |
| `spot`, `quoted_at`, `legs_indicative` | Present when a window sells. `spot` is the underlying mid the strikes were picked against and `quoted_at` the UTC time of the quotes. `legs_indicative: true` means the quotes are from before that session's 09:35 ET entry: a call at or after 09:35 ET returns strikes from quotes taken at that time, and `quoted_at` says when. |
| `windows[]` | Always four entries, in this order: the same-day expiry, then the expiries closest to one week, two weeks and one month out. |
| `windows[].expiry`, `days_to_expiry` | The listed expiry this window covers and the calendar days from `session` to it. `expiry` is absent when no listed expiry falls in the range, so read it with `.get("expiry")`. |
| `windows[].action` | `sell`, `skip` (no new trade at this expiry) or `unavailable` (no answer: a symbol outside coverage or a missing day of data). `unavailable` reads like a skip. |
| `windows[].candidates[]` | Present only on `sell`, in a fixed order. Can be empty: a structure whose legs cannot all be found in the chain is left out. |
| `candidates[].structure` | `short_put`, `short_call`, `short_strangle`, `short_straddle`, `tail_hedged_put` (short put with a far out-of-the-money put bought below it), `put_credit_spread` or `put_bwb` (put broken-wing butterfly). |
| `candidates[].exit` | `expiry`: hold to expiration. `tp50`: close once the position can be bought back for half of the credit or less, otherwise hold to expiration. |
| `candidates[].legs[]` | `side`, `quantity`, `type`, `strike`, `delta`, `bid`, `ask` for one unit of the structure. |
| `candidates[].mid_credit` | Net credit per share at mid: each sold leg's mid times its quantity, minus each bought leg's mid times its quantity. Multiply by 100 for one unit in dollars. |

## How strikes are picked

Only out-of-the-money contracts with a bid above zero, a bid/ask spread of at most 20% of the mid and open interest of at least 250. Among those, the contract whose delta is closest to the structure's target and within 0.05 of it; ties go to the tighter spread, then the higher open interest. A structure whose legs cannot all be found in the chain is left out, because the backtest could not have filled it either.

The rules and the backtest behind them are described in [the backtest article](https://flashalpha.com/articles/sell-window-backtest-every-trade-2018-2026).

## Past sessions

The historical API returns the answer for a past session with `?at=` (Growth: the last 12 months; Alpha: any past session). The strikes come from the archive chain at `at`, and `at=<session>T09:35:00` (a US Eastern time) returns the entry strikes the backtest used. Use [flashalpha-historical-python](https://github.com/FlashAlpha-lab/flashalpha-historical-python) or the [historical API](https://flashalpha.com/docs/historical-sell-window).

## Plans

Growth or higher (Basic or higher applied only through November 2026). Past sessions through the historical API: Growth for the last 12 months, Alpha for any past session. See [plans](https://flashalpha.com/pricing).

## FAQ

### What does sell-window return?

For SPY, QQQ and IWM, an `action` of `sell`, `skip` or `unavailable` for each of four expiry windows in the session, and on `sell` the candidate structures with strikes, quotes, the credit at mid and the exit rule. It is data, not investment advice.

### Does it forecast market direction?

No. It returns a per-expiry action from the previous session's close and does not forecast price direction. The action is about new trades and says nothing about positions already open. Short options can lose more than the premium collected.

### How are the strikes chosen?

From the option chain, by the contract rules in [How strikes are picked](#how-strikes-are-picked). Each leg carries its own delta and quote.

### Which symbols does it cover?

SPY, QQQ and IWM. Any other symbol returns HTTP 200 with every window `unavailable`.

### Which plan do I need?

Growth or higher (Basic or higher applied only through November 2026). Past sessions through the historical API need Growth (the last 12 months) or Alpha (any past session).

### How is it different from the other strategy endpoints?

The other `/v1/strategies/*` endpoints score one trade idea in a shared decision envelope. sell-window returns one action per expiry and has its own response shape, with no score.

## Links

- [API docs](https://flashalpha.com/docs/lab-api-strategies-sell-window)
- [Historical API docs](https://flashalpha.com/docs/historical-sell-window)
- [Plans](https://flashalpha.com/pricing)

## Other languages

- JavaScript / TypeScript: [flashalpha-js](https://github.com/FlashAlpha-lab/flashalpha-js)
- Go: [flashalpha-go](https://github.com/FlashAlpha-lab/flashalpha-go)
- Java: [flashalpha-java](https://github.com/FlashAlpha-lab/flashalpha-java)
- .NET: [flashalpha-dotnet](https://github.com/FlashAlpha-lab/flashalpha-dotnet)
- Past sessions (Python): [flashalpha-historical-python](https://github.com/FlashAlpha-lab/flashalpha-historical-python)

Keywords: sell-window, sell or skip per expiry, option selling API, short premium, SPY QQQ IWM options, 0DTE sell or skip, candidate strikes, exit rules, options analytics API.
