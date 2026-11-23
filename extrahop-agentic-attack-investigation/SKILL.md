---
name: extrahop-agentic-attack-investigation
description: Investigate whether an agentic (LLM-driven) attack has occurred on a network monitored by ExtraHop. Reviews detections, records, and metrics for ARTEX/ScopeWeaver/ScopeSentry artifacts, unsanctioned LLM API egress, and machine-speed multi-tool kill chains, then returns a verdict. Use when asked to check for AI-agent attacks, ARTEX activity, LLM-driven pentest tooling, or to triage an alert that may be agent-driven.
---

# Agentic Attack Investigation (ExtraHop)

Decides whether observed network activity looks like an attack run by an LLM agent such as ARTEX (English fork: ScopeWeaver, with the ScopeSentry scanner), or a similar tool. The question is not "is there a scan" but "is an LLM planning and executing this, and what did it reach."

## Ground rules

- Absence of tool artifacts does not clear a host. ARTEX is usually run from a VPS or hop point outside the target, executes ordinary CLI tools (nmap, curl, evil-winrm, Impacket, hydra), and leaves few ARTEX-specific traces. Effects (signal C) are the most reliable evidence.
- Most ARTEX-specific indicators are brittle literals (User-Agent strings, logo strings) that an attacker can edit. Treat them as strong when present, never as proof of absence.
- Never print, log, echo, or put in a report any credential, API key, or bearer token, and never place one on a command line. Do not copy secrets from source documents into output. Credentials may be read from a credential manager only as described in "Connection and credentials" and only into memory or a 0600 token file that is deleted at the end.
- Read-only. Only the endpoints on the allow-list in `references/api-queries.md` (searches, metrics, GETs). Never create, change, or delete anything on the console.
- Be gentle with a shared console: follow "Load and safety" below.
- Report what could not be queried. Coverage gaps belong in the output. An error, a 429, or a 5xx is never an empty result.

## Step 0 - Capability probe (always first)

Run the probes in `references/api-queries.md` (section "Capability probe") and record the result:

| Capability | Probe | If it fails |
|---|---|---|
| Detections | `POST /detections/search` limit 1 | Stop. Ask the user for access; nothing else is reliable. |
| Metrics | `POST /metrics/total` on `net`/`bytes`, `object_type:"network"` | Skip the metric sweep, note the gap. |
| Records (legacy) | `POST /records/search` with `types:["~http"]`, limit 1 | Try EQL. |
| Records (EQL) | `POST /search/eql/records` with `userAgent ~ "x" \| limit 1` | Records unavailable. |

EQL over the API needs RevealX 360 with Premium Investigation, or RevealX Enterprise with a supported recordstore. 360 without Premium has detections and metrics only. Choose the mode:

- **Records available** (either endpoint works): run all steps below yourself.
- **Records unavailable**: run detection and metric steps yourself. For record steps, hand the user the EQL from `references/api-queries.md` (section "EQL for the UI") to run in Records, say what each result would mean (the guidance is in each step), and ask them to paste results back.
- **TLS not decrypted** (the `ssl.decrypted` metric is 0, or HTTP records show `isDecrypted=false`): User-Agents, paths, and bodies of **HTTPS** traffic are invisible, but plaintext HTTP (often the ARTEX enrich and probe traffic, on port 80 and other ports) is still fully visible. Always run the User-Agent and path queries anyway; a test console with no decryption still showed `scopeweaver` and `artex-enrich/1.0` over plain HTTP. For the HTTPS portion use SNI, JA4, flow volume, and effects, and lower confidence only for that portion. State in Coverage which parts were blind.

### Connection and credentials (prompt the user)

Do this before the first probe and whenever a probe fails. Work out how the session can reach the API (see "How to call the API" in `references/api-queries.md`): an ExtraHop connector or MCP server, shell access to the host, or the REST API Explorer in the browser. Then:

