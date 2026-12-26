import { useEffect, useRef, useState } from "react";
import { addSession, api, download, fmtDate, fmtPct, fmtTime, fmtUsd, type Session } from "./api";
import type { Store } from "./App";
import { BudgetBlocks, DataTable, Topology, Waterfall } from "./charts";
import { Studio } from "./studio";
import { validate } from "./theme";

const ICON: Record<string, string> = { accept: "✓", reject: "✕", inconclusive: "?" };
const TONE: Record<string, string> = { accept: "ok", reject: "bad", inconclusive: "warn" };
const Decision = ({ d }: { d: string }) => <span className={"pill " + TONE[d]} data-testid="decision-pill">{ICON[d]} {d === "inconclusive" ? "No conclusion" : d[0].toUpperCase() + d.slice(1)}</span>;

function Empty({ s }: { s: Store }) {
  return (<div className="panel" style={{ marginTop: 20 }}><h2>Nothing to replay yet</h2>
    <p>This workspace has no scenario. Enter totals you already have, or import telemetry and price tables first.</p>
    {s.can("write") ? <div className="rowx" style={{ marginTop: 12 }}><NewScenario s={s} /><button onClick={() => s.go("import")}>Import data</button></div>
      : <p>Your role can read results but not create scenarios.</p>}</div>);
}

function NewScenario({ s }: { s: Store }) {
  const dlg = useRef<HTMLDialogElement>(null);
  const [f, setF] = useState({ name: "", requests: "", target: "99.9", bc: "", bf: "", cc: "", cf: "" });
  const [err, setErr] = useState("");
  const inp = (k: keyof typeof f, label: string, type = "text") => <label>{label}<input type={type} inputMode={type === "text" ? undefined : "decimal"} value={f[k]} required onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>;
  return (<><button className="primary" onClick={() => dlg.current?.showModal()}>New scenario</button>
    <dialog ref={dlg} aria-labelledby="ns-h"><h2 id="ns-h">New scenario from totals</h2>
      <form onSubmit={async (e) => { e.preventDefault(); setErr("");
        try {
          const sc = await api("/scenarios", { body: { name: f.name, inputs: { source: "direct", requests: Number(f.requests), target_pct: f.target,
            baseline: { cost: f.bc, failures: Number(f.bf), config: {} }, candidate: { cost: f.cc, failures: Number(f.cf), config: {} } } } });
          dlg.current?.close(); await s.refresh(); s.pickScenario(sc.id);
        } catch (x: any) { setErr(x.detail ?? String(x)); } }}>
        {inp("name", "Name")}<div className="grid2" style={{ marginTop: 10 }}>{inp("requests", "Requests replayed", "number")}{inp("target", "Success target %")}
          {inp("bc", "Existing cost (USD)")}{inp("bf", "Existing failures", "number")}{inp("cc", "Candidate cost (USD)")}{inp("cf", "Candidate failures", "number")}</div>
        {err && <div className="banner bad" role="alert">{err}</div>}
        <div className="rowx" style={{ marginTop: 14 }}><button className="primary">Create</button><button type="button" onClick={() => dlg.current?.close()}>Cancel</button></div>
      </form></dialog></>);
}

