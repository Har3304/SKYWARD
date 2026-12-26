"""API-level acceptance, permission, recovery and ingestion tests (offline, synthetic fixtures)."""
import json
from decimal import Decimal

from conftest import CASE, WS

from skyward import db as dbm
from skyward import runs
from skyward.models import Run, RunStep

E = CASE["expected"]


def _assert_expected(b):
    assert b["allowed"] == E["allowed"]
    assert Decimal(b["savings_pct"]) == Decimal(str(E["savings_pct"]))
    assert Decimal(b["baseline"]["success_pct"]) == Decimal(str(E["baseline_pct"]))
    assert Decimal(b["candidate"]["success_pct"]) == Decimal(str(E["candidate_pct"]))
    assert b["decision"] == E["decision"]


# ---- SKYWARD-01 --------------------------------------------------------------------------------
def test_sky01_direct_inputs_through_api_and_export(fresh):
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    assert run["status"] == "completed"
    _assert_expected(run["result"]["budget"])
    assert [s["name"] for s in run["steps"]] == ["intake", "monitor", "investigate", "propose", "replay", "review"]
    doc = json.loads(fresh.get(f"/runs/{run['id']}/export?format=json").text)
    assert doc["engine_decision"] == "reject" and doc["allowed_failures"] == 10 and doc["savings_pct"] == "20"
    assert doc["table"] == [["Cost (USD)", "$100.00", "$80.00", "Save $20.00"], ["Failures", "5", "15", "Over by 5"],
                            ["Success", "99.95%", "99.85%", "Below target"],
                            ["Budget left", "5 failures", "-5 failures", "Reject"]]
    md = fresh.get(f"/runs/{run['id']}/export?format=md")
    assert "Reject the cheaper option" in md.text and "attachment" in md.headers["content-disposition"]
    assert fresh.get(f"/runs/{run['id']}/export?format=csv").status_code == 200
    assert "<h2>Reject the cheaper option</h2>" in fresh.get(f"/runs/{run['id']}/export?format=html").text


def test_sky01_demo_uses_same_engine_from_imported_telemetry(demo):
    """Demo totals are NOT stored anywhere: they come out of ingestion + replay + dated prices + FX."""
    runs_ = demo.get("/runs").json()
    assert len(runs_) == 1 and runs_[0]["status"] == "completed"
    r = demo.get(f"/runs/{runs_[0]['id']}").json()["result"]
    assert r["source"] == "telemetry" and r["modeled"] is True
    b = r["budget"]
    assert b["requests"] == CASE["inputs"]["requests"]
    assert (Decimal(b["baseline"]["cost"]), b["baseline"]["failures"]) == (Decimal(CASE["inputs"]["baseline"][0]), CASE["inputs"]["baseline"][1])
    assert (Decimal(b["candidate"]["cost"]), b["candidate"]["failures"]) == (Decimal(CASE["inputs"]["candidate"][0]), CASE["inputs"]["candidate"][1])
    _assert_expected(b)
    assert len(r["rollback"]) == 4 and r["rollback"][0]["threshold"] == 10
    lb = next(i for i in r["cost"]["baseline"]["items"] if i["sku"] == "lb_hour")
    assert lb["unit_price_usd"] == "2"  # 1.60 EUR x 1.25 USD/EUR, normalised at ingestion


# ---- SKYWARD-02 --------------------------------------------------------------------------------
def test_sky02_boundary_replays_are_part_of_every_direct_run(fresh):
    run = fresh.run(fresh.direct()["id"])
    assert run["result"]["boundary"] == [{"failures": 10, "decision": "accept", "meets_target": True},
                                         {"failures": 11, "decision": "reject", "meets_target": False}]


def test_sky02_pass_at_10_fail_at_11_via_api(fresh):
    assert fresh.run(fresh.direct(cf=10)["id"])["result"]["budget"]["decision"] == "accept"
    assert fresh.run(fresh.direct(cf=11)["id"])["result"]["budget"]["decision"] == "reject"


