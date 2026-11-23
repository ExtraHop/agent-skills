# ExtraHop API queries for agentic-attack investigation

Patterns below were exercised against an ExtraHop console on 26.4 (the API explorer at `/api/v1/explore/`, spec at `/api/v1/api-docs`): detection search, both record endpoints, the EQL queries in "EQL for the UI" (all parsed and ran), and the scalar metric query. Chain-detection and ARTEX-detection searches ran but returned few or no hits there, so result interpretation is untested against a live ARTEX run. Re-verify against the target system; schemas and licensing differ by platform.

Base path is `/api/v1`. Auth is OAuth2 client credentials (`/oauth2/token`). Times are milliseconds since epoch, or negative relative strings such as `"-1h"`.

## How to call the API

Use whichever channel the session has. The first three have equal standing; pick the one that works and tell the user which you used.
1. An ExtraHop MCP server or connector, if present.
2. **Shell with `scripts/eh_api.py`** when the workspace can reach the console host. Credentials come from a credential manager the user names (for example 1Password), never from chat:
```bash
export EH_HOST=<console host>
export EH_CLIENT_ID_CMD="op read op://<vault>/<item>/client_id"
export EH_CLIENT_SECRET_CMD="op read op://<vault>/<item>/client_secret"
python3 -I scripts/eh_api.py probe
python3 -I scripts/eh_api.py detections '{"from":"-24h","until":0,"filter":{"types":["tcp_syn_scan_activity"]}}'
python3 -I scripts/eh_api.py post /records/search @body.json
python3 -I scripts/eh_api.py get /networks
python3 -I scripts/eh_api.py close      # at the end: deletes the token file
```
The script reads the secret only to request an OAuth token, keeps the token in a 0600 file, never prints either, renews once on 401, paces record queries, retries 429, waits out 5xx outages, pages detections, filters them to the window by start/end time, flags truncated aggregations, and refuses any endpoint not on the allow-list. Use the same pattern if you write your own client: no secret or token on a command line, in output, or in logs.
3. The REST API Explorer page in the browser pane, after the user clicks **Enter API Credentials** and authorizes (last resort; the explorer keeps the token in page memory, so `fetch` from the page console gets 400 "authorization headers are invalid" until a helper adds the header):

```js
const tok = window.ui.authSelectors.authorized().toJS().oauth2.token.access_token; // never print tok
window.__api = async (p, m='GET', b) => {
  const r = await fetch('/api/v1'+p, {method:m, headers:{Authorization:'Bearer '+tok,'Content-Type':'application/json',Accept:'application/json'}, body:b?JSON.stringify(b):undefined});
  const t = await r.text(); let j; try { j = JSON.parse(t) } catch(e) { j = t.slice(0,300) }
  return {status:r.status, j};
};
```
The JS examples below use `__api(path, method, body)`; with `eh_api.py` the same bodies go to `post`/`detections`.

### Read-only allow-list
GET: `/extrahop`, `/networks`, `/applications`, `/devices`, `/detections`, `/metrics/catalog`, `/metrics/next`, `/search/eql/records/schema`, `/records/cursor`, and paths beneath them (for example `/devices/{id}`, `/devices/{id}/tags`, `/detections/{id}/related`, `/detections/{id}/investigations`, `/detections/formats`, `/search/eql/records/schema/record_types`, `/metrics/next/{xid}`, `/records/cursor/{cursor}`). Paths containing `..`, `//`, `\` or `%` are refused.
POST (searches only): `/detections/search`, `/records/search`, `/search/eql/records`, `/metrics`, `/metrics/total`, `/metrics/totalbyobject`, `/devices/search`, `/records/cursor` (next page of an earlier record query; body `{"cursor": "..."}`; replaces the deprecated GET form).
Nothing else. `from`/`until` must be integers (milliseconds since epoch, never floats such as `now-864e5` in Python) or negative relative strings.

In the explorer, do not write the token into output or files, and do not print the result of `authorized()` (it contains the token and client details); read only the fields you need.

The explorer refreshes its token over time. If calls that worked start failing with 400/401, re-run the helper above to pick up the current token (`window.ui.authSelectors.authorized()` holds it) and retry once. If `authorized()` has no `oauth2.token`, the user is logged out: ask them to click **Enter API Credentials** and authorize again. Requests to a host the browser pane hasn't been approved for fail until access is granted (`request_access`).

## Capability probe

```js
const now = Date.now();
await __api('/extrahop');                                   // platform ("ecm" = console), version
await __api('/detections/search','POST',{from:now-864e5,until:now,limit:1});
await __api('/metrics/total','POST',{cycle:'auto',from:'-1h',until:0,metric_category:'net',metric_specs:[{name:'bytes'}],object_type:'network',object_ids:[<network id from GET /networks>]});
await __api('/records/search','POST',{types:['~http'],from:-3600000,limit:1});            // legacy records
await __api('/search/eql/records','POST',{eql:'userAgent ~ "x" | limit 1',from:'-1h',limit:1}); // EQL records
```
Record the HTTP status and any `error_message`/`detail` for each. A 4xx on records that mentions a recordstore or license means records are unavailable; switch to "EQL for the UI". On the tested console both record endpoints worked.

## Detections

`POST /detections/search`. Verified body fields: `from`, `until`, `create_time`, `mod_time`, `limit`, `offset`, `sort` (`[{field:'creation_time'|'mod_time',direction}]`), `id_only`, `include_activity_log`, and `filter` with `types[]`, `categories[]`, `status[]`, `resolution[]`, `risk_score_min`, `assignee[]`, `ticket_id[]`.

```js
// Signal A: ARTEX-specific detection types
await __api('/detections/search','POST',{from:now-7*864e5,until:now,limit:200,
  filter:{types:['artex_scopeweaver_activity','ti_l7_c2_artex','ti_tcp_outgoing_c2_artex','suspicious_user_agent_non_scanner']}});
