# Data providers and subscription requirements

## Providers in use (Phase 2)

**Do not assume a provider offers licensed real-time spot XAUUSD.** Plans, coverage and terms change, so check them yourself when you sign up.

### OANDA v20 REST: XAUUSD and FX prices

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
  - If Finnhub refuses access, the provider panel shows `calendar: access_denied` and the FRED release-date calendar stays in use.
  - When access is available, events include exact UTC times, impact, actual, forecast and previous values.
- **Limits:** the free tier allows about 60 calls per minute. Our usage is a few calls every 5 minutes.

## Not used yet

| Need | Options for later |
|---|---|
| Intraday DXY, real-time yields | Twelve Data, Polygon/Massive (paid) |
| Second gold price source, to check providers against each other | Twelve Data (XAU/USD). The comparison check is built (`compare_providers`) but needs a second feed. |
| Crypto | Exchange public APIs (Coinbase, Kraken, Binance), subject to regional terms |
| Positioning / sentiment | CFTC Commitments of Traders (free, weekly) |
| Cloud LLM (optional) | Any OpenAI-compatible endpoint. Off by default, and each provider must be explicitly approved. |

All credentials live in `.env`, which is read only by the backend containers. They are never sent to the browser.
