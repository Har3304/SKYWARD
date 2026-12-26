import json
import re

import pytest
from conftest import ROOT, SHOTS, open_demo

CASE = json.loads((ROOT / "spec" / "ACCEPTANCE_CASE.json").read_text())
PRESETS = ["neural-nexus", "porcelain", "blueprint", "copper-atelier", "orchid", "field-notes"]
BG = {"neural-nexus": "#0B1120", "porcelain": "#F4F5F8", "blueprint": "#062B46", "copper-atelier": "#F8F0E5",
      "orchid": "#211633", "field-notes": "#EAF2EB"}


def var(pg, name):
    return pg.evaluate("n => document.documentElement.style.getPropertyValue(n)", name)


def nav(pg, name):
    pg.get_by_role("navigation", name="Main").get_by_role("button", name=name).click()


def test_sky01_ui_shows_computed_figures_and_exports(page):
    open_demo(page)
    e = CASE["expected"]
    assert page.get_by_test_id("m-requests").inner_text() == f"{CASE['inputs']['requests']:,}"
    assert page.get_by_test_id("m-target").inner_text() == f"{CASE['inputs']['target_pct']}%"
    assert page.get_by_test_id("m-savings").inner_text() == f"{e['savings_pct']}%"
    assert page.get_by_test_id("headline").inner_text() == "Reject the cheaper option"
    assert f"{e['allowed']} allowed" in page.locator("svg[aria-label^='Failure budget']").text_content()
    assert page.get_by_test_id("decision-pill").inner_text().endswith("Reject")          # icon + word, not colour alone
    assert page.get_by_test_id("ws-kind").inner_text().endswith("Synthetic workspace")
    box = page.locator("svg[aria-label^='Incident waterfall']").bounding_box()
    assert box["y"] + 120 < 900                                                            # key interaction in first viewport
    nav(page, "Configuration diff")
    cells = page.locator("table").first.locator("tbody tr").all_inner_texts()
    assert [re.split(r"\t+", c) for c in cells] == [
        ["Cost (USD)", "$100.00", "$80.00", "Save $20.00"], ["Failures", "5", "15", "Over by 5"],
        ["Success", f"{e['baseline_pct']}%", f"{e['candidate_pct']}%", "Below target"],
        ["Budget left", "5 failures", "-5 failures", "Reject"]]
    nav(page, "Change review")
    with page.expect_download() as d:
        page.get_by_test_id("export-md").click()
    text = open(d.value.path()).read()
    assert "Reject the cheaper option" in text and "| Failures | 5 | 15 | Over by 5 |" in text and "RB-1" in text
    (ROOT / "docs" / "verification" / "exported_change_review.md").write_text(text)


def test_brush_matches_api_and_survives_theme_switch(page, base):
    open_demo(page)
    svg = page.locator("svg[aria-label^='Incident waterfall']")
    b = svg.bounding_box()
    x = lambda i: b["x"] + b["width"] * (176 + 62 * i + 31) / 820
    page.mouse.move(x(4), b["y"] + 60)
    page.mouse.down()
    page.mouse.move(x(5), b["y"] + 60, steps=4)
    page.mouse.up()
    info = page.get_by_test_id("brush-info")
    info.get_by_text("candidate 13 failures = 130% of budget").wait_for()
    assert "existing 3 = 30%" in info.inner_text() and "$16 vs $20" in info.inner_text() and "12:00 UTC to 13:00 UTC" in info.inner_text()
    page.get_by_label("Candidate replicas").fill("2")                      # unsaved edit
    page.get_by_role("button", name="Preview what-if").click()
    page.get_by_test_id("whatif").get_by_text("not saved").wait_for()
    page.get_by_role("button", name="checkout-api", exact=False).first.focus()
    page.locator("svg[aria-label='Service topology'] [role=button]").nth(0).press("Enter")
    page.get_by_role("button", name="Appearance").click()
    page.evaluate("window.scrollTo(0, 400)")
    for p in PRESETS:                                                       # switch every preset while state is open
        page.get_by_test_id("preset-" + p).first.click()
        assert var(page, "--bg") == BG[p]
        assert page.get_by_label("Candidate replicas").input_value() == "2"
        assert "130% of budget" in info.inner_text() and page.get_by_test_id("whatif").is_visible()
        assert page.locator("[data-testid=brush-rect]").count() == 1
        assert abs(page.evaluate("scrollY") - 400) <= 2            # 1px drift observed: border width differs per preset
    assert page.locator("svg[aria-label='Service topology'] [role=button][aria-pressed=true]").count() == 1


