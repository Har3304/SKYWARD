"""Assisted mode with a SCRIPTED stand-in for the model (actor = replayed_model) and provider failure paths
through httpx.MockTransport. None of this proves a live model integration."""
import json
import os
from pathlib import Path

import httpx
import pytest

from skyward import llm
from skyward.config import Settings

Q = "What would make the candidate pass the target?"


def policy(messages):
    """Stand-in policy: chooses the next tool from the evidence returned so far (so runs can diverge)."""
    results = [json.loads(m["content"].split(": ", 1)[1]) for m in messages if m["content"].startswith("TOOL RESULT")]
    if not results:
        return json.dumps({"tool": "telemetry_completeness", "args": {}})
    if results[0].get("complete") is False:
        return json.dumps({"final": "Telemetry is incomplete, so no conclusion can be given."})
    if len(results) == 1:
        return json.dumps({"tool": "budget_summary", "args": {}})
    b = results[1]["budget"]
    if b["decision"] == "reject" and len(results) == 2:
        return json.dumps({"tool": "find_pass_threshold", "args": {}})
    if b["decision"] == "reject" and len(results) == 3:
        t = results[2]["threshold"]
        return json.dumps({"tool": "replay_candidate", "args": {"failures": t["max_passing_failures"]}})
    if b["decision"] == "reject":
        t = results[2]["threshold"]
        return json.dumps({"final": f"It would pass with at most {t['max_passing_failures']} failures; it has "
                                    f"{t['current_failures']}, so {t['failures_to_remove']} fewer are needed."})
    if len(results) == 2:
        return json.dumps({"tool": "cost_items", "args": {}})
    return json.dumps({"final": f"It already passes: {b['candidate']['failures']} failures against {b['allowed']} allowed."})


def assisted(ws, responder):
    llm.set_provider(llm.ReplayProvider(responder))
    assert ws.put("/workspace/mode", {"mode": "assisted"}).json()["available"] is True


def test_sky03_adaptive_tool_selection_changes_with_evidence(fresh):
    assisted(fresh, policy)
    sc = fresh.direct()
    run1 = fresh.run(sc["id"])
    a1 = fresh.post(f"/runs/{run1['id']}/ask", {"question": Q}).json()
    new = {**sc["inputs"], "candidate": {"cost": 80, "failures": 10, "config": {}}}
    fresh.put(f"/scenarios/{sc['id']}", {"inputs": new})
    run2 = fresh.run(sc["id"])
    a2 = fresh.post(f"/runs/{run2['id']}/ask", {"question": Q}).json()
    sc3 = fresh.direct(complete=False)
    a3 = fresh.post(f"/runs/{fresh.run(sc3['id'])['id']}/ask", {"question": Q}).json()
    t1, t2, t3 = ([s["tool"] for s in a["steps"]] for a in (a1, a2, a3))
    assert t1 == ["telemetry_completeness", "budget_summary", "find_pass_threshold", "replay_candidate"]
    assert t2 == ["telemetry_completeness", "budget_summary", "cost_items"]
    assert t3 == ["telemetry_completeness"]
    assert a1["actor"] == a2["actor"] == "replayed_model" and a1["stop"] == "final"
    assert a1["challenges"] == [] and "at most 10" in a1["text"] and a2["challenges"] == [] and "already passes" in a2["text"]
    assert a3["suppressed"] is True and a3["model_text_withheld"] is True and "does not offer" in a3["text"]
    assert a1["usage"]["cost_usd"] is None and a1["usage"]["cost_note"] == "unknown"
    tr = fresh.get(f"/runs/{run1['id']}/trace").json()["entries"]
    ask_tr = [e for e in tr if e["ask_id"] == a1["id"]]
    assert [e["actor"] for e in ask_tr][-1] == "verifier" and {e["actor"] for e in ask_tr} == {"replayed_model", "verifier"}
    assert fresh.get(f"/proposals/{run1['result']['proposal_id']}").json()["approvals"] == []  # model output is never a human decision
    if os.environ.get("SKYWARD_WRITE_EVIDENCE"):
        out = Path(__file__).resolve().parents[2] / "docs" / "verification" / "assisted_contrast_runs.json"
        out.write_text(json.dumps({"label": "SCRIPTED STAND-IN (replayed_model). Not a live model. Proves the loop, tool gating "
                                            "and verifier only.", "question": Q,
                                   "runs": [{"case": c, "tools": a["steps"], "stop": a.get("stop"), "text": a["text"],
                                             "challenges": a["challenges"], "suppressed": a["suppressed"], "usage": a["usage"]}
                                            for c, a in (("original: 15 failures", a1), ("changed input: 10 failures", a2),
                                                         ("incomplete telemetry", a3))]}, indent=2))


def test_sky03_verifier_challenges_unsupported_conclusions(fresh):
    assisted(fresh, lambda m: json.dumps({"final": "The candidate passes the target with 7 failures. Apply the change now."}))
    run = fresh.run(fresh.direct()["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": Q}).json()
    kinds = {c["type"] for c in a["challenges"]}
    assert kinds == {"unsupported_number", "contradicts_engine", "no_budget_evidence", "action_not_permitted"}
    assert "at most 10" in a["verified_text"] and a["preview"]["value"] == 10


def test_model_cannot_call_tools_outside_its_role_or_invent_args(fresh):
    seq = iter([json.dumps({"tool": "propose_configs", "args": {}}), json.dumps({"tool": "drop_database", "args": {}}),
                json.dumps({"tool": "replay_candidate", "args": {"failures": 3, "apply": True}}), "not json at all",
                json.dumps({"tool": "budget_summary", "args": {}}), json.dumps({"final": "Rejected: 15 failures against 10 allowed."})])
    assisted(fresh, lambda m: next(seq))
    run = fresh.run(fresh.direct()["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": "Why was the candidate rejected?"}).json()
    assert [s.get("ok") for s in a["steps"]] == [False, False, False, None, True]
    assert "may not call" in a["steps"][0]["error"] and "unknown argument" in a["steps"][2]["error"]
    assert a["steps"][3]["error"] == "unparseable model reply" and a["challenges"] == []


