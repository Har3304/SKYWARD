import { useRef, useState } from "react";
import { fmtTime } from "./api";

const A = "var(--accent)", K = "var(--ink)", C = "var(--card)", M = "var(--muted)", BAD = "var(--bad)";

export function Logo() {
  return (<svg width="36" height="36" viewBox="0 0 40 40" aria-hidden="true">
    {[0, 1, 2].map((i) => <rect key={i} x={4 + i * 6} y={4 + i * 6} width={32 - 12 * i} height={32 - 12 * i} rx="3" transform={`rotate(${54 + i * 12} 20 20)`} fill="none" stroke={A} strokeWidth="2.4" />)}
  </svg>);
}

export function DataTable({ caption, head, rows }: { caption: string; head: string[]; rows: (string | number)[][] }) {
  const [open, setOpen] = useState(false);
  return (<div>
    <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} data table</button>
    {open && <div className="scroll"><table><caption className="sr">{caption}</caption>
      <thead><tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table></div>}
  </div>);
}

/** One block per failed request. Blocks past the allowance are hatched and marked, so colour is not the only cue. */
export function BudgetBlocks({ budget, modeled }: { budget: any; modeled: boolean }) {
  const allowed = budget.allowed, mx = Math.max(budget.baseline.failures, budget.candidate.failures, allowed);
  const n = Math.max(Math.ceil(allowed * 1.5), mx, 1), blocks = n <= 40;
  const W = 820, x0 = 164, span = 600, step = span / n, bw = Math.max(2, step * 0.76);
  const rowsD = [["Baseline", budget.baseline], [modeled ? "Candidate (modeled)" : "Candidate", budget.candidate]] as const;
  const lineX = x0 + allowed * step - (step - bw) / 2;
  return (<div>
    <div className="canvas"><svg viewBox={`0 0 ${W} 236`} role="img" aria-label={`Failure budget: ${allowed} failures allowed. Baseline ${budget.baseline.failures}, candidate ${budget.candidate.failures}.`}>
      <defs><pattern id="over" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill={K} /><rect width="2.4" height="6" fill={C} /></pattern></defs>
      {rowsD.map(([name, o], j) => { const y = 78 + j * 84; return (<g key={name}>
        <text x="80" y={y + 5} fill={K} textAnchor="middle" fontWeight="550" fontSize="15">{name}</text>
        {blocks ? Array.from({ length: n }, (_, i) => (
          <rect className="blk" key={i} x={x0 + step * i} y={y - 20} width={bw} height="40" rx="6" stroke={i < o.failures ? (i < allowed ? A : K) : M}
            fill={i < o.failures ? (i < allowed ? A : "url(#over)") : C} />))
          : (<><rect x={x0} y={y - 16} width={span} height="32" rx="6" fill={C} stroke={M} />
            <rect className="blk" x={x0} y={y - 16} width={span * Math.min(o.failures, allowed) / n} height="32" rx="6" fill={A} />
            {o.failures > allowed && <rect className="blk" x={x0 + span * allowed / n} y={y - 16} width={span * (o.failures - allowed) / n} height="32" fill="url(#over)" stroke={K} />}</>)}
        <text x="790" y={y + 6} fill={K} textAnchor="middle" fontWeight="550" fontSize="20">{o.failures}</text>
        {o.failures > allowed && <text x="790" y={y + 26} fill={BAD} textAnchor="middle" fontSize="12" fontWeight="600">over by {o.failures - allowed}</text>}
      </g>); })}
      <path d={`M${lineX} 40V204`} stroke={A} strokeWidth="2" strokeDasharray="4 4" />
      <text x={Math.min(Math.max(lineX, 60), 760)} y="28" fill={A} textAnchor="middle" fontWeight="550" fontSize="14">{allowed} allowed</text>
      <text x="410" y="226" fill={M} textAnchor="middle" fontSize="13">{blocks ? "One block is one failed request. Hatched blocks exceed the allowance." : "Bar length is failed requests. The hatched part exceeds the allowance."}</text>
    </svg></div>
    <DataTable caption="Failure budget" head={["Option", "Failures", "Allowed", "Budget left", "Success"]}
      rows={rowsD.map(([nm, o]) => [nm, o.failures, allowed, o.budget_left, o.success_pct + "%"])} />
  </div>);
}

type Lane = { service: string; buckets: { ts: string; requests: number; failures: number }[] };