function ScenarioBar({ s }: { s: Store }) {
  const r = s.run;
  return (<div className="rowx noprint" style={{ margin: "14px 0" }}>
    <label>Scenario<select aria-label="Scenario" value={s.scenario?.id ?? ""} onChange={(e) => s.pickScenario(e.target.value)}>
      {s.scenarios.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
    {s.can("write") && <div className="rowx" style={{ alignSelf: "end" }}>
      <button onClick={() => s.startRun(false)} disabled={s.live}>Replay</button>
      <button onClick={() => s.startRun(true)} disabled={s.live && r?.status !== "paused"}>Step through</button>
      {r?.status === "paused" && <><button className="primary" onClick={() => api(`/runs/${r.id}/step`, { method: "POST" }).then(() => s.openRun(r.id)).catch(s.fail)}>Next step</button>
        <button onClick={() => api(`/runs/${r.id}/resume`, { method: "POST" }).then(() => s.openRun(r.id)).catch(s.fail)}>Run to end</button></>}
      {r && ["running", "paused", "queued"].includes(r.status) && <button onClick={() => api(`/runs/${r.id}/cancel`, { method: "POST" }).then(() => s.openRun(r.id)).catch(s.fail)}>Cancel</button>}
      {r?.status === "interrupted" && <button className="primary" onClick={() => api(`/runs/${r.id}/resume`, { method: "POST" }).then(() => s.openRun(r.id)).catch(s.fail)}>Resume</button>}
      <NewScenario s={s} /></div>}
  </div>);
}

/** Step list driven only by stored checkpoints and streamed run events. */
function Activity({ s }: { s: Store }) {
  const r = s.run; if (!r) return null;
  const done = new Map<number, any>(r.steps.map((x: any) => [x.index, x]));
  let running = -1;
  for (const e of s.events) { if (e.type === "step.started") running = e.index!; if (e.type === "step.completed") { done.set(e.index!, { summary: e.summary, duration_ms: e.duration_ms }); if (running === e.index) running = -1; } }
  return (<div style={{ marginTop: 18 }}><div className="flex"><div className="ey">Run activity</div><span className="pill" role="status" data-testid="run-status">{r.status}{s.live ? " · live" : ""}</span></div>
    <ol className="steps" aria-label="Run steps">{r.plan.map((p: any, i: number) => { const d = done.get(i), st = d ? "done" : i === running ? "running" : "pending"; return (
      <li key={p.name} data-s={st}><span className="ic" aria-hidden="true">{d ? "✓" : st === "running" ? "▸" : "·"}</span>
        <span><b>{p.name}</b> <span className="tag">{p.role}</span><br /><span style={{ color: "var(--muted)" }}>{d ? `${d.summary} (${d.duration_ms.toFixed(1)} ms)` : st === "running" ? "running" : "not started"}</span></span></li>); })}</ol>
    {r.error && <div className="banner bad" role="alert">Run failed: {r.error}</div>}</div>);
}

function Ask({ s }: { s: Store }) {
  const r = s.run; const [q, setQ] = useState(""); const [busy, setBusy] = useState(false); const [ans, setAns] = useState<any>(null); const [pv, setPv] = useState<any>(null);
  const dlg = useRef<HTMLDialogElement>(null);
  useEffect(() => { setAns(null); }, [r?.id]);
  if (!r || r.status !== "completed") return null;
  const ask = async (text: string) => { setBusy(true); try { setAns(await api(`/runs/${r.id}/ask`, { body: { question: text } })); } catch (e) { s.fail(e); } finally { setBusy(false); } };
  const preview = async (p: any) => {
    const inputs = structuredClone(s.scenario.inputs);
    if (p.kind === "what_if") inputs.candidate.failures = p.value; else inputs[p.field] = p.value;
    try { setPv({ p, inputs, res: await api(`/scenarios/${s.scenario.id}/evaluate`, { body: { inputs } }) }); dlg.current?.showModal(); } catch (e) { s.fail(e); }
  };
  const sel = s.service ? ` Selected: ${s.service}.` : "";
  return (<div className="ask"><div className="ey">Ask SKYWARD</div>
    <p style={{ fontSize: ".88em" }}>About this run{s.brush ? `, window ${s.brush[0]}–${s.brush[1]}` : ""}.{sel} {s.me.workspace.mode === "assisted" && !s.me.provider.configured ? "Assisted mode has no model configured, so answers come from the offline workflow." : ""}</p>
    {s.can("ask") ? <>{r.suggested_questions.map((x: string) => <button key={x} className="q" disabled={busy} onClick={() => ask(x)}>{x}</button>)}
      <form className="rowx" style={{ marginTop: 8 }} onSubmit={(e) => { e.preventDefault(); if (q.trim().length > 2) ask(q); }}>
        <input aria-label="Your question" placeholder="Ask about this decision" value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} /><button disabled={busy}>Ask</button></form></>
      : <p>Your role cannot ask questions. Suggested questions and answers are available to owners, analysts and reviewers.</p>}
    {busy && <p role="status">Reading evidence…</p>}
    {ans && (<div className="answer" data-testid="answer" aria-live="polite"><small>{ans.actor === "fixed_workflow" ? "Offline rules" : ans.actor === "live_model" ? "Model answer" : "Replayed model answer"}{ans.fallback ? " · fallback: " + ans.fallback.reason : ""}</small>
      <p style={{ color: "var(--ink)" }}>{ans.text}</p>
      {ans.challenges?.length > 0 && <div className="banner bad"><b>Verifier challenged this answer:</b><ul>{ans.challenges.map((c: any, i: number) => <li key={i}>{c.detail}</li>)}</ul>{ans.verified_text && <p style={{ color: "var(--ink)" }}><b>Calculated:</b> {ans.verified_text}</p>}</div>}
      {ans.evidence?.length > 0 && <p>Evidence: {ans.evidence.map((e: any) => <button key={e.id} className="link" style={{ marginRight: 10 }} onClick={() => s.go("evidence", e.id)}>{e.label}</button>)}</p>}
      {ans.preview && <button onClick={() => preview(ans.preview)}>{ans.preview.label}</button>}</div>)}
    <dialog ref={dlg} aria-labelledby="pv-h">{pv && <><h2 id="pv-h">Preview: nothing is saved yet</h2><p>{pv.p.label}. {pv.res.summary}</p>
      <ResultTable table={pv.res.table} />
      <div className="rowx" style={{ marginTop: 14 }}>{s.can("write") && <button className="primary" onClick={async () => {
        try { await api(`/scenarios/${s.scenario.id}`, { method: "PUT", body: { inputs: pv.inputs } }); dlg.current?.close(); await s.refresh(); await s.startRun(false); } catch (e) { s.fail(e); } }}>Save to scenario and replay</button>}
        <button onClick={() => dlg.current?.close()}>Close without saving</button></div></>}</dialog>
  </div>);
}