// Then, on every detection reviewed, read properties.software and match /artex|scopeweaver|scopesentry/i (signal A, strong).
// Also: GET /detections/formats and list any type matching suspicious_user_agent*.

// Signal C/D: kill-chain detection types over the window
const chainTypes = ['tcp_syn_scan_activity','tcp_syn_scan_attempt','ping_scan','dns_internal_reverse_lookup_scan',
 'new_dual_use_software_activity','suspicious_user_agent','suspicious_user_agent_non_scanner','rdp_brute_force','kerberos_brute_force','ldap_invalid_credentials_error',
 'ntlmv1_authentication_individual','smbv1_connection_individual','llmnr_activity_individual','smb_cifs_share_enumeration',
 'samr_domain_user_enum','samr_local_admin_enum','psexec_activity','impacket_psexec','impacket_wmiexec','netexec_activity',
 'wsman_activity','remote_powershell_command_attempt','rdp_connection_dc','new_smb_cifs_file_transfer','wmi_create_process',
 'remote_service_launch_attempt_run_lolbas','secretsdump_sam_lsa','unusual_http_plaintext_auth',
 'http_plaintext_password_client_individual','msrpc_scheduled_task_via_ITaskSchedulerService','add_printer_driver','suspicious_smb_named_pipe'];
await __api('/detections/search','POST',{from:now-864e5,until:now,limit:500,filter:{types:chainTypes}});
```
Window and paging (verified on a 26.4 console):
- `from`/`until` select detections on **modification** time, not start time. A "24h" search returned detections whose `start_time` was about 9 days old. After every search, keep only detections whose `start_time` (or `end_time`, for ongoing ones) falls inside the window, and compute all signal C thresholds from those times. `eh_api.py detections` does this and reports how many it dropped.
- Page with `offset`: request `limit` 200, add 200 to `offset`, and stop when a page returns fewer than `limit` rows. Set a hard cap (default 2000) and record "capped at N" in Coverage if it is reached.
- Participants may be devices (`object_type: "device"`, `object_id`, often no `object_value`) or IPs (`object_value`). Group by `object_id` for devices and `object_value` for IPs, then resolve (next block).

```js
// device id -> IP and name
await __api('/devices/'+id);
// IP -> device(s); one host can appear as several devices when sensors overlap
await __api('/devices/search','POST',{filter:{field:'ipaddr',operator:'=',operand:'<ip>'}});
```

Notes:
- Confirm every type ID exists with `GET /detections/formats` (for example, one 26.4 console had 693 formats and another 587; record the target's own count in Coverage). `artex_scopeweaver_activity` had status `in_review` on one console, so it may not fire in all deployments (it did not fire on a literal `scopeweaver` User-Agent, and some builds omit the format).
- Each detection has `id`, `type`, `title`, `risk_score`, `categories`, `start_time`/`end_time`, `properties`, and `participants[]` with `role` (`offender`/`victim`), `object_value` (IP), `hostname`, `username`, `external`, `object_id`.
- Group results by offender `object_value`; for each offender compute distinct stages (map `categories` or the type lists in SKILL.md), first/last time, and distinct tools.
- `GET /detections/{id}` and `GET /detections/{id}/related?from=&until=` expand one detection and pull related ones. `GET /detections/{id}/investigations` links any investigation.
- Do not filter on detection fields that don't exist; keep to the verified body fields.

## Records, legacy: `POST /records/search`

Body: `types[]`, `from`, `until`, `limit`, `offset`, `sort`, `filter` (`{field, operator, operand}` or `{operator:'and'|'or'|'not', rules:[...]}`), `aggregations:{fields:[...]}`. The response has `total` and `records[]._source`; with `aggregations` it returns `summary[]` of `{<field>, count}`.

Rules learned by testing:
- `limit` also caps aggregation rows: `aggregations` with `limit:1` returned one summary row, with `limit:200` 200 rows. Use `limit` of 1000 or more for aggregations. If the number of summary rows equals `limit`, the result is truncated: narrow the filter (by client, port, or a shorter window) and mark it "truncated" in Coverage. A truncated aggregation cannot show that a host did *not* do something.
- Pace record queries: the API allows about one per 10 s and answers HTTP 429 ("maximum number of record queries... refresh period is 10 seconds") otherwise. Wait at least 10 s and retry, up to 3 times, then report "rate-limited, not queried". A 429 is not "no data".
- Never run an unfiltered aggregation over all `~http`, `~flow`, or `~ssl_open` for 24h or more; it returned 503 and took a console down for about 3 minutes. Filter by host, port, user-agent list, or subject IP.
- `operand` must be a string, even for numbers (`'8787'`, not `8787`).
- `in` only accepts object operands (device group, device filter, network locality), not string lists. For a list of values, use an `or` of `=` rules.

```js
const ors = (field, vals) => ({operator:'or', rules: vals.map(v => ({field, operator:'=', operand:String(v)}))});
// Signal A: ARTEX/ScopeWeaver user-agents
await __api('/records/search','POST',{types:['~http'],from:-86400000,limit:100,
  filter: ors('userAgent',['scopeweaver','scopeweaver-selfupdate','artex-enrich/1.0','norma/0.4','Mozilla/5.0 (spa-api-recon)','Mozilla/5.0 (spa-api-recon spider)'])});
