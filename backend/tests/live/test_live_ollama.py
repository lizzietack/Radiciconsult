"""The Phase 3 and 4 exit test: every analyst role returns a valid report from a REAL model (local or
cloud, as assigned), then the team debates and the consensus is computed reproducibly, on the real
stored XAUUSD data. Opt-in (it takes several minutes and needs Ollama with the model installed):

    docker compose exec -e LIVE_OLLAMA_TESTS=1 backend pytest tests/live/test_live_ollama.py -v -s

It does not call Claude (the judge is skipped). With local models it costs nothing; with a cloud model
(for example ANALYST_MODEL=openai) it is billed to that key, typically a few cents. The run it creates is
a real run and appears on the AI Analyst Team, Debate Room and Consensus Centre pages.
"""

import os

import httpx
import pytest

from app.agents import team
from app.agents.roles import ALL_ROLES
from app.core.config import get_settings
from app.db.session import session_scope
from app.llm import registry, router
from app.models import AnalysisRunRow

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("LIVE_OLLAMA_TESTS") != "1", reason="set LIVE_OLLAMA_TESTS=1"),
]


@pytest.fixture(scope="module")
def run():
    s = get_settings()
    try:
        tags = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=10).json()
    except httpx.HTTPError as e:
        pytest.fail(f"Ollama is not reachable at {s.ollama_base_url}: {e}")
    installed = {m["name"] for m in tags.get("models", [])}
    reg = registry.load()
    for r in ALL_ROLES:
        mid = router.assigned_model(r.key)
        why = router.usable(reg.get(mid), mid)
        assert why is None, f"{r.key}: {why}"
        if reg[mid].local:
            assert reg[mid].model in installed, (
                f"{reg[mid].model} is not installed: ollama pull {reg[mid].model}"
            )
    with session_scope() as db:
        out = team.run(db, "XAUUSD", trigger="manual", with_judge=False)
        if out["status"] == "aborted":
            pytest.skip(f"snapshot rejected, so no analyst ran: {out['detail']}")
        view = team.serialize_run(db, db.get(AnalysisRunRow, out["run_id"]))
    print(f"\nrun {out['run_id']}: {out['status']} in {out['minutes']} min; tally {out['tally']}")
    return view


@pytest.mark.parametrize("role", [r.key for r in ALL_ROLES])
def test_role_returns_valid_report_from_real_model(run, role):
    rep = next(r for r in run["reports"] if r["role"] == role)
    print(
        f"\n{role}: {rep['status']} {rep['bias']} {rep['confidence']} via {rep['served_model']} "
        f"in {rep['attempts']} attempt(s): {rep['summary'][:300]}"
    )
    assert rep["status"] == "ok", rep["error"]
    assert rep["served_model"], "no model recorded"
    if role != "strategist":
        assert rep["supporting_evidence"] or rep["bias"] == "neutral"
        assert set(rep["evidence_ids"]) <= {f["id"] for f in team_evidence(run)}


def team_evidence(run):
    with session_scope() as db:
        return db.get(AnalysisRunRow, run["id"]).evidence["facts"]


def test_usage_recorded(run):
    u = run["usage"]
    print(f"\nusage: {u}")
    assert u["calls"] >= 9 and u["tokens_out"] > 0


def test_debate_and_consensus(run):
    """Phase 4 on real models: the debate (when the team disagrees), reassessment, and a reproducible
    decision. Claude is not called here, so the decision comes from the weighted vote."""
    d, c = run["debate"], run["consensus"]
    print(
        f"\ndebate: held={d.get('held')} ({d.get('reason')}); rounds {d.get('rounds')}; stopped: {d.get('stopped_because')}"
    )
    for m in run["debate_messages"]:
        print(
            f"  [r{m['round']}] {m['speaker_role']} -> {m['target_role']} ({m['stance']}): {m['claim'][:200]} {m['evidence_ids']}"
        )
    for r in run["revised"]:
        print(
            f"  reassessed {r['role']}: {r['extra'].get('decision')} -> {r['bias']}: {r['extra'].get('change_reason', '')[:200]}"
        )
    print(
        f"consensus: {c['decision']} (vote {c['vote_decision']}, score {c['weighted_score']}, disagreement {c['disagreement']})"
    )
    print(f"  reasons: {c['no_trade_reasons'] + c['veto_reasons']}")
    if d.get("held"):
        assert run["debate_messages"], [t for t in d["turns"] if not t["ok"]]
        assert all(m["evidence_ids"] for m in run["debate_messages"])
    assert c and len(c["votes"]) == 7
    with session_scope() as db:
        from app.models import ConsensusReportRow

        row = db.get(ConsensusReportRow, c["id"])
        check = team.verify_consensus(db, row)
    assert check["reproducible"], check["differences"]
