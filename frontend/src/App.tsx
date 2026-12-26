import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, activate, active, addSession, api, dropSession, sessions, setPresenter, streamEvents, type RunEvent, type Session } from "./api";
import { Logo } from "./charts";
import { Studio } from "./studio";
import { DEFAULT, apply, forget, stored, validate, type Prefs } from "./theme";
import { ConfigDiff, Evidence, Imports, Reliability, Review, Runs, Settings } from "./views";

const PAGES = [["reliability", "Service reliability"], ["diff", "Configuration diff"], ["review", "Change review"], ["runs", "Saved runs"],
  ["evidence", "Evidence"], ["import", "Import"], ["settings", "Settings"]] as const;
export type Page = typeof PAGES[number][0];

export type Store = {
  me: any; scenarios: any[]; scenario: any | null; runs: any[]; run: any | null; events: RunEvent[]; live: boolean;
  topo: { nodes: any[]; edges: any[] }; wf: { lanes: any[]; markers: any[] };
  draft: any | null; setDraft: (d: any | null) => void; whatIf: any | null; setWhatIf: (w: any | null) => void;
  brush: [number, number] | null; setBrush: (b: [number, number] | null) => void; brushInfo: any | null;
  service: string | null; setService: (s: string | null) => void;
  can: (cap: string) => boolean; presenter: boolean; notify: (m: string) => void; fail: (e: unknown) => void;
  refresh: () => Promise<void>; reboot: () => Promise<void>; openRun: (id: string) => Promise<void>; pickScenario: (id: string) => void;
  startRun: (step: boolean) => Promise<void>; go: (p: Page, focus?: string) => void; focus: string | null;
  saved: Prefs; themeDraft: Prefs; setThemeDraft: (p: Prefs) => void; keepTheme: (p: Prefs | null) => void;
};