function ResultTable({ table }: { table: string[][] }) {
  return (<div className="scroll"><table><thead><tr>{["Measure", "Baseline", "Candidate", "Decision"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
    <tbody>{table.map((r) => <tr key={r[0]}><th scope="row" style={{ background: "none", fontWeight: 500 }}>{r[0]}</th><td>{r[1]}</td><td>{r[2]}</td><td className="dec">{r[3]}</td></tr>)}</tbody></table></div>);
}

function Note({ s }: { s: Store }) {
  const r = s.run;
  if (!r?.result) return <><div className="ey">Decision note</div><h3>{r ? "Replay in progress" : "No replay yet"}</h3><p>{r ? "The decision appears when the review step completes." : "Run a replay to get a decision."}</p></>;
  const b = r.result.budget;
  return (<><div className="flex"><div className="ey">Decision note</div><Decision d={b.decision} /></div>
    <h3 data-testid="headline">{r.headline}</h3><p data-testid="summary">{r.summary}</p>
    {r.result.suggestion && <p style={{ marginTop: 8 }}><b>Suggestion (not applied):</b> {r.result.suggestion.text}</p>}
    {!r.result.completeness.complete && <div className="banner">Partial telemetry: {r.result.completeness.missing_buckets.length || "some"} bucket(s) missing. Advice and rollback criteria are withheld.</div>}</>);
}

function Editor({ s }: { s: Store }) {
  const sc = s.scenario; if (!sc) return null;
  const d = s.draft ?? sc.inputs, dirty = !!s.draft, tel = d.source === "telemetry";
  const set = (fn: (x: any) => void) => { const n = structuredClone(d); fn(n); s.setDraft(n); s.setWhatIf(null); };
  const num = (label: string, val: any, on: (v: string) => void, step = "1") => <label>{label}<input type="number" step={step} value={val} disabled={!s.can("write")} onChange={(e) => on(e.target.value)} /></label>;
  const body = () => { const n = structuredClone(d); if (tel) { n.candidate_replicas = Number(n.candidate_replicas); } else { n.requests = Number(n.requests); n.baseline.failures = Number(n.baseline.failures); n.candidate.failures = Number(n.candidate.failures); } return n; };
  return (<div className="panel"><div className="flex"><h2>Editable assumptions</h2>{dirty && <span className="pill warn">● Unsaved edits</span>}</div>
    <p>{tel ? "Change the proposed size or stress the recorded demand, then preview before saving." : "Change the recorded totals, then preview before saving."}</p>
    <div className="grid3" style={{ marginTop: 12 }}>
      {tel ? <>{num("Candidate replicas", d.candidate_replicas, (v) => set((n) => (n.candidate_replicas = v)))}
        {num("Demand multiplier", d.assumptions.spike_multiplier, (v) => set((n) => (n.assumptions.spike_multiplier = v || "1")), "0.05")}
        <label>Apply multiplier to<select value={d.assumptions.spike_from == null ? "all" : "win"} disabled={!s.can("write")} onChange={(e) => set((n) => { const w = e.target.value === "win" && s.brush; n.assumptions.spike_from = w ? s.brush![0] : null; n.assumptions.spike_to = w ? s.brush![1] : null; })}>
          <option value="all">whole window</option><option value="win" disabled={!s.brush}>{s.brush ? `brushed buckets ${s.brush[0]}–${s.brush[1]}` : "brushed window (brush first)"}</option></select></label></>
        : <>{num("Requests", d.requests, (v) => set((n) => (n.requests = v)))}{num("Candidate failures", d.candidate.failures, (v) => set((n) => (n.candidate.failures = v)))}
          {num("Candidate cost (USD)", d.candidate.cost, (v) => set((n) => (n.candidate.cost = v)), "0.01")}</>}
    </div>
    <div className="rowx" style={{ marginTop: 12 }}>
      <button disabled={!dirty} onClick={() => api(`/scenarios/${sc.id}/evaluate`, { body: { inputs: body() } }).then(s.setWhatIf).catch(s.fail)}>Preview what-if</button>
      {s.can("write") && <button className="primary" disabled={!dirty} onClick={async () => { try { await api(`/scenarios/${sc.id}`, { method: "PUT", body: { inputs: body() } }); s.setDraft(null); s.setWhatIf(null); await s.refresh(); await s.startRun(false); } catch (e) { s.fail(e); } }}>Save and replay</button>}
      <button disabled={!dirty} onClick={() => { s.setDraft(null); s.setWhatIf(null); }}>Discard edits</button>
    </div>
    {s.whatIf && <div className="banner" data-testid="whatif"><b>What-if (not saved):</b> {s.whatIf.headline}. {s.whatIf.summary}<ResultTable table={s.whatIf.table} /></div>}
  </div>);
}

function Inspector({ s }: { s: Store }) {
  const diff = (s.whatIf ?? s.run?.result)?.diff; if (!diff) return null;
  const cell = (v: any) => v == null ? <span style={{ color: "var(--muted)" }}>not set</span> : String(v);
  return (<div className="panel"><div className="flex"><h2>Configuration inspector</h2><span className="pill">Sandbox diff · never applied</span></div>
    <div className="scroll"><table style={{ marginTop: 12 }}><thead><tr><th scope="col">Setting</th><th scope="col">Existing</th><th scope="col">Proposed</th></tr></thead>
      <tbody>{diff.map((x: any) => <tr key={x.field} className={x.changed ? "changed" : ""}><th scope="row" style={{ background: "none", fontWeight: 500 }}><code>{x.field}</code>{x.changed && <span className="tag">changed</span>}{x.derived && <span className="tag">calculated</span>}</th>
        <td>{cell(x.baseline)}</td><td>{cell(x.candidate)}</td></tr>)}</tbody></table></div></div>);
}

export function Reliability({ s }: { s: Store }) {
  if (!s.scenarios.length) return <Empty s={s} />;
  const res = s.run?.result, bi = s.brushInfo;
  const cand = res?.buckets ? { service: s.scenario?.inputs.service, buckets: res.buckets.candidate } : null;
  return (<><ScenarioBar s={s} />
    <div className="layout">
      <div className="stack">
        <div className="panel"><div className="flex"><h2>Incident waterfall</h2><span className="pill">{res?.modeled ? "Observed + modeled" : "Evidence view"}</span></div>
          <p>Drag across the spike to see its share of the error budget and of spend.</p>
          <Waterfall lanes={s.wf.lanes} markers={s.wf.markers} candidate={cand} selected={s.service} brush={s.brush} onBrush={s.setBrush} />
          <div className="flex" style={{ marginTop: 10 }} aria-live="polite"><small>Selected window</small>
            <b data-testid="brush-info">{bi ? `${fmtTime(bi.from)} to ${fmtTime(bi.to)}: candidate ${bi.candidate.failures} failures = ${fmtPct(bi.candidate.budget_consumed_pct)} of budget (existing ${bi.baseline.failures} = ${fmtPct(bi.baseline.budget_consumed_pct)}); spend ${fmtUsd(bi.candidate.spend_usd)} vs ${fmtUsd(bi.baseline.spend_usd)}`
              : s.brush ? "calculating…" : res?.buckets ? "none: drag on the chart or use From / To" : "not available for totals-only scenarios"}</b></div>
          <h4 style={{ marginTop: 18 }}>Service topology</h4>
          <Topology topo={s.topo} selected={s.service} onSelect={s.setService} />
        </div>
        {res && <div className="panel"><div className="flex"><h2>Failure budget</h2><span className="pill">{res.modeled ? "Candidate is modeled" : "Recorded totals"}</span></div>
          <BudgetBlocks budget={res.budget} modeled={res.modeled} />
          <div className="flex" style={{ marginTop: 8 }}><small>Selected evidence</small><b>Cost · USD &nbsp;→&nbsp; {s.run.table[0][3]}</b></div></div>}
        <Editor s={s} /><Inspector s={s} />
      </div>
      <div className="panel"><Note s={s} /><Ask s={s} /><Activity s={s} /></div>
    </div></>);
}

export function ConfigDiff({ s }: { s: Store }) {
  const [n, setN] = useState(""); const [rep, setRep] = useState<any[]>([]);
  if (!s.scenarios.length) return <Empty s={s} />;
  const r = s.run, res = r?.result; if (!res) return <><ScenarioBar s={s} /><div className="panel"><Note s={s} /><Activity s={s} /></div></>;
  const tel = res.source === "telemetry";
  const replay = async () => { const inputs = structuredClone(s.scenario.inputs); if (tel) inputs.candidate_replicas = Number(n); else inputs.candidate.failures = Number(n);
    try { const x = await api(`/scenarios/${s.scenario.id}/evaluate`, { body: { inputs } }); setRep((p) => [{ n, b: x.budget }, ...p].slice(0, 6)); } catch (e) { s.fail(e); } };
  return (<><ScenarioBar s={s} /><div className="layout">
    <div className="stack">
      <div className="panel"><div className="flex"><h2>Configuration diff</h2><span className="pill">{r.table.length} records</span></div><div style={{ marginTop: 16 }}><ResultTable table={r.table} /></div>
        {res.notes.map((x: string) => <p key={x} style={{ marginTop: 8, fontSize: ".9em" }}>{x}</p>)}</div>
      <div className="panel"><h2>What would make the candidate pass?</h2>
        {res.suppressed ? <div className="banner">Advice withheld: telemetry is incomplete.</div> : <>
          <p>Boundary replays run with every replay; add your own below. Nothing here is saved.</p>
          <div className="scroll"><table style={{ marginTop: 10 }} data-testid="boundary"><thead><tr><th scope="col">{tel ? "Replicas" : "Candidate failures"}</th><th scope="col">{tel ? "Modeled failures" : "Meets target"}</th><th scope="col">{tel ? "At 1.2× demand" : "Allowance"}</th><th scope="col">Outcome</th></tr></thead><tbody>
            {tel ? res.stress.map((x: any) => <tr key={x.replicas}><td>{x.replicas}</td><td>{x.failures}</td><td>{x.failures_at_1_2x_demand} ({x.decision_at_1_2x_demand})</td><td className="dec">{ICON[x.decision]} {x.decision}</td></tr>)
              : res.boundary.map((x: any) => <tr key={x.failures}><td>{x.failures}</td><td>{x.meets_target ? "yes" : "no"}</td><td>{res.budget.allowed}</td><td className="dec">{ICON[x.decision]} {x.decision}</td></tr>)}
            {rep.map((x, i) => <tr key={i}><td>{x.n} <span className="tag">your replay</span></td><td>{tel ? x.b.candidate.failures : x.b.candidate.meets_target ? "yes" : "no"}</td><td>{tel ? "not run" : x.b.allowed}</td><td className="dec">{ICON[x.b.decision]} {x.b.decision}</td></tr>)}
          </tbody></table></div>
          <form className="rowx" style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); if (n !== "") replay(); }}>
            <label>{tel ? "Replay with replicas" : "Replay with candidate failures"}<input type="number" min={tel ? 1 : 0} value={n} onChange={(e) => setN(e.target.value)} /></label><button style={{ alignSelf: "end" }}>Replay what-if</button></form></>}
      </div>
      {res.options?.options && !res.suppressed && <div className="panel"><h2>Smaller configurations considered</h2>
        <div className="scroll"><table style={{ marginTop: 10 }}><thead><tr><th scope="col">Option</th><th scope="col">Failures{tel ? " (modeled)" : ""}</th><th scope="col">Cost</th><th scope="col">Outcome</th></tr></thead><tbody>
          {res.options.options.map((o: any) => <tr key={o.label}><td>{o.label}</td><td>{o.failures}</td><td>{fmtUsd(o.cost)}</td><td className="dec">{ICON[o.decision]} {o.decision}</td></tr>)}</tbody></table></div></div>}
      <Inspector s={s} />
    </div>
    <div className="panel"><Note s={s} />
      <div className="kv" style={{ marginTop: 14 }}><span>Success</span><span>{r.table[2][3]}</span></div><div className="kv"><span>Budget left</span><span>{r.table[3][3]}</span></div>
      {res.cost.baseline.items.length > 0 && <><h4 style={{ marginTop: 16 }}>Itemised cost (modeled)</h4>
        <DataTable caption="Cost items" head={["Option", "SKU", "Quantity", "Unit price", "Amount"]} rows={(["baseline", "candidate"] as const).flatMap((k) => res.cost[k].items.map((i: any) => [k, i.sku, i.quantity, fmtUsd(i.unit_price_usd), fmtUsd(i.amount_usd)]))} /></>}
      {res.hypotheses?.hypotheses?.length > 0 && <><h4 style={{ marginTop: 16 }}>Ranked hypotheses</h4>{res.hypotheses.hypotheses.map((h: any) => <div className="kv" key={h.id} style={{ display: "block" }}><b>{h.title}</b> <span className="tag">score {h.score}</span><p style={{ fontSize: ".9em" }}>For: {h.evidence}. Against: {h.counterevidence}.</p></div>)}</>}
    </div></div></>);
}