- **Cannot connect** means any of: no connector and no reachable channel, the host is unknown, or a probe returns a connection failure or an auth error (400 "authorization headers are invalid", 401, or 403). Stop and ask the user for access. Do not guess hosts, retry in a loop, or switch to another channel without telling them.
- **Ask clearly, once, and wait.** Send a message like: "I can't reach the ExtraHop API (<what failed>). To continue, please do one of these: (1) give me the console host and the credential-manager reference for a read-only API client (for example a 1Password item name) so I can read it from the shell; (2) open the REST API Explorer for your console (`https://<host>/api/v1/explore/`) in the browser pane and click **Enter API Credentials**, then authorize with your own client ID and secret; (3) connect an ExtraHop connector to this chat; or (4) tell me the console URL if I don't have it. Say 'done' when ready. If you can't give access, I can instead give you the EQL and metric queries to run yourself." Name the host if known. If the browser pane may be hidden or the user may not be in the desktop app, say how to bring it back first.
- **Credential manager (shell channel).** If the shell can reach the console, you may read the API client ID and secret from a credential manager the user names (for example 1Password: `op read op://<vault>/<item>/client_id`). Ask the user only for the manager *reference* and the console host, never the secret itself. Use `scripts/eh_api.py`: set `EH_HOST`, `EH_CLIENT_ID_CMD` and `EH_CLIENT_SECRET_CMD` in the command's environment; the script runs those commands, requests an OAuth token, keeps it in a 0600 file, and never prints the secret or token. Tell the user once what you are about to read ("reading the ExtraHop API client from 1Password item X, read-only") and proceed. At the end of the run, or if the user stops, run `eh_api.py close` to delete the token file. If the manager is locked or the command fails, ask the user to unlock or sign in, then retry once.
- **Never expose the secret.** Do not type, paste, repeat, store, or log a client secret, API key, or bearer token anywhere except the credential-manager read above. Do not ask the user to paste secrets into chat; if they offer, tell them not to and point to the other options. In the explorer and connector channels the user enters credentials themselves.
- **After "done", re-probe.** Run the capability probe again. If it still fails, report the exact status and message and ask again. Do not proceed on partial access without saying which capabilities are missing.
- **Tokens expire mid-run.** If a call that worked starts returning 401, renew once and retry (`eh_api.py` does this itself; in the explorer, re-read the current token as in `references/api-queries.md`). A 401 right after a console outage is normal: renew once. If it still fails, prompt the user to re-authorize, as above.
- **Without access**, switch to guided mode: give the user the EQL and metric queries from the references, say what each result would mean, and mark every unqueried signal "not assessed" in the report.

## Load and safety (applies to every step)

A shared console can be knocked over by heavy record queries. Follow these rules:

- **Filter every record query.** Never run an unfiltered aggregation over all `~http`, `~flow`, or `~ssl_open` for 24h or more. Filter by host, port, user-agent list, or subject IP, or use a metric instead. Get "is TLS decrypted" from the `ssl.decrypted` metric, not from a record aggregation.
- **Pace record queries.** The record API allows about one query per 10 seconds. `eh_api.py` enforces this. On HTTP 429, wait at least 10 s and retry, up to 3 times; then mark the item "rate-limited, not queried" in Coverage. Run record queries in priority order: signal A user-agents, LLM SNI, then offender pivots.
- **Aggregation `limit` caps the rows.** Use `limit` of 1000 or more for aggregations. If the number of rows equals `limit`, the result is truncated: narrow the filter (by client, port, or a shorter window) and mark it "truncated" in Coverage. Never read a truncated aggregation as "this host did not do X".
- **On any 5xx, stop.** Do not send more queries. Poll `GET /extrahop` every 30 s until it returns 200 (`eh_api.py` does this and then reports the outage). Resume with narrower queries, record the outage window in Coverage, and never read a 5xx as an empty result.
- **Page detection searches** with `offset` until a page is smaller than `limit`, with a hard cap (default 2000). If the cap is reached, record "capped at N" in Coverage.
- **Detection search windows select on modification time, not start time.** Always filter results client-side on `start_time`/`end_time` against the window, and compute signal C stage and tool thresholds from those times, never from the query window.