export default function App() {
  const [sess, setSess] = useState<Session | null>(active());
  const [page, setPage] = useState<Page>(() => (PAGES.find((p) => p[0] === location.hash.slice(1)) ?? PAGES[0])[0]);
  const [me, setMe] = useState<any>(null);
  const [scenarios, setScenarios] = useState<any[]>([]);
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [run, setRun] = useState<any>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [live, setLive] = useState(false);
  const [topo, setTopo] = useState<any>({ nodes: [], edges: [] });
  const [wf, setWf] = useState<any>({ lanes: [], markers: [] });
  const [draft, setDraft] = useState<any>(null);
  const [whatIf, setWhatIf] = useState<any>(null);
  const [brush, setBrushState] = useState<[number, number] | null>(null);
  const [brushInfo, setBrushInfo] = useState<any>(null);
  const [service, setService] = useState<string | null>(null);
  const [presenter, setPres] = useState(false);
  const [toast, setToast] = useState("");
  const [error, setError] = useState<{ status: number; detail: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [saved, setSaved] = useState<Prefs>(() => stored() ?? DEFAULT);
  const [themeDraft, setThemeDraftState] = useState<Prefs>(saved);
  const stop = useRef<() => void>();

  const notify = useCallback((m: string) => { setToast(m); setTimeout(() => setToast(""), 4000); }, []);
  const fail = useCallback((e: unknown) => {
    if (e instanceof ApiError) { if (e.status === 0 || e.status === 401) setError({ status: e.status, detail: e.detail }); else notify((e.status === 403 ? "Not permitted: " : "") + e.detail); }
    else notify(String(e));
  }, [notify]);

  const setThemeDraft = useCallback((p: Prefs) => { setThemeDraftState(p); apply(p, false); }, []);
  const keepTheme = useCallback((p: Prefs | null) => {
    (async () => {
      try {
        if (p) { await api("/theme", { method: "PUT", body: p }); setSaved(p); setThemeDraftState(p); apply(p); notify("Appearance saved."); }
        else { const r = await api("/theme", { method: "DELETE" }); forget(); const v = validate(r.workspace_default); const d = v.ok ? v.prefs : DEFAULT; setSaved(d); setThemeDraftState(d); apply(d); notify("Appearance reset."); }
      } catch (e) { fail(e); }
    })();
  }, [fail, notify]);

  const openRun = useCallback(async (id: string) => {
    stop.current?.();
    const r = await api(`/runs/${id}`);
    setRun(r); setScenarioId(r.scenario_id); setEvents([]);
    const terminal = ["completed", "failed", "cancelled"].includes(r.status);
    setLive(!terminal);
    stop.current = streamEvents(id, (e) => setEvents((x) => [...x, e]), async () => {
      setLive(false);
      try { setRun(await api(`/runs/${id}`)); setRuns(await api("/runs")); } catch { /* shown on next action */ }
    });
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const m = await api("/me"); setMe(m); setError(null);
      const [sc, rs, tp, w] = await Promise.all([api("/scenarios"), api("/runs"), api("/topology"), api("/waterfall")]);
      setScenarios(sc); setRuns(rs); setTopo(tp); setWf(w);
      const personal = validate(m.theme.personal), wsd = validate(m.theme.workspace_default);
      const t = personal.ok ? personal.prefs : stored() ?? (wsd.ok ? wsd.prefs : DEFAULT);   // personal beats workspace default
      setSaved(t); setThemeDraftState((d) => (JSON.stringify(d) === JSON.stringify(saved) ? t : d)); apply(t);
      return { sc, rs };
    } catch (e) { fail(e); return null; } finally { setLoading(false); }
  }, [fail, saved]);

  useEffect(() => { apply(saved); }, []);  // eslint-disable-line
  useEffect(() => {
    if (!sess) return;
    setMe(null); setRun(null); setScenarioId(null); setDraft(null); setWhatIf(null); setBrushState(null); setBrushInfo(null); setService(null);
    refresh().then((d) => { if (d?.rs.length) openRun(d.rs[0].id).catch(fail); else if (d?.sc.length) setScenarioId(d.sc[0].id); });
    return () => stop.current?.();
  }, [sess?.token]);  // eslint-disable-line
  useEffect(() => { const h = () => setPage((PAGES.find((p) => p[0] === location.hash.slice(1)) ?? PAGES[0])[0]); addEventListener("hashchange", h); return () => removeEventListener("hashchange", h); }, []);
  useEffect(() => { const mq = matchMedia("(prefers-color-scheme: dark)"); const h = () => apply(themeDraft, false); mq.addEventListener("change", h); return () => mq.removeEventListener("change", h); }, [themeDraft]);

  const scenario = scenarios.find((s) => s.id === scenarioId) ?? null;
  const setBrush = useCallback((b: [number, number] | null) => {
    setBrushState(b); setBrushInfo(null);
    if (b && scenarioId) api(`/scenarios/${scenarioId}/brush`, { body: { lo: b[0], hi: b[1] } }).then(setBrushInfo).catch(fail);
  }, [scenarioId, fail]);
  const go = useCallback((p: Page, f?: string) => { setFocus(f ?? null); location.hash = p; setPage(p); }, []);
  const startRun = useCallback(async (step: boolean) => {
    if (!scenarioId) return;
    try { const r = await api("/runs", { body: { scenario_id: scenarioId, step_through: step }, headers: { "Idempotency-Key": crypto.randomUUID() } }); setRuns(await api("/runs")); await openRun(r.id); }
    catch (e) { fail(e); }
  }, [scenarioId, openRun, fail]);

  const enter = async (fn: () => Promise<Session>) => { try { const s = await fn(); addSession(s); setSess(s); setError(null); } catch (e) { fail(e); } };
  const demo = () => enter(() => api("/demo/session", { method: "POST", anon: true }));

  if (!sess) return <Landing demo={demo} create={(name) => enter(() => api("/workspaces", { body: { name }, anon: true }))} error={error} toast={toast} />;

  const st: Store = { me, scenarios, scenario, runs, run, events, live, topo, wf, draft, setDraft, whatIf, setWhatIf, brush, setBrush, brushInfo, service, setService,
    can: (c) => !!me?.can.includes(c), presenter, notify, fail, refresh: async () => { await refresh(); }, reboot: async () => { stop.current?.(); setRun(null); setDraft(null); setWhatIf(null); setBrushState(null); setBrushInfo(null); const d = await refresh(); if (d?.rs.length) await openRun(d.rs[0].id); else setScenarioId(d?.sc[0]?.id ?? null); }, openRun, pickScenario: (id) => { setScenarioId(id); setDraft(null); setWhatIf(null); setBrushState(null); setBrushInfo(null); const r = runs.find((x) => x.scenario_id === id); if (r) openRun(r.id).catch(fail); else setRun(null); },
    startRun, go, focus, saved, themeDraft, setThemeDraft, keepTheme };
  const ready = me && me.user.id === sess.user.id;
  const b = run?.result?.budget;
  const title = PAGES.find((p) => p[0] === page)![1];
  document.title = `SKYWARD · ${title}`;
  const all = sessions();
  return (<>
    <a className="skip" href="#main">Skip to content</a>
    <header className="top">
      <div className="brand"><Logo />SKYWARD</div>
      <nav className="main" aria-label="Main">{PAGES.map(([id, label]) => <button key={id} aria-current={page === id ? "page" : undefined} onClick={() => go(id)}>{label}</button>)}</nav>
      <div className="tools">
        <select aria-label="Workspace" value={sess.workspace.id + sess.user.id} onChange={(e) => {
          if (e.target.value === "+demo") return void demo();
          if (e.target.value === "+out") { dropSession(sess.token); setSess(active()); return; }
          activate(e.target.value); setSess(active()); }}>
          {all.map((s) => <option key={s.token} value={s.workspace.id + s.user.id}>{s.workspace.name} · {s.user.role}</option>)}
          <option value="+demo">+ New demo workspace</option><option value="+out">Leave this workspace</option>
        </select>
        <button aria-pressed={presenter} onClick={() => { setPresenter(!presenter); setPres(!presenter); setTimeout(() => { refresh(); if (run) openRun(run.id).catch(fail); }, 0); }} title="Hide infrastructure identifiers (applied by the server)">Presenter</button>
        <button aria-expanded={drawer} onClick={() => setDrawer(!drawer)}>Appearance</button>
      </div>
    </header>
    <main id="main">
      <div className="flex">
        <div><div className="ey">Cloud infrastructure intelligence &nbsp;/&nbsp; {scenario?.name ?? "no scenario"}</div><h1>{title}</h1></div>
        <div className="rowx">
          {presenter && <span className="pill">◐ Presenter view</span>}
          <span className="pill" data-testid="ws-kind">● {me?.workspace.kind === "demo" ? "Synthetic workspace" : "Workspace: " + sess.workspace.name}</span>
          <span className="pill">Mode: {me?.workspace.mode ?? "…"}</span>
        </div>
      </div>
      {error && <div className="banner bad" role="alert">{error.status === 0 ? "Offline: " : "Session problem: "}{error.detail} <button onClick={() => refresh()}>Retry</button></div>}
      {loading && !me && <p role="status" style={{ marginTop: 20 }}>Loading workspace…</p>}
      {b && ["reliability", "diff", "review"].includes(page) && (
        <section className="strip" aria-label="Key figures">
          <div><strong data-testid="m-requests">{b.requests.toLocaleString()}</strong><p>Requests</p></div>
          <div><strong data-testid="m-target">{b.target_pct}%</strong><p>Success target</p></div>
          <div><strong data-testid="m-savings">{b.savings_pct == null ? "n/a" : Math.round(+b.savings_pct * 100) / 100 + "%"}</strong><p>Nominal savings{run.result.modeled ? " (modeled)" : ""}</p></div>
        </section>)}
      {run && !run.current && run.status === "completed" && ["reliability", "diff", "review"].includes(page) && (
        <div className="banner" role="status">Stale: the inputs changed after this run. Figures below describe the earlier inputs. {st.can("write") && <button onClick={() => startRun(false)}>Replay now</button>}</div>)}
      {ready && page === "reliability" && <Reliability s={st} />}
      {ready && page === "diff" && <ConfigDiff s={st} />}
      {ready && page === "review" && <Review s={st} />}
      {ready && page === "runs" && <Runs s={st} />}
      {ready && page === "evidence" && <Evidence s={st} />}
      {ready && page === "import" && <Imports s={st} />}
      {ready && page === "settings" && <Settings s={st} setSess={setSess} />}
      <footer className="foot"><small>SKYWARD &nbsp;/&nbsp; simulated changes only &nbsp;/&nbsp; nothing here modifies cloud resources</small>
        <small>{run ? `run ${run.id.slice(0, 8)} · ${run.status}` : "no run"}</small></footer>
    </main>
    {drawer && (<aside className="drawer" aria-label="Appearance studio"><div className="flex"><span /><button onClick={() => setDrawer(false)}>Close</button></div>
      <Studio saved={saved} draft={themeDraft} setDraft={setThemeDraft} keep={keepTheme} wsDefault={validate(me?.theme.workspace_default).ok ? me.theme.workspace_default : null} canAdmin={st.can("admin")} notify={notify} /></aside>)}
    {toast && <div className="toast" role="status">{toast}</div>}
  </>);
}