export function Review({ s }: { s: Store }) {
  const r = s.run; const [p, setP] = useState<any>(null); const [note, setNote] = useState(""); const [hist, setHist] = useState<any[]>([]); const [ev, setEv] = useState<any[]>([]);
  const pid = r?.result?.proposal_id;
  const load = () => { if (pid) { api(`/proposals/${pid}`).then(setP).catch(s.fail); api(`/runs/${r.id}/evidence`).then(setEv).catch(s.fail); } api("/reviews").then(setHist).catch(s.fail); };
  useEffect(() => { setP(null); load(); }, [pid, s.presenter]);  // eslint-disable-line
  if (!s.scenarios.length) return <Empty s={s} />;
  const decide = async (action: string) => { try { await api(`/proposals/${pid}/approvals`, { body: { action, input_hash: p.input_hash, note } }); setNote(""); load(); s.notify("Review recorded."); } catch (e) { s.fail(e); load(); } };
  const last = p?.approvals.at(-1);
  return (<><ScenarioBar s={s} /><div className="layout">
    <div className="stack"><div className="panel"><div className="flex"><h2>Change review</h2><span className="pill" data-testid="review-state">{last ? `Review: ${last.state}` : "Draft · awaiting review"}</span></div>
      {!r?.result ? <div style={{ marginTop: 14 }}><Note s={s} /></div> : <div className="sheet" data-testid="sheet">
        <Note s={s} />
        {r.table.map((row: string[]) => <div className="kv" key={row[0]}><span>{row[0]}</span><span>{row[3]}</span></div>)}
        <h4 style={{ marginTop: 16 }}>Evidence</h4>
        <p>{ev.filter((e) => e.kind !== "decision").slice(0, 8).map((e) => <button key={e.id} className="link" style={{ marginRight: 12 }} onClick={() => s.go("evidence", e.id)}>{e.label}{e.modeled ? " (modeled)" : ""}</button>)}</p>
        <h4 style={{ marginTop: 16 }}>Rollback criteria</h4>
        {r.result.rollback.length ? <ul>{r.result.rollback.map((x: any) => <li key={x.id}><b>{x.id}</b> {x.text}</li>)}</ul> : <p>Withheld: no conclusion was reached.</p>}
      </div>}
      {p && <div style={{ marginTop: 18 }}><h4>Human review</h4>
        {!p.current && <div className="banner">Stale: inputs changed after this proposal was computed. Replay before reviewing.</div>}
        {p.approvals.length === 0 && <p>No human decision recorded yet.</p>}
        {p.approvals.map((a: any) => <div className="kv" key={a.id}><span>{a.action === "approve_change" ? "Approved" : "Rejected"} by {a.reviewer} · {fmtDate(a.created_at)}{a.note ? ` · “${a.note}”` : ""}</span><span>{a.state}{a.state === "approved" || a.state === "rejected" ? ` until ${fmtDate(a.expires_at)}` : ""}</span></div>)}
        {s.can("review") ? <div className="noprint" style={{ marginTop: 10 }}><label>Review note<input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="rowx" style={{ marginTop: 10 }}><button className="primary" disabled={!p.current} onClick={() => decide(p.engine_decision === "accept" ? "approve_change" : "reject_change")}>{p.engine_decision === "accept" ? "Approve change" : "Confirm rejection"}</button>
            <button disabled={!p.current || p.engine_decision === "inconclusive"} onClick={() => decide(p.engine_decision === "accept" ? "reject_change" : "approve_change")}>{p.engine_decision === "accept" ? "Reject anyway" : "Approve anyway"}</button></div>
          <p style={{ fontSize: ".86em", marginTop: 6 }}>Bound to these inputs ({p.input_hash.slice(0, 10)}…). It becomes stale if the data changes and expires on its own.</p></div>
          : <p>Your role ({s.me.user.role}) cannot record a review.</p>}</div>}
      {r?.status === "completed" && <div className="noprint" style={{ marginTop: 18 }}><h4>Export for the meeting</h4><div className="rowx">
        {["md", "html", "csv", "json"].map((f) => <button key={f} data-testid={"export-" + f} onClick={() => download(r.id, f, s.themeDraft.preset).catch(s.fail)}>Download .{f}</button>)}<button onClick={() => print()}>Print</button></div>
        <p style={{ fontSize: ".86em", marginTop: 6 }}>{s.presenter || ["viewer", "presenter"].includes(s.me.user.role) ? "Presenter copy: infrastructure identifiers and reviewer names are hidden by the server." : "Internal copy. Switch on Presenter for an external copy."}</p></div>}
    </div>
    <div className="panel"><h2>Review history</h2>{hist.length === 0 ? <p>No reviews yet.</p> : hist.map((h) => <div className="kv" key={h.proposal_id}><button className="link" onClick={() => s.openRun(h.run_id).catch(s.fail)}>{h.title} · {fmtDate(h.created_at)}</button><span>{ICON[h.engine_decision]} {h.engine_decision} · {h.state}</span></div>)}</div></div>
    <div className="panel noprint"><Studio saved={s.saved} draft={s.themeDraft} setDraft={s.setThemeDraft} keep={s.keepTheme} wsDefault={validate(s.me.theme.workspace_default).ok ? s.me.theme.workspace_default : null} canAdmin={s.can("admin")} notify={s.notify} /></div>
  </div></>);
}