def test_sky02_incomplete_telemetry_suppresses_advice_everywhere(fresh):
    run = fresh.run(fresh.direct(complete=False)["id"])
    res = run["result"]
    assert res["budget"]["decision"] == "inconclusive" and res["suppressed"] is True
    assert res["rollback"] == [] and res["suggestion"] is None
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": "What would make the candidate pass the target?"}).json()
    assert a["suppressed"] is True and a["preview"] is None and "does not offer" in a["text"]
    p = fresh.get(f"/proposals/{res['proposal_id']}").json()
    r = fresh.post(f"/proposals/{p['id']}/approvals", {"action": "approve_change", "input_hash": p["input_hash"]})
    assert r.status_code == 409
    assert "No conclusion" in fresh.get(f"/runs/{run['id']}/export?format=md").text


def test_sky02_missing_bucket_in_real_telemetry_suppresses(demo):
    imp = next(i for i in demo.get("/imports").json() if i["kind"] == "telemetry")
    rows = demo.get(f"/imports/{imp['id']}").json()["rows"]
    victim = next(r for r in rows if r["raw"]["service"] == "checkout-api" and r["raw"]["timestamp"].startswith("2026-12-01T11") and r["status"] == "accepted")
    assert demo.post(f"/imports/{imp['id']}/revert").status_code == 200
    r = demo.c.patch(f"/api/imports/{imp['id']}/rows/{victim['id']}", json={"corrected": {"requests": "not-a-number"}}, headers=demo.h)
    assert r.status_code == 200
    eff = demo.post(f"/imports/{imp['id']}/commit").json()["effects"]
    sc = demo.get("/scenarios").json()[0]
    assert sc["id"] in eff["scenarios_changed"]
    res = demo.run(sc["id"])["result"]
    assert res["budget"]["decision"] == "inconclusive" and len(res["completeness"]["missing_buckets"]) >= 1


def test_sky02_secrets_redacted_and_presenter_view_hides_identifiers(demo):
    run_id = demo.get("/runs").json()[0]["id"]
    full = json.dumps(demo.get(f"/runs/{run_id}").json())
    assert "demo-not-a-real-secret" not in full and "[redacted-secret]" in full and "123456789012" in full
    for who in (demo.member("presenter"), demo.member("viewer")):
        txt = json.dumps(who.get(f"/runs/{run_id}").json()) + who.get(f"/runs/{run_id}/export?format=md").text \
            + json.dumps(who.get(f"/runs/{run_id}/trace").json())
        assert "123456789012" not in txt and "checkout.internal.example" not in txt and "[hidden]" in txt
    owner_p = json.dumps(demo.get(f"/runs/{run_id}?presenter=true").json())
    assert "123456789012" not in owner_p
    imp = next(i for i in demo.get("/imports").json() if i["kind"] == "resource_limits")
    assert "demo-not-a-real-secret" not in demo.get(f"/imports/{imp['id']}/original").text
    assert demo.member("analyst").get(f"/imports/{imp['id']}/original").status_code == 403
    assert demo.get(f"/imports/{imp['id']}/original?presenter=true").status_code == 403


def test_simulated_only_no_outbound_calls_in_offline_run(fresh, monkeypatch):
    import socket

    def boom(*a, **k):
        raise AssertionError("outbound network connection attempted in offline mode")
    monkeypatch.setattr(socket.socket, "connect", boom)      # the in-process test client uses no sockets
    monkeypatch.setattr(socket, "create_connection", boom)
    run = fresh.run(fresh.direct()["id"])
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": "What would make the candidate pass the target?"}).json()
    assert a["actor"] == "fixed_workflow" and "at most 10" in a["text"] and a["preview"]["value"] == 10
    assert {e["key"] for e in a["evidence"]} == {"allowed", "candidate_failures"}


