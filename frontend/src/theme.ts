// Semantic theme tokens. Every preset has a light and a dark variant derived here; nothing else sets colours.

export type Prefs = {
  version: 1;
  preset: PresetId;
  scheme: "preset" | "light" | "dark" | "system";
  contrast: "normal" | "high";
  density: "compact" | "comfortable" | "spacious";
  motion: "full" | "reduced" | "off";
  type_scale: number;
  accent: string | null;
};
export type PresetId = "neural-nexus" | "porcelain" | "blueprint" | "copper-atelier" | "orchid" | "field-notes";

type Preset = { id: PresetId; name: string; native: "light" | "dark"; bg: string; card: string; ink: string; accent: string;
  radius: number; head: string; note: string; canvas: "dots" | "grid" | "none" | "contour" };

const SANS = "Inter, 'Segoe UI', system-ui, -apple-system, Arial, sans-serif";
const SERIF = "Georgia, 'Iowan Old Style', 'Times New Roman', serif";

export const PRESETS: Preset[] = [
  { id: "neural-nexus", name: "Neural Nexus", native: "dark", bg: "#0B1120", card: "#151F35", ink: "#EEF4FF", accent: "#81E6D9", radius: 10, head: SANS, canvas: "dots", note: "Ink navy, luminous paths" },
  { id: "porcelain", name: "Porcelain", native: "light", bg: "#F4F5F8", card: "#FFFFFF", ink: "#19273A", accent: "#2949B5", radius: 14, head: SERIF, canvas: "none", note: "White planes, cobalt rules" },
  { id: "blueprint", name: "Blueprint", native: "dark", bg: "#062B46", card: "#103B59", ink: "#F2FAFF", accent: "#80DEFF", radius: 3, head: SANS, canvas: "grid", note: "Technical grid, square corners" },
  { id: "copper-atelier", name: "Copper Atelier", native: "light", bg: "#F8F0E5", card: "#FFFBF5", ink: "#36241B", accent: "#993D18", radius: 6, head: SERIF, canvas: "none", note: "Warm paper, serif titles" },
  { id: "orchid", name: "Orchid", native: "dark", bg: "#211633", card: "#32244A", ink: "#FCF6FF", accent: "#E4B6FF", radius: 22, head: SANS, canvas: "dots", note: "Plum surfaces, rounded inspectors" },
  { id: "field-notes", name: "Field Notes", native: "light", bg: "#EAF2EB", card: "#FAFFFA", ink: "#16392E", accent: "#086149", radius: 12, head: SANS, canvas: "contour", note: "Sage canvas, forest ink" },
];
export const DEFAULT: Prefs = { version: 1, preset: "neural-nexus", scheme: "preset", contrast: "normal", density: "comfortable", motion: "full", type_scale: 1, accent: null };