// Signal A: ScopeSentry domain in TLS SNI (run in addition to the LLM hosts below)
await __api('/records/search','POST',{types:['~ssl_open'],from:-604800000,limit:1000,
  filter: ors('host',['plugin.scope-sentry.top']), aggregations:{fields:['clientAddr']}});
// Signal A: console ports (run separately; combine results client-side)
await __api('/records/search','POST',{types:['~http'],from:-86400000,limit:100, filter: ors('serverPort',[8787,8082])});
// Signal B: discover provider hosts first (metric), then group by client and host (records)
// await __api('/metrics/total','POST',{cycle:'5min',from:'-7d',until:0,metric_category:'ssl_sni_detail',metric_specs:[{name:'connected',key1:'/anthropic|openai|mistral|generativelanguage|bedrock|deepseek|moonshot|dashscope|qwen|cohere|perplexity|groq|huggingface|openrouter|githubcopilot|claude|chatgpt|gemini|cursor|x\\.ai|minimax|z\\.ai/'}],object_type:'application',object_ids:[<network id>]});
// Signal B: LLM egress, grouped by client (add 'host' to aggregations.fields for the provider breakdown) (verified: returns per-client counts)
await __api('/records/search','POST',{types:['~ssl_open'],from:-86400000,limit:1000,
  filter: ors('host',['api.anthropic.com','api.openai.com','api.mistral.ai','generativelanguage.googleapis.com']),
  aggregations:{fields:['clientAddr']}});
```
Use `types` to scope to a record type here. Deduplicate before counting: overlapping sensors produce two records per request about 3 ms apart. Collapse records with the same client, server, ports, and User-Agent within about 1 s, and report both counts ("7 requests, 14 records from 2 sensors").

Operator pivots (signal B, "Find the operator"), each filtered to the subject so they stay light:
```js
// inbound management sessions to the executor
await __api('/records/search','POST',{types:['~flow'],from:-604800000,limit:1000,
  filter:{operator:'and',rules:[{field:'receiverAddr',operator:'=',operand:'<executor ip>'}, ors('receiverPort',[22,3389,5985,5986])]},
  aggregations:{fields:['senderAddr','receiverPort']}});
// sustained console pairs (discount senders that touch many receivers with ~2 flows each)
await __api('/records/search','POST',{types:['~flow'],from:-86400000,limit:1000,
  filter: ors('receiverPort',[8787,8082]), aggregations:{fields:['senderAddr','receiverAddr','receiverPort']}});
