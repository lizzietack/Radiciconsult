"""Model registry, router rules, adapters and report validation. Simulated model replies only: these do
not show that any real model produces valid reports (see tests/live/test_live_ollama.py)."""

import json

import httpx
import pytest
from pydantic import SecretStr

from app.agents import analyst, strategist
from app.agents.roles import ALL_ROLES, SPECIALISTS
from app.analysis.evidence import Catalogue, Fact
from app.core.config import get_settings
from app.llm import providers, registry, router
from app.llm.providers import ChatResult, LLMError
from app.llm.registry import ModelSpec
from app.llm.router import InvalidOutput, Router, usable

LOCAL = ModelSpec("local-a", "ollama", "mistral-nemo:latest", local=True, approved=True)
LOCAL_B = ModelSpec("local-b", "ollama", "llama3.1:8b", local=True, approved=True)
UNAPPROVED = ModelSpec("rogue", "openai_compatible", "x", local=False, approved=False)
CLOUD = ModelSpec(
    "cloud",
    "anthropic",
    "claude-opus-5-5",
    local=False,
    approved=True,
    cost_in_per_mtok=4,
    cost_out_per_mtok=20,
)
REG = {m.id: m for m in (LOCAL, LOCAL_B, UNAPPROVED, CLOUD)}


class FakeDB:
    def __init__(self):
        self.rows = []

    def add(self, r):
        self.rows.append(r)

    def commit(self):
        pass


def scripted(*replies):
    """chat_fn returning the given replies in order; an Exception instance is raised instead."""
    calls = []
    it = iter(replies)

    def fn(spec, system, messages, schema, max_tokens):
        calls.append({"spec": spec.id, "messages": messages, "schema": schema})
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return ChatResult(r, spec.model, 100, 50, 1234)

    fn.calls = calls
    return fn


def ok_validate(text):
    d = json.loads(text)
    if not d.get("ok"):
        raise InvalidOutput("ok must be true")
    return d


@pytest.fixture
def cfg(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "analyst_model", "local-a")
    monkeypatch.setattr(s, "strategist_model", "local-a")
    monkeypatch.setattr(s, "role_models", {})
    monkeypatch.setattr(s, "llm_fallback_models", [])
    monkeypatch.setattr(s, "cloud_llm_enabled", False)
    return s


# ---------- registry ----------


def test_bundled_registry_parses_and_default_model_substituted():
    reg = registry.parse(registry.BUNDLED.read_text())
    assert reg["local-default"].model == get_settings().ollama_default_model
    assert reg["local-default"].local and reg["local-default"].approved
    assert not reg["openai-compatible-example"].approved
    assert reg["openai"].model == get_settings().openai_model and not reg["openai"].local
    assert reg["claude-opus"].cost(1_000_000, 1_000_000) == 24


@pytest.mark.parametrize(
    "text",
    [
        "models: [{id: a, provider: nope, model: m, local: true, approved: true}]",
        "models: [{id: a, provider: ollama, model: m, local: false, approved: true}]",
        (
            "models: [{id: a, provider: ollama, model: m, local: true, approved: true},"
            " {id: a, provider: ollama, model: n, local: true, approved: true}]"
        ),
    ],
)
def test_registry_rejects_bad_entries(text):
    with pytest.raises(registry.RegistryError):
        registry.parse(text)


def test_api_key_comes_from_named_env(monkeypatch):
    spec = ModelSpec("x", "openai_compatible", "m", local=False, approved=True, api_key_env="MY_TEST_KEY")
    monkeypatch.delenv("MY_TEST_KEY", raising=False)
    assert spec.api_key() == "" and spec.public()["key_configured"] is False
    monkeypatch.setenv("MY_TEST_KEY", "zz-secret-zz")
    assert spec.public()["key_configured"] is True and "zz-secret-zz" not in json.dumps(spec.public())


# ---------- routing rules ----------


def test_role_override_and_strategist_model(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "role_models", {"technical": "local-b"})
    monkeypatch.setattr(cfg, "strategist_model", "cloud")
    assert router.assigned_model("technical") == "local-b"
    assert router.assigned_model("quant") == "local-a"
    assert router.assigned_model("strategist") == "cloud"


