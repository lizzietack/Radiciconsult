"""FRED series used for intermarket/fundamental context.

Note: FRED does not publish the ICE US Dollar Index (DXY). DTWEXBGS (Nominal Broad U.S. Dollar Index,
Federal Reserve) is used as a *proxy* and is always labelled as such.
"""

MACRO_SERIES: dict[str, dict] = {
    "DGS10": {"name": "US 10-Year Treasury yield", "unit": "%", "frequency": "daily"},
    "DGS2": {"name": "US 2-Year Treasury yield", "unit": "%", "frequency": "daily"},
    "DFII10": {"name": "US 10-Year real yield (TIPS)", "unit": "%", "frequency": "daily"},
    "T10YIE": {"name": "10-Year breakeven inflation", "unit": "%", "frequency": "daily"},
    "DTWEXBGS": {"name": "Broad US Dollar Index (DXY proxy, not DXY)", "unit": "index", "frequency": "daily"},
    "DFF": {"name": "Effective Fed Funds rate", "unit": "%", "frequency": "daily"},
    "CPIAUCSL": {"name": "CPI, all items (SA)", "unit": "index", "frequency": "monthly"},
    "PCEPI": {"name": "PCE price index", "unit": "index", "frequency": "monthly"},
    "PAYEMS": {"name": "Nonfarm payrolls", "unit": "thousands", "frequency": "monthly"},
    "UNRATE": {"name": "Unemployment rate", "unit": "%", "frequency": "monthly"},
}

# FRED release ids used to build a free, date-only calendar of US data releases.
# All four are published at 08:30 New York time (BLS: CPI, employment; BEA: GDP, PCE). FRED gives only the
# date, so the event is placed at that standard time; it is still marked time_known=False (not confirmed).
RELEASE_TIME_ET = (8, 30)
FRED_RELEASES: dict[int, dict] = {
    10: {"event": "CPI (Consumer Price Index)", "importance": "high"},
    50: {"event": "Employment Situation (NFP, unemployment)", "importance": "high"},
    53: {"event": "GDP", "importance": "high"},
    54: {"event": "Personal Income and Outlays (PCE)", "importance": "high"},
}