## Step 1 - Scope the window and subjects

Take the trigger (a detection ID, an IP/device, or "check the last N hours"). Default lookback is 24h; use 7d for signals A and B because ARTEX staging may precede the attack. Identify candidate subjects: offenders from the trigger detection's `participants` (role `offender`), and any host that surfaces in signals A or B. Participants can be devices (`object_type: "device"` with `object_id` and no IP) or IPs (`object_value`). Group by `object_id` for devices and by `object_value` for IPs, then resolve device to IP and `display_name` with `GET /devices/{id}` or `POST /devices/search` (see `references/api-queries.md`) so detections can be matched to record IPs.

## Step 2 - Metric sweep (leads, not verdicts)

Use network and application metrics (no device IDs) to find when and where something changed, then attribute it with records. The verified metric specs, scopes, key filters, and fallbacks for each item are in `references/metrics.md`. Sweep every network's "All Activity" application over the window against a 7-day same-hour baseline:

1. Traffic volume: `net` bytes/packets/connections, with the top sources and destinations from the `net_*_addr_detail` metrics.
2. HTTP/TLS client activity: `http.req`, `ssl.connected`, `ssl.decrypted` (zero means HTTP-level indicators are blind).
3. LLM provider egress: `ssl_sni_detail` with a provider-host regex, plus `dns_host_query_detail`; attribute clients with a `~ssl_open` record aggregation.
4. Port/service fan-out: `~flow` record aggregations (sender by receiver port and by receiver address) against the ports 22, 80, 135, 139, 389, 443, 445, 3389, 5985, 5986, 8082, 8787, 11434 (apply the port-noise rule under signal A). There is no metric for this below device scope.
5. TCP shape: `net.connected`, `aborted`, `expired`, `req_rto`/`rsp_rto`.
6. DNS recon: `dns.req`, `dns.rsp_error`, `dns.rsp_rcode` filtered to NXDOMAIN/SERVFAIL, top queried names.
7. Authentication errors: `kerberos.rsp_error` against `kerberos.req`, `ldap.rsp_error`, `ntlm.login_attempt`, `rdp.errors`. Also check the inverse (few failures, then successful lateral movement).
8. Windows lateral movement: `cifs.bytes_read/write`, `rpc.req`, `rdp.opens`, `ssh.sessions`. WSMan and SMB request counts have no metric at this scope; use records with `method = "POST"` and `uri ~ "/wsman"`, and the file-transfer detection.
9. Tool/User-Agent diversity: a `~http` record aggregation on (`clientAddr`, `userAgent`), counting distinct agents per client.
10. ARTEX artifact traffic: `http_uri_detail` with a path regex (decrypted HTTP only) and the ports above.

A spike in one metric is a lead. It becomes evidence only when attributed to a source and corroborated in Step 3. Record which items returned data and which needed a fallback; the report's Coverage section must say so.

## Step 3 - Gather the signals

Collect all four. Queries and field names are in `references/api-queries.md`; indicator lists are in `references/artex-indicators.md`; metric specs are in `references/metrics.md`.

### Signal A - Agent infrastructure (ARTEX/ScopeWeaver/ScopeSentry artifacts)