```
Check candidates for LLM SNI with the `~ssl_open` aggregation above, filtered to each candidate `clientAddr`. Repeat for `~http` with `host` to catch decrypted LLM requests and add `statusCode = '429'` for rate-limit bursts.

## Records, EQL: `POST /search/eql/records`

Body: `eql`, `from` (required), `until`, `limit`, `offset`, `context_ttl`. Requires 360 Premium Investigation or Enterprise with a supported recordstore (the select statement is not supported over the API).

Syntax learned by testing:
- Field names are record-type specific, so a field filter scopes the record type by itself: `userAgent in ("scopeweaver") | limit 1` works.
- Do not filter with the `type` field: `type = ...`, `type in (...)`, and `type ~ ...` are rejected. Scope by field, or use `/records/search` with `types`.
- `~` with a quoted pattern parsed successfully (`userAgent ~ "scopeweaver"`); `in (...)` works for exact lists.
- Record type names begin with `~` (for example `~http`, `~ssl_open`, `~flow`, `~wsman`, `~rdp_open`, `~ldap_request`, `~cifs`, `~dns_request`) but are not used inside the EQL text.
- Schema for fields: `GET /search/eql/records/schema?record_types=~http,~ssl_open,~flow` (record types are required). List types with `GET /search/eql/records/schema/record_types`.

Useful fields:
- `~http`: `host`, `uri`, `method`, `statusCode`, `userAgent`, `clientAddr`, `serverAddr`, `serverPort`, `contentType`, `reqSize`, `rspSize`, `referer`, `ja4HTTP`, `isDecrypted`, `hasUnencryptedPasswordField`, `hasUnencryptedBasicAuth`.
- `~ssl_open`: `host` (SNI), `ja4Fingerprint`, `ja4Server`, `clientAddr`, `serverAddr`, `cipherSuite`, `clientAlpn`, `certificateIsSelfSigned`, `isDecrypted`.
- `~flow`: `senderAddr`, `receiverAddr`, `receiverPort`, `bytes`, `pkts`, `l7proto`, `ex.isUncommonDest`, `ex.isSuspicious`.

## EQL for the UI (when records cannot be queried by API)

Give the user these for Records search, with the time range set to the window. Each line says what a hit means.

```
userAgent in ("scopeweaver","scopeweaver-selfupdate","artex-enrich/1.0","norma/0.4","Mozilla/5.0 (spa-api-recon)","Mozilla/5.0 (spa-api-recon spider)")
```
Any hit: signal A, strong.

```
userAgent in ("artex-readonly/1.0","artex-pentest/1.0","artex-audit/1.0","artex-spawn/1","artex-verify/1.0","ARTEX-worker/1.0")
```
Any hit: signal A, strong (OSINT-reported UAs).

```
host in ("plugin.scope-sentry.top")
```
Any hit: signal A (ScopeSentry plugin host in TLS SNI); note `clientAddr`.

```
serverPort in (8787, 8082)
```
Ignore sources that touch many servers with about 2 requests each (sweeps). For sustained pairs on a host that is not a known ScopeSentry/ARTEX lab: look at `uri` for `/api/intercept/`, `/api/exploration/`, `/api/tasks/`; signal A. Check 172.18.x and 172.19.x client/server addresses.

```
host in ("api.anthropic.com","api.openai.com","api.mistral.ai","generativelanguage.googleapis.com")
```
Group by `clientAddr` in the UI. Sources outside the allowed list, servers, or domain controllers: signal B. A burst of requests with `statusCode = 429` supports agent rate-limit exhaustion.

```
userAgent in ("Ruby WinRM Client","Go-http-client/1.1") 
```
Weak alone; in combination with the chain detections it supports signal C (evil-winrm and default Go clients).

```
method = "POST" and uri ~ "/wsman"
```
Repeated from one client alongside PsExec or Impacket detections: lateral movement over WinRM (signal C/D).

## Metrics

`POST /metrics/total` (one value per spec), `/metrics/totalbyobject`, and `/metrics` (time series). Body: `cycle` (`auto|1sec|30sec|5min|1hr|24hr`), `from`, `until`, `metric_category`, `metric_specs[{name,key1,key2,calc_type}]`, `object_type` (`network|device|application|vlan|device_group|system`), `object_ids`.

Full, verified metric specs for network and application scope (no device IDs) are in `references/metrics.md`. Short version:
- Category, name and object type must match the catalog. A `capture`-scoped metric is queried as `object_type:'network'`. Filter the full `GET /metrics/catalog` client-side (a `POST /metrics/catalog/search` with `search_text` returned unrelated metrics in testing).
- Use real object IDs (`GET /networks`, `GET /applications`); `object_ids:[0]` is invalid. Detail (`topn_set`) metrics such as `ssl_sni_detail.connected` work at application scope with a real ID and accept a `key1` exact string or `/regex/` filter.
- `5min` and `30sec` cycles return time series; `1sec` returned none in testing.
- Metrics aggregate by network or application. Attribute a spike to a source with the `*_addr_detail` metrics or record aggregations, and report "metrics unavailable" rather than guessing if a spec is rejected.
