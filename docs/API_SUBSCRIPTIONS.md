# Data providers and subscription requirements

## Providers in use (Phase 2)

**Do not assume a provider offers licensed real-time spot XAUUSD.** Plans, coverage and terms change, so check them yourself when you sign up.

### Twelve Data (default): XAUUSD prices and candles

- **Key:** sign up at twelvedata.com, then copy the key from *Account → API Keys*. Set `TWELVEDATA_API_KEY`. `MARKET_DATA_PROVIDER=twelvedata` is the default.
- **What we use** (GET only):
  - `/time_series` for M5, M15, M30, H1, H4, D1 and W1 candles, requested in UTC.
  - `/quote` for the latest price.
  - The key is sent in the `Authorization` header, so it never appears in URLs or logs.
- **What the data is, and isn't:**
  - Aggregated OTC prices, not an exchange feed.
  - **No volume** for forex/metals. Candles are stored with `volume_type = none`.
  - **No bid/ask.** Quotes are a single last price, stored as `quote_type = last`. The spread is shown as "n/a", never as 0.
  - The newest bar may still be forming. It is marked incomplete until its period ends, then overwritten with the final values.
  - Weekly bars are relabelled to open Monday 00:00 UTC, our convention for every provider.
- **Credits:** every symbol in every request costs 1 credit. The free plan allows **8 per minute and 800 per day**.
  - The app keeps its own count in Redis and **refuses to send a request that would exceed your plan**. A refusal shows as `rate_limited` with the reason. The provider panel shows credits used today and this minute.
  - If you upgrade, set `TWELVEDATA_CREDITS_PER_MINUTE` and `TWELVEDATA_CREDITS_PER_DAY` to your plan's limits.
