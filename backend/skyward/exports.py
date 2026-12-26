"""Change-review export in Markdown, JSON, CSV and HTML. Rounding happens here (presentation)."""
from __future__ import annotations

import html
import json
from decimal import Decimal

from .security import csv_cell


def money(s) -> str:
    return f"${Decimal(str(s)):,.2f}"


def pct(s) -> str:
    d = Decimal(str(s)).quantize(Decimal("0.01"))
    return f"{d.normalize():f}%" if d == d.to_integral() else f"{d:f}%"


def headline(b: dict) -> tuple[str, str]:
    if b["decision"] == "inconclusive":
        return ("No conclusion: telemetry incomplete",
                "One or more expected telemetry buckets are missing. SKYWARD does not offer advice on incomplete evidence.")
    if b["decision"] == "reject":
        if "candidate_exceeds_failure_allowance" in b["reasons"]:
            return ("Reject the cheaper option",
                    f"The candidate exceeds the allowance by {b['over_by']} failure(s). "
                    + ("The existing configuration stays within the service target." if b["baseline"]["meets_target"]
                       else "The existing configuration also exceeds the allowance."))
        if "peak_minute_rate_exceeds_candidate_capacity" in b["reasons"]:
            return ("Reject: bursts exceed capacity",
                    "Hourly totals fit the allowance, but the recorded peak-minute rate is above the candidate's capacity.")
        return ("Reject: no saving", "The candidate does not cost less than the existing configuration.")
    return ("Accept the cheaper option", f"The candidate stays within the allowance with {b['candidate']['budget_left']} failure(s) to spare.")


def table(b: dict) -> list[list[str]]:
    d = {"accept": "Accept", "reject": "Reject", "inconclusive": "No conclusion"}[b["decision"]]
    sv = Decimal(b["savings_abs"])
    return [["Cost (USD)", money(b["baseline"]["cost"]), money(b["candidate"]["cost"]),
             (f"Save {money(sv)}" if sv > 0 else f"Costs {money(-sv)} more" if sv < 0 else "No saving")],
            ["Failures", str(b["baseline"]["failures"]), str(b["candidate"]["failures"]),
             f"Over by {b['over_by']}" if b["over_by"] else "Within allowance"],
            ["Success", pct(b["baseline"]["success_pct"]), pct(b["candidate"]["success_pct"]),
             ("Burst risk" if b.get("burst_risk") else "Meets target") if b["candidate"]["meets_target"] else "Below target"],
            ["Budget left", f"{b['baseline']['budget_left']} failures", f"{b['candidate']['budget_left']} failures", d]]


def document(run: dict, scenario: dict, approvals: list[dict], evidence: list[dict], audience: str) -> dict:
    r, b = run["result"], run["result"]["budget"]
    h, body = headline(b)
    return {"schema": "skyward.change_review/1", "audience": audience, "scenario": scenario["name"],
            "run_id": run["id"], "input_hash": run["input_hash"], "generated_from": "stored run result",
            "headline": h, "summary": body, "requests": b["requests"], "target_pct": b["target_pct"],
            "allowed_failures": b["allowed"], "savings_pct": b["savings_pct"], "engine_decision": b["decision"],
            "table": table(b), "notes": r["notes"], "modeled": r["modeled"], "diff": r["diff"],
            "rollback": r["rollback"], "evidence": evidence, "human_review": approvals,
            "disclaimer": "Simulated change only. SKYWARD did not modify any cloud resource."}