# ---- SKYWARD-04 --------------------------------------------------------------------------------
def test_changed_input_regression_and_stale_approval(fresh):
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    pid = run["result"]["proposal_id"]
    p = fresh.get(f"/proposals/{pid}").json()
    reviewer = fresh.member("reviewer")
    assert fresh.member("analyst").post(f"/proposals/{pid}/approvals", {"action": "reject_change", "input_hash": p["input_hash"]}).status_code == 403
    a = reviewer.post(f"/proposals/{pid}/approvals", {"action": "reject_change", "input_hash": p["input_hash"], "note": "agree"})
    assert a.status_code == 201 and a.json()["state"] == "rejected" and a.json()["reviewer"] == "Reviewer"
    new = dict(sc["inputs"])
    new["candidate"] = {**new["candidate"], "failures": 9}
    up = fresh.put(f"/scenarios/{sc['id']}", {"inputs": new}).json()
    assert up["input_hash"] != sc["input_hash"] and up["version"] == 2
    assert up["effects"]["stale_approvals"][0]["state"] == "stale"
    p2 = fresh.get(f"/proposals/{pid}").json()
    assert p2["current"] is False and p2["approvals"][0]["state"] == "stale"
    assert reviewer.post(f"/proposals/{pid}/approvals", {"action": "approve_change", "input_hash": p["input_hash"]}).status_code == 409
    old = fresh.get(f"/runs/{run['id']}").json()
    assert old["current"] is False and old["result"]["budget"]["decision"] == "reject"  # history is not rewritten
    run2 = fresh.run(sc["id"])
    assert run2["result"]["budget"]["decision"] == "accept" and run2["current"] is True
    hist = fresh.get("/reviews").json()
    assert [h["state"] for h in hist] == ["awaiting review", "stale"]


def test_approval_expiry(fresh, monkeypatch):
    from skyward import api
    run = fresh.run(fresh.direct()["id"])
    p = fresh.get(f"/proposals/{run['result']['proposal_id']}").json()
    monkeypatch.setattr(api.settings, "approval_ttl_hours", -1)
    a = fresh.post(f"/proposals/{p['id']}/approvals", {"action": "reject_change", "input_hash": p["input_hash"]}).json()
    assert a["state"] == "expired"


def test_workspace_isolation_guessing_ids(fresh, demo, client):
    other = WS(client, client.post("/api/workspaces", json={"name": "Rival"}).json())
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    pid = run["result"]["proposal_id"]
    imp = demo.get("/imports").json()[0]["id"]
    for who in (other, demo):
        for url in (f"/runs/{run['id']}", f"/runs/{run['id']}/export", f"/runs/{run['id']}/trace", f"/runs/{run['id']}/evidence",
                    f"/runs/{run['id']}/events", f"/runs/{run['id']}/asks", f"/scenarios/{sc['id']}", f"/proposals/{pid}"):
            assert who.get(url).status_code == 404, url
        assert who.post(f"/runs/{run['id']}/ask", {"question": "why rejected?"}).status_code == 404
        assert who.post(f"/runs/{run['id']}/cancel").status_code == 404
        assert who.post("/runs", {"scenario_id": sc["id"]}).status_code == 404
        assert who.post(f"/proposals/{pid}/approvals", {"action": "approve_change", "input_hash": "0" * 64}).status_code == 404
        assert who.put(f"/scenarios/{sc['id']}", {"inputs": sc["inputs"]}).status_code == 404
    assert other.get(f"/imports/{imp}").status_code == 404 and other.post(f"/imports/{imp}/revert").status_code == 404
    assert other.get("/runs").json() == [] and other.get("/scenarios").json() == [] and other.get("/imports").json() == []
    assert other.get("/topology").json() == {"nodes": [], "edges": []}
    assert client.get(f"/api/runs/{run['id']}").status_code == 401
    assert client.get(f"/api/runs/{run['id']}", headers={"Authorization": "Bearer skw_guess"}).status_code == 401
    assert client.get(f"/api/runs/{run['id']}/does-not-exist", headers=other.h).status_code == 404


def test_role_matrix(fresh):
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    viewer, presenter, analyst, reviewer = (fresh.member(r) for r in ("viewer", "presenter", "analyst", "reviewer"))
    for ro in (viewer, presenter):
        assert ro.get(f"/runs/{run['id']}").status_code == 200
        assert ro.get(f"/runs/{run['id']}/export").status_code == 200
        assert ro.post("/runs", {"scenario_id": sc["id"]}).status_code == 403
        assert ro.post("/scenarios", {"name": "x", "inputs": sc["inputs"]}).status_code == 403
        assert ro.post(f"/runs/{run['id']}/ask", {"question": "why rejected?"}).status_code == 403
        assert ro.upload("dependencies", "source,target\na,b\n").status_code == 403
    for na in (viewer, presenter, analyst, reviewer):
        assert na.post("/members", {"name": "x", "role": "owner"}).status_code == 403
        assert na.put("/workspace/mode", {"mode": "bounded"}).status_code == 403
        assert na.post("/workspace/reset").status_code == 403
        assert na.get("/audit").status_code == 403
    assert reviewer.post("/runs", {"scenario_id": sc["id"]}).status_code == 403
    assert analyst.post("/runs", {"scenario_id": sc["id"]}).status_code == 202


