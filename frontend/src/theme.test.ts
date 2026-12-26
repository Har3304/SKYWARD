import { describe, expect, it } from "vitest";
import { contrast, DEFAULT, derive, PRESETS, validate, type Prefs } from "./theme";

const PAIRS: [string, string, number][] = [
  ["--ink", "--bg", 4.5], ["--ink", "--card", 4.5], ["--ink", "--wash", 4.5], ["--muted", "--card", 4.5], ["--muted", "--bg", 4.5],
  ["--muted", "--wash", 4.5], ["--accent", "--card", 4.5], ["--accent", "--bg", 4.5], ["--accent", "--wash", 4.5],
  ["--on-accent", "--accent", 4.5], ["--ok", "--card", 4.5], ["--warn", "--card", 4.5], ["--bad", "--card", 4.5],
  ["--bad", "--wash", 4.5], ["--chart-2", "--card", 3], ["--chart-3", "--card", 3], ["--chart-4", "--card", 3],
];
const variants: Prefs[] = [];
for (const p of PRESETS) for (const scheme of ["light", "dark"] as const) for (const c of ["normal", "high"] as const)
  variants.push({ ...DEFAULT, preset: p.id, scheme, contrast: c });

describe("token contrast across every preset x scheme x contrast variant", () => {
  it("covers 24 variants", () => expect(variants.length).toBe(24));
  for (const v of variants) {
    it(`${v.preset} / ${v.scheme} / ${v.contrast}`, () => {
      const t = derive(v).tokens;
      for (const [fg, bg, min] of PAIRS) expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
      if (v.contrast === "high") expect(contrast(t["--accent"], t["--card"])).toBeGreaterThanOrEqual(7);
    });
  }
  it("native swatches are used unmodified for the preset's own scheme", () => {
    for (const p of PRESETS) {
      const t = derive({ ...DEFAULT, preset: p.id }).tokens;
      expect([t["--bg"], t["--card"], t["--ink"], t["--accent"]]).toEqual([p.bg, p.card, p.ink, p.accent]);
    }
  });
  it("custom accents are corrected to 4.5:1 on every variant, including hostile choices", () => {
    for (const accent of ["#FFFFFF", "#000000", "#777777", "#FFFF00", "#0000FF", "#FF0000"])
      for (const v of variants) {
        const r = derive({ ...v, accent });
        for (const bg of ["--card", "--bg", "--wash"]) expect(contrast(r.tokens["--accent"], r.tokens[bg])).toBeGreaterThanOrEqual(4.5);
      }
  });
});

describe("strict import validation", () => {
  it("accepts a valid document and fills defaults", () => {
    const r = validate({ version: 1, preset: "orchid", accent: "#7A3FF2" });
    expect(r.ok && r.prefs.preset === "orchid" && r.prefs.density === "comfortable").toBe(true);
  });
  it.each([[null], [[]], ["x"], [{ version: 2 }], [{ version: 1, preset: "hotdog" }], [{ version: 1, accent: "red" }],
    [{ version: 1, accent: "#fff;background:url(x)" }], [{ version: 1, type_scale: 9 }], [{ version: 1, type_scale: "1" }],
    [{ version: 1, css: "body{}" }], [{ version: 1, motion: "wild" }], [{ version: 1, __proto__: { polluted: true }, tokens: {} }]])(
    "rejects %j", (bad) => expect(validate(bad).ok).toBe(false));
});