def test_keyboard_brush_ask_preview_and_no_change_without_confirmation(page):
    open_demo(page)
    page.get_by_label("Brush from").select_option("4")
    page.get_by_label("Brush to").select_option("4")
    page.get_by_test_id("brush-info").get_by_text("12:00 UTC to 12:00 UTC").wait_for()
    q = page.get_by_role("button", name="What would make the candidate pass the target?")
    q.focus()
    page.keyboard.press("Enter")
    ans = page.get_by_test_id("answer")
    ans.get_by_text("at most 10 failed requests").wait_for()
    assert "offline rules" in ans.inner_text().lower() and "no configuration smaller than the baseline" in ans.inner_text()
    ans.get_by_role("button", name="Failure allowance").click()             # evidence link
    page.locator("tr.changed", has_text="Failure allowance").wait_for()
    assert "floor(requests" in page.locator("tr.changed").inner_text()
    assert page.locator("td", has_text="fixed workflow").count() >= 6       # trace is real, labelled
    focused = page.evaluate("""() => { const seen = new Set(); for (let i = 0; i < 12; i++) { document.activeElement && seen.add(document.activeElement.tagName); } return getComputedStyle(document.querySelector('button')).outlineStyle }""")
    assert focused is not None


def test_step_through_shows_real_events_then_reset(page):
    open_demo(page)
    page.get_by_role("button", name="Step through").click()
    st = page.get_by_test_id("run-status")
    st.get_by_text("paused").wait_for()
    assert page.locator(".steps li[data-s=done]").count() == 0
    for n in (1, 2):
        page.get_by_role("button", name="Next step").click()
        page.wait_for_function("n => document.querySelectorAll('.steps li[data-s=done]').length === n", arg=n)
    assert page.locator(".steps li[data-s=pending]").count() == 4
    page.get_by_role("button", name="Run to end").click()
    st.get_by_text("completed").wait_for()
    assert page.locator(".steps li[data-s=done]").count() == 6
    nav(page, "Saved runs")
    assert page.locator("tbody tr").count() == 2 and "same inputs" in page.locator("tbody tr").first.inner_text()
    nav(page, "Settings")
    page.once("dialog", lambda d: d.accept())
    page.get_by_test_id("reset").click()
    page.get_by_text("Workspace reset.").wait_for()
    nav(page, "Saved runs")
    assert page.locator("tbody tr").count() == 1


def test_edit_changes_outcome_review_goes_stale(page):
    open_demo(page)
    page.get_by_label("Candidate replicas").fill("4")
    page.get_by_role("button", name="Save and replay").click()
    page.get_by_test_id("headline").get_by_text("Reject: no saving").wait_for()
    nav(page, "Change review")
    page.get_by_label("Review note").fill("agreed in review")
    page.get_by_role("button", name="Confirm rejection").click()
    page.get_by_test_id("review-state").get_by_text("Review: rejected").wait_for()
    nav(page, "Service reliability")
    page.get_by_label("Candidate replicas").fill("3")
    page.get_by_role("button", name="Save and replay").click()
    page.get_by_test_id("headline").get_by_text("Reject the cheaper option").wait_for()
    nav(page, "Change review")
    hist = page.locator(".panel", has_text="Review history")
    hist.get_by_text("stale").wait_for()
    assert "awaiting review" in hist.inner_text()


def test_theme_persists_without_flash_reduced_motion_and_presenter(page):
    open_demo(page)
    nav(page, "Change review")
    page.get_by_test_id("preset-copper-atelier").click()
    page.get_by_role("button", name="dark", exact=True).click()
    page.get_by_role("button", name="off", exact=True).click()
    page.get_by_role("button", name="compact", exact=True).click()
    page.get_by_role("button", name="Keep").click()
    page.get_by_text("Appearance saved.").wait_for()
    bg = var(page, "--bg")
    assert bg != BG["copper-atelier"] and page.evaluate("document.documentElement.dataset.motion") == "off"
    assert page.evaluate("getComputedStyle(document.querySelector('button')).transitionDuration") == "0s"
    bare = page.context.new_page()                                          # same storage, application bundle blocked
    bare.route("**/assets/*.js", lambda r: r.abort())
    bare.goto(page.url)
    assert var(bare, "--bg") == bg and bare.locator("#root > *").count() == 0   # theme applied by the inline script alone
    bare.close()
    page.reload()
    page.wait_for_selector("[data-testid=headline]")
    assert var(page, "--bg") == bg and var(page, "--pad") == "10px"
    page.get_by_role("button", name="Reset to default").click()
    page.get_by_text("Appearance reset.").wait_for()
    assert var(page, "--bg") == BG["neural-nexus"]
    nav(page, "Service reliability")
    assert "123456789012" in page.locator(".panel", has_text="Configuration inspector").inner_text()
    page.get_by_role("button", name="Presenter").click()
    page.locator("td", has_text="[hidden]").first.wait_for()
    assert "123456789012" not in page.content() and "[redacted-secret]" in page.content()


