"""Changing settings from the dashboard (real Postgres)."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core import runtime
from app.core.config import get_settings
from app.models import AppSetting, SettingChangeRow
from app.paper import service as paper
from tests.integration.test_market_data import db  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _clean():
    runtime.apply({})
    yield
    runtime.apply({})


def changes(db, key):  # noqa: F811
    return db.scalars(select(SettingChangeRow).where(SettingChangeRow.key == key)).all()


def test_change_is_stored_applied_recorded_and_reset(db):  # noqa: F811
    s = get_settings()
    env = s.paper_spread_usd
    before = len(changes(db, "paper_spread_usd"))
    item = runtime.change(db, "paper_spread_usd", 0.6)
    assert item["value"] == 0.6 and item["default"] == env and item["changed"]
    assert paper.costs().spread == 0.6 and paper.assumptions()["spread_usd"] == 0.6
    assert db.get(AppSetting, runtime.OVERRIDES_KEY).value["paper_spread_usd"] == 0.6

    runtime.change(db, "paper_spread_usd", 0.6)  # same value: nothing new to record
    item = runtime.change(db, "paper_spread_usd", reset=True)
    assert item["value"] == env and not item["changed"]
    assert "paper_spread_usd" not in db.get(AppSetting, runtime.OVERRIDES_KEY).value
    rows = changes(db, "paper_spread_usd")[before:]
    assert [(r.action, r.old_value["v"], r.new_value["v"]) for r in rows] == [
        ("set", env, 0.6),
        ("reset", 0.6, env),
    ]
    assert runtime.history(db, 5)[0]["label"] == "Spread"


def test_another_process_picks_up_stored_changes(db):  # noqa: F811
    runtime.change(db, "consensus_min_voters", 5)
    runtime.apply({})  # as if this were a different process that has not synced yet
    assert get_settings().consensus_min_voters != 5 or runtime.env_value("consensus_min_voters") == 5
    runtime.apply(runtime.stored(db))
    assert get_settings().consensus_min_voters == 5


def test_refused_changes_store_nothing(db):  # noqa: F811
    before = len(changes(db, "consensus_threshold"))
    with pytest.raises(ValueError, match="STRONG threshold"):
        runtime.change(db, "consensus_threshold", 0.85)
    with pytest.raises(KeyError):
        runtime.change(db, "trading_mode", "live")
    assert len(changes(db, "consensus_threshold")) == before
    assert get_settings().trading_mode == "paper"


def test_stored_unknown_keys_are_ignored(db):  # noqa: F811
    row = db.get(AppSetting, runtime.OVERRIDES_KEY)
    value = {"trading_mode": "live", "risk_min_rr": 2.0}
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=runtime.OVERRIDES_KEY, value=value))
    db.flush()
    runtime.apply(runtime.stored(db))
    assert get_settings().trading_mode == "paper" and get_settings().risk_min_rr == 2.0


def test_history_is_append_only(db):  # noqa: F811
    runtime.change(db, "risk_min_rr", 2.0)
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("UPDATE settings_changes SET source = 'x'"))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("DELETE FROM settings_changes"))