// ---------- colour maths
type RGB = [number, number, number];
export const hex2rgb = (h: string): RGB => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) as RGB;
export const rgb2hex = (c: RGB) => "#" + c.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0")).join("").toUpperCase();
const lin = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
export const luminance = (h: string) => { const [r, g, b] = hex2rgb(h); return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b); };
export const contrast = (a: string, b: string) => { const x = luminance(a), y = luminance(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
export const mix = (a: string, b: string, t: number) => { const x = hex2rgb(a), y = hex2rgb(b); return rgb2hex([0, 1, 2].map((i) => x[i] * t + y[i] * (1 - t)) as RGB); };

function rgb2hsl(h: string): [number, number, number] {
  const [r, g, b] = hex2rgb(h).map((v) => v / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  if (!d) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const hue = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [hue * 60, s, l];
}
function hsl2hex(h: number, s: number, l: number) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return rgb2hex([(r + m) * 255, (g + m) * 255, (b + m) * 255]);
}
/** Move `fg` lightness away from the backgrounds until it reaches `ratio` on every one of them. */
export function ensure(fg: string, bgs: string[], ratio: number): string {
  const worst = (c: string) => Math.min(...bgs.map((b) => contrast(c, b)));
  if (worst(fg) >= ratio) return fg;
  const [h, s, l] = rgb2hsl(fg);
  const dark = bgs.reduce((a, b) => a + luminance(b), 0) / bgs.length < 0.4;
  for (let i = 1; i <= 100; i++) {
    const c = hsl2hex(h, s, dark ? Math.min(1, l + i * 0.01) : Math.max(0, l - i * 0.01));
    if (worst(c) >= ratio) return c;
  }
  return dark ? "#FFFFFF" : "#000000";
}

export type Tokens = Record<string, string>;
export type Resolved = { tokens: Tokens; scheme: "light" | "dark"; preset: Preset; accentAdjusted: boolean };

export function resolveScheme(p: Prefs, systemDark: boolean): "light" | "dark" {
  const preset = PRESETS.find((x) => x.id === p.preset) ?? PRESETS[0];
  return p.scheme === "preset" ? preset.native : p.scheme === "system" ? (systemDark ? "dark" : "light") : p.scheme;
}

export function derive(p: Prefs, systemDark = false): Resolved {
  const preset = PRESETS.find((x) => x.id === p.preset) ?? PRESETS[0];
  const scheme = resolveScheme(p, systemDark), hc = p.contrast === "high";
  let { bg, card, ink } = preset;
  const rawAccent = p.accent ?? preset.accent;
  if (scheme !== preset.native) {
    const [h, s] = rgb2hsl(preset.native === "dark" ? preset.bg : preset.ink);
    const sat = Math.min(s, 0.45);
    if (scheme === "light") { bg = hsl2hex(h, sat * 0.55, 0.955); card = hsl2hex(h, sat * 0.4, 0.995); ink = hsl2hex(h, Math.max(sat, 0.3), 0.14); }
    else { bg = hsl2hex(h, Math.max(sat, 0.3), 0.085); card = hsl2hex(h, Math.max(sat, 0.28), 0.145); ink = hsl2hex(h, 0.35, 0.95); }
  }
  if (hc) { ink = scheme === "dark" ? "#FFFFFF" : "#000000"; bg = scheme === "dark" ? mix(bg, "#000000", 0.5) : mix(bg, "#FFFFFF", 0.5); }
  const need = hc ? 7 : 4.5;
  const wash0 = mix(rawAccent, card, 0.1);
  let accent = ensure(rawAccent, [card, bg, wash0], need);
  const wash = mix(accent, card, hc ? 0.14 : 0.1);
  accent = ensure(accent, [card, bg, wash], need);
  const muted = hc ? ink : ensure(mix(ink, card, 0.72), [card, bg, wash], 4.5);
  const status = (h: string) => ensure(h, [card, bg, wash], need);
  const onAccent = contrast(bg, accent) >= contrast(ink, accent) ? bg : ink;
  const dens = { compact: [10, 12, 34], comfortable: [14, 20, 44], spacious: [20, 28, 52] }[p.density];
  const tokens: Tokens = {
    "--bg": bg, "--card": card, "--ink": ink, "--accent": accent, "--muted": muted, "--wash": wash,
    "--on-accent": ensure(onAccent, [accent], 4.5),
    "--line": mix(ink, card, hc ? 0.55 : 0.16), "--line-strong": mix(ink, card, hc ? 0.8 : 0.34),
    "--ok": status(scheme === "dark" ? "#6EE7A8" : "#0B6B3A"), "--warn": status(scheme === "dark" ? "#FFD27A" : "#8A5300"),
    "--bad": status(scheme === "dark" ? "#FF9C9C" : "#B3261E"),
    "--chart-1": accent, "--chart-2": ensure(mix(ink, accent, 0.55), [card], 3), "--chart-3": ensure(scheme === "dark" ? "#F6B26B" : "#9A5B00", [card], 3),
    "--chart-4": ensure(scheme === "dark" ? "#C4A7FF" : "#5B3FB0", [card], 3),
    "--code-bg": mix(ink, card, 0.07), "--overlay": scheme === "dark" ? "rgba(0,0,0,.6)" : "rgba(20,24,36,.38)",
    "--focus": accent, "--halo": preset.id === "orchid" ? `0 0 0 4px ${mix(accent, card, 0.35)}` : "none",
    "--radius": preset.radius + "px", "--font-head": preset.head, "--font-body": SANS,
    "--pad": dens[0] + "px", "--gap": dens[1] + "px", "--row": dens[2] + "px", "--fs": (15 * p.type_scale).toFixed(2) + "px",
    "--speed": p.motion === "off" ? "0ms" : p.motion === "reduced" ? "80ms" : "220ms",
    "--canvas": preset.canvas === "none" ? "none"
      : preset.canvas === "grid" ? `linear-gradient(${mix(ink, card, 0.1)} 1px, transparent 1px), linear-gradient(90deg, ${mix(ink, card, 0.1)} 1px, transparent 1px)`
      : preset.canvas === "contour" ? `repeating-radial-gradient(circle at 20% 120%, transparent 0 22px, ${mix(ink, card, 0.07)} 22px 23px)`
      : `radial-gradient(${mix(ink, card, 0.18)} .9px, transparent 1px)`,
    "--canvas-size": preset.canvas === "grid" ? "20px 20px" : preset.canvas === "contour" ? "auto" : "16px 16px",
  };
  return { tokens, scheme, preset, accentAdjusted: accent.toUpperCase() !== rawAccent.toUpperCase() };
}

// ---------- strict validation of imported documents
const KEYS = ["version", "preset", "scheme", "contrast", "density", "motion", "type_scale", "accent"];
export function validate(x: unknown): { ok: true; prefs: Prefs } | { ok: false; error: string } {
  if (typeof x !== "object" || x === null || Array.isArray(x)) return { ok: false, error: "theme must be a JSON object" };
  const o = x as Record<string, unknown>;
  const extra = Object.keys(o).filter((k) => !KEYS.includes(k));
  if (extra.length) return { ok: false, error: "unknown key(s): " + extra.join(", ") };
  if (o.version !== 1) return { ok: false, error: "unsupported version (expected 1)" };
  const oneOf = (k: string, vals: string[], d: string) => (o[k] === undefined ? d : vals.includes(o[k] as string) ? (o[k] as string) : null);
  const preset = oneOf("preset", PRESETS.map((p) => p.id), DEFAULT.preset), scheme = oneOf("scheme", ["preset", "light", "dark", "system"], "preset");
  const con = oneOf("contrast", ["normal", "high"], "normal"), den = oneOf("density", ["compact", "comfortable", "spacious"], "comfortable");
  const mot = oneOf("motion", ["full", "reduced", "off"], "full");
  if (!preset || !scheme || !con || !den || !mot) return { ok: false, error: "preset, scheme, contrast, density or motion has an unknown value" };
  const ts = o.type_scale === undefined ? 1 : o.type_scale;
  if (typeof ts !== "number" || !(ts >= 0.85 && ts <= 1.4)) return { ok: false, error: "type_scale must be a number from 0.85 to 1.4" };
  const ac = o.accent === undefined ? null : o.accent;
  if (ac !== null && (typeof ac !== "string" || !/^#[0-9A-Fa-f]{6}$/.test(ac))) return { ok: false, error: "accent must be a #RRGGBB colour or null" };
  return { ok: true, prefs: { version: 1, preset, scheme, contrast: con, density: den, motion: mot, type_scale: ts, accent: ac } as Prefs };
}

// ---------- applying + persistence (CSS variables only: no re-render, so UI state survives a theme switch)
const LS = "skyward.theme";
export function cssText(r: Resolved): string { return Object.entries(r.tokens).map(([k, v]) => `${k}:${v}`).join(";"); }
export function apply(p: Prefs, remember = true): Resolved {
  const r = derive(p, typeof matchMedia !== "undefined" && matchMedia("(prefers-color-scheme: dark)").matches);
  const el = document.documentElement;
  el.dataset.switching = "1";   // colours change in one frame: no half-faded controls between themes
  el.style.cssText = cssText(r);
  if (typeof requestAnimationFrame !== "undefined") requestAnimationFrame(() => requestAnimationFrame(() => { delete el.dataset.switching; }));
  el.dataset.scheme = r.scheme; el.dataset.preset = p.preset; el.dataset.motion = p.motion; el.dataset.contrast = p.contrast; el.dataset.density = p.density;
  el.style.colorScheme = r.scheme;
  if (remember) { try { localStorage.setItem(LS, JSON.stringify({ prefs: p, css: cssText(r), scheme: r.scheme })); } catch { /* storage unavailable */ } }
  return r;
}
export function stored(): Prefs | null {
  try { const v = validate(JSON.parse(localStorage.getItem(LS) || "null")?.prefs); return v.ok ? v.prefs : null; } catch { return null; }
}
export function forget() { try { localStorage.removeItem(LS); } catch { /* ignore */ } }