def test_unapproved_and_cloud_never_in_chain(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "analyst_model", "rogue")
    monkeypatch.setattr(cfg, "llm_fallback_models", ["cloud", "local-b", "missing"])
    models, skipped = router.chain("technical", REG)
    assert [m.id for m in models] == ["local-b"]
    assert any("not approved" in s for s in skipped)
    assert any("CLOUD_LLM_ENABLED=false" in s for s in skipped)
    assert any("not in the model registry" in s for s in skipped)
    monkeypatch.setattr(cfg, "cloud_llm_enabled", True)
    assert [m.id for m in router.chain("technical", REG)[0]] == ["cloud", "local-b"]


def test_no_usable_model_fails_visibly_without_calls(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "analyst_model", "rogue")
    fn, db = scripted(), FakeDB()
    res = Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete("technical", "s", [], {}, ok_validate)
    assert not res.ok and fn.calls == [] and db.rows == []
    assert "not approved" in res.errors[0]


def test_success_records_usage(cfg):
    fn, db = scripted('{"ok": true}'), FakeDB()
    res = Router(db, run_id=None, reg=REG, chat_fn=fn, lock_factory=None).complete(
        "quant", "s", [], {}, ok_validate
    )
    assert res.ok and res.model.id == "local-a" and res.attempts == 1
    (u,) = db.rows
    assert (u.role, u.model_id, u.outcome, u.tokens_in, u.tokens_out, u.latency_ms) == (
        "quant",
        "local-a",
        "ok",
        100,
        50,
        1234,
    )
    assert u.est_cost_usd == 0


def test_one_repair_then_fallback_then_failure(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "llm_fallback_models", ["local-b"])
    fn, db = scripted('{"ok": false}', '{"ok": true}'), FakeDB()
    res = Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete(
        "quant", "s", [{"role": "user", "content": "q"}], {}, ok_validate
    )
    assert res.ok and res.attempts == 2 and [r.outcome for r in db.rows] == ["invalid_output", "ok"]
    repair = fn.calls[1]["messages"]
    assert repair[-2]["role"] == "assistant" and "ok must be true" in repair[-1]["content"]

    # invalid twice on the first model, then the fallback model answers
    fn, db = scripted('{"ok": false}', '{"ok": false}', '{"ok": true}'), FakeDB()
    res = Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete("quant", "s", [], {}, ok_validate)
    assert (
        res.ok
        and res.model.id == "local-b"
        and [c["spec"] for c in fn.calls] == ["local-a", "local-a", "local-b"]
    )

    # model down, fallback down: failure with both reasons, every attempt recorded
    fn, db = (
        scripted(LLMError("unavailable", "conn refused"), LLMError("model_not_found", "pull it")),
        FakeDB(),
    )
    res = Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete("quant", "s", [], {}, ok_validate)
    assert not res.ok and [r.outcome for r in db.rows] == ["unavailable", "model_not_found"]
    assert "conn refused" in res.errors[0] and "pull it" in res.errors[1]


def test_cloud_cost_estimated(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "cloud_llm_enabled", True)
    monkeypatch.setattr(cfg, "analyst_model", "cloud")
    fn, db = scripted('{"ok": true}'), FakeDB()
    Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete("quant", "s", [], {}, ok_validate)
    assert float(db.rows[0].est_cost_usd) == pytest.approx((100 * 4 + 50 * 20) / 1e6)


def test_busy_local_lock_is_an_error_not_a_wait_forever(cfg):
    class Lock:
        def acquire(self):
            return False

    fn, db = scripted(), FakeDB()
    res = Router(db, reg=REG, chat_fn=fn, lock_factory=lambda t: Lock()).complete(
        "quant", "s", [], {}, ok_validate
    )
    assert not res.ok and fn.calls == [] and db.rows[0].outcome == "unavailable"


# ---------- adapters ----------


def test_ollama_adapter_sends_schema_and_maps_errors():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "model": "mistral-nemo:latest",
                "message": {"content": '{"a":1}'},
                "done_reason": "stop",
                "prompt_eval_count": 900,
                "eval_count": 120,
            },
        )

    r = providers.ollama_chat(
        LOCAL,
        "sys",
        [{"role": "user", "content": "u"}],
        {"type": "object"},
        512,
        transport=httpx.MockTransport(handler),
    )
    assert (r.text, r.tokens_in, r.tokens_out) == ('{"a":1}', 900, 120)
    body = seen[0]
    assert body["format"] == {"type": "object"} and body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert (
        body["options"]["num_ctx"] == get_settings().ollama_num_ctx and body["options"]["num_predict"] == 512
    )

    def nf(req):
        return httpx.Response(404, json={"error": "model 'x' not found"})

    with pytest.raises(LLMError) as e:
        providers.ollama_chat(LOCAL, "s", [], {}, 10, transport=httpx.MockTransport(nf))
    assert e.value.kind == "model_not_found" and "ollama pull" in e.value.message

    def length(req):
        return httpx.Response(200, json={"message": {"content": "{"}, "done_reason": "length"})

    with pytest.raises(LLMError, match="truncated"):
        providers.ollama_chat(LOCAL, "s", [], {}, 10, transport=httpx.MockTransport(length))

    def down(req):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError, match="unavailable"):
        providers.ollama_chat(LOCAL, "s", [], {}, 10, transport=httpx.MockTransport(down))


