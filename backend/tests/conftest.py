import json
import os
import tempfile
import time
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="skyward-test-")
os.environ["SKYWARD_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
for k in [k for k in os.environ if k.startswith("SKYWARD_LLM")]:
    del os.environ[k]

from fastapi.testclient import TestClient

from skyward import cli, llm
from skyward.api import app

cli.init_db()  # real migration path, not create_all
CASE = json.loads((Path(__file__).resolve().parents[2] / "spec" / "ACCEPTANCE_CASE.json").read_text())


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _no_provider():
    llm.set_provider(None)
    yield
    llm.set_provider(None)


class WS:
    def __init__(self, client, sess):
        self.c, self.token, self.id = client, sess["token"], sess["workspace"]["id"]
        self.h = {"Authorization": f"Bearer {self.token}"}

    def get(self, url, **kw):
        return self.c.get("/api" + url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def post(self, url, json=None, **kw):
        return self.c.post("/api" + url, json=json, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def put(self, url, json=None):
        return self.c.put("/api" + url, json=json, headers=self.h)

    def member(self, role):
        r = self.post("/members", {"name": role.title(), "role": role})
        assert r.status_code == 201
        return WS(self.c, r.json())

    def wait(self, run_id, until=("completed", "failed", "cancelled", "paused", "interrupted"), timeout=15):
        t = time.time()
        while time.time() - t < timeout:
            r = self.get(f"/runs/{run_id}").json()
            if r["status"] in until:
                return r
            time.sleep(0.03)
        raise AssertionError(f"run {run_id} still {r['status']}")

    def run(self, scenario_id, **kw):
        r = self.post("/runs", {"scenario_id": scenario_id, **kw})
        assert r.status_code == 202, r.text
        return self.wait(r.json()["id"])

    def upload(self, kind, text, name=None):
        return self.c.post("/api/imports/preview", data={"kind": kind}, headers=self.h,
                           files={"file": (name or f"{kind}.csv", text.encode() if isinstance(text, str) else text)})

    def direct(self, cf=None, complete=True, **cfg):
        i = CASE["inputs"]
        body = {"name": "Acceptance case", "inputs": {
            "source": "direct", "requests": i["requests"], "target_pct": i["target_pct"],
            "baseline": {"cost": i["baseline"][0], "failures": i["baseline"][1], "config": cfg.get("base", {})},
            "candidate": {"cost": i["candidate"][0], "failures": i["candidate"][1] if cf is None else cf,
                          "config": cfg.get("cand", {})}, "telemetry_complete": complete}}
        r = self.post("/scenarios", body)
        assert r.status_code == 201, r.text
        return r.json()


@pytest.fixture
def demo(client):
    r = client.post("/api/demo/session")
    assert r.status_code == 201, r.text
    return WS(client, r.json())


@pytest.fixture
def fresh(client):
    r = client.post("/api/workspaces", json={"name": "Acme platform", "owner_name": "Avery"})
    assert r.status_code == 201
    return WS(client, r.json())
