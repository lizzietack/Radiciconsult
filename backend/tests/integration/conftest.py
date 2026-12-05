import pytest

from app.data import instruments


@pytest.fixture(autouse=True)
def classes_on_gold_provider(request, monkeypatch):
    """Many scenarios predate per-market price sources: they use BTCUSD or USDCAD as symbols no background
    job feeds and seed their bars under the gold provider (MARKET_DATA_PROVIDER). Forex normally comes from
    MT5 and crypto from Binance, so route both to the gold provider here. Tests of the real per-class
    routing are marked `class_providers`."""
    if request.node.get_closest_marker("class_providers") is None:
        monkeypatch.setattr(instruments, "CLASS_PROVIDER", {})