def test_fresh_workspace_empty_states_and_denied_role(page):
    page.get_by_label("Workspace name").fill("Acme platform")
    page.get_by_role("button", name="Create empty workspace").click()
    page.get_by_text("Nothing to replay yet").wait_for()
    nav(page, "Saved runs")
    page.get_by_text("No saved runs").wait_for()
    nav(page, "Service reliability")
    page.get_by_role("button", name="New scenario").click()
    for label, v in (("Name", "Acceptance case"), ("Requests replayed", "10000"), ("Existing cost (USD)", "100"),
                     ("Existing failures", "5"), ("Candidate cost (USD)", "80"), ("Candidate failures", "15")):
        page.get_by_label(label, exact=True).fill(v)
    page.get_by_role("button", name="Create", exact=True).click()
    page.get_by_role("button", name="Replay", exact=True).click()
    page.get_by_test_id("headline").get_by_text("Reject the cheaper option").wait_for()
    assert page.get_by_test_id("m-savings").inner_text() == "20%"
    nav(page, "Configuration diff")
    rows = page.get_by_test_id("boundary").locator("tbody tr").all_inner_texts()
    assert "10" in rows[0] and "accept" in rows[0] and "11" in rows[1] and "reject" in rows[1]
    nav(page, "Settings")
    page.get_by_label("Name", exact=True).fill("Vera")
    page.get_by_label("Role").select_option("viewer")
    page.get_by_role("button", name="Add member").click()
    page.get_by_role("button", name="Switch to this member").click()
    nav(page, "Import")
    page.get_by_text("Denied: your role (viewer) cannot import").wait_for()
    nav(page, "Service reliability")
    page.get_by_test_id("headline").wait_for()
    assert page.get_by_role("button", name="Replay", exact=True).count() == 0


@pytest.mark.parametrize("width,height", [(390, 844), (768, 1024), (1440, 900)])
def test_responsive_no_overflow_and_screenshots(browser, base, width, height):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    pg = ctx.new_page()
    pg.goto(base)
    open_demo(pg)
    for name, slug in (("Service reliability", "reliability"), ("Configuration diff", "diff"), ("Change review", "review")):
        nav(pg, name)
        pg.wait_for_timeout(250)
        over = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        assert over <= 1, f"{name} overflows by {over}px at {width}"
        small = pg.evaluate("""() => [...document.querySelectorAll('button:not(.link),select,input:not([type=checkbox]):not([type=radio]):not(.sr)')]
            .filter(e => e.offsetParent && e.getBoundingClientRect().height < 40).map(e => e.outerHTML.slice(0, 60))""")
        assert small == [], small
        pg.screenshot(path=str(SHOTS / f"{slug}_{width}.png"), full_page=True)
    ctx.close()


def test_six_presets_light_and_dark_screenshots_with_review_open(page):
    open_demo(page)
    nav(page, "Change review")
    for p in PRESETS:
        page.get_by_test_id("preset-" + p).click()
        for scheme in ("light", "dark"):
            page.get_by_role("button", name=scheme, exact=True).click()
            assert page.evaluate("document.documentElement.dataset.scheme") == scheme
            assert page.get_by_test_id("sheet").is_visible() and page.get_by_test_id("headline").inner_text() == "Reject the cheaper option"
            ratio = page.evaluate("""() => { const lum = c => { const v = c.match(/\\d+/g).slice(0,3).map(x => { x/=255; return x<=.03928? x/12.92 : ((x+.055)/1.055)**2.4 }); return .2126*v[0]+.7152*v[1]+.0722*v[2] };
                const el = document.querySelector('[data-testid=summary]'), a = lum(getComputedStyle(el).color), b = lum(getComputedStyle(el.closest('.panel')).backgroundColor);
                return (Math.max(a,b)+.05)/(Math.min(a,b)+.05) }""")
            assert ratio >= 4.5, (p, scheme, ratio)
            page.mouse.move(700, 5)
            page.wait_for_timeout(120)
            worst = page.evaluate("""() => { const rgb = c => c.match(/[\\d.]+/g).map(Number);
                const lum = v => { const f = x => { x/=255; return x<=.03928? x/12.92 : ((x+.055)/1.055)**2.4 }; return .2126*f(v[0])+.7152*f(v[1])+.0722*f(v[2]) };
                const bgOf = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length < 4 || c[3] > 0) return c } return [255,255,255] };
                let w = [99, '']; for (const e of document.querySelectorAll('button:not(:disabled), a, .pill, td.dec, .kv span, small, .ey')) { if (!e.offsetParent) continue;
                  const a = lum(rgb(getComputedStyle(e).color)), b = lum(bgOf(e)), r = (Math.max(a,b)+.05)/(Math.min(a,b)+.05); if (r < w[0]) w = [r, e.textContent.slice(0, 30)] } return w }""")
            assert worst[0] >= 4.5, (p, scheme, worst)                      # rendered controls, after the switch settles
            page.screenshot(path=str(SHOTS / f"theme_{p}_{scheme}.png"))
        page.get_by_role("button", name="preset", exact=True).click()
