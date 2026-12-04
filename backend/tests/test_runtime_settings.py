"""Dashboard-editable settings: validation and applying/restoring values in a process (no database)."""

import pytest

from app.consensus.decision import config_from_settings
from app.core import runtime
from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _clean():
    runtime.apply({})
    yield
    runtime.apply({})


@pytest.mark.parametrize(
    ("key", "value", "msg"),
    [
        ("risk_per_trade_pct", 10, "between 0.1 and 5"),
        ("risk_per_trade_pct", "1", "a number"),
        ("risk_per_trade_pct", True, "a number"),
        ("consensus_min_voters", 3.5, "whole number"),
        ("risk_min_data_quality", "any", "one of valid, warning"),
        ("debate_enabled", "no", "true or false"),
        ("consensus_threshold", 0.7, "STRONG threshold must be above"),
    ],
)
def test_invalid_values_are_refused(key, value, msg):
    with pytest.raises(ValueError, match=msg):
        runtime.check(key, value, runtime.effective())


def test_only_listed_settings_can_change():
    for forbidden in ("trading_mode", "api_key", "market_data_provider", "anthropic_api_key", "database_url"):
        with pytest.raises(KeyError):
            runtime.check(forbidden, "x", runtime.effective())
    s = get_settings()
    assert all(hasattr(s, k) for k in runtime.EDITABLE)  # every listed key is a real setting
    assert {sp.group for sp in runtime.EDITABLE.values()} <= set(runtime.GROUPS)


def test_apply_overrides_then_restores_the_env_value():
    s = get_settings()
    env = s.risk_min_rr
    runtime.apply({"risk_min_rr": 2.5})
    assert s.risk_min_rr == 2.5 and config_from_settings()["min_rr"] == 2.5  # read where it is used
    assert runtime.env_value("risk_min_rr") == env and runtime.item("risk_min_rr")["changed"] is True
    runtime.apply({})
    assert s.risk_min_rr == env and runtime.item("risk_min_rr")["changed"] is False
