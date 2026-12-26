"""Browser tests against the REAL built UI + API (offline mode, synthetic demo data, fresh SQLite file)."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "screenshots"


@pytest.fixture(scope="session")
def base():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SKYWARD_")}
    env["SKYWARD_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp(prefix='skyward-e2e-')}/e2e.db"
    env["SKYWARD_STEP_DELAY_S"] = "0.25"   # test hook: makes step events observable; default is 0
    p = subprocess.Popen([sys.executable, "-m", "skyward.cli", "serve", str(port)], cwd=ROOT / "backend", env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            urllib.request.urlopen(url + "/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.25)
    else:
        p.kill()
        raise RuntimeError("server did not start")
    yield url
    p.terminate()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def page(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
    pg.goto(base)
    yield pg
    assert pg.errors == [], pg.errors
    ctx.close()


def open_demo(pg):
    pg.get_by_role("button", name="Open the demo workspace").click()
    pg.wait_for_selector("[data-testid=headline]")
    pg.wait_for_selector("[data-testid=run-status]:has-text('completed')")
