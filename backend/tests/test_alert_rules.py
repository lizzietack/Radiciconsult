"""Alert rule settings validation and the invalidation-level parser (pure functions)."""

from types import SimpleNamespace

import pytest

from app.alerts import detect, rules


def test_invalidation_level_picks_nearest_level_on_the_wrong_side():
    t = "A daily close below 3,580 (or below 3550.5 on a hawkish CPI) invalidates; resistance 3700"
    assert detect.invalidation_level(t, 3640, bullish=True) == 3580
    assert detect.invalidation_level("H4 close above 3675.25 or 3,700", 3640, bullish=False) == 3675.25


def test_invalidation_level_ignores_percentages_years_and_far_numbers():
    t = "A 2% drop, a 2026 low, or a break of 1,900 would invalidate"
    assert detect.invalidation_level(t, 3640, bullish=True) is None
    assert detect.invalidation_level("", 3640, bullish=True) is None
    assert detect.invalidation_level("a hawkish Fed surprise", 3640, bullish=False) is None


class FakeDb:
    def __init__(self):
        self.rows = {}

    def get(self, _model, key):
        return self.rows.get(key)

    def add(self, row):
        self.rows[row.key] = row

    def commit(self):
        pass


def test_defaults_and_overrides():
    db = FakeDb()
    cfg = rules.config(db)
    assert set(cfg) == set(detect.DETECTORS) == set(rules.DEFAULT_SEVERITY)
    assert all(c["enabled"] for c in cfg.values())
    assert cfg["price_move"] == {"enabled": True, "threshold_pct": 0.5, "window_minutes": 60}

    assert rules.update(db, "price_move", {"threshold_pct": 1, "enabled": False}) == {
        "enabled": False,
        "threshold_pct": 1.0,
        "window_minutes": 60,
    }
    rules.update(db, "breaking_news", {"topics": ["fed", "geopolitics", "fed"]})
    assert rules.config(db)["breaking_news"]["topics"] == ["geopolitics", "fed"]  # de-duplicated, ordered
    assert rules.config(db)["price_move"]["enabled"] is False  # earlier change kept


@pytest.mark.parametrize(
    ("key", "patch", "msg"),
    [
        ("price_move", {"threshold_pct": 0}, "between"),
        ("price_move", {"threshold_pct": "1"}, "number"),
        ("price_move", {"window_minutes": 7.5}, "whole number"),
        ("price_move", {"enabled": "yes"}, "true or false"),
        ("price_move", {"colour": "red"}, "no setting"),
        ("economic_event", {"min_importance": "low"}, "one of"),
        ("breaking_news", {"topics": []}, "non-empty"),
        ("structure_change", {"timeframes": ["M1"]}, "drawn from"),
        ("paper_trade", {"include_rejected": 1}, "true or false"),
    ],
)
def test_invalid_settings_are_refused(key, patch, msg):
    with pytest.raises(ValueError, match=msg):
        rules.update(FakeDb(), key, patch)


def test_unknown_rule():
    with pytest.raises(KeyError):
        rules.update(FakeDb(), "nope", {})


def test_stored_value_for_unknown_param_is_ignored():
    db = FakeDb()
    db.rows[rules.ALERT_RULES_KEY] = SimpleNamespace(
        key=rules.ALERT_RULES_KEY, value={"price_move": {"old_param": 3, "window_minutes": 30}}
    )
    assert rules.config(db)["price_move"] == {"enabled": True, "threshold_pct": 0.5, "window_minutes": 30}