export function Runs({ s }: { s: Store }) {
  if (!s.runs.length) return <div className="panel" style={{ marginTop: 20 }}><h2>No saved runs</h2><p>Every replay is kept here with its inputs, so you can see what changed since the last decision.</p></div>;
  const byScenario: Record<string, any[]> = {}; s.runs.forEach((r) => (byScenario[r.scenario_id] ??= []).push(r));
  return (<div className="panel" style={{ marginTop: 20 }}><h2>Saved runs</h2><div className="scroll"><table style={{ marginTop: 12 }}><thead><tr>{["Scenario", "Started", "Status", "Outcome", "Mode", "Since previous run", ""].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
    <tbody>{s.runs.map((r) => { const l = byScenario[r.scenario_id], prev = l[l.indexOf(r) + 1];
      const delta = !prev ? "first run" : prev.input_hash === r.input_hash ? "same inputs" : prev.decision !== r.decision ? `inputs changed: ${prev.decision ?? "none"} → ${r.decision ?? "none"}` : "inputs changed, same outcome";
      return (<tr key={r.id} className={s.run?.id === r.id ? "changed" : ""}><td>{r.scenario}</td><td>{fmtDate(r.created_at)}</td><td>{r.status}</td><td className="dec">{r.decision ? `${ICON[r.decision]} ${r.decision}` : "none"}</td><td>{r.mode}</td><td>{delta}</td>
        <td><button onClick={() => s.openRun(r.id).then(() => s.go("reliability")).catch(s.fail)}>Open</button></td></tr>); })}</tbody></table></div></div>);
}

export function Evidence({ s }: { s: Store }) {
  const r = s.run; const [ev, setEv] = useState<any[]>([]); const [tr, setTr] = useState<any>(null);
  useEffect(() => { if (r) { api(`/runs/${r.id}/evidence`).then(setEv).catch(s.fail); api(`/runs/${r.id}/trace`).then(setTr).catch(s.fail); } }, [r?.id, r?.status, s.presenter]);  // eslint-disable-line
  useEffect(() => { if (s.focus) document.getElementById("ev-" + s.focus)?.scrollIntoView({ block: "center" }); }, [s.focus, ev]);
  if (!r) return <div className="panel" style={{ marginTop: 20 }}><h2>No evidence yet</h2><p>Evidence is recorded when a replay completes.</p></div>;
  const KIND: Record<string, string> = { observed: "Observed fact", calculated: "Calculated", suggestion: "Suggestion", decision: "Human decision" };
  return (<div className="stack" style={{ marginTop: 20 }}>
    <div className="panel"><h2>Evidence for run {r.id.slice(0, 8)}</h2><p>Observed facts, calculated results, suggestions and human decisions are kept apart.</p>
      <div className="scroll"><table style={{ marginTop: 12 }}><thead><tr>{["Type", "Item", "Value", "How it was obtained"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{ev.map((e) => <tr key={e.id} id={"ev-" + e.id} className={s.focus === e.id ? "changed" : ""}><td>{KIND[e.kind]}{e.modeled && <span className="tag">modeled</span>}</td><td>{e.label}</td>
          <td><b>{typeof e.value === "object" ? e.value.text : String(e.value)}</b> {e.unit}</td><td>{e.source}</td></tr>)}</tbody></table></div></div>
    {tr && <div className="panel"><h2>Trace</h2><p>What each role decided and which tool it used. Model reasoning is never stored or shown.</p>
      <div className="scroll"><table style={{ marginTop: 12 }}><thead><tr>{["#", "Role", "Actor", "Decision", "Tool", "Parameters", "ms", "Cost"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{tr.entries.map((t: any, i: number) => <tr key={i}><td>{t.ask_id ? "ask " : ""}{t.seq}</td><td>{t.role}</td><td>{t.actor.replace("_", " ")}</td><td>{t.decision}</td><td>{t.tool ? <code>{t.tool}</code> : ""}</td>
          <td><code>{JSON.stringify(t.params)}</code></td><td>{t.duration_ms.toFixed(1)}</td><td>{t.cost_usd == null ? "unknown" : "$" + t.cost_usd}</td></tr>)}</tbody></table></div></div>}
  </div>);
}

export function Imports({ s }: { s: Store }) {
  const [list, setList] = useState<any[]>([]); const [cur, setCur] = useState<any>(null); const [kind, setKind] = useState("telemetry"); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<{ id: string; key: string; val: string } | null>(null);
  const load = () => api("/imports").then(setList).catch(s.fail);
  useEffect(() => { load(); }, []);  // eslint-disable-line
  const op = async (o: string) => { try { const r = await api(`/imports/${cur.id}/${o}`, { method: "POST" }); s.notify(`${o}: ${r.records} record(s)` + (r.effects.stale_approvals.length ? `; ${r.effects.stale_approvals.length} approval(s) now stale` : "")); setCur(await api(`/imports/${cur.id}`)); load(); s.refresh(); } catch (e) { s.fail(e); } };
  const REQ: Record<string, string> = { telemetry: "service, timestamp, requests, failures (+ cpu_pct, peak_rpm)", deploy_markers: "service, timestamp, version (+ note)", dependencies: "source, target", resource_limits: "service, config, replicas, capacity_per_replica", prices: "sku, unit, price, currency, valid_from (+ valid_to)", fx_rates: "currency, usd_per_unit, valid_from (+ valid_to)" };
  return (<div className="layout" style={{ marginTop: 20 }}>
    <div className="panel"><h2>Import read-only exports</h2><p>CSV or JSON. Files are previewed first; nothing is used until you commit, and a commit can be reverted.</p>
      {s.can("write") ? <form className="rowx" style={{ marginTop: 12 }} onSubmit={async (e) => { e.preventDefault(); const f = (e.currentTarget.elements.namedItem("file") as HTMLInputElement).files?.[0]; if (!f) return; setErr(""); setBusy(true);
        const fd = new FormData(); fd.append("kind", kind); fd.append("file", f);
        try { setCur(await api("/imports/preview", { form: fd })); load(); } catch (x: any) { setErr(x.detail); } finally { setBusy(false); } }}>
        <label>Kind<select value={kind} onChange={(e) => setKind(e.target.value)}>{Object.keys(REQ).map((k) => <option key={k}>{k}</option>)}</select></label>
        <label style={{ flex: 1 }}>File<input name="file" type="file" accept=".csv,.json,text/csv,application/json" required /></label><button className="primary" style={{ alignSelf: "end" }} disabled={busy}>Preview</button></form>
        : <div className="banner">Denied: your role ({s.me.user.role}) cannot import. You can still inspect existing imports.</div>}
      <p style={{ fontSize: ".86em", marginTop: 6 }}>Required columns for {kind}: <code>{REQ[kind]}</code>. Timestamps need a timezone offset. Secret-looking values are masked on arrival.</p>
      {busy && <p role="status">Parsing…</p>}{err && <div className="banner bad" role="alert">{err}</div>}
      {cur && <div style={{ marginTop: 16 }}><div className="flex"><h4>{cur.filename} <span className="tag">{cur.status}</span> <span className="tag">transform v{cur.transform_version}</span></h4>
        <span>{cur.summary.accepted} accepted · {cur.summary.rejected} rejected · {cur.summary.duplicate} duplicate · {cur.summary.corrected} corrected</span></div>
        {s.can("write") && <div className="rowx" style={{ margin: "10px 0" }}><button className="primary" disabled={cur.status === "committed"} onClick={() => op("commit")}>Commit accepted rows</button>
          <button disabled={cur.status !== "committed"} onClick={() => op("revert")}>Revert</button><button disabled={cur.status !== "committed"} onClick={() => op("reprocess")}>Reprocess</button></div>}
        <div className="scroll" style={{ maxHeight: 420, overflowY: "auto" }}><table><thead><tr><th scope="col">Row</th><th scope="col">Status</th><th scope="col">Data</th><th scope="col">Reason</th><th /></tr></thead>
          <tbody>{cur.rows.map((r: any) => <tr key={r.id} className={r.status !== "accepted" ? "changed" : ""}><td>{r.row_no}</td><td>{r.status === "accepted" ? "✓ accepted" : r.status === "duplicate" ? "⧉ duplicate" : "✕ rejected"}</td>
            <td><code>{JSON.stringify({ ...r.raw, ...(r.corrected || {}) })}</code>{r.corrected && <span className="tag">corrected</span>}</td><td>{r.reason}</td>
            <td>{s.can("write") && cur.status !== "committed" && r.status !== "accepted" && <button onClick={() => setEdit({ id: r.id, key: Object.keys(r.raw)[1] ?? "", val: "" })}>Correct</button>}</td></tr>)}</tbody></table></div>
        {edit && <form className="rowx" style={{ marginTop: 10 }} onSubmit={async (e) => { e.preventDefault(); try { setCur(await api(`/imports/${cur.id}/rows/${edit.id}`, { method: "PATCH", body: { corrected: { [edit.key]: edit.val } } })); setEdit(null); } catch (x) { s.fail(x); } }}>
          <label>Field<select value={edit.key} onChange={(e) => setEdit({ ...edit, key: e.target.value })}>{Object.keys(cur.rows.find((r: any) => r.id === edit.id).raw).map((k) => <option key={k}>{k}</option>)}</select></label>
          <label style={{ flex: 1 }}>Corrected value<input value={edit.val} onChange={(e) => setEdit({ ...edit, val: e.target.value })} /></label><button className="primary" style={{ alignSelf: "end" }}>Apply correction</button><button type="button" style={{ alignSelf: "end" }} onClick={() => setEdit(null)}>Cancel</button></form>}
      </div>}
    </div>
    <div className="panel"><h2>Imports</h2>{list.length === 0 ? <p>None yet.</p> : list.map((i) => <div className="kv" key={i.id}><button className="link" onClick={() => api(`/imports/${i.id}`).then(setCur).catch(s.fail)}>{i.kind} · {i.filename}</button><span>{i.status} · {i.summary.accepted}/{i.summary.accepted + i.summary.rejected + i.summary.duplicate}</span></div>)}</div>
  </div>);
}

export function Settings({ s, setSess }: { s: Store; setSess: (x: Session | null) => void }) {
  const [members, setMembers] = useState<any[]>([]); const [nm, setNm] = useState(""); const [role, setRole] = useState("reviewer"); const [made, setMade] = useState<Session | null>(null);
  const admin = s.can("admin");
  useEffect(() => { if (admin) api("/members").then(setMembers).catch(s.fail); }, [admin, made]);  // eslint-disable-line
  const allow: string[] = s.me.workspace.policy.allow ?? [];
  return (<div className="grid2" style={{ marginTop: 20 }}>
    <div className="stack">
      <div className="panel"><h2>Operating mode</h2>{s.me.modes.map((m: any) => (<label key={m.id} className="rowx" style={{ margin: "12px 0", alignItems: "flex-start", flexWrap: "nowrap" }}>
        <input type="radio" name="mode" checked={s.me.workspace.mode === m.id} disabled={!admin} onChange={async () => { try { const r = await api("/workspace/mode", { method: "PUT", body: { mode: m.id } }); s.notify(`Mode: ${r.mode}. ${r.preserved.runs} run(s) kept; ${r.rechecked.length} approval(s) need attention.`); await s.refresh(); } catch (e) { s.fail(e); } }} />
        <span><b style={{ color: "var(--ink)" }}>{m.id}</b> {!m.available && <span className="tag">unavailable</span>}<br />{m.detail}</span></label>))}
        <h4 style={{ marginTop: 10 }}>Bounded automation allowlist</h4>
        {[["auto_rerun_on_change", "Replay automatically when inputs change"], ["auto_revoke_stale_approvals", "Revoke approvals that became stale"]].map(([k, label]) => (
          <label key={k} className="rowx" style={{ margin: "8px 0", flexWrap: "nowrap" }}><input type="checkbox" checked={allow.includes(k)} disabled={!admin} onChange={async (e) => { try { await api("/workspace/policy", { method: "PUT", body: { allow: e.target.checked ? [...allow, k] : allow.filter((x) => x !== k) } }); await s.refresh(); } catch (x) { s.fail(x); } }} /><span>{label}</span></label>))}
        <p style={{ fontSize: ".86em" }}>Only these internal, reversible steps can run on their own, and only in bounded mode. Automation never approves a change and never touches cloud resources.</p>
        <p style={{ fontSize: ".86em" }}>Model provider: {s.me.provider.provider}. {s.me.provider.detail}.</p></div>
      {admin && <div className="panel"><h2>Members</h2>{members.map((m) => <div className="kv" key={m.id}><span>{m.name}</span><span>{m.role}</span></div>)}
        <form className="rowx" style={{ marginTop: 12 }} onSubmit={async (e) => { e.preventDefault(); try { setMade(await api("/members", { body: { name: nm, role } })); setNm(""); } catch (x) { s.fail(x); } }}>
          <label style={{ flex: 1 }}>Name<input value={nm} required maxLength={80} onChange={(e) => setNm(e.target.value)} /></label>
          <label>Role<select value={role} onChange={(e) => setRole(e.target.value)}>{["analyst", "reviewer", "viewer", "presenter", "owner"].map((r) => <option key={r}>{r}</option>)}</select></label><button style={{ alignSelf: "end" }}>Add member</button></form>
        {made && <div className="banner ok">Access token for {made.user.name} (shown once): <code>{made.token}</code>
          <div className="rowx" style={{ marginTop: 8 }}><button onClick={() => { addSession(made); setSess(made); setMade(null); }}>Switch to this member</button><button onClick={() => setMade(null)}>Dismiss</button></div></div>}</div>}
      {admin && <div className="panel"><h2>Reset</h2><p>{s.me.workspace.kind === "demo" ? "Restores the demo to its starting data and replays it." : "Removes all imports, scenarios and runs from this workspace. No sample data is added."}</p>
        <button style={{ marginTop: 10 }} data-testid="reset" onClick={async () => { if (!confirm("Reset this workspace? Imports, scenarios, runs and reviews will be removed.")) return; try { await api("/workspace/reset", { method: "POST" }); await s.reboot(); s.notify("Workspace reset."); } catch (e) { s.fail(e); } }}>Reset workspace</button></div>}
    </div>
    <div className="panel"><Studio saved={s.saved} draft={s.themeDraft} setDraft={s.setThemeDraft} keep={s.keepTheme} wsDefault={validate(s.me.theme.workspace_default).ok ? s.me.theme.workspace_default : null} canAdmin={admin} notify={s.notify} /></div>
  </div>);
}
