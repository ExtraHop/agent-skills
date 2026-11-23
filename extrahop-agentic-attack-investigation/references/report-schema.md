# HTML report schema

Write the findings to a JSON file, then render it:

```
python3 -I scripts/render_report.py report.json agentic-attack-report.html
```

The output is one self-contained HTML file (inline CSS and JS, no network calls) in an ExtraHop-style dark theme that prints cleanly. All text is inserted as text, never as HTML, so evidence strings from the network are safe to include. Deliver the HTML file to the user and summarize the verdict in the reply.

Every field is optional; sections without data are omitted. Use `null` for a signal that was not assessed, and say why in `gaps`.

```json
{
  "meta": {
    "org": "ExtraHop Threat Research",
    "classification": "Sensitive - do not share outside the security team",
    "generated_at": "2026-11-18T14:30:00Z",
    "window": {"from": "2026-11-17T14:30:00Z", "to": "2026-11-18T14:30:00Z"},
    "platform": "RevealX console",
    "version": "26.4",
    "trigger": "Detection 47244643388 / host 10.0.5.6",
    "footer": "optional override"
  },
  "verdict": {
    "label": "confirmed | likely | tooling_present | suspicious | no_activity_found | inconclusive | benign | authorized",
    "confidence": "high | medium | low",
    "summary": "Two or three sentences a reader can act on.",
    "deciding_signals": ["A", "C"]
  },
  "signals": [
    {"id": "A", "fired": true, "strength": "strong | weak",
     "summary": "One sentence.",
     "evidence": [{"kind": "detection", "text": "ti_l7_c2_artex x2 from 10.0.5.6"},
                  {"kind": "user-agent", "text": "scopeweaver-selfupdate seen 14 times"}]},
    {"id": "B", "fired": false, "summary": "No unsanctioned LLM egress."},
    {"id": "C", "fired": true, "strength": "strong", "summary": "...", "evidence": []},
    {"id": "D", "fired": null, "summary": "Not assessed: records unavailable."}
  ],
  "timeline": [
    {"time": "2026-11-17T22:58:00Z", "signal": "C", "label": "TCP SYN Scan Activity", "host": "10.0.5.6", "detection_id": 123}
  ],
  "stages": [
    {"name": "Recon", "count": 3}, {"name": "Credential access", "count": 0},
    {"name": "Discovery", "count": 1}, {"name": "Lateral movement", "count": 4},
    {"name": "Execution / persistence", "count": 1}, {"name": "C2 / exfil", "count": 0}
  ],
  "hosts": [
    {"ip": "10.0.5.6", "hostname": "att-kali-0", "role": "offender | victim | operator | other",
     "signals": ["A", "C"], "first_seen": "...", "last_seen": "...", "note": "..."}
  ],
  "llm_egress": [{"client": "10.20.7.9", "count": 68, "hosts": ["api.openai.com"]}],
  "detections": [
    {"time": "...", "title": "...", "type": "wsman_activity", "offender": "10.0.5.6", "victim": "10.0.4.6", "risk": 70, "id": 123}
  ],
  "coverage": [
    {"capability": "Detections", "status": "ok | failed | skipped | partial", "detail": "POST /detections/search"}
  ],
  "gaps": ["TLS was not decrypted, so User-Agent and path indicators were not visible."],
  "actions": [{"priority": "high | medium | low", "text": "Block egress from 10.0.5.6 to LLM provider hosts."}],
  "eql_for_ui": [
    {"title": "ARTEX user-agents", "query": "userAgent in (\"scopeweaver\")", "meaning": "Any hit is strong signal A."}
  ]
}
```

Rules:
- Stage names should follow SKILL.md stages; counts are distinct detections in that stage from the subject offender.
- `timeline.signal` must be `A`-`D`; the lane is chosen from it.
- Include `eql_for_ui` only when records could not be queried by API, and always list the missing capability in `coverage` and `gaps`.
- Counts of requests versus records: deduplicate overlapping-sensor records and state both ("7 requests, 14 records from 2 sensors") in evidence text.
- Detection coverage gap: when records show ARTEX indicators but the ARTEX detections did not fire, add a `coverage` entry (`capability: "ARTEX detections"`, `status: "partial"`, detail with the format status and the record evidence) and an `actions` entry to feed back to the detection owners.
- Authorization: state in `verdict.summary` and `gaps` whether authorization was confirmed (by whom) or assumed (from which pattern, for example a shared hostname prefix).
- `hosts[].role: "operator"` only when the timing overlap in SKILL.md "Find the operator" holds; otherwise list the candidate as `other` with the reason.
- The renderer validates the JSON before writing and exits non-zero on errors: `verdict.label` and `confidence` must be documented values; `signals[].id`, `deciding_signals`, and `timeline[].signal` must be A-D; `meta.window` needs `from` and `to`; `hosts[].role`, `coverage[].status`, `actions[].priority` must be documented values. It warns (without failing) on missing sections, on malformed `stages`, `llm_egress`, or `detections` entries (which are left out of the page), on `eql_for_ui` present while records were available, and on demo data.
- For `no_activity_found`, list each weak item in `signals[].evidence` (client, what, why it reads as ordinary) and the sweep's limits in `gaps`; the summary must say what the sweep could not see.
- `meta.classification` is required in practice: the renderer warns when it is empty. See SKILL.md "Handling the report".
- For a `confirmed` or `likely` verdict, include a `coverage` entry with `capability: "Second-pass review"` (`ok`, `partial`, or `skipped` with the reason in `detail`). The renderer warns when it is missing.
- Name-based inferences (hostname prefixes and the like) appear as "authorization assumed" in `gaps` and the verdict summary, never as a reason to lower the verdict.
- Never put API keys, tokens, or passwords in the JSON.
