#!/usr/bin/env python3
"""Render an investigation report JSON into a standalone HTML page.

Usage: python3 -I render_report.py REPORT.json OUTPUT.html

Validates the JSON against references/report-schema.md (errors exit 1 and
nothing is written; warnings go to stderr), then embeds it into
assets/report-template.html (single file, no external dependencies).
"""
import json
import sys
from pathlib import Path

PLACEHOLDER = "/*__REPORT_JSON__*/null"
LABELS = {"confirmed", "likely", "tooling_present", "suspicious", "no_activity_found", "inconclusive", "benign", "authorized"}
CONF = {"high", "medium", "low"}
SIG = {"A", "B", "C", "D"}
STRENGTH = {"strong", "weak"}
ROLES = {"offender", "victim", "operator", "other"}
STATUS = {"ok", "failed", "skipped", "partial"}
PRIORITY = {"high", "medium", "low"}


def validate(d):
    errs, warns = [], []
    if not isinstance(d, dict):
        return ["top level must be a JSON object"], warns

    def one_of(val, allowed, where, required=False):
        if val is None:
            if required:
                errs.append(f"{where} is required (one of {sorted(allowed)})")
        elif not isinstance(val, str) or val not in allowed:
            errs.append(f"{where} is {val!r}; must be one of {sorted(allowed)}")

    def lst(key):
        v = d.get(key)
        if v is None:
            return []
        if not isinstance(v, list):
            errs.append(f"{key} must be a list")
            return []
        return v

    v = d.get("verdict")
    if not isinstance(v, dict):
        errs.append("verdict is required")
    else:
        one_of(v.get("label"), LABELS, "verdict.label", True)
        one_of(v.get("confidence"), CONF, "verdict.confidence")
        if not v.get("summary"):
            warns.append("verdict.summary is empty")
        ds = v.get("deciding_signals")
        if not isinstance(ds, list) and ds not in (None, "", False):
            errs.append("verdict.deciding_signals must be a list")
        for s in ds if isinstance(ds, list) else []:
            one_of(s, SIG, "verdict.deciding_signals[]")

    meta = d.get("meta")
    if meta is not None and not isinstance(meta, dict):
        errs.append("meta must be an object")
    meta = meta if isinstance(meta, dict) else {}
    w = meta.get("window")
    if not isinstance(w, dict) or not w.get("from") or not w.get("to"):
        errs.append("meta.window with from and to is required")

    seen = set()
    for i, s in enumerate(lst("signals")):
        if not isinstance(s, dict):
            errs.append(f"signals[{i}] must be an object")
            continue
        one_of(s.get("id"), SIG, f"signals[{i}].id", True)
        if not isinstance(s.get("id"), str):
            continue
        if s.get("id") in seen:
            errs.append(f"signals[{i}].id {s.get('id')!r} is duplicated")
        seen.add(s.get("id"))
        one_of(s.get("strength"), STRENGTH, f"signals[{i}].strength")
    if not seen:
        warns.append("no signals; the signal cards will be empty")
    elif seen != SIG:
        warns.append("signals missing for " + ", ".join(sorted(SIG - seen)) + " (use fired:null and say why in gaps)")

    def objs(key):
        out = []
        for i, x in enumerate(lst(key)):
            if isinstance(x, dict):
                out.append((i, x))
            else:
                errs.append(f"{key}[{i}] must be an object")
        return out

    for i, t in objs("timeline"):
        one_of(t.get("signal"), SIG, f"timeline[{i}].signal", True)
    for i, h in objs("hosts"):
        one_of(h.get("role"), ROLES, f"hosts[{i}].role")
    cov_items = objs("coverage")
    for i, c in cov_items:
        one_of(c.get("status"), STATUS, f"coverage[{i}].status")
    cov = [c for _, c in cov_items]
    for i, a in objs("actions"):
        one_of(a.get("priority"), PRIORITY, f"actions[{i}].priority")

    if not cov:
        warns.append("no coverage section; say what was and was not queried")
    if not lst("gaps"):
        warns.append("no gaps listed")
    if d.get("eql_for_ui"):
        rec = [c for c in cov if isinstance(c, dict) and "record" in str(c.get("capability", "")).lower()]
        if rec and all(c.get("status") == "ok" for c in rec):
            warns.append("eql_for_ui is present but records were available; include it only when records could not be queried")
    if not meta.get("classification"):
        warns.append("meta.classification is empty; label the report sensitive (see SKILL.md, Handling the report)")
    lab = (v or {}).get("label") if isinstance(v, dict) else None
    if lab in ("confirmed", "likely") and not any(
            isinstance(c, dict) and "second-pass" in str(c.get("capability", "")).lower() for c in cov):
        warns.append("verdict is %s but there is no 'Second-pass review' coverage entry (required; see SKILL.md)" % lab)
    if "demo" in str(meta.get("classification", "")).lower():
        warns.append("report is marked DEMO data; do not ship it as a real result")
    return errs, warns


def tolerate(d):
    """Drop malformed parts of the optional display-only sections so the page still renders; returns warnings."""
    warns = []
    if not isinstance(d, dict):
        return warns
    for key in ("stages", "llm_egress", "detections"):
        v = d.get(key)
        if v is None:
            continue
        if not isinstance(v, list):
            warns.append(f"{key} is not a list; section omitted")
            d[key] = []
            continue
        good = [x for x in v if isinstance(x, dict)]
        if len(good) != len(v):
            warns.append(f"{key}: {len(v) - len(good)} item(s) are not objects and were omitted")
            d[key] = good
    return warns


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    report_path, out_path = Path(sys.argv[1]), Path(sys.argv[2])
    template = Path(__file__).resolve().parent.parent / "assets" / "report-template.html"
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"cannot read report JSON: {e}", file=sys.stderr)
        return 1
    errs, warns = validate(data)
    warns += tolerate(data)
    for w in warns:
        print(f"warning: {w}", file=sys.stderr)
    if errs:
        for e in errs:
            print(f"error: {e}", file=sys.stderr)
        print(f"{len(errs)} error(s); nothing written", file=sys.stderr)
        return 1
    html = template.read_text(encoding="utf-8")
    if PLACEHOLDER not in html:
        print("template placeholder not found", file=sys.stderr)
        return 1
    # Keep the JSON from closing the script tag or starting an HTML comment.
    blob = json.dumps(data, ensure_ascii=False)
    blob = blob.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    blob = blob.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    out_path.write_text(html.replace(PLACEHOLDER, blob, 1), encoding="utf-8")
    print(f"wrote {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