def test_openai_compatible_adapter(monkeypatch):
    spec = ModelSpec(
        "o",
        "openai_compatible",
        "m",
        local=False,
        approved=True,
        base_url="https://llm.example/v1",
        api_key_env="OAI_TEST_KEY",
    )
    with pytest.raises(LLMError, match="auth"):
        providers.openai_compatible_chat(spec, "s", [], {}, 10)
    monkeypatch.setenv("OAI_TEST_KEY", "secret-value")
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "model": "m-1",
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    r = providers.openai_compatible_chat(
        spec, "s", [], {"type": "object"}, 10, transport=httpx.MockTransport(handler)
    )
    assert (r.served_model, r.tokens_in, r.tokens_out) == ("m-1", 7, 3)
    assert (
        seen[0].url.path == "/v1/chat/completions"
        and seen[0].headers["Authorization"] == "Bearer secret-value"
    )
    assert json.loads(seen[0].content)["response_format"]["json_schema"]["schema"] == {"type": "object"}


# ---------- report validation ----------


def _cat():
    c = Catalogue("XAUUSD", "snap", 4000.0)
    for fid, grp in (
        ("tech:H4:rsi14", "technical"),
        ("tech:H4:ema50", "technical"),
        ("price:last", "price"),
        ("news:abcd1234", "news"),
        ("risk:rr_long", "risk"),
    ):
        c.add(
            Fact(
                fid, grp, f"statement {fid}", "src", "2026-12-03T10:00:00+00:00", untrusted_text=grp == "news"
            )
        )
    return c


def _rep(**kw):
    base = {
        "bias": "bullish",
        "confidence": 60,
        "timeframe": "H4",
        "horizon": "1-3 days",
        "summary": "s",
        "supporting_evidence": [{"evidence_id": "tech:H4:rsi14", "why": "w"}],
        "opposing_evidence": [{"evidence_id": "tech:H4:ema50", "why": "w"}],
        "key_levels": [{"price": 3950, "kind": "support", "note": ""}],
        "expected_conditions": "e",
        "invalidation": "i",
        "hypotheses": [],
    }
    return json.dumps(base | kw)


def test_schema_restricts_ids_to_catalogue():
    s = analyst.schema(["a", "b"])
    assert s["properties"]["supporting_evidence"]["items"]["properties"]["evidence_id"]["enum"] == ["a", "b"]
    assert analyst.schema(["a"], risk=True)["properties"]["bias"]["enum"] == ["neutral"]


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"supporting_evidence": [{"evidence_id": "tech:H4:made_up", "why": "w"}]}, "unknown evidence ids"),
        ({"confidence": 140}, "outside 0-100"),
        ({"supporting_evidence": []}, "needs at least one supporting"),
        ({"key_levels": [{"price": 6000, "kind": "target", "note": ""}]}, "more than 20%"),
        ({"bias": "up"}, "does not match the schema"),
        ({"summary": " "}, "summary is empty"),
    ],
)
def test_validator_rejections(kw, msg):
    c = _cat()
    with pytest.raises(InvalidOutput, match=msg):
        analyst.validator(set(c.facts), c.price)(_rep(**kw))


def test_risk_officer_must_be_neutral():
    c = _cat()
    with pytest.raises(InvalidOutput, match="must be neutral"):
        analyst.validator(set(c.facts), c.price, risk=True)(_rep(assessment="caution"))


def test_report_statements_come_from_catalogue_not_model():
    c = _cat()
    rep = analyst.validator(set(c.facts), c.price)(_rep())
    out = analyst.to_report(SPECIALISTS[0], router.RouteResult(True, rep, LOCAL, "mistral-nemo:latest", 1), c)
    assert out["supporting_evidence"][0]["statement"] == "statement tech:H4:rsi14"
    assert out["evidence_ids"] == ["tech:H4:ema50", "tech:H4:rsi14"] and out["data_sources"] == ["src"]