def test_step_ceiling_stops_a_looping_model(fresh):
    assisted(fresh, lambda m: json.dumps({"tool": "budget_summary", "args": {}}))
    run = fresh.run(fresh.direct()["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": Q}).json()
    assert a["stop"] == "max_steps" and len(a["steps"]) == 6 and a["challenges"][0]["type"] == "no_final_answer"
    assert "at most 10" in a["verified_text"]


def cfg(**kw):
    base = dict(llm_provider="huggingface", llm_model="test/model", llm_api_key="hf_" + "x" * 30, llm_max_retries=2,
                llm_cooldown_s=30, llm_timeout_s=1)
    return Settings(**{**base, **kw})


def make(handler, **kw):
    llm.OpenAICompatible._cooldown_until.clear()
    calls = []

    def h(req):
        calls.append(req)
        return handler(req)
    return llm.OpenAICompatible(cfg(**kw), transport=httpx.MockTransport(h), sleep=lambda s: None), calls


OK = {"choices": [{"message": {"content": "{\"final\": \"ok\"}"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}, "model": "test/model"}


def test_provider_success_usage_and_unknown_price():
    p, calls = make(lambda r: httpx.Response(200, json=OK))
    c = p.complete([{"role": "user", "content": "hi"}])
    assert (c.tokens_in, c.tokens_out, c.cost_usd, c.actor) == (1000, 500, None, "live_model")  # no price configured -> unknown, not 0
    assert calls[0].headers["authorization"].startswith("Bearer hf_") and str(calls[0].url) == "https://router.huggingface.co/v1/chat/completions"
    p2, _ = make(lambda r: httpx.Response(200, json=OK), llm_price_in="0.5", llm_price_out="1.5")
    assert p2.complete([])
    assert p2.complete([]).cost_usd == "0.00125"


def test_provider_timeout_retries_are_bounded_then_cooldown():
    def boom(r):
        raise httpx.ReadTimeout("slow")
    p, calls = make(boom)
    with pytest.raises(llm.ProviderError) as e:
        p.complete([])
    assert e.value.kind == "timeout" and len(calls) == 3
    assert p.available() == (False, "provider cooling down after repeated failures")
    with pytest.raises(llm.ProviderError) as e2:
        p.complete([])
    assert e2.value.kind == "cooldown" and len(calls) == 3


@pytest.mark.parametrize("resp,kind,n", [(httpx.Response(500), "http_error", 3), (httpx.Response(429), "http_error", 3),
                                         (httpx.Response(401, text="bad key hf_secret"), "http_error", 1),
                                         (httpx.Response(200, json={"oops": 1}), "bad_response", 1),
                                         (httpx.Response(200, text="<html>"), "bad_response", 1)])
def test_provider_error_classes(resp, kind, n):
    p, calls = make(lambda r: resp)
    with pytest.raises(llm.ProviderError) as e:
        p.complete([])
    assert e.value.kind == kind and len(calls) == n and "hf_" not in str(e.value)


def test_provider_not_configured_and_ollama_needs_no_key():
    assert llm.OpenAICompatible(cfg(llm_api_key="")).available()[0] is False
    assert llm.OpenAICompatible(cfg(llm_provider="ollama", llm_api_key="")).available()[0] is True
    assert llm.OpenAICompatible(cfg(llm_provider="groq")).base == "https://api.groq.com/openai/v1"
    assert llm.Provider().available()[0] is False
    assert "hf_" not in repr(cfg())


def test_ask_falls_back_to_offline_when_provider_fails(fresh):
    def boom(r):
        raise httpx.ConnectError("down")
    p, calls = make(boom)
    llm.set_provider(p)
    fresh.put("/workspace/mode", {"mode": "assisted"})
    run = fresh.run(fresh.direct()["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": Q}).json()
    assert a["actor"] == "fixed_workflow" and a["fallback"]["reason"] == "http_error" and "at most 10" in a["text"] and len(calls) == 3
    a2 = fresh.post(f"/runs/{run['id']}/ask", {"question": Q}).json()  # cooling down: no further outbound attempt
    assert a2["fallback"]["reason"] == "not_configured" and len(calls) == 3


def test_token_ceiling_stops_the_loop_and_secrets_never_reach_the_model(fresh, monkeypatch):
    from skyward import ask
    seen = []

    def handler(r):
        seen.append(r.content.decode())
        return httpx.Response(200, json={**OK, "choices": [{"message": {"content": "{\"tool\": \"budget_summary\", \"args\": {}}"}}]})
    p, calls = make(handler)
    llm.set_provider(p)
    monkeypatch.setattr(ask.settings, "llm_max_tokens_per_run", 2500)
    fresh.put("/workspace/mode", {"mode": "assisted"})
    sc = fresh.direct(cand={"api_key": "sk-abcdefghijklmnopqrstuvwxyz", "note": "token=supersecretvalue"})
    run = fresh.run(sc["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": Q + " password=hunter2hunter2"}).json()
    assert a["stop"] == "budget" and len(calls) == 2 and a["usage"]["tokens_in"] == 2000
    blob = "".join(seen)
    assert "hunter2hunter2" not in blob and "sk-abcdefghijklmnopqrstuvwxyz" not in blob and "supersecretvalue" not in blob
