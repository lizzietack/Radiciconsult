"""Horizons and the scoring rules (pure). Prices are invented to exercise each rule."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.core.config import get_settings
from app.predictions import horizons, scoring
from app.predictions.service import ballot_inputs

T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


def test_horizons_have_exact_check_times_and_legacy_labels_map_to_the_end_of_their_range():
    assert horizons.check_at(T0, "4h") == ("4h", T0 + timedelta(hours=4))
    assert horizons.check_at(T0, "1w") == ("1w", T0 + timedelta(days=7))
    assert horizons.check_at(T0, "1-3 days") == ("3d", T0 + timedelta(days=3))
    assert horizons.check_at(T0, "intraday")[0] == "1d"
    assert horizons.check_at(T0, None) == ("1d", T0 + timedelta(days=1))


def test_band_is_half_the_average_hourly_range():
    bars = [scoring.Bar(T0 + timedelta(hours=i), 100, 103, 99, 101) for i in range(24)]
    assert scoring.band(bars) == 2.0
    assert scoring.band(bars[:5]) is None  # too few bars to say what a real move is


def test_direction_is_right_only_beyond_the_band():
    assert scoring.realized(2.5, 2.0) == "up" and scoring.realized(-2.5, 2.0) == "down"
    assert scoring.realized(1.9, 2.0) == "flat"
    assert scoring.is_correct("bullish", "up") and not scoring.is_correct("bullish", "flat")
    assert scoring.is_correct("neutral", "flat") and not scoring.is_correct("neutral", "down")
    assert scoring.is_correct("bearish", "down")


def test_path_reports_which_level_came_first_and_stop_wins_a_tie():
    b = lambda i, h, lo: scoring.Bar(T0 + timedelta(minutes=5 * i), 100, h, lo, 100)
    assert scoring.path("long", 95, 110, [b(0, 104, 99), b(1, 111, 100)]) == "target"
    assert scoring.path("long", 95, 110, [b(0, 104, 94), b(1, 111, 100)]) == "stop"
    assert scoring.path("long", 95, 110, [b(0, 111, 94)]) == "stop"  # both in one bar
    assert scoring.path("short", 105, 90, [b(0, 104, 89)]) == "target"
    assert scoring.path("short", 105, 90, [b(0, 104, 99)]) == "neither"


def test_brier_and_calibration_bins():
    rows = [(80, True), (80, False), (60, True), (None, True)]
    assert scoring.brier(rows) == round(((0.8 - 1) ** 2 + 0.8**2 + (0.6 - 1) ** 2 + 0.5**2) / 4, 4)
    bins = {b["range"]: b for b in scoring.calibration_bins(rows)}
    assert bins["80-100"] == {"range": "80-100", "n": 2, "hit_rate_pct": 50.0}
    assert bins["60-69"]["hit_rate_pct"] == 100.0 and bins["0-49"]["n"] == 0


def test_track_record_changes_the_vote_only_after_the_minimum(monkeypatch):
    monkeypatch.setattr(get_settings(), "prediction_min_outcomes", 20)
    assert ballot_inputs({"hits": 15, "n": 19, "brier": 0.1}) == ({"hits": 0, "n": 0}, {"score": 1.0, "n": 0})
    rel, cal = ballot_inputs({"hits": 15, "n": 20, "brier": 0.1})
    assert rel == {"hits": 15, "n": 20} and cal == {"score": 0.9, "n": 20}
    assert ballot_inputs(None)[0] == {"hits": 0, "n": 0}


def test_ballot_carries_the_track_record_into_the_vote(monkeypatch):
    from app.agents.graph import _ballot
    from app.consensus import voting

    monkeypatch.setattr(get_settings(), "prediction_min_outcomes", 20)
    rep = {
        "id": "r1",
        "status": "ok",
        "stage": "original",
        "bias": "bullish",
        "confidence": 60,
        "timeframe": "H4",
        "supporting_evidence": [],
        "opposing_evidence": [],
    }

    good = _ballot(
        "technical", rep, None, SimpleNamespace(facts={}), set(), {"hits": 18, "n": 20, "brier": 0.1}
    )
    new = _ballot(
        "technical", rep, None, SimpleNamespace(facts={}), set(), {"hits": 18, "n": 10, "brier": 0.1}
    )
    cfg = {"weight_exponents": {}, "evidence_target": 2.0, "timeframe_relevance": {"H4": 1.0}}
    (vg,) = voting.weigh([good], cfg)
    (vn,) = voting.weigh([new], cfg)
    assert vg["components"]["accuracy"] == round(19 / 22, 6) and vg["components"]["outcomes_recorded"] == 20
    assert vn["components"]["accuracy"] == 0.5  # too few scored views: neutral