def test_fresh_workspace_is_never_seeded_and_demo_reset(fresh, demo):
    for url in ("/runs", "/scenarios", "/imports", "/reviews"):
        assert fresh.get(url).json() == []
    sc = demo.get("/scenarios").json()[0]
    demo.put(f"/scenarios/{sc['id']}", {"inputs": {**sc["inputs"], "candidate_replicas": 2}})
    demo.run(sc["id"])
    assert len(demo.get("/runs").json()) == 2
    assert demo.post("/workspace/reset").json() == {"reset": True, "reseeded": True}
    runs_ = demo.get("/runs").json()
    assert len(runs_) == 1 and demo.get("/scenarios").json()[0]["inputs"]["candidate_replicas"] == 3
    _assert_expected(demo.get(f"/runs/{runs_[0]['id']}").json()["result"]["budget"])
    fresh.direct()
    assert fresh.post("/workspace/reset").json()["reseeded"] is False and fresh.get("/scenarios").json() == []


# ---- runs: idempotency, step-through, cancel, events, recovery ---------------------------------
def test_idempotency_key_returns_same_run(fresh):
    sc = fresh.direct()
    a = fresh.post("/runs", {"scenario_id": sc["id"]}, headers={"Idempotency-Key": "k-1"})
    b = fresh.post("/runs", {"scenario_id": sc["id"]}, headers={"Idempotency-Key": "k-1"})
    assert a.status_code == 202 and b.status_code == 200 and b.json()["idempotent_replay"] is True
    assert a.json()["id"] == b.json()["id"]
    fresh.wait(a.json()["id"])
    assert len(fresh.get("/runs").json()) == 1


def test_step_through_then_cancel(fresh):
    sc = fresh.direct()
    r = fresh.post("/runs", {"scenario_id": sc["id"], "step_through": True}).json()
    run = fresh.wait(r["id"])
    assert run["status"] == "paused" and run["steps"] == []
    for n in range(1, 3):
        assert fresh.post(f"/runs/{r['id']}/step").status_code == 200
        import time
        for _ in range(200):
            run = fresh.get(f"/runs/{r['id']}").json()
            if run["status"] == "paused" and len(run["steps"]) == n:
                break
            time.sleep(0.02)
        assert len(run["steps"]) == n and run["status"] == "paused"
    assert fresh.post(f"/runs/{r['id']}/cancel").status_code == 200
    assert fresh.wait(r["id"], until=("cancelled",))["status"] == "cancelled"
    assert fresh.post(f"/runs/{r['id']}/cancel").status_code == 409
    assert fresh.get(f"/runs/{r['id']}/export").status_code == 409


def _sse(resp):
    out = []
    for block in resp.text.split("\n\n"):
        d = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "data" in d:
            out.append((d.get("id"), d.get("event"), json.loads(d["data"])))
    return out


def test_event_stream_sequence_and_reconnect(fresh):
    run = fresh.run(fresh.direct()["id"])
    ev = _sse(fresh.get(f"/runs/{run['id']}/events"))
    seqs = [int(i) for i, _, _ in ev if i]
    assert seqs == list(range(1, len(seqs) + 1)) and len(seqs) == 14  # started + 6x(started, completed) + completed
    assert ev[0][1] == "run.started" and ev[-2][1] == "run.completed" and ev[-1][1] == "idle"
    again = _sse(fresh.get(f"/runs/{run['id']}/events", headers={"Last-Event-ID": "10"}))
    assert [int(i) for i, _, _ in again if i] == [11, 12, 13, 14]
    assert _sse(fresh.get(f"/runs/{run['id']}/events?after=14"))[0][1] == "idle"