function Landing({ demo, create, error, toast }: { demo: () => void; create: (n: string) => void; error: any; toast: string }) {
  const [name, setName] = useState("");
  return (<main className="landing">
    <div className="brand"><Logo />SKYWARD</div>
    <div><div className="ey">Cloud infrastructure intelligence</div>
      <h1>Is the cheaper configuration still reliable enough?</h1>
      <p style={{ marginTop: 12 }}>Replay recorded demand against a proposed change, see whether it stays inside the error budget, and take the change review into your meeting.</p></div>
    {error && <div className="banner bad" role="alert">{error.detail}</div>}
    <div className="panel"><h2>Open the demo</h2><p>A private workspace with synthetic telemetry. Nothing is shared between visitors.</p>
      <button className="primary" style={{ marginTop: 12 }} onClick={demo}>Open the demo workspace</button></div>
    <div className="panel"><h2>Start with your own data</h2><p>An empty workspace. No sample records are added.</p>
      <form className="rowx" style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); if (name.trim()) create(name.trim()); }}>
        <label style={{ flex: 1 }}>Workspace name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required /></label>
        <button style={{ alignSelf: "end" }}>Create empty workspace</button></form></div>
    <small>Read-only and simulated inputs only. SKYWARD never changes cloud resources.</small>
    {toast && <div className="toast" role="status">{toast}</div>}
  </main>);
}
