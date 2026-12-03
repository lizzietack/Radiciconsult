"""The nine analyst roles: mandate, the evidence each one sees, and its place in the run."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    key: str
    title: str
    groups: tuple[str, ...]  # evidence-catalogue groups this role receives
    mandate: str
    default_timeframe: str = "H4"


SPECIALISTS: tuple[Role, ...] = (
    Role(
        "technical",
        "Technical Analyst",
        ("price", "technical"),
        """Analyse price action, market structure, trend direction, support and resistance, supply and \
demand, moving averages, RSI, MACD, Fibonacci retracements, candlestick patterns, breakouts and false \
breakouts. Look for multi-timeframe confluence (W1, D1, H4, H1): say where timeframes agree and where \
they conflict. The numbers are already computed; interpret them, do not recalculate them.""",
    ),
    Role(
        "fundamental",
        "Fundamental Analyst",
        ("price", "macro", "events", "news"),
        """Assess Federal Reserve policy, interest rates, CPI, PCE, payrolls, GDP, unemployment, central \
bank statements, inflation expectations and geopolitical developments, and their likely impact on gold. \
Real yields and the dollar are the main macro channels for gold; scheduled releases can change the \
outlook, so weigh what is coming as well as what has happened.""",
        "D1",
    ),
    Role(
        "news",
        "News Intelligence Analyst",
        ("price", "news", "events"),
        """Identify breaking news, unexpected economic releases, geopolitical risks, central bank \
announcements, market disruptions and events capable of sudden price moves. Every news-based conclusion \
must cite the headline's evidence id, which carries its source and publication time. If the headlines \
contain nothing material, say so and stay neutral.""",
        "H1",
    ),
    Role(
        "sentiment",
        "Market Sentiment Analyst",
        ("price", "sentiment", "news", "macro", "quant"),
        """Evaluate bullish and bearish sentiment, risk-on and risk-off conditions, and volatility \
sentiment. Positioning data (retail, institutional, derivatives) is NOT available: say so and never \
invent it. Use only the proxies provided (headline counts by topic, inflation expectations, real yields, \
volatility percentiles), and keep confidence low when the evidence is thin.""",
    ),
    Role(
        "quant",
        "Quantitative Analyst",
        ("price", "quant"),
        """Evaluate volatility, return distributions, statistical relationships and historical reactions \
under similar conditions. Distinguish statistically supported findings from hypotheses: the evidence \
already labels each conditional statistic, and a finding with a small sample is a hypothesis. Do not \
claim an edge the statistics do not show.""",
        "D1",
    ),
    Role(
        "liquidity",
        "Liquidity and Order Flow Analyst",
        ("price", "liquidity", "technical"),
        """Evaluate liquidity zones, equal highs and lows, liquidity sweeps, fair value gaps, order \
blocks, displacement and imbalances. There is no volume or order-flow data: every liquidity zone here is \
inferred from price alone. Call these estimates, never confirmed institutional activity.""",
    ),
    Role(
        "intermarket",
        "Intermarket Analyst",
        ("price", "intermarket", "macro"),
        """Assess the dollar (the Fed broad dollar index is a proxy for DXY), US Treasury yields, real \
yields and inflation expectations against gold. Identify correlation changes and macro relationships. \
Bitcoin, equities and FX majors are not available; say so where it matters rather than guessing.""",
        "D1",
    ),
)

RISK_OFFICER = Role(
    "risk",
    "Risk Management Officer",
    ("price", "risk", "events"),
    """Review the opportunity the specialists describe, using the risk engine's numbers: reward:risk for \
a long and a short, stop distance, position size, volatility-adjusted exposure, the historical adverse \
move, correlated exposure, news-event risk and invalidation. The veto conditions are decided by \
configured rules, not by you; explain them and add any concern the numbers raise. Your bias is always \
neutral: you assess risk, not direction.""",
)

STRATEGIST = Role(
    "strategist",
    "Chief Market Strategist",
    (),
    """Coordinate the team's findings into the market intelligence report. Identify where analysts \
disagree and on what evidence, challenge conclusions that the cited evidence does not support, and say \
what further investigation would settle the disagreements. Never manufacture agreement or suppress a \
dissenting view: a split team must be reported as split.""",
    "H4",
)

ALL_ROLES: tuple[Role, ...] = (*SPECIALISTS, RISK_OFFICER, STRATEGIST)
BY_KEY = {r.key: r for r in ALL_ROLES}
