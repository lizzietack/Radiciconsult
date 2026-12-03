import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize("mode", ["live", "LIVE", "real", "broker", ""])
def test_non_paper_modes_rejected(mode):
    with pytest.raises(ValidationError, match="paper trading only|not permitted"):
        Settings(trading_mode=mode)


def test_paper_mode_accepted_case_insensitive():
    assert Settings(trading_mode=" Paper ").trading_mode == "paper"


def test_short_api_key_rejected():
    with pytest.raises(ValidationError):
        Settings(api_key="short")


def test_no_broker_execution_code_present():
    """Guard: the release must not ship broker order-execution modules."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    forbidden = ("place_live_order", "broker_execute", "submit_live_order")
    hits = [p for p in root.rglob("*.py") for f in forbidden if f in p.read_text()]
    assert hits == []