/** Incident waterfall. Drag across buckets (or use the From/To selectors) to brush a window. */
export function Waterfall({ lanes, markers, candidate, selected, brush, onBrush }: {
  lanes: Lane[]; markers: { service: string; ts: string; version: string }[]; candidate: { service: string; buckets: any[] } | null;
  selected: string | null; brush: [number, number] | null; onBrush: (b: [number, number] | null) => void;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<[number, number] | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; t: string } | null>(null);
  const axis = candidate?.buckets.map((b) => b.ts) ?? lanes[0]?.buckets.map((b) => b.ts) ?? [];
  if (!axis.length) return <p>No telemetry imported yet. Import telemetry to see the incident waterfall.</p>;
  const all: (Lane & { modeled?: boolean })[] = [...lanes];
  if (candidate) all.splice(all.findIndex((l) => l.service === candidate.service) + 1, 0,
    { service: candidate.service + " candidate", modeled: true, buckets: candidate.buckets.map((b) => ({ ts: b.ts, requests: b.demand, failures: b.failures })) });
  const W = 820, x0 = 176, span = 620, bw = span / axis.length, lh = 40, H = 34 + all.length * lh + 26;
  const maxReq = Math.max(...all.flatMap((l) => l.buckets.map((b) => b.requests)), 1);
  const idx = (e: React.PointerEvent) => { const r = ref.current!.getBoundingClientRect(); return Math.min(axis.length - 1, Math.max(0, Math.floor(((e.clientX - r.left) / r.width * W - x0) / bw))); };
  const sel = drag ?? brush;
  return (<div className="rel">
    <div className="canvas"><svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Incident waterfall: requests and failures per service and hour"
      onPointerDown={(e) => { if (e.pointerType === "mouse" && e.button !== 0) return; const i = idx(e); setDrag([i, i]); (e.target as Element).setPointerCapture?.(e.pointerId); }}
      onPointerMove={(e) => { if (drag) setDrag([drag[0], idx(e)]); }}
      onPointerUp={() => { if (drag) { onBrush([Math.min(...drag), Math.max(...drag)]); setDrag(null); } }}
      onPointerLeave={() => setTip(null)} style={{ cursor: "crosshair" }}>
      {sel && <rect x={x0 + Math.min(...sel) * bw} y="22" width={(Math.abs(sel[1] - sel[0]) + 1) * bw} height={H - 46} fill="var(--wash)" stroke={A} strokeWidth="2" rx="4" data-testid="brush-rect" />}
      {all.map((l, j) => { const y = 34 + j * lh, on = selected && l.service.startsWith(selected); return (<g key={l.service} opacity={selected && !on ? 0.45 : 1}>
        <text x="8" y={y + 22} fill={l.modeled ? A : K} fontSize="13" fontWeight={on ? 700 : 500}>{l.modeled ? "↳ candidate (modeled)" : l.service}</text>
        {l.buckets.map((b) => { const i = axis.indexOf(b.ts); if (i < 0) return null; const h = 4 + 26 * b.requests / maxReq; return (<g key={b.ts}
          onPointerEnter={(e) => { const r = ref.current!.getBoundingClientRect(); setTip({ x: e.clientX - r.left, y: e.clientY - r.top, t: `${l.service} ${fmtTime(b.ts)}: ${b.requests.toLocaleString()} requests, ${b.failures} failed` }); }}>
          <rect className="blk" x={x0 + i * bw + 2} y={y + 32 - h} width={bw - 4} height={h} rx="2" fill={l.modeled ? "none" : "var(--chart-2)"} stroke={l.modeled ? A : "none"} strokeDasharray={l.modeled ? "3 2" : ""} opacity={l.modeled ? 1 : 0.55} />
          {b.failures > 0 && (<g><path d={`M${x0 + i * bw + bw / 2} ${y + 4}l8 8l-8 8l-8-8z`} fill={BAD} stroke={C} />
            <text x={x0 + i * bw + bw / 2} y={y + 16} textAnchor="middle" fontSize="10" fontWeight="700" fill={C}>{b.failures > 99 ? "!" : b.failures}</text></g>)}
        </g>); })}
      </g>); })}
      {markers.map((m) => { const i = axis.indexOf(m.ts), j = all.findIndex((l) => l.service === m.service); if (i < 0 || j < 0) return null; const x = x0 + i * bw; return (
        <g key={m.service + m.ts}><path d={`M${x} ${34 + j * lh}v${lh - 4}`} stroke={K} strokeWidth="1.5" strokeDasharray="3 3" />
          <path d={`M${x - 5} ${34 + j * lh}h10l-5 7z`} fill={K} /><title>{`${m.service} deployed ${m.version} at ${fmtTime(m.ts)}`}</title></g>); })}
      {axis.map((t, i) => (i % Math.ceil(axis.length / 10) === 0) && <text key={t} x={x0 + i * bw + bw / 2} y={H - 8} textAnchor="middle" fontSize="11" fill={M}>{t.slice(11, 16)}</text>)}
      <text x="8" y="16" fontSize="11" fill={M}>Bar: requests. Diamond: failed requests. Triangle: deployment.</text>
    </svg></div>
    {tip && <div className="tip" style={{ left: tip.x, top: tip.y }}>{tip.t}</div>}
    <div className="rowx" role="group" aria-label="Brush window">
      <label>From<select aria-label="Brush from" value={brush ? brush[0] : ""} onChange={(e) => { const v = +e.target.value; onBrush([v, Math.max(v, brush ? brush[1] : v)]); }}>
        <option value="" disabled>select</option>{axis.map((t, i) => <option key={t} value={i}>{t.slice(11, 16)}</option>)}</select></label>
      <label>To<select aria-label="Brush to" value={brush ? brush[1] : ""} onChange={(e) => { const v = +e.target.value; onBrush([Math.min(v, brush ? brush[0] : v), v]); }}>
        <option value="" disabled>select</option>{axis.map((t, i) => <option key={t} value={i}>{t.slice(11, 16)}</option>)}</select></label>
      <button onClick={() => onBrush(null)} disabled={!brush} style={{ alignSelf: "end" }}>Clear window</button>
    </div>
    <DataTable caption="Waterfall data" head={["Service", "Hour (UTC)", "Requests", "Failures"]}
      rows={all.flatMap((l) => l.buckets.map((b) => [l.service + (l.modeled ? " (modeled)" : ""), b.ts.slice(11, 16), b.requests, b.failures]))} />
  </div>);
}