def test_recovery_resumes_from_checkpoint_without_recomputing(fresh):
    sc = fresh.direct()
    r = fresh.post("/runs", {"scenario_id": sc["id"], "step_through": True}).json()
    fresh.wait(r["id"])
    fresh.post(f"/runs/{r['id']}/step")
    import time
    for _ in range(200):
        if len(fresh.get(f"/runs/{r['id']}").json()["steps"]) == 1:
            break
        time.sleep(0.02)
    with dbm.session_scope() as db:  # simulate a process that died mid-run
        run = db.get(Run, r["id"])
        run.status, run.step_through = "running", False
        first = db.query(RunStep).filter_by(run_id=r["id"]).one()
        first_id, first_finished = first.id, first.finished_at
    assert runs.recover_interrupted() >= 1
    assert fresh.get(f"/runs/{r['id']}").json()["status"] == "interrupted"
    assert fresh.post(f"/runs/{r['id']}/resume").status_code == 200
    done = fresh.wait(r["id"], until=("completed", "failed"))
    assert done["status"] == "completed" and len(done["steps"]) == 6
    _assert_expected(done["result"]["budget"])
    with dbm.session_scope() as db:
        s0 = db.query(RunStep).filter_by(run_id=r["id"], idx=0).one()
        assert (s0.id, s0.finished_at) == (first_id, first_finished)
    types = [e[1] for e in _sse(fresh.get(f"/runs/{r['id']}/events"))]
    assert "run.interrupted" in types and "run.resumed" in types


def test_failed_step_is_reported_not_hidden(demo):
    sc = demo.get("/scenarios").json()[0]
    imp = next(i for i in demo.get("/imports").json() if i["kind"] == "prices")
    r = demo.post("/runs", {"scenario_id": sc["id"], "step_through": True}).json()
    demo.wait(r["id"])
    demo.post(f"/imports/{imp['id']}/revert")          # dependency disappears while the run is paused
    demo.post(f"/runs/{r['id']}/resume")
    done = demo.wait(r["id"], until=("completed", "failed"))
    assert done["status"] == "failed" and "missing dependency" in done["error"]


# ---- ingestion ---------------------------------------------------------------------------------
def test_demo_ingestion_preview_states_and_provenance(demo):
    imp = next(i for i in demo.get("/imports").json() if i["kind"] == "telemetry")
    assert imp["summary"] == {"accepted": 30, "rejected": 2, "duplicate": 1, "corrected": 0} and imp["status"] == "committed"
    rows = demo.get(f"/imports/{imp['id']}").json()["rows"]
    reasons = sorted(r["reason"] for r in rows if r["status"] != "accepted")
    assert reasons == ["failures exceed requests", "same key as row 14 in this file", "timestamp has no timezone offset (add Z or +hh:mm)"]
    wf = demo.get("/waterfall").json()
    assert [lane["service"] for lane in wf["lanes"]] == ["checkout-api", "edge-gateway", "payments-db"]
    assert all(len(lane["buckets"]) == 10 and lane["buckets"][0]["fact_id"] for lane in wf["lanes"])
    topo = demo.get("/topology").json()
    assert {(e["source"], e["target"]) for e in topo["edges"]} == {("edge-gateway", "checkout-api"), ("checkout-api", "payments-db")}
    assert next(n for n in topo["nodes"] if n["id"] == "checkout-api")["failures"] == 5


def test_timezone_normalisation_and_reversible_reprocess(fresh):
    csv_ = ("service,timestamp,requests,failures\nsvc,2026-12-01T10:00:00+02:00,100,1\nsvc,2026-12-01T08:00:00Z,100,1\n"
            "svc,1796115600,50,0\n")
    imp = fresh.upload("telemetry", csv_).json()
    assert imp["summary"] == {"accepted": 2, "rejected": 0, "duplicate": 1, "corrected": 0}  # +02:00 and Z are the same instant
    assert imp["status"] == "previewed" and fresh.get("/waterfall").json()["lanes"] == []      # preview stores no facts
    assert fresh.post(f"/imports/{imp['id']}/commit").json()["records"] == 2
    assert fresh.post(f"/imports/{imp['id']}/commit").status_code == 422
    wf = fresh.get("/waterfall").json()["lanes"][0]["buckets"]
    assert [b["ts"] for b in wf] == ["2026-12-01T08:00:00Z", "2026-12-01T09:00:00Z"]
    assert fresh.post(f"/imports/{imp['id']}/revert").json()["records"] == 2 and fresh.get("/waterfall").json()["lanes"] == []
    out = fresh.post(f"/imports/{imp['id']}/reprocess").json()
    assert out["records"] == 2 and out["transform_version"] == 2
    assert csv_ == fresh.get(f"/imports/{imp['id']}/original").text  # original untouched by corrections/reprocessing


