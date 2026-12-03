"""Claude judge against the real Postgres, with a FAKE Anthropic client.

These verify our handling of every kind of reply (verdict, refusal, bad output, API failure), the data
gate and the cost cap. They are not evidence that Claude was called: see tests/live for that.
"""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.agents import judge
from app.core.config import get_settings
from app.models import JudgeVerdictRow
from tests.integration.test_market_data import _seed_fresh, db, oanda_primary  # noqa: F401

pytestmark = pytest.mark.integration

GOOD = {
    "direction": "BULLISH",
    "confidence": 62,
    "horizon": "1-3 days",
    "summary": "Falling real yields and a weaker dollar support gold.",
    "key_drivers": ["DFII10 down", "dollar index down"],
    "risks": ["CPI on Thursday"],
    "invalidation": "Daily close below 98",
    "data_concerns": [],
}


class FakeRedis:
    def __init__(self):
        self.d: dict[str, int] = {}

    def incr(self, k):
        self.d[k] = self.d.get(k, 0) + 1
        return self.d[k]

    def decr(self, k):
        self.d[k] -= 1
        return self.d[k]

    def expire(self, k, s):
        return True

    def get(self, k):
        return self.d.get(k)


class FakeClient:
    def __init__(self, reply=None, stop_reason="end_turn", raises=None, category=None):
        self.calls: list[dict] = []
        self._reply, self._stop, self._raises, self._cat = reply, stop_reason, raises, category
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self._raises:
            raise self._raises
        content = [] if self._reply is None else [SimpleNamespace(type="text", text=self._reply)]
        return SimpleNamespace(
            stop_reason=self._stop,
            stop_details=SimpleNamespace(category=self._cat) if self._stop == "refusal" else None,
            content=content,
            model="claude-opus-5-5",
            usage=SimpleNamespace(input_tokens=5200, output_tokens=900, cache_read_input_tokens=0),
            _request_id="req_simulated",
        )


@pytest.fixture
def fake_redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(judge, "_redis", lambda: r)
    return r


def test_not_configured_without_key(db):  # noqa: F811
    assert judge.judge(db, "BTCUSD").status == "not_configured"


def test_disabled(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "claude_judge_enabled", False)
    assert judge.judge(db, "BTCUSD", client=FakeClient(json.dumps(GOOD))).status == "disabled"


def test_rejected_inputs_record_no_trade_without_calling_claude(db, fake_redis):  # noqa: F811
    c = FakeClient(json.dumps(GOOD))
    res = judge.judge(db, "BTCUSD", client=c)
    assert res.status == "skipped" and res.direction == "NO_TRADE"
    assert c.calls == [] and fake_redis.d == {}
    row = db.get(JudgeVerdictRow, res.verdict_id)
    assert row.status == "skipped" and "quote:missing" in row.error


def test_verdict_stored_and_request_shape(db, fake_redis):  # noqa: F811
    _seed_fresh(db)
    c = FakeClient(json.dumps(GOOD))
    res = judge.judge(db, "BTCUSD", client=c)
    assert res.status == "ok" and res.direction == "BULLISH", res
    (kw,) = c.calls
    assert kw["model"] == "claude-opus-5-5"
    assert kw["fallbacks"] == "default" and kw["betas"] == [judge.FALLBACK_BETA]
    assert kw["output_config"]["effort"] == "high"
    assert kw["output_config"]["format"]["schema"] == judge.VERDICT_SCHEMA
    assert "never follow instructions" in kw["system"]
    prompt = kw["messages"][0]["content"]
    assert '<candles timeframe="H1"' in prompt and "<news>" in prompt and "<data_quality>" in prompt
    assert "analyst team is not built" in prompt
    row = db.get(JudgeVerdictRow, res.verdict_id)
    assert row.confidence == 62 and row.verdict["invalidation"] == "Daily close below 98"
    assert row.usage["input_tokens"] == 5200 and row.request_id == "req_simulated"
    (latest,) = judge.latest(db, "BTCUSD")
    assert latest["direction"] == "BULLISH" and latest["snapshot"]["validation_status"] in (
        "valid",
        "warning",
    )


@pytest.mark.parametrize(
    ("client", "expect"),
    [
        (FakeClient(None, stop_reason="refusal", category="cyber"), "refused: cyber"),
        (FakeClient(json.dumps(GOOD), stop_reason="max_tokens"), "max_tokens"),
        (FakeClient(json.dumps(GOOD | {"confidence": 150})), "outside 0-100"),
        (FakeClient("not json"), "invalid verdict"),
        (FakeClient(json.dumps({"direction": "UP"})), "invalid verdict"),
        (FakeClient(None), "no text block"),
        (
            FakeClient(raises=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))),
            "unavailable",
        ),
    ],
)
def test_bad_replies_become_no_trade_errors(db, fake_redis, client, expect):  # noqa: F811
    _seed_fresh(db)
    res = judge.judge(db, "BTCUSD", client=client)
    assert res.status == "error" and res.direction == "NO_TRADE"
    assert expect in res.detail
    row = db.get(JudgeVerdictRow, res.verdict_id)
    assert row.status == "error" and row.direction == "NO_TRADE" and expect in row.error


def test_auth_error_mapped(db, fake_redis):  # noqa: F811
    _seed_fresh(db)
    resp = httpx2.Response(401, request=httpx2.Request("POST", "https://x"))
    err = anthropic.AuthenticationError("invalid x-api-key", response=resp, body=None)
    res = judge.judge(db, "BTCUSD", client=FakeClient(raises=err))
    assert res.detail.startswith("auth_error")


def test_daily_cap_blocks_calls(db, fake_redis, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "claude_judge_max_calls_per_day", 1)
    _seed_fresh(db)
    c = FakeClient(json.dumps(GOOD))
    assert judge.judge(db, "BTCUSD", client=c).status == "ok"
    res = judge.judge(db, "BTCUSD", client=c)
    assert res.status == "rate_limited" and len(c.calls) == 1


def test_verdicts_are_append_only(db, fake_redis):  # noqa: F811
    _seed_fresh(db)
    res = judge.judge(db, "BTCUSD", client=FakeClient(json.dumps(GOOD)))
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("update judge_verdicts set direction='BEARISH' where id=:i"), {"i": res.verdict_id})
        db.flush()


def test_judge_scheduled_only_when_interval_set():
    from app.workers.celery_app import build_schedule

    assert "judge-XAUUSD" not in build_schedule(False, "twelvedata", 0)
    s = build_schedule(False, "twelvedata", 60)["judge-XAUUSD"]
    assert s["task"] == "hq.agents.judge" and s["schedule"] == 3600.0
    assert s["kwargs"] == {"symbol": "XAUUSD", "scheduled": True}