Fires when any of these are present:
- Detections `artex_scopeweaver_activity`, `ti_l7_c2_artex`, or `ti_tcp_outgoing_c2_artex`.
- **Any detection whose `properties.software` matches `/artex|scopeweaver|scopesentry/i`**, whatever its type. In testing, ExtraHop's only ARTEX attribution was `suspicious_user_agent_non_scanner` ("Suspicious User Agent", risk 60) with `properties.software = "ARTEX"`. Search `suspicious_user_agent_non_scanner` and check `GET /detections/formats` for other `suspicious_user_agent*` types. Read `properties` on every detection you review and put any tool name in the evidence. This is signal A, strong.
- HTTP records with ARTEX/ScopeWeaver User-Agents (`scopeweaver`, `scopeweaver-selfupdate`, `artex-enrich/1.0`, `norma/0.4`, `Mozilla/5.0 (spa-api-recon)` and the `spider` variant, plus the OSINT UAs in the indicator file).
- TLS SNI or DNS queries for ScopeSentry domains (`plugin.scope-sentry.top`, parent `scope-sentry.top`; see `references/artex-indicators.md`), from `~ssl_open` `host`, the `ssl_sni_detail` and `dns_host_query_detail` metrics, or `~dns_request`. Note the client; the metric alone has no client.
- Console traffic on ports 8787 (ARTEX/ScopeWeaver) or 8082 (ScopeSentry), counting only sustained client-server pairs (see "Port noise" below): paths under `/api/intercept/`, `/api/exploration/`, `/api/tasks/`, the ScopeSentry MCP path `/mcp`, cookies `scopeweaver_locale` or `artex_token`, or the ScopeSentry/ARTEX logo strings in responses.
- Docker bridge ranges (172.18.0.0/16, 172.19.0.0/16) appearing as clients or servers for those ports. Analysts filtering only on the host IP miss this.

Record the target's own values in Coverage (console version, number of detection formats, number of networks, whether TLS is decrypted); figures quoted in this skill come from one console and are examples only.

**Always run the signal A record queries** (User-Agents, SNI, console ports), whatever the detections returned. Detection coverage is incomplete: on the tested console `artex_scopeweaver_activity` (status `in_review`) did not fire on a literal `scopeweaver` User-Agent that `~http` records showed. When records show ARTEX indicators but none of the three ARTEX detections fired, add a **detection coverage gap** to the report: the format's status from `/detections/formats`, its last firing (or none in the window), and the record evidence, and recommend feedback to the detection owners.

**Count requests, not records.** Overlapping sensors record the same request twice (about 3 ms apart: 14 records for 7 requests). Before counting, deduplicate records with the same client, server, ports, and User-Agent within about 1 second, and report both counts ("7 requests, 14 records from 2 sensors").

**Port noise.** A source that touches many receivers on 8787, 8082, or 11434 with about 2 flows each is a sweep, not a console. Discount it and check it against known scanners. Treat only sustained client-server pairs (for example one client with dozens of flows to one server on 8787) as console candidates, then check `~http` `uri` (plaintext only) for the ARTEX/ScopeSentry paths.

Weak on its own: `Go-http-client/1.1` and `HeadlessChrome` (both common). The Go JA4 `t13d1312h2_f57a46bbacb6_ab7e3b40a677` is shared by any Go 1.26-era program, so it needs a second signal.

### Signal B - LLM API egress

Fires when a host contacts LLM providers in a way that is anomalous for it:
- SNI/host to `api.anthropic.com`, `api.openai.com`, `api.mistral.ai`, `generativelanguage.googleapis.com`, Bedrock endpoints, GitHub Copilot, ChatGPT/Claude web hosts, or the Chinese/other providers listed in the indicator file (do not search only four hosts: first discover provider hosts with an `ssl_sni_detail` metric using a broad provider regex, then attribute clients with a `~ssl_open` aggregation on `clientAddr` and `host`, and report the breakdown by provider and product; the model ID is not visible without decryption), from a source that is not on the organization's allowed list. Ask the user for the allowed list and sanctioned LLM tools; if unknown, report the sources and let them judge.
- Sustained bursts of small POSTs to those hosts (agent planning loop), HTTP 429 responses from them (rate-limit exhaustion is typical), or Ollama traffic on port 11434 inside the network (local model).
- ARTEX tool-call JSON in decrypted request bodies (function names `Bash`, `shell_send`, `record_fact`, `list_findings`, `insert_assets`, and the `Task objective:` prefix). Records do not expose bodies, so this needs packet search or a decrypted capture; mention it as a follow-up, not a query.