def test_missing_dependency_fx_and_prices(fresh):
    p = fresh.upload("prices", "sku,unit,price,currency,valid_from\nlb_hour,hour,1.6,EUR,2026-11-01T00:00:00Z\n").json()
    assert p["rows"][0]["status"] == "rejected" and "missing dependency: no committed FX rate for EUR" in p["rows"][0]["reason"]
    fresh.post(f"/imports/{fresh.upload('telemetry', 'service,timestamp,requests,failures\ns,2026-12-01T08:00:00Z,100,0\n').json()['id']}/commit")
    fresh.post(f"/imports/{fresh.upload('resource_limits', 'service,config,replicas,capacity_per_replica\ns,c,2,100\n').json()['id']}/commit")
    body = {"name": "t", "inputs": {"source": "telemetry", "service": "s", "target_pct": "99", "window_start": "2026-12-01T08:00:00Z",
                                   "window_end": "2026-12-01T09:00:00Z", "baseline_config": "c", "candidate_replicas": 1}}
    r = fresh.post("/scenarios", body)
    assert r.status_code == 422 and "missing price for sku 'replica_hour'" in r.json()["detail"]
    body["inputs"]["baseline_config"] = "nope"
    assert "no resource limits named 'nope'" in fresh.post("/scenarios", body).json()["detail"]


def test_adversarial_uploads_and_inputs(fresh, monkeypatch):
    from skyward import api
    assert fresh.upload("telemetry", b"\xff\xfe\x00bad").status_code == 422
    assert fresh.upload("nope", "a,b\n1,2\n").status_code == 422
    assert fresh.upload("telemetry", "service,requests\nx,1\n").json()["detail"].startswith("missing column")
    assert fresh.upload("telemetry", "[1,2,3]", "t.json").status_code == 422
    monkeypatch.setattr(api.settings, "max_upload_bytes", 200)
    assert "exceeds" in fresh.upload("telemetry", "service,timestamp,requests,failures\n" + "x" * 500).json()["detail"]
    monkeypatch.setattr(api.settings, "max_upload_bytes", 2_000_000)
    monkeypatch.setattr(api.settings, "max_rows", 3)
    assert "more than 3 rows" in fresh.upload("dependencies", "source,target\n" + "a,b\n" * 5).json()["detail"]
    sc = fresh.direct()
    for bad in ({"requests": -1}, {"requests": 1e30}, {"target_pct": "DROP TABLE"}, {"target_pct": 0}, {"extra": 1}):
        assert fresh.post("/scenarios", {"name": "x", "inputs": {**sc["inputs"], **bad}}).status_code == 422, bad
    evil = {**sc["inputs"], "candidate": {"cost": 80, "failures": 15, "config": {"note": "=HYPERLINK(\"http://x\")", "api_key": "sk-abcdefghijklmnopqrstuvwx"}}}
    s2 = fresh.post("/scenarios", {"name": "<script>alert(1)</script>", "inputs": evil}).json()
    run = fresh.run(s2["id"])
    assert "sk-abcdefghijklmnopqrstuvwx" not in json.dumps(run)
    csv_ = fresh.get(f"/runs/{run['id']}/export?format=csv").text
    assert "\"'=HYPERLINK" in csv_ and '"=HYPERLINK' not in csv_
    assert "<script>" not in fresh.get(f"/runs/{run['id']}/export?format=html").text
    assert fresh.post(f"/runs/{run['id']}/ask", {"question": "x" * 600}).status_code == 422


