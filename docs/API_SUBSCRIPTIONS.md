# External providers and subscription requirements

Nothing in Phase 1 needs a paid subscription. Phase 2 needs at least one real XAUUSD source before any acceptance criterion about market data can pass.

**Do not assume a provider offers licensed real-time spot XAUUSD.** Check each provider's current plan, licensing and redistribution terms yourself. The notes below describe the adapters we plan to build. They are not a guarantee of what a provider offers, and they need to be re-verified before integration.

| Provider | Planned use | Account/key | Notes / limits to verify |
|---|---|---|---|
| **OANDA v20** (practice) | XAUUSD, FX quotes and candles (M5–W1), streaming prices | Free practice account + API token (`OANDA_API_TOKEN`) | These are broker indicative prices, not an exchange feed. XAU availability depends on the account's region. Personal use only. |
| **Twelve Data** | XAU/USD, FX, DXY, crypto OHLC | API key, with a free tier | The free tier has per-minute and daily credit limits and may delay some symbols. WebSocket access needs a paid plan. |
| **Polygon.io** (Massive) | FX/crypto aggregates | Paid plan for real-time | Real-time currencies need a paid subscription. |
| **FRED** (St. Louis Fed) | US 10Y (DGS10), 10Y TIPS real yield (DFII10), breakeven (T10YIE), CPI, PCE, payrolls | Free API key (`FRED_API_KEY`) | Daily or lower frequency, published with a lag. Use for macro context, not intraday signals. |
| **Finnhub** | Economic calendar, market news | API key, with a free tier | Calendar and news coverage differ by plan. |
| **Official RSS** (Federal Reserve, BLS, BEA, ECB) | Central bank statements and release notices | None | These are authoritative sources. Respect each site's polling guidance. |
| **Crypto exchange public APIs** | BTC and other crypto prices | Usually none for public market data | Terms and access vary by region. |
| **OpenAI-compatible LLM endpoint** (optional) | Debate arbitration and hard reasoning tasks | Key kept in backend env only | Off by default (`CLOUD_LLM_ENABLED=false`). Each provider must be explicitly approved in the model registry. |

Each provider credential is set in `.env`, read only by backend containers, and never exposed to the frontend.