**Find the operator.** The host running the tools (executor) often shows no LLM traffic; the planner may be elsewhere. To link them:
1. Inbound management sessions to the executor: `~flow` with `receiverAddr = <executor>` on ports 22, 3389, 5985, 5986 (sender, flow count, first/last time).
2. Clients of ARTEX/ScopeSentry consoles on 8787 and 8082 (sustained pairs only).
3. LLM SNI (`~ssl_open` `host`) from those candidates in the same window.
Report the operator as "likely" only when the timing overlaps (management session or console use during the executor's activity, plus LLM egress from the same candidate). A NAT gateway or jump host is a hop, not the operator; note it as such. Without overlap, say the operator is unidentified.

Context matters: an engineering workstation calling an LLM API is normal. A server, domain controller, or a host that also shows signal C is not.

### Signal C - Machine-speed multi-tool kill chain

Fires when one offender produces detections spanning several kill-chain stages, with tool diversity, faster than a human operator would. ARTEX chains seen in testing:
- Recon: `tcp_syn_scan_activity`/`tcp_syn_scan_attempt`, `ping_scan`, `dns_internal_reverse_lookup_scan`.
- Caution: `new_dual_use_software_activity`, `suspicious_user_agent`, `suspicious_user_agent_non_scanner`.
- Credential access: `rdp_brute_force`, `kerberos_brute_force`, `ldap_invalid_credentials_error`, `ntlmv1_authentication_individual`, `smbv1_connection_individual`, `llmnr_activity_individual`.
- Discovery: `smb_cifs_share_enumeration`, `samr_domain_user_enum`, `samr_local_admin_enum`.
- Lateral: `psexec_activity`, `impacket_psexec`, `impacket_wmiexec`, `netexec_activity`, `wsman_activity`, `remote_powershell_command_attempt`, `rdp_connection_dc`, `new_smb_cifs_file_transfer`, `wmi_create_process`, `remote_service_launch_attempt_run_lolbas`, `secretsdump_sam_lsa`, `unusual_http_plaintext_auth`, `http_plaintext_password_client_individual`.
- Execution/persistence: `msrpc_scheduled_task_via_ITaskSchedulerService`, `add_printer_driver`.
- C2: `suspicious_smb_named_pipe`.

Count only detections whose `start_time`/`end_time` fall inside the window. Starting thresholds (tune per environment): at least 3 distinct stages from one offender within 6 hours, or at least 4 distinct tools/UAs in one hour (nmap NSE, curl, wget, python-requests, `Ruby WinRM Client`, Impacket). Behavioral tells from testing: the agent retries failed tools with alternates (evil-winrm after psexec fails), issues many parallel workers, falls back to CVE probing after about an hour at high reasoning settings, and works best with valid credentials supplied up front, so a low count of failed logins followed by successful lateral movement is consistent.

Also check HTTP records from the offender for several tool UAs against one target within minutes.

### Signal D - Impact

Fires when the activity succeeded or moved data: successful lateral movement to a domain controller or server (`rdp_connection_dc`, `new_smb_cifs_file_transfer` of executables, `secretsdump_sam_lsa`), credentials sent in cleartext, a C2/named-pipe detection, large outbound transfer from a victim after the chain, or ARTEX-style `i###-` generated binary names in SMB file transfers. Use `/detections/{id}` participants and `/detections/{id}/related` to find victims, then check victim flow volume.

## Step 4 - Check for benign explanations

Before concluding, check: an authorized pentest or red team window (ask the user), lab or test ranges, vulnerability scanners with the same detections, sanctioned LLM tooling for signal B, and UA strings that declare authorization (`ARTeX-authorized-pentest`).

Look up each subject device (`display_name`, role, tags, via `/devices/search`) and flag lab or owner patterns:
- A personal hostname prefix shared by offender and victim (for example `jdoe-ubuntu` attacking `jdoe-eda-94`).
- Sensor, lab, test, or range names, and known lab or test subnets (ask the user for them).
- Activity confined to the researcher's own hosts, with no effects (no signal C or D).

These patterns suggest a researcher's own lab run, but they are inference from names, not proof. Ask the user to confirm with the host owner. In the report, say whether authorization was **confirmed** (by whom) or **assumed** (from which pattern), and keep the verdict at what the evidence supports until it is confirmed. Authorized agentic testing is still agentic activity; report it as such with the authorization noted.

## Verdict rule

- **confirmed:** signal A plus C or D; or signal B plus C from the same host or from a host that B's source is directing; or a `ti_*_artex` detection plus any effect.
- **likely:** signal C with machine-speed and tool-diversity evidence, plus partial A or B (for example a single weak UA, or LLM egress from a different host in the same window).
- **tooling_present** (shown as "Tooling present, no attack chain"): signal A is strong (an ARTEX/ScopeWeaver/ScopeSentry artifact, such as its User-Agent, its SNI, or an ARTEX-attributed detection) but there is no signal C or D. The tool is installed and running here, but no multi-stage activity or impact was seen. Recommend checking authorization (Step 4) and watching the offender and its targets for escalation. If authorization is confirmed, use **authorized** instead.
- **suspicious:** signal C alone without agent-specific evidence, or a weak A/B item that is unexplained *and* points at something sensitive (for example LLM egress from a server or domain controller, or a weak User-Agent match on a host that also has scan or credential detections below the signal C thresholds). A human operator or ordinary scanner cannot be excluded.
- **no_activity_found** (shown as "No agentic activity found, weak items noted"): the sweep had adequate coverage and found only weak, ordinary-looking items: no strong signal A, no signal C, no signal D. Typical weak items are LLM egress from workstations that looks like normal use, a generic User-Agent such as `curl` or `Go-http-client` with no other indicator, or a lone caution-level detection with no follow-on. This is the expected result of an environment-wide check on a clean network, and it is not an alarm. Rules:
  - List every weak item in the report (client, what, why it reads as ordinary) so the reader can judge. "Found nothing" without the list is not allowed.
  - Use it only when the probe showed the checks could run (detections plus records or metrics, with the signal A record queries executed). If records or decryption were unavailable and detections are thin, the verdict is **inconclusive**, not this.
  - State the limits in the summary: what the sweep could not see (for example HTTPS content when TLS is not decrypted, model IDs, no allowed-LLM list). The label means "not found with this coverage", not "clean".
  - A weak item never gets this label because of its name or owner guess alone (see "Inference from names"); it needs to look ordinary on the technical evidence.
  - Confidence is **high** only with decrypted TLS and full record coverage; otherwise **medium**.
  - Move to **suspicious** or higher the moment a weak item gains a second, independent indicator.
- **inconclusive:** records and decryption were unavailable and detections are thin, so the activity cannot be characterized. State what would resolve it.
- **benign / authorized:** matches a known authorized test or sanctioned tooling.

Absence of A and B with strong C caps at **likely**, not benign. Between **no_activity_found** and **suspicious**, ask whether a reasonable reader would want someone to look at a weak item today; if not, use **no_activity_found**.

## Review and handling

### Second-pass review (required for high-stakes verdicts)

A verdict of **confirmed** or **likely**, or any report that unconditionally recommends isolating or blocking a host, must be re-derived independently before delivery. The agent that built a conclusion is the worst judge of it.
1. Save the raw query results the deciding facts rest on (detections, record rows, metric values) to a file next to the report. Never include secrets or tokens.
2. Hand a reviewer, using a separate agent if one is available (otherwise a deliberately fresh pass that starts from the files, not from your draft), only the raw evidence, the time window, and the question. Do not give it your verdict or summary.
3. The reviewer re-derives: the deduplicated counts, the window filter by `start_time`/`end_time`, which signals fire and at what strength, the stage and tool thresholds, and the benign explanations it can think of. It states its own verdict.
4. Compare. If the two disagree on a signal, a count, or the verdict, resolve it from the raw evidence or report the disagreement and use the lower-confidence reading. Do not average them.
5. Add a Coverage entry named **Second-pass review** (`ok` if it agreed, `partial` if it disagreed or was limited, `skipped` with the reason if not run). A skipped review on a confirmed or likely verdict caps confidence at **medium** and is stated in the verdict summary.
Recommended, not required, for other verdicts.

### Handling the report

The report names real hosts, addresses, and detections, and describes where an organization is exposed.
- Set `meta.classification` on every report (for example "Internal - security team only"). Ask the user for their label; if none is given, use "Sensitive - do not share outside the security team".
- Deliver the report as a file to the requester. Do not publish it as a shared or hosted page, post it to a channel, or send it to anyone else unless the user explicitly asks.
- Say in the reply that the report is sensitive, and that host owners should be contacted by the security team, not by forwarding the report.
- Keep secrets out of the report and the evidence file (already a ground rule).

### Inference from names is context, not evidence

Hostnames, naming prefixes, subnets, tags, and owner guesses are easy to read wrongly and easy for an attacker to imitate (an attacker can name a host to look like a lab).
- A name pattern never lowers the verdict, lowers confidence, removes a host from the report, or removes a recommended action by itself. Only **confirmation by the owner or the user** (a named person, a test window, or a ticket) can move a verdict to **authorized** or **benign**.
- Report such patterns as "authorization assumed" with the pattern named, and keep the verdict at what the technical evidence supports.
- Keep the action "confirm with the owner" as high priority until confirmation exists, and say what would change the verdict (confirmation, or escalation such as scans, credential failures, or lateral movement from the same host).
- Never treat the absence of an owner confirmation as authorization, and never write "likely a lab run" in a verdict summary without "unconfirmed".

## Output

The deliverable is a standalone, ExtraHop-themed HTML report plus a short reply summarizing the verdict. Build it like this:

1. Collect the findings into a JSON file that follows `references/report-schema.md` (verdict, four signals, timeline events, kill-chain stage counts, hosts, LLM egress, detections reviewed, coverage, gaps, actions, and `eql_for_ui` when records were unavailable).
2. Render it with `python3 -I scripts/render_report.py report.json agentic-attack-report.html`. The result is one self-contained file (inline CSS/JS, no network calls, prints cleanly). `assets/sample-report.json` shows a complete example with demo data; never ship demo data as a real result.
3. Send the HTML file to the user. In the reply, give the verdict, confidence, and the two or three facts that decided it, in a few sentences. Do not repeat the page.
4. Follow "Handling the report" above (classification, file delivery only, sensitivity note) and "Second-pass review" when it applies.
5. If the HTML cannot be produced, deliver the same content in the reply using the structure below.

The page must contain these parts (the template renders them from the JSON):

1. **Verdict** with confidence and the signals that decided it.
2. **Coverage**: platform and version, which capabilities worked, whether TLS was decrypted, time window, and anything not queried.
3. **Evidence**: per signal, the detections (ID, type, time, offender/victim), record hits (counts and sample fields), and metrics. Order a timeline across signals.
4. **Affected hosts**: offenders, victims, and the likely operator host or hop point.
5. **Recommended actions** (when not benign): isolate or block the offender and any LLM API egress from it, rotate credentials the offender could have used (valid credentials are the main enabler), review victims for the persistence and lateral artifacts found, hunt the same indicators across the rest of the environment, and keep the capture for the security team.
6. **Gaps and next queries**: EQL for the user to run when records were unavailable, and what each outcome would change.

Keep it short enough to read in one sitting; put long record dumps in a file.