# ---- differentiator: brush, what-if, options ---------------------------------------------------
def test_brush_contribution_and_editable_assumption(demo):
    sc = demo.get("/scenarios").json()[0]
    b = demo.post(f"/scenarios/{sc['id']}/brush", {"lo": 4, "hi": 5}).json()
    assert b["baseline"]["failures"] == 3 and b["candidate"]["failures"] == 13
    assert b["candidate"]["budget_consumed_pct"] == 130.0 and b["baseline"]["budget_consumed_pct"] == 30.0
    assert (b["baseline"]["spend_usd"], b["candidate"]["spend_usd"]) == ("20", "16")
    assert demo.post(f"/scenarios/{sc['id']}/brush", {"lo": 5, "hi": 99}).status_code == 422
    spiked = {**sc["inputs"], "candidate_replicas": 4, "assumptions": {"spike_multiplier": "1.5", "spike_from": 4, "spike_to": 4}}
    ev = demo.post(f"/scenarios/{sc['id']}/evaluate", {"inputs": spiked}).json()
    assert ev["stored"] is False and ev["buckets"]["baseline_modeled"] is True
    assert ev["budget"]["requests"] == 10800 and ev["buckets"]["candidate"][4]["overflow"] == 280
    assert demo.get(f"/scenarios/{sc['id']}").json()["inputs"]["assumptions"]["spike_multiplier"] == "1"
    run = demo.get(f"/runs/{demo.get('/runs').json()[0]['id']}").json()["result"]
    assert run["options"]["min_passing"] == 4 and [o["decision"] for o in run["options"]["options"]] == ["reject"] * 4
    assert run["hypotheses"]["top"] == "H-capacity" and run["drift"]["findings"][0]["marker"] == "v2.4.1"
    assert run["stress"][0]["failures_at_1_2x_demand"] > run["stress"][0]["failures"]


def test_trace_has_roles_tools_durations_and_no_reasoning(demo):
    run_id = demo.get("/runs").json()[0]["id"]
    t = demo.get(f"/runs/{run_id}/trace").json()
    assert {e["role"] for e in t["entries"]} == {"monitor", "investigator", "cost_agent", "replay_worker", "reviewer"}
    for e in t["entries"]:
        assert e["actor"] == "fixed_workflow" and e["tool"] in t["role_tools"][e["role"]]
        assert e["duration_ms"] >= 0 and e["cost_usd"] == "0" and "reasoning" not in json.dumps(e).lower()
    ev = demo.get(f"/runs/{run_id}/evidence").json()
    assert {e["kind"] for e in ev} == {"observed", "calculated"}
    assert next(e for e in ev if e["key"] == "candidate_failures")["modeled"] is True


def test_role_tool_permissions_enforced(fresh):
    import pytest

    from skyward import tools as T
    for role, tool in (("cost_agent", "replay_candidate"), ("monitor", "find_pass_threshold"), ("reviewer", "propose_configs"),
                       ("investigator", "propose_configs"), ("nobody", "budget_summary"), ("reviewer", "os.system")):
        with dbm.session_scope() as db, pytest.raises(T.ToolDenied):
            T.call(T.Ctx(db, fresh.id, {"source": "direct"}, run_id=None, ask_id=None), role, tool, {})
    denied = [t for t in dbm.SessionLocal().query(T.Trace).filter_by(workspace_id=fresh.id) if t.result.get("denied")]
    assert len(denied) == 6 and all(t.actor == 'verifier' for t in denied)  # every denial is itself traced


# ---- modes, bounded automation, themes ---------------------------------------------------------
def test_modes_preserve_work_and_report_unavailable_honestly(fresh):
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    m = fresh.put("/workspace/mode", {"mode": "assisted"}).json()
    assert m["available"] is False and "unavailable" in m["detail"] and m["preserved"] == {"scenarios": 1, "runs": 1}
    a = fresh.post(f"/runs/{run['id']}/ask", {"question": "Why was the candidate rejected?"}).json()
    assert a["actor"] == "fixed_workflow" and a["fallback"]["reason"] == "not_configured"
    assert fresh.get("/me").json()["provider"]["live_verified"] is False
    assert fresh.get(f"/runs/{run['id']}").json()["status"] == "completed"


