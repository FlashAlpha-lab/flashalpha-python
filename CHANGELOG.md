# Changelog

## 1.10.0 - 2027-01-01

### Added
- Two Free-plan `flashalpha` command line subcommands, matching the `quote` and `expirations` commands of flashalpha-go 1.8.0. Each uses 1 request. The existing commands (levels, gex, greeks, iv, account, maxpain, flow) keep their arguments, output and exit codes.
  - `flashalpha quote SYMBOL [--json]`: a stock quote CLI on `GET /stockquote/{ticker}` (`client.stock_quote()`). It prints the symbol, bid, ask, mid, the spread (ask minus bid, `n/a` when a side is null) and `lastUpdate`, then the note `lastPrice equals mid on this path; it is not a last-trade price. Outside trading hours the quote can be from an earlier session.` `--json` prints the API object as returned, `endpoint_version` and `data_as_of` included.
  - `flashalpha expirations SYMBOL [--all] [--json]`: lists option expirations from `GET /v1/options/{ticker}` (`client.options()`). It prints `Next expiration:` (the first listed expiry after today's New York date, as `next_expiration` picks it, or `none after today`), then up to 10 expirations in ascending order with their strike counts and `... N more (use --all)`. `--all` lists every one. An empty or missing expirations list prints `No expirations listed for SYMBOL` and exits 1.
  - For both, a SYMBOL that is empty, holds a space or does not match `SYMBOL_PATTERN` (1 to 12 letters, digits or `. ^ = -`, with at least one letter or digit) exits 2 before any request, without echoing the value. A 401 prints `Authentication failed: check FLASHALPHA_API_KEY`; a 403 names the plan (the API's, else Basic, or Growth for a `=F` futures symbol) and the API's `try_instead` when it sends one (a `/v1/` path, or `/stockquote/` for `quote`; any other value, such as a full URL, is not printed). The key is masked in everything printed.
- `flashalpha.cli.format_quote(payload) -> list[str]` and `flashalpha.cli.format_expirations(payload, today, show_all=False) -> list[str]`, pure helpers with no network. `flashalpha.cli.SYMBOL_PATTERN`; `flashalpha.ai.SYMBOL_PATTERN` is now the same object, with the same value as before.
- README.md and llms.txt: a "Stock quote and option expirations (Free)" part of the Command line section with Sample data output.
- tests/test_cli.py (offline, Sample data): unsorted expirations print sorted, a frozen New York clock at 23:30 ET picks the following date, the `... more` line and `--all`, a null bid, `--json` pass-through of the envelope, bad symbols with no request, key-free 401 and 403 messages, over a fake client and over HTTP with `responses`.
- Keywords: "stock quote cli", "stock quote command line", "option expirations", "list option expirations", "options chain expirations".

## 1.9.0 - 2027-01-01

### Added
- **`flashalpha.ai`: LLM function calling without a framework (OpenAI, Anthropic).** A new module in the core package that uses only the standard library and the SDK: no new dependency, and `import flashalpha` does not import it.
  - `get_tool_schemas(format="openai", tier="free") -> list[dict]`: FlashAlpha tools as JSON Schema tool definitions. `"openai"` is the Chat Completions shape `{"type": "function", "function": {name, description, parameters}}`, `"openai_responses"` the Responses API shape `{"type": "function", name, description, parameters, "strict": False}` (strict mode would need every property required), `"anthropic"` the Messages API shape `{name, description, input_schema}`. Every parameters object has `"type": "object"`, a `required` list and `"additionalProperties": false`. No schema has an API key property.
  - Tools: on Free (6) `flashalpha_key_levels` (`GET /v1/exposure/levels/{symbol}`), `flashalpha_option_expirations` (`GET /v1/options/{ticker}`: expirations ascending, `next_expiration`, `expiration_count`), `flashalpha_gex` (`GET /v1/exposure/gex/{symbol}` for one expiry; `"next"` resolves the first listed expiry after today's New York date; returns the `max_strikes` strikes with the largest absolute `net_gex`, in strike order, and `strikes_total`), `flashalpha_stock_quote` (`GET /stockquote/{ticker}`), `flashalpha_bsm_greeks` (`GET /v1/pricing/greeks`) and `flashalpha_implied_volatility` (`GET /v1/pricing/iv`); `tier="basic"` adds `flashalpha_max_pain` (`GET /v1/maxpain/{symbol}`); `tier="growth"` adds `flashalpha_exposure_summary` (`GET /v1/exposure/summary/{symbol}`). Descriptions name each tool's plan, say that `gamma_flip` is a level only when `gamma_flip_status` is `"available"`, and say that on Free, ETFs and indexes (SPY, QQQ, SPX) need Basic.
  - `FlashAlphaToolRunner(client=None, *, api_key=None, tier="free", max_strikes=20)` with `.tool_names`, `.run(name, arguments)` and a `repr` without the key. It reads `FLASHALPHA_API_KEY` when neither client nor key is given. `run()` accepts a dict or a JSON string (parsed with `json.loads` only) and validates before any request: a known tool within the tier, an object with no unknown keys, the symbol, finite and positive numbers, `YYYY-MM-DD` dates. Validation and API errors are returned as `{"error": {"type", "message", "status_code", "required_plan", "current_plan", "try_instead"}}` with the key masked in every string. The constructor raises `ValueError` only for a bad `tier` or `max_strikes`, without repeating the value.
- `examples/ai_function_calling.py` and a README section "LLM function calling without a framework (OpenAI, Anthropic)" with the Free-key example, Sample data output, and short OpenAI Chat Completions and Anthropic tool use loops. The same in llms.txt and AGENTS.md.
- tests/test_ai.py (offline, Sample data with 2030 dates): schema shapes and counts, dispatch of every tool against a fake client and against the real SDK with an in-memory `Session.get`, validation with zero client calls, plan errors, key masking, and the README block equal to the example file.
- Keywords: "openai function calling", "anthropic tool use", "llm tools", "llm function calling", "ai agent tools". The pyproject description mentions the tool schemas.

## 1.8.1 - 2026-12-31

Documentation only. No code or interface change: every method, argument and response is the same as in 1.8.0.

### Changed
- sell-window sections in README.md, llms.txt, AGENTS.md and docs/sell-window.md are retitled "sell-window: sell or skip per expiry (SPY, QQQ, IWM)". They describe what `GET /v1/strategies/sell-window/{symbol}` returns: for each of four expiry windows an `action` of `sell`, `skip` or `unavailable`, and on `sell` the candidate structures with strikes, quotes, the credit at mid and the exit rule. The backtest figure tables, P&L, drawdown, Sharpe ratio and sizing sentences, the forward-test and trading-guide links and the question-style headings are removed; one link to the backtest article on flashalpha.com remains. The plan reads Growth or higher (Basic or higher applied only through November 2026).
- The `sell_window()` and `SellWindowResponse` docstrings and `examples/sell_window.py` use the same neutral wording. docs/sell-window.md samples use invented dates labelled "Sample data", and `at=<session>T09:35:00` is marked as US Eastern time.
- The 1.4.0 entry below is reworded without advice-like copy; the PyPI keyword "when to sell options" is replaced by "sell or skip per expiry".
- llms.txt describes FlashAlpha as "an options analytics API".
- AGENTS.md: no em dashes; the sell-window routing list of "should I sell" questions and the backtest drawdown and P&L figures are removed.
- article-flashalpha-python-sdk.md: no em dashes; the quick start and key levels examples run on a Free key (AAPL with one expiry; SPY needs Basic); the key levels example no longer reads a `max_pain` field that the levels endpoint does not return; examples above Free name their plan; the 0DTE expected-move and VRP sentences describe what the numbers measure; the plan table matches the README.
- pyproject description: "the sell-window per-expiry sell or skip endpoint".

### Added
- tests/test_docs.py (offline): README.md, llms.txt, AGENTS.md, docs/sell-window.md and the article contain no em dash, no "institutional-grade", none of the words that describe FlashAlpha data as computed or stored ahead of time, and no "you should" or "should you", and the sell-window sections carry no backtest figures or sizing text. tests/test_quickstart.py also checks that the first python block of the README is the Free Quick Start.

## 1.8.0 - 2026-12-31

### Added
- Five new `flashalpha` command line subcommands. Each one wraps an existing client method, has `--json` (the response with the key redacted), and uses 1 request:
  - `flashalpha greeks --spot S --strike K --dte D --sigma V [--type call|put] [--r R] [--q Q]`: Black-Scholes-Merton theoretical price and first, second and third order Greeks from `GET /v1/pricing/greeks` (`client.greeks()`). Free. No SYMBOL.
  - `flashalpha iv --spot S --strike K --dte D --price P [--type call|put] [--r R] [--q Q]`: `implied_volatility` and `implied_volatility_pct` from `GET /v1/pricing/iv` (`client.iv()`). Free. No SYMBOL. A 422 exits 1 with `error: the API could not determine IV: the price is outside the arbitrage-free range (422)`.
  - `flashalpha account`: plan, daily limit, usage today, remaining requests and reset time from `GET /v1/account` (`client.account()`). Free. No SYMBOL. It never prints `email` or `user_id`, and `--json` drops both keys.
  - `flashalpha maxpain SYMBOL [--expiration YYYY-MM-DD]`: max pain strike, distance from spot, put/call OI ratio, pin probability, dealer alignment with gamma flip and walls, and up to 5 rows of max pain by expiration, from `GET /v1/maxpain/{symbol}` (`client.max_pain()`). Basic plan. The text output does not print the API's `signal` field or `dealer_alignment.description`; `--json` passes the whole response through.
  - `flashalpha flow SYMBOL [--min-score N] [--structure block|sweep] [--window-minutes N] [--limit N] [--expiry YYYY-MM-DD]`: the scored unusual options flow feed from `GET /v1/flow/signals/{symbol}` (`client.flow_signals()`), 10 signals by default, as a table of ts, expiry, strike, right, side, size, premium, structure, aggressor, open_close_bias and score. Alpha plan. `intent`, `conviction` and `tags` appear only in `--json`. An empty window prints `No signals in the window.`
  - `flashalpha flow SYMBOL --summary [--expiry YYYY-MM-DD]`: flow direction, live GEX, `flow_gex_pct_shift` (the API's fraction, then the same value in percent; `n/a` when null), contracts with flow and contracts total from `GET /v1/flow/summary/{symbol}` (`client.flow_summary()`). Growth plan.
- Numeric arguments are checked before any request (finite; spot, strike, sigma and price greater than 0; dte 0 or more; flow limits in the API's ranges). A bad value exits 2 without echoing it.
- A 403 names the plan: the one the API sends, or else the command's own plan (Basic for `maxpain`, Alpha for `flow`, Growth for `flow --summary`).
- `flashalpha.cli` formatters: `format_greeks`, `format_iv`, `format_account`, `format_max_pain`, `format_flow_signals`, `format_flow_summary`.
- The parser description and every command's `--help` name the plan the command needs.
- Keywords: "black scholes greeks cli", "implied volatility cli", "max pain", "max pain command line", "options flow cli", "unusual options flow".

### Changed
- `main()` is restructured so `greeks`, `iv` and `account` need no SYMBOL. `levels` and `gex` keep their arguments, output and exit codes.

### Fixed
- Docstrings of `flow_levels`, `flow_pin_risk`, `flow_summary`, `flow_gex`, `flow_dex` and `flow_dealer_risk`: they need Growth or higher, not Alpha. The matching response types (`FlowLevelsResponse`, `FlowPinRiskResponse`, `FlowSummaryResponse`, `FlowGexResponse`, `FlowDexResponse`, `FlowDealerRiskResponse`) say the same now, and `FlowSummaryResponse.flow_direction` lists the API's values (`no_flow`, `neutral`, `amplifying`, `dampening`, `regime_flip`).

## 1.7.0 - 2026-12-31

### Added
- **Options data as pandas DataFrames**, an optional extra: `pip install "flashalpha[pandas]"` (`pandas>=1.5`).
  - `fa.gex_frame(symbol, *, expiration=None, min_oi=None)`: gamma exposure (GEX) by strike from `GET /v1/exposure/gex/{symbol}`, one row per strike, indexed by `strike` (float, ascending). Columns `call_gex`, `put_gex`, `net_gex`, `call_oi`, `put_oi`, `call_volume`, `put_volume`, `call_oi_change`, `put_oi_change` (float64, a missing field is NaN). `df.attrs` holds `symbol`, `underlying_price`, `as_of`, `expiration`, `gamma_flip`, `gamma_flip_status`, `net_gex` and `net_gex_label`. Free for one listed expiry after today on single stocks such as AAPL; Growth for the full chain.
  - `fa.option_chain_frame(symbol, *, expiry=None, strike=None, option_type=None)`: the options chain with quotes, implied volatility and Greeks from `GET /optionquote/{ticker}`, one row per contract, for both the list and the single-contract response. `type` is normalised to `"C"`/`"P"`, `expiry` is datetime64, `last_update` is UTC datetime64, `bidSize`/`askSize` become `bid_size`/`ask_size`, sorted by expiry, strike and type. Growth or higher; `svi_vol` needs Alpha and is NaN below it.
  - The same functions as `flashalpha.frames.gex_frame(client, ...)` and `flashalpha.frames.option_chain_frame(client, ...)`. They are not exported from the package root: pandas is imported only when they are called, so `import flashalpha` works without pandas, and without it they raise `ImportError` with the install hint before sending a request.
- Keywords: "options chain pandas", "options chain dataframe", "gex dataframe", "greeks dataframe".

### Fixed
- `max_pain` docstring: it requires Basic or higher, not Growth.

## 1.6.0 - 2026-12-31

### Added
- **`flashalpha` command line** (console script `flashalpha`, also `python -m flashalpha`), a gamma exposure (GEX) CLI on a Free key for single stocks such as AAPL:
  - `flashalpha levels SYMBOL [--json]`: key levels from `GET /v1/exposure/levels/{symbol}`. Prints the symbol, underlying price and `as_of`, then call wall, put wall, gamma flip with `gamma_flip_status`, max positive and negative gamma, highest OI strike and 0DTE magnet. A null prints as `n/a`; a numeric flip whose status is not `available` prints as `<value> (unverified: <status>)`. No regime is derived from the flip.
  - `flashalpha gex SYMBOL --expiration next|YYYY-MM-DD [--top N] [--json]`: GEX by strike for one expiry from `GET /v1/exposure/gex/{symbol}?expiration=`. `next` (the default) takes the earliest expiration from `GET /v1/options/{ticker}` strictly after today's date in New York, and exits 2 before any GEX request when there is none. Prints net GEX, the gamma flip with its status, `as_of`, and the N strikes (default 10) with the largest absolute net GEX, in strike order. `--expiry` is accepted as another name for `--expiration`.
  - `--json` prints the raw API response. `flashalpha --version`.
  - The key comes only from `FLASHALPHA_API_KEY` and is never printed. Exit codes: 0 success; 1 API or network error (`Authentication failed: check FLASHALPHA_API_KEY`, the plan the API names and `try_instead` for a 403, the API message for 404 and 429); 2 usage error, missing key, or no next expiration.
- `flashalpha.cli` helpers: `main(argv=None) -> int`, `next_expiration(meta, now=None) -> str | None`, `next_expiry(expirations, today) -> str | None`, `format_gex(resp, expiry, top=10)`, `format_levels(resp)`.
- Dependency `tzdata` on Windows only, for the New York date.

### Changed
- Package `authors` is the organisation only ("FlashAlpha").

### Fixed
- The client no longer sends the `X-Api-Key` header after a redirect to another host. It is kept only when the redirect stays on the same origin (host, scheme and port), or upgrades from `http` to `https` on the default ports, the same rule requests applies to `Authorization`.
- `FlashAlpha(api_key)` raises `ValueError` with a fixed message for a key with leading whitespace or a line break, instead of a requests `InvalidHeader` error that quoted the key.
- Quick Start: the next expiry is taken with `flashalpha.cli.next_expiration` (today's New York date, not the UTC date), and the examples read `gamma_flip_status` with `.get()`.
- An error response whose body is JSON but not an object (for example a list) now raises the exception for its status instead of `AttributeError`, and a `Retry-After` header that is not a number of seconds gives `retry_after=None` instead of `ValueError`.

## 1.5.0 - 2026-11-19

### Added
- **expiry impact** (`fa.expiry_impact(symbol, expiry=None, limit=None)`) for `GET /v1/exposure/expiry-impact/{symbol}`: Compares the current SPY or QQQ gamma distribution with the same captured inputs after excluding one expiry. Requires Growth or higher.
- **strike dependency** (`fa.strike_dependency(symbol, strike=...)`) for `GET /v1/exposure/strike-dependency/{symbol}`: Attributes the gamma at one exact observed SPY or QQQ strike to its expiries: does the level depend on a single maturity? Requires Growth or higher.

## 1.4.0 - 2026-11-06

### Added
- **sell-window** (`fa.sell_window(symbol)`) for `GET /v1/strategies/sell-window/{symbol}`: an `action` of `sell`, `skip` or `unavailable` for each of four expiry windows on SPY, QQQ and IWM, and on `sell` the candidate structures (strikes, quotes, exit rule). Live answers needed Basic or higher through November 2026, and Growth or higher from December 1, 2026. Past sessions come from the historical API: Growth for the last 12 months, Alpha for any past session. (Wording revised in 1.8.1.)
- **`SellWindowResponse`** with typed windows, candidates and legs. It has its own shape, not the strategy decision envelope.
- `docs/sell-window.md`, a full reference with the backtest, FAQ and links.

## 1.3.0 - 2026-08-25

### Added
- **`data_as_of` response envelope.** Every successful response now carries
  `data_as_of`, reporting when each upstream feed last delivered to the node that
  answered: equity and index spot, their option chains, futures and futures options,
  the classified trade tape, settled open interest, and the macro series, each
  reported separately because they arrive over different pipes and fail
  independently. `endpoint_version` identifies the deployment that produced the
  response.
- **`DataAsOf`** exported as a `TypedDict` and added to every `*Response` type, so
  the envelope has editor completion and type checking rather than being an untyped
  passthrough. Responses are dicts at runtime, so this is additive: existing code is
  unaffected.

### Notes
- Read each feed against its own cadence rather than against `as_of`. Settled open
  interest dated to the previous session's close is correct, since it is published
  once per session; an options feed an hour behind during the regular session is not.
- A `null` means that node has not seen that feed, not that it is broken.
- The field evidences that a feed delivered recently. It does not assert that every
  contract in a chain is equally current.


## 1.1.0 - 2026-06-08

### Added
- **Strategy Signals** - 10 decision-support endpoints returning a uniform
  `StrategyDecisionResponse` envelope (score, decision band, regime, ranked
  tradeable structures, metrics, risk flags): `strategy_flow_anomaly`,
  `strategy_expiry_positioning`, `strategy_zero_dte`, `strategy_dealer_regime`,
  `strategy_vol_carry`, `strategy_yield_enhancement`, `strategy_surface_anomaly`,
  `strategy_skew`, `strategy_term_structure`, `strategy_tail_pricing`.
- **Earnings Analytics** - `earnings_calendar`, `earnings_expected_move`,
  `earnings_history`, `earnings_iv_crush`, `earnings_vrp`,
  `earnings_dealer_positioning`, `earnings_strategies`, `earnings_screener`
  (event-implied move decomposition, IV crush distribution, earnings VRP
  richness, dealer positioning into the event, suitability scores).
- **Structures** (pure-math, POST) - `structure_pnl` (at-expiry P&L curve,
  breakevens, max profit/loss) and `structure_greeks` (aggregate Black-Scholes
  greeks across multi-leg positions, per-leg expiry + IV).
- **Zero-DTE Flow** - intraday, simulation-aware: `flow_zero_dte_snapshot`,
  `flow_zero_dte_series`, `flow_zero_dte_hedge_flow`, `flow_zero_dte_heatmap`,
  `flow_zero_dte_strike_flow`, plus `flow_dealer_premium` (full-tape Net Dealer
  Premium) and `flow_stock_bars` (multi-resolution OHLCV+flow bars).
- **Exposure (additional)** - `exposure_sheet` (unified per-strike
  GEX/DEX/VEX/CHEX/DAG + Line-in-the-Sand + gamma peaks + OPEX flags),
  `exposure_term_structure`, `exposure_basket` (weighted cross-symbol aggregate),
  `exposure_oi_diff` (day-over-day OI deltas).
- **Volatility / vol-arb** - `surface_svi` (live SVI params per slice),
  `liquidity`, `skew_term`, `spot_vol_correlation`, `dispersion`
  (implied-vs-realized correlation / dispersion trading), `expected_move`,
  `vrp_history`.
- **Macro / reference** - `vix_state` (over/under-vixing regime),
  `universe` (curated tier-1/tier-2 directory), `screener_fields`.
- Response `TypedDict`s for every new endpoint family, all exported from the
  package root (`StrategyDecisionResponse`, the `Earnings*`, `Structure*`,
  `FlowZeroDte*`, `ExposureSheet*`/`ExposureBasket*`/`ExposureOiDiff*`,
  `SurfaceSviResponse`, `DispersionResponse`, `VixStateResponse`,
  `UniverseResponse`, `ExpectedMoveResponse`, `VrpHistoryResponse`, etc.).

### Changed
- `zero_dte(symbol, ...)` gained an optional `expiry="YYYY-MM-DD"` param to
  target a specific same-day-style expiry (1DTE / 2DTE / any expiry).
- `vrp(symbol, ...)` gained an optional `date="YYYY-MM-DD"` param to return the
  persisted VRP snapshot for that date instead of the live dashboard.

## 1.0.1 - 2026-05-21

### Added
- `flow_signals(symbol, ...)` and `flow_signals_summary(symbol, ...)`:
  scored, classified unusual-flow feed for one underlying. Each notable
  print is coalesced into a signal (block/sweep, NBBO aggressor,
  opening/closing bias, intent), scored 0-100 with a transparent
  component breakdown, and enriched with chain context (greeks,
  IV-vs-ATM, moneyness, estimated delta-notional). Summary endpoint
  rolls up net bullish/bearish and opening/closing premium plus the top
  10 signals. New `TypedDict` types: `FlowSignal`, `FlowSignalsResponse`,
  `FlowSignalsSummaryResponse`, `FlowSignalsChain`,
  `FlowSignalScoreBreakdown`, `FlowSignalEnrichment`. Requires Alpha.
- Live integration tests for both signals endpoints.

## 1.0.0 - 2026-05-15

### Added
- **Live Flow API tier** - typed models + client methods + LLM-discoverable docs
  for all 22 `/v1/flow/*` endpoints (analytics: levels, pin-risk, summary, oi,
  gex, dex, dealer-risk, live; raw flow: option/stock recent, summary, blocks,
  history, cumulative, leaderboards, outliers). Flow gex/dex reuse the existing
  `GexStrikeRow`/`DexStrikeRow` types.
- Per-endpoint live integration tests for every Flow endpoint.

### Changed / Breaking
- `SurfaceResponse.slices_used` is now `int` (a slice count), was `List[str]`;
  corrected to match the API.
- Removed `exposure_history()` - the `/v1/exposure/history` endpoint does not exist.

### Added (prior 0.4.0-rc cycle)
- `docs/api.md` - full endpoint reference, URL-prefix table, response schemas, and sample JSON for every endpoint
- 17 integration regression tests (`tests/test_integration.py`) guarding against response-shape and URL-pattern regressions reported by Alpha users:
  - Nested VRP response (`vrp.z_score`, `gex_conditioned.harvest_score`, `regime.net_gex`, `directional.*`)
  - `exposure_summary` nesting (`exposures.net_gex`)
  - VRP directional field names (`downside_vrp`/`upside_vrp`, not `put_vrp`/`call_vrp`)
  - URL-prefix mix - `/stockquote`, `/optionquote`, `/historical/*` without `/v1/`; everything else with
  - `/v1/stock/{sym}/summary` canonical vs `/v1/summary/{sym}` 404
  - Canonical `POST /v1/screener` + `/v1/screener/live` deprecation
  - `/v1/vrp/{sym}` REST endpoint (until `vrp()` method ships)

## 0.3.2 (2026-04-07)

### Added
- `max_pain()` - max pain analysis with dealer alignment overlay, pain curve, OI breakdown, expected move context, pin probability, and multi-expiry calendar (Growth+)

## 0.3.1 (2026-04-02)

### Changed
- Screener endpoint renamed: `/v1/screener/live` → `/v1/screener` (canonical). The SDK's `screener()` method now POSTs to `/v1/screener`.

## 0.3.0 (2026-03-30)

### Added
- `screener()` - live options screener. Filter/rank symbols by gamma exposure, VRP, volatility, greeks, harvest scores, and custom formulas. Growth: 10-symbol universe, up to 10 rows. Alpha: ~250 symbols, up to 50 rows, formulas, and harvest/dealer-flow-risk scores.
- Recursive filter trees (leaf + `and`/`or` groups), cascading filters via `expiries.*` / `strikes.*` / `contracts.*` prefixes, multi-sort, pagination, inline and named formulas, `select=["*"]` for the full flat object.
- Unit + integration test coverage for screener filter tree, operators, formulas, and tier gating.

## 0.2.0 (2026-03-26)

### Added
- `zero_dte()` - real-time 0DTE analytics (regime, pin risk, expected move, hedging, decay)
- `exposure_history()` - daily exposure snapshots for trend analysis
- `adv_volatility()` - advanced volatility analytics (SVI parameters, variance surface, arbitrage detection, greeks surfaces, variance swap pricing)
- Comprehensive method reference table in README
- SEO-optimized keywords in PyPI metadata

### Changed
- Updated API plans table to reflect current tiers (Free/Basic/Growth/Alpha)
- Improved README structure and documentation

## 0.1.0 (2026-03-13)

### Added
- Initial release
- Core client with all FlashAlpha API endpoints
- Exposure analytics: `gex()`, `dex()`, `vex()`, `chex()`, `exposure_levels()`, `exposure_summary()`, `narrative()`
- Market data: `stock_quote()`, `option_quote()`, `stock_summary()`, `surface()`
- Historical data: `historical_stock_quote()`, `historical_option_quote()`
- Pricing: `greeks()`, `iv()`, `kelly()`
- Volatility: `volatility()`
- Reference: `tickers()`, `options()`, `symbols()`, `account()`, `health()`
- Error handling: `AuthenticationError`, `TierRestrictedError`, `NotFoundError`, `RateLimitError`, `ServerError`
- 36 unit tests, 23 integration tests
