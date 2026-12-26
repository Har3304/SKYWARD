import { useRef, useState } from "react";
import { api } from "./api";
import { DEFAULT, PRESETS, derive, validate, type Prefs } from "./theme";

/** Appearance studio. `draft` is a temporary preview; nothing is saved until "Keep". */
export function Studio({ saved, draft, setDraft, keep, wsDefault, canAdmin, notify }: {
  saved: Prefs; draft: Prefs; setDraft: (p: Prefs) => void; keep: (p: Prefs | null) => void; wsDefault: Prefs | null; canAdmin: boolean; notify: (m: string) => void;
}) {
  const file = useRef<HTMLInputElement>(null);
  const [err, setErr] = useState("");
  const dirty = JSON.stringify(saved) !== JSON.stringify(draft);
  const r = derive(draft, typeof matchMedia !== "undefined" && matchMedia("(prefers-color-scheme: dark)").matches);
  const set = (patch: Partial<Prefs>) => setDraft({ ...draft, ...patch });
  const preset = PRESETS.find((p) => p.id === draft.preset)!;
  const seg = <K extends keyof Prefs>(label: string, key: K, vals: Prefs[K][]) => (
    <fieldset style={{ border: 0, padding: 0, margin: "14px 0 0" }}><legend className="ey">{label}</legend>
      <div className="rowx" style={{ marginTop: 6 }}>{vals.map((v) => <button key={String(v)} aria-pressed={draft[key] === v} onClick={() => set({ [key]: v } as Partial<Prefs>)}>{String(v)}</button>)}</div></fieldset>);
  return (<div data-testid="studio">
    <div className="ey">Appearance studio</div>
    <h3>{preset.name}</h3>
    <p>{preset.note}. Applies to every view; your work stays as it is.</p>
    <div className="themes" role="group" aria-label="Preset">{PRESETS.map((p) => (
      <button key={p.id} aria-pressed={draft.preset === p.id} onClick={() => set({ preset: p.id })} data-testid={"preset-" + p.id}>
        <div className="palette">{[p.bg, p.card, p.ink, p.accent].map((c) => <i key={c} style={{ background: c }} />)}</div>{p.name}</button>))}</div>
    {seg("Scheme", "scheme", ["preset", "light", "dark", "system"])}
    {seg("Contrast", "contrast", ["normal", "high"])}
    {seg("Density", "density", ["compact", "comfortable", "spacious"])}
    {seg("Motion", "motion", ["full", "reduced", "off"])}
    <label style={{ marginTop: 14 }}>Type size: {Math.round(draft.type_scale * 100)}%
      <input type="range" min="0.85" max="1.4" step="0.05" value={draft.type_scale} onChange={(e) => set({ type_scale: +e.target.value })} /></label>
    <div className="rowx" style={{ marginTop: 14 }}>
      <label>Custom accent<input type="color" aria-label="Custom accent colour" value={draft.accent ?? preset.accent} onChange={(e) => set({ accent: e.target.value.toUpperCase() })} /></label>
      <button onClick={() => set({ accent: null })} disabled={!draft.accent} style={{ alignSelf: "end" }}>Use preset accent</button>
    </div>
    {draft.accent && <p role="status" style={{ marginTop: 6 }}>{r.accentAdjusted ? `Adjusted to ${r.tokens["--accent"]} to keep text contrast at ${draft.contrast === "high" ? "7" : "4.5"}:1.` : "Accent passes the contrast check as chosen."}</p>}
    <div className="rowx" style={{ marginTop: 18 }}>
      <button className="primary" disabled={!dirty} onClick={() => keep(draft)}>Keep</button>
      <button disabled={!dirty} onClick={() => setDraft(saved)}>Undo preview</button>
      <button onClick={() => keep(null)}>Reset to default</button>
    </div>
    <p role="status" style={{ marginTop: 8 }}>{dirty ? "Previewing. Not saved yet." : "Saved as your personal choice."}{wsDefault ? ` Workspace default: ${PRESETS.find((p) => p.id === wsDefault.preset)?.name}.` : ""}</p>
    <div className="rowx" style={{ marginTop: 10 }}>
      <button onClick={() => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2)], { type: "application/json" })); a.download = "skyward-theme.json"; a.click(); }}>Export JSON</button>
      <button onClick={() => file.current?.click()}>Import JSON</button>
      <input ref={file} type="file" accept="application/json,.json" className="sr" aria-label="Import theme JSON" onChange={async (e) => {
        const f = e.target.files?.[0]; e.target.value = ""; if (!f) return;
        if (f.size > 4096) { setErr("Theme file is too large."); return; }
        let j: unknown; try { j = JSON.parse(await f.text()); } catch { setErr("That file is not valid JSON."); return; }
        const v = validate(j); if (!v.ok) { setErr("Not imported: " + v.error); return; }
        setErr(""); setDraft(v.prefs); notify("Theme imported as a preview. Choose Keep to save it.");
      }} />
      {canAdmin && <button onClick={async () => { try { await api("/workspace/theme", { method: "PUT", body: draft }); notify("Saved as the workspace default."); } catch (e: any) { setErr(e.detail); } }}>Set as workspace default</button>}
    </div>
    {err && <div className="banner bad" role="alert">{err}</div>}
    <pre aria-label="Theme document">{JSON.stringify(draft === DEFAULT ? DEFAULT : draft)}</pre>
  </div>);
}