def to_md(d: dict) -> str:
    L = [f"# Change review: {d['scenario']}", "", f"**{d['headline']}**", "", d["summary"], "",
         f"- Requests replayed: {d['requests']:,}", f"- Success target: {d['target_pct']}%",
         f"- Failure allowance: {d['allowed_failures']}",
         f"- Nominal savings: {pct(d['savings_pct']) if d['savings_pct'] is not None else 'n/a'}",
         f"- Engine outcome: {d['engine_decision']}", f"- Audience: {d['audience']}", "",
         "| Measure | Baseline | Candidate | Decision |", "|---|---|---|---|"]
    L += ["| " + " | ".join(c.replace("|", "\\|") for c in row) + " |" for row in d["table"]]
    L += ["", "## Configuration diff (sandbox only)", "", "| Field | Baseline | Candidate |", "|---|---|---|"]
    L += [f"| {x['field']} | {x['baseline']} | {x['candidate']} |" for x in d["diff"] if x["changed"]]
    L += ["", "## Rollback criteria", ""] + ([f"- **{x['id']}** {x['text']}" for x in d["rollback"]] or ["- Withheld: no conclusion was reached."])
    L += ["", "## Human review", ""] + ([f"- {a['action']} by {a['reviewer']} at {a['created_at']} - state: {a['state']}"
                                         + (f" - note: {a['note']}" if a["note"] else "") for a in d["human_review"]] or ["- No human decision recorded."])
    L += ["", "## Evidence", ""] + [f"- [{e['kind']}{' / modeled' if e['modeled'] else ''}] {e['label']}: {e['value']}"
                                    f"{' ' + e['unit'] if e['unit'] else ''} - {e['source']} (`{e['id']}`)" for e in d["evidence"]]
    L += ["", "## Notes", ""] + [f"- {n}" for n in d["notes"]] + ["", f"_{d['disclaimer']}_", "",
                                                                   f"Run `{d['run_id']}` / input hash `{d['input_hash'][:16]}`"]
    return "\n".join(L) + "\n"


def to_csv(d: dict) -> str:
    rows = [["section", "measure", "baseline", "candidate", "decision"]]
    rows += [["summary", *r] for r in d["table"]]
    rows += [["diff", x["field"], x["baseline"], x["candidate"], "changed" if x["changed"] else "same"] for x in d["diff"]]
    rows += [["rollback", x["id"], x["text"], "", ""] for x in d["rollback"]]
    rows += [["review", a["action"], a["reviewer"], a["state"], a["note"]] for a in d["human_review"]]
    return "\r\n".join(",".join(csv_cell(c) for c in r) for r in rows) + "\r\n"


def to_html(d: dict, t: dict) -> str:
    e = html.escape
    rows = "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in d["table"])
    rb = "".join(f"<li><b>{e(x['id'])}</b> {e(x['text'])}</li>" for x in d["rollback"]) or "<li>Withheld: no conclusion.</li>"
    hr = "".join(f"<li>{e(a['action'])} by {e(a['reviewer'])}: {e(a['state'])}</li>" for a in d["human_review"]) or "<li>No human decision recorded.</li>"
    return (f"<!doctype html><meta charset=utf-8><title>Change review: {e(d['scenario'])}</title><style>"
            f"body{{font:15px/1.5 system-ui,sans-serif;margin:40px auto;max-width:820px;padding:0 20px;background:{t['bg']};color:{t['ink']}}}"
            f"h1,h2{{font-family:{t['font']}}}.sheet{{background:{t['card']};border-left:4px solid {t['accent']};padding:24px}}"
            f"table{{border-collapse:collapse;width:100%}}td,th{{padding:10px;border-bottom:1px solid {t['ink']}33;text-align:left}}"
            f"td:last-child{{font-weight:600}}</style><h1>Change review</h1><div class=sheet><h2>{e(d['headline'])}</h2>"
            f"<p>{e(d['summary'])}</p><table><tr><th>Measure<th>Baseline<th>Candidate<th>Decision</tr>{rows}</table>"
            f"<h3>Rollback criteria</h3><ul>{rb}</ul><h3>Human review</h3><ul>{hr}</ul><p><i>{e(d['disclaimer'])}</i></p>"
            f"<p><small>{e(d['scenario'])} / run {e(d['run_id'])} / audience {e(d['audience'])}</small></p></div>")


def dumps(d: dict) -> str:
    return json.dumps(d, indent=2, sort_keys=True)