def test_failed_route_becomes_withdrawn_report():
    out = analyst.to_report(
        SPECIALISTS[0], router.RouteResult(False, errors=["local-a: unavailable: x"]), _cat()
    )
    assert out["status"] == "withdrawn" and out["bias"] == "withdrawn" and "unavailable" in out["summary"]


def test_headlines_are_wrapped_as_untrusted():
    c = _cat()
    block = analyst.evidence_block(c.group("news"), [])
    assert "<untrusted>statement news:abcd1234</untrusted>" in block


def test_nine_roles_with_distinct_evidence():
    assert len(ALL_ROLES) == 9 and len({r.key for r in ALL_ROLES}) == 9
    assert "liquidity" in {r.key: r.groups for r in SPECIALISTS}["liquidity"]


# ---------- strategist ----------


def _r(role, bias, status="ok"):
    return {"role": role, "bias": bias, "status": status}


def test_tally_and_split_rules():
    reps = [
        _r("technical", "bullish"),
        _r("intermarket", "bearish"),
        _r("quant", "neutral"),
        _r("news", "withdrawn", "withdrawn"),
        _r("risk", "neutral"),
    ]
    t = strategist.tally(reps)
    assert t["counts"] == {"bullish": 1, "bearish": 1, "neutral": 1, "withdrawn": 1} and t["split"]
    v = strategist.validator({"tech:H4:rsi14"}, t)
    base = {
        "summary": "s",
        "bias": "neutral",
        "confidence": 40,
        "consensus_strength": "split",
        "disagreements": [],
        "challenges": [],
        "further_investigation": [],
    }
    with pytest.raises(InvalidOutput, match="no disagreement is listed"):
        v(json.dumps(base))
    d = [{"roles": ["technical", "intermarket"], "topic": "dollar", "evidence_ids": ["tech:H4:rsi14"]}]
    with pytest.raises(InvalidOutput, match="cannot be 'strong'"):
        v(json.dumps(base | {"disagreements": d, "consensus_strength": "strong"}))
    assert v(json.dumps(base | {"disagreements": d})).consensus_strength == "split"


def test_output_is_bounded_for_slow_machines():
    s = analyst.schema(["a"])["properties"]
    assert s["supporting_evidence"]["maxItems"] == 4 and s["key_levels"]["maxItems"] == 3
    assert strategist.schema(["a"])["properties"]["disagreements"]["maxItems"] == 4
    assert get_settings().llm_max_output_tokens <= 1500


def test_failed_call_records_elapsed_time(cfg):
    fn, db = scripted(LLMError("timeout", "timed out")), FakeDB()
    Router(db, reg=REG, chat_fn=fn, lock_factory=None).complete("quant", "s", [], {}, ok_validate)
    assert db.rows[0].outcome == "timeout" and db.rows[0].latency_ms is not None


def test_openai_entry_request_shape(monkeypatch):
    """The bundled OpenAI entry: key from settings, max_completion_tokens, strict schema, no temperature."""
    spec = registry.parse(registry.BUNDLED.read_text())["openai"]
    monkeypatch.setattr(get_settings(), "openai_api_key", SecretStr("zz-openai-zz"))
    assert spec.api_key() == "zz-openai-zz" and "zz-openai-zz" not in json.dumps(spec.public())
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        assert req.headers["Authorization"] == "Bearer zz-openai-zz"
        assert req.url.host == "api.openai.com"
        return httpx.Response(
            200,
            json={
                "model": "gpt-x",
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    providers.openai_compatible_chat(
        spec, "s", [], {"type": "object"}, 1200, transport=httpx.MockTransport(handler)
    )
    body = seen[0]
    assert body["max_completion_tokens"] == 6000 and "max_tokens" not in body
    assert "temperature" not in body and body["reasoning_effort"] == "low"
    assert body["response_format"]["json_schema"]["strict"] is True


def test_openai_is_cloud_gated(monkeypatch):
    reg = registry.parse(registry.BUNDLED.read_text())
    monkeypatch.setattr(get_settings(), "cloud_llm_enabled", False)
    assert "CLOUD_LLM_ENABLED=false" in usable(reg["openai"], "openai")
    monkeypatch.setattr(get_settings(), "cloud_llm_enabled", True)
    assert usable(reg["openai"], "openai") is None
