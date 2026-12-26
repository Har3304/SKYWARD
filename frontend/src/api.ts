export type Session = { token: string; user: { id: string; name: string; role: string }; workspace: { id: string; name: string; kind: string } };
export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(detail); }
}
const SK = "skyward.sessions", AK = "skyward.active";
let presenter = false;
export const setPresenter = (v: boolean) => { presenter = v; };

export function sessions(): Session[] { try { return JSON.parse(localStorage.getItem(SK) || "[]"); } catch { return []; } }
export function active(): Session | null { const s = sessions(); return s.find((x) => x.workspace.id + x.user.id === localStorage.getItem(AK)) ?? s[0] ?? null; }
export function addSession(s: Session) {
  const all = sessions().filter((x) => x.token !== s.token); all.push(s);
  localStorage.setItem(SK, JSON.stringify(all)); localStorage.setItem(AK, s.workspace.id + s.user.id);
}
export function activate(key: string) { localStorage.setItem(AK, key); }
export function dropSession(token: string) { localStorage.setItem(SK, JSON.stringify(sessions().filter((x) => x.token !== token))); }

function url(path: string) { return "/api" + path + (presenter ? (path.includes("?") ? "&" : "?") + "presenter=true" : ""); }

export async function api<T = any>(path: string, opt: { method?: string; body?: unknown; form?: FormData; headers?: Record<string, string>; raw?: boolean; anon?: boolean } = {}): Promise<T> {
  const s = active();
  const headers: Record<string, string> = { ...(opt.headers || {}) };
  if (s && !opt.anon) headers.Authorization = "Bearer " + s.token;
  if (opt.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(url(path), { method: opt.method || (opt.body !== undefined || opt.form ? "POST" : "GET"), headers, body: opt.form ?? (opt.body !== undefined ? JSON.stringify(opt.body) : undefined) });
  } catch { throw new ApiError(0, "The server cannot be reached. Check that SKYWARD is running, then retry."); }
  if (!res.ok) {
    let d = res.statusText;
    try { const j = await res.json(); d = typeof j.detail === "string" ? j.detail : (j.detail?.[0]?.msg ? `${j.detail[0].loc?.slice(1).join(".")}: ${j.detail[0].msg}` : d); } catch { /* not json */ }
    throw new ApiError(res.status, d);
  }
  return (opt.raw ? res : res.json()) as Promise<T>;
}

export async function download(runId: string, format: string, preset: string) {
  const res = await api<Response>(`/runs/${runId}/export?format=${format}&preset=${preset}`, { raw: true });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = `skyward-change-review-${runId}.${format}`;
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export type RunEvent = { seq: number; type: string; ts: string; step?: string; role?: string; index?: number; summary?: string; error?: string; duration_ms?: number };

/** Server-sent events over fetch (so the bearer header can be sent). Reconnects with Last-Event-ID; drops repeated seq. */
export function streamEvents(runId: string, onEvent: (e: RunEvent) => void, onIdle: (status: string) => void): () => void {
  const ctl = new AbortController();
  let last = 0, stopped = false;
  (async () => {
    while (!stopped) {
      try {
        const s = active();
        const res = await fetch(`/api/runs/${runId}/events`, { headers: { Authorization: "Bearer " + s?.token, "Last-Event-ID": String(last) }, signal: ctl.signal });
        if (!res.ok || !res.body) { onIdle("error"); return; }
        const rd = res.body.getReader(), dec = new TextDecoder();
        let buf = "";
        for (;;) {
          const { done, value } = await rd.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const block = buf.slice(0, i); buf = buf.slice(i + 2);
            const f: Record<string, string> = {};
            for (const line of block.split("\n")) { const k = line.indexOf(": "); if (k > 0) f[line.slice(0, k)] = line.slice(k + 2); }
            if (!f.data) continue;
            const d = JSON.parse(f.data);
            if (f.event === "idle") { stopped = true; onIdle(d.status); return; }
            if (d.seq > last) { last = d.seq; onEvent(d); }
          }
        }
      } catch { if (stopped) return; await new Promise((r) => setTimeout(r, 800)); }
    }
  })();
  return () => { stopped = true; ctl.abort(); };
}

export const fmtPct = (s: string | number | null | undefined) => s == null ? "n/a" : (Math.round(Number(s) * 100) / 100).toString() + "%";
export const fmtUsd = (s: string | number) => "$" + Number(s).toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
export const fmtTime = (iso: string | null | undefined) => iso ? iso.slice(11, 16) + " UTC" : "";
export const fmtDate = (iso: string | null | undefined) => iso ? iso.slice(0, 10) + " " + iso.slice(11, 16) + " UTC" : "";