- **Polling** (per symbol, on fixed, staggered minutes so no minute uses more than 3 credits):

  | Job | Schedule |
  |---|---|
  | Quote | every 5 min |
  | M5 and M15 candles | every 10 min |
  | M30 and H1 candles | every 30 min |
  | H4, D1 and W1 candles | every 2 h |

  That is about 680 credits on a full trading day. Jobs pause 30 minutes after the market closes (weekends, and gold's daily break), so nothing is spent while nothing can change. The first run always backfills, even when the market is closed.
- **Consequence:** a quote can be up to about 5 minutes old. Snapshots treat a Twelve Data quote as stale after **420 s** (90 s for OANDA). Override this with `QUOTE_MAX_AGE_SECONDS`.
- **More symbols:** `TWELVEDATA_SYMBOLS` (a JSON list, default `["XAUUSD"]`). Each extra symbol adds about 680 credits/day, which exceeds the free plan.
- **Verified:** the real API's rejection of an invalid key (HTTP 401 with an error body) is mapped to `auth_error`. Real data still has to be verified with your key: see the live tests in the README.

### OANDA v20 REST (alternative): XAUUSD and FX prices

Used only when `MARKET_DATA_PROVIDER=oanda`. It needs a **v20 REST API token**. An OANDA MT4/MT5 demo login does **not** include one, and in some regions OANDA only offers MT4/MT5 accounts.

- **Account:** create a free **practice** (demo) account at oanda.com. In the account portal, open *Manage API Access* and generate a token.
- **Settings:**
  - `OANDA_API_TOKEN` (required)
  - `OANDA_ENVIRONMENT=practice` (the default)
  - `OANDA_ACCOUNT_ID` (optional; discovered from the token if left empty)
- **What we use:**
  - Candles for M5, M15, M30, H1, H4, D1 and W1, with mid prices plus bid/ask closes.
  - Bid/ask quotes for XAUUSD, XAGUSD and the six major FX pairs.
  - These calls are read-only. The adapter only performs GET requests on candle, pricing and account-list endpoints. A test fails the build if order, trade or position endpoints appear.
- **Caveats:**
  - Prices are OANDA's indicative OTC quotes, not an exchange feed.
  - Volume is **tick volume**, labelled as such everywhere.
  - Whether XAU_USD is available depends on your account's regulatory region. If it isn't, the candle sync reports `bad_response` for XAUUSD.
  - The data is for your personal use under OANDA's terms.
- **Polling:** quotes every 15 s; M5/M15 candles every 60 s; M30/H1 every 5 min; H4/D1/W1 every 15 min. This is far below OANDA's documented rate limits. Streaming is not used yet.

### FRED (Federal Reserve Bank of St. Louis): rates, inflation, labour, dollar

- **Key:** free at https://fred.stlouisfed.org/docs/api/api_key.html. Set it as `FRED_API_KEY`.
- **Series:**

  | Series | Meaning |
  |---|---|
  | DGS10, DGS2 | Nominal Treasury yields |
  | DFII10 | 10-year real yield |
  | T10YIE | 10-year breakeven inflation |
  | DFF | Effective Fed Funds rate |
  | CPIAUCSL | CPI |
  | PCEPI | PCE price index |
  | PAYEMS | Nonfarm payrolls |
  | UNRATE | Unemployment rate |
  | **DTWEXBGS** | Nominal Broad U.S. Dollar Index. This is a **proxy, not the ICE DXY.** FRED does not publish DXY, and the UI labels this series accordingly. |

- **Calendar:** release *dates* for CPI, Employment Situation (NFP), GDP and Personal Income & Outlays (PCE). FRED gives no release time, so these show as "time TBC".
- **Caveats:** the data is daily or monthly and published with a lag. Use it for macro context, not intraday timing. The latest data vintage overwrites the previous one, and `realtime_start` records which vintage is stored.
- **Polling:** macro series every 6 h; release dates hourly.

### Finnhub: market news and economic calendar

- **Key:** free at https://finnhub.io/register. Set it as `FINNHUB_API_KEY`. It is sent in the `X-Finnhub-Token` header.
- **News:** the `general` and `forex` categories, polled every 5 min.
  - Items without a source URL or a publication time are dropped.
  - HTML and control characters are stripped, and the text is stored as untrusted data.
  - Syndicated copies of the same story are de-duplicated by normalised headline.
- **Economic calendar:** this endpoint **may require a paid Finnhub plan**.
  - If Finnhub refuses access, the provider panel shows `calendar: access_denied` and the FRED release-date calendar stays in use. FRED gives dates only, so CPI, NFP, GDP and PCE are placed at their standard 08:30 New York release time.
  - When access is available, events include exact UTC times, impact, actual, forecast and previous values.
- **Limits:** the free tier allows about 60 calls per minute. Our usage is a few calls every 5 minutes.

### Anthropic API (Claude): the final judge

- **Key:** create one at platform.claude.com under *API keys* and set `ANTHROPIC_API_KEY`. This is a pay-as-you-go API account; a Claude.ai chat subscription does not include API usage.
- **What we use:** the Messages API, one request per verdict, with JSON-schema structured output and server-side refusal fallback. Model `claude-opus-5-5` by default (`CLAUDE_JUDGE_MODEL`), effort `high` (`CLAUDE_JUDGE_EFFORT`).
- **Cost (estimate, not yet measured on real data):** a verdict sends roughly 6,000-10,000 input tokens and produces a few thousand output tokens including reasoning. At $4 / $20 per million input / output tokens that is roughly **$0.05-0.20 per verdict**. The defaults (hourly while the market is open, capped at 24 a day) put a full trading day at roughly **$1-5**. Real usage is stored with every verdict, so it can be checked.
- **Controls:** `CLAUDE_JUDGE_INTERVAL_MINUTES` (0 = on request only), `CLAUDE_JUDGE_MAX_CALLS_PER_DAY`, `CLAUDE_JUDGE_EFFORT` (lower = cheaper), `CLAUDE_JUDGE_ENABLED=false` to turn it off.
- **Privacy:** each verdict sends the market snapshot (prices, macro series, events, headlines) to Anthropic. No credentials, account data or paper positions are sent.
- **Verified:** the real API's rejection of an invalid key is mapped to `auth_error`. A real verdict still has to be run with your key.

## Not used yet

| Need | Options for later |
|---|---|
| Intraday DXY, real-time yields | Twelve Data (higher plans), Polygon/Massive (paid) |
| Second gold price source, to check providers against each other | FMP or OANDA. The comparison check is built (`compare_providers`) but needs a second feed. |
| Crypto | Exchange public APIs (Coinbase, Kraken, Binance), subject to regional terms |
| Positioning / sentiment | CFTC Commitments of Traders (free, weekly) |
| Cloud LLM (optional) | Any OpenAI-compatible endpoint. Off by default, and each provider must be explicitly approved. |

All credentials live in `.env`, which is read only by the backend containers. They are never sent to the browser.