export function Topology({ topo, selected, onSelect }: { topo: { nodes: any[]; edges: any[] }; selected: string | null; onSelect: (s: string | null) => void }) {
  if (!topo.nodes.length) return <p>No services yet. Import dependencies or telemetry.</p>;
  const depth: Record<string, number> = {};
  topo.nodes.forEach((n) => (depth[n.id] = 0));
  for (let k = 0; k < topo.nodes.length; k++) topo.edges.forEach((e) => { depth[e.target] = Math.max(depth[e.target], depth[e.source] + 1); });
  const cols = Math.max(...Object.values(depth)) + 1, per: Record<number, number> = {}, pos: Record<string, [number, number]> = {};
  const rowsN = Math.max(...Array.from({ length: cols }, (_, d) => topo.nodes.filter((n) => depth[n.id] === d).length));
  const W = 820, H = 30 + rowsN * 76, cw = W / cols;
  topo.nodes.forEach((n) => { const d = depth[n.id]; per[d] = (per[d] || 0) + 1; pos[n.id] = [cw * d + cw / 2, 52 + (per[d] - 1) * 76]; });
  const bw = Math.min(200, cw - 40);
  return (<div className="canvas"><svg viewBox={`0 0 ${W} ${H}`} aria-label="Service topology">
    {topo.edges.map((e) => { const [x1, y1] = pos[e.source], [x2, y2] = pos[e.target]; return (
      <g key={e.source + e.target}><path d={`M${x1 + bw / 2} ${y1}C${(x1 + x2) / 2} ${y1} ${(x1 + x2) / 2} ${y2} ${x2 - bw / 2 - 8} ${y2}`} stroke={M} strokeWidth="2" fill="none" />
        <path d={`M${x2 - bw / 2 - 9} ${y2 - 5}l9 5l-9 5z`} fill={M} /></g>); })}
    {topo.nodes.map((n) => { const [x, y] = pos[n.id], on = selected === n.id; return (
      <g key={n.id} role="button" tabIndex={0} aria-pressed={on} aria-label={`${n.id}: ${n.failures} failed of ${n.requests} requests. ${on ? "Selected" : "Select"}`}
        onClick={() => onSelect(on ? null : n.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(on ? null : n.id); } }} style={{ cursor: "pointer" }}>
        <rect x={x - bw / 2} y={y - 28} width={bw} height="56" rx="8" fill={on ? "var(--wash)" : C} stroke={A} strokeWidth={on ? 3.5 : 1.2} />
        <text x={x} y={y - 4} textAnchor="middle" fill={K} fontSize="15" fontWeight="600">{n.id}</text>
        <text x={x} y={y + 16} textAnchor="middle" fill={n.failures ? BAD : M} fontSize="12" fontWeight="600">
          {n.has_telemetry ? `${n.failures ? "◆ " : ""}${n.failures} failed / ${n.requests.toLocaleString()}` : "no telemetry"}</text>
      </g>); })}
  </svg></div>);
}