def test_bounded_automation_only_runs_allowlisted_steps(fresh):
    sc = fresh.direct()
    run = fresh.run(sc["id"])
    p = fresh.get(f"/proposals/{run['result']['proposal_id']}").json()
    fresh.post(f"/proposals/{p['id']}/approvals", {"action": "reject_change", "input_hash": p["input_hash"]})
    fresh.put("/workspace/mode", {"mode": "bounded"})
    new = {**sc["inputs"], "candidate": {"cost": 80, "failures": 12, "config": {}}}
    eff = fresh.put(f"/scenarios/{sc['id']}", {"inputs": new}).json()["effects"]
    assert eff["auto_runs"] == [] and fresh.get(f"/proposals/{p['id']}").json()["approvals"][0]["state"] == "stale"
    assert fresh.put("/workspace/policy", {"allow": ["delete_everything"]}).status_code == 422
    fresh.put("/workspace/policy", {"allow": ["auto_rerun_on_change", "auto_revoke_stale_approvals"]})
    new["candidate"]["failures"] = 10
    eff = fresh.put(f"/scenarios/{sc['id']}", {"inputs": new}).json()["effects"]
    assert len(eff["auto_runs"]) == 1
    auto = fresh.wait(eff["auto_runs"][0])
    assert auto["mode"] == "bounded" and auto["result"]["budget"]["decision"] == "accept"
    assert fresh.get(f"/proposals/{p['id']}").json()["approvals"][0]["state"] == "revoked"
    assert {"auto.rerun"} <= {a["action"] for a in fresh.get("/audit").json()}
    assert fresh.get(f"/proposals/{auto['result']['proposal_id']}").json()["approvals"] == []  # automation never approves


def test_theme_prefs_personal_over_workspace_and_strict_validation(fresh):
    assert fresh.get("/me").json()["theme"] == {"personal": None, "workspace_default": None}
    assert fresh.put("/workspace/theme", {"preset": "blueprint"}).status_code == 200
    analyst = fresh.member("analyst")
    assert analyst.put("/workspace/theme", {"preset": "orchid"}).status_code == 403
    assert analyst.put("/theme", {"preset": "orchid", "scheme": "light", "density": "compact", "accent": "#7A3FF2"}).status_code == 200
    t = analyst.get("/me").json()["theme"]
    assert t["personal"]["preset"] == "orchid" and t["workspace_default"]["preset"] == "blueprint"
    for bad in ({"preset": "hotdog"}, {"accent": "red"}, {"accent": "#12345"}, {"type_scale": 9}, {"version": 2},
                {"preset": "orchid", "css": "body{display:none}"}, {"accent": "#fff;background:url(x)"}):
        assert analyst.put("/theme", bad).status_code == 422, bad
    assert analyst.c.delete("/api/theme", headers=analyst.h).json()["personal"] is None


def test_burst_guard_rejects_when_peak_minute_rate_exceeds_capacity(fresh):
    """Regression for the benchmark finding: hourly totals can hide a burst inside the hour."""
    def up(kind, text):
        assert fresh.post(f"/imports/{fresh.upload(kind, text).json()['id']}/commit").status_code == 200
    up("prices", "sku,unit,price,currency,valid_from\nreplica_hour,hour,2,USD,2026-01-01T00:00:00Z\nlb_hour,hour,2,USD,2026-01-01T00:00:00Z\n")
    up("resource_limits", "service,config,replicas,capacity_per_replica\ns,c,3,600\n")
    up("telemetry", "service,timestamp,requests,failures,peak_rpm\ns,2026-12-01T08:00:00Z,1000,0,25\ns,2026-12-01T09:00:00Z,1000,0,\n")
    body = {"name": "burst", "inputs": {"source": "telemetry", "service": "s", "target_pct": "99", "window_start": "2026-12-01T08:00:00Z",
                                       "window_end": "2026-12-01T10:00:00Z", "baseline_config": "c", "candidate_replicas": 2}}
    r = fresh.run(fresh.post("/scenarios", body).json()["id"])
    b = r["result"]["budget"]
    assert b["candidate"]["failures"] == 0 and b["burst_risk"] is True and b["decision"] == "reject"   # 25 rpm > 20 rpm capacity
    assert b["reasons"] == ["peak_minute_rate_exceeds_candidate_capacity"] and r["headline"] == "Reject: bursts exceed capacity"
    assert any("covers 1 of 2 buckets" in n for n in r["result"]["notes"])
    assert r["result"]["options"]["min_passing"] == 3
