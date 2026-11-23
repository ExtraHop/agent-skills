# Metric hunting (network and application scope)

Verified against one console on 26.4 (1h and 24h windows); names and counts below are examples, not guarantees. Re-check names with `GET /metrics/catalog` on the target; catalogs differ by build and enabled protocols. No device IDs are needed for anything below.

## Object types and IDs

- The catalog labels scope as `capture`, `application`, `device`, `system`, `vlan`, `flow_*`. A `capture` metric is queried with `object_type: "network"`. There is no `site` object type in the API enum or the catalog; use networks and applications.
- Network IDs: `GET /networks`. Application IDs: `GET /applications`. Each network has an "All Activity" application, and on the console tested its ID equalled the network's ID (this may differ on yours). Confirm with `GET /applications` and loop over every network.
- `object_ids:[0]` is invalid. Detail (`topn_set`) metrics fail with "invalid stat name" or "spec name or category is incorrect" if the category/name/object_type triple is wrong, so check the catalog first.

## Query shapes

```js
const m = (category, name, object_type, id, key1, cycle='5min', from='-1h') =>
  __api('/metrics/total','POST',{cycle, from, until:0, metric_category:category,
    metric_specs:[Object.assign({name}, key1 ? {key1} : {})], object_type, object_ids:[id]});
// scalar:  stats[0].values[0] is a number
// topn_set: stats[0].values[0] is [{key:{key_type,str|addr,...}, vtype, value}, ...]
// time series (spikes): POST /metrics with the same body; one point per bucket
```
- `key1` filters topn metrics: an exact string works (`'api.openai.com'`) and a regex in slashes works (`'/api\\.(openai|anthropic|mistral)\\.(com|ai)/'`).
- Time series buckets: `5min` and `30sec` returned points; `1sec` returned none for a one-minute window (retention). Use 5min for baselines and 30sec for the last hours.
- Record aggregations used as fallbacks (items 1, 4, 9 and LLM client attribution): `limit` also caps the aggregation rows, so use `limit` of 1000 or more, and if rows equal `limit` mark the result "truncated" and narrow the filter. Never run them unfiltered over 24h or more; use a host, port, or subject-IP filter. Prefer the `ssl.decrypted` metric over a record aggregation for the decrypted check. Record queries are paced to about one per 10 s.
- Metrics aggregate by network or application, not by source. When a spike or hit needs attribution, use the `*_addr_detail` topn metrics or the record aggregations below.

## Item by item

Status: **V** = ran and returned data, **C** = in the catalog but not run, **R** = no network/application metric, use records or detections.

| # | What to look for | Metric specs (category.name, scope) | Status | Fallback or note |
|---|---|---|---|---|
| 1 | Traffic volume spike | `net.bytes`, `net.pkts`, `net.external_bytes_out` (network); `net.connected`, `net.req_bytes`, `net.rsp_bytes` (application) | V (bytes, pkts, external_bytes_out, connected) | Series at 5min/30sec. Attribute with `net_client_addr_detail.connected` and `net_server_addr_detail.connected` (application, topn; V). Flow count: `POST /records/search` `~flow` with aggregations. |
| 2 | HTTP/HTTPS client activity | `http.req` (application or network), `http.rsp_error`, `ssl.connected`, `ssl.decrypted` (application) | V | By client: `http_client_addr_detail.req` (V). By URI: `http_uri_detail.req` (V). `ssl.decrypted` of 0 means HTTP-level indicators are blind. |
| 3 | LLM provider egress | `ssl_sni_detail.connected`, `ssl_sni_detail.req_l2_bytes` (application, topn, with `key1` regex) | V | The regex query returned counts per provider host. SNI metrics have no client; get the client with a `~ssl_open` record aggregation on `clientAddr`. For 429 bursts use `~http` records (`statusCode`); `http.status_code` (topn) is C. Also `dns_host_query_detail.req` with a host regex (V) to catch lookups that never connect. |
| 4 | Port/service fan-out | none at network/application scope | R | Records: `~flow` aggregations on (`senderAddr`, `receiverPort`) and (`senderAddr`, `receiverAddr`) both work (V). Count distinct `receiverPort` and `receiverAddr` per sender, focused on 22, 80, 135, 139, 389, 443, 445, 3389, 5985, 5986, 8082, 8787, 11434. `netflow_proto_port_detail.bytes/pkts` exist only for NetFlow sources. |
| 5 | TCP scan/failure shape | `net.connected`, `net.aborted`, `net.closed`, `net.expired`, `net.req_rto`, `net.rsp_rto` (application) | V (connected, aborted, expired, req_rto) | High `aborted` or `expired` relative to `connected` is the scan shape. No retransmit metric below device scope, so pair with `tcp_syn_scan_activity` and `tcp_syn_scan_attempt` detections. |
| 6 | DNS recon | `dns.req`, `dns.rsp_error` (application); `dns.rsp_rcode` (topn; `key1:'/NXDOMAIN/'` V, `'/SERVFAIL/'` C); `dns_host_query_detail.req` (topn names, V) | V | There is no NXDOMAIN metric by name; use `rsp_rcode` with a key filter. Client attribution: `dns_client_addr_detail` (C) or `~dns_request` record aggregation on `clientAddr`. Reverse-lookup volume: `dns_internal_reverse_lookup_scan` detection. |
| 7 | Authentication error bursts | `kerberos.rsp_error` against `kerberos.req`; `ldap.rsp_error`, `ldap.error_msg_short` (topn); `ntlm.login_attempt` (network); `rdp.errors`, `rdp.opens` (application) | V | NTLM has no failure split below device scope; SMB auth failures have no metric. Use detections (`kerberos_brute_force`, `rdp_brute_force`, `ldap_invalid_credentials_error`, `ntlmv1_authentication_individual`) and `~cifs` records. Watch the inverse: few errors followed by successful lateral movement. |
| 8 | Windows lateral movement | `cifs.bytes_read`, `cifs.bytes_write` (network); `rpc.req`, `rpc.req_op` (topn); `rdp.opens`; `ssh.sessions` (application) | V (cifs, rpc.req, rdp.opens, ssh.sessions) | WSMan/WinRM has no metric below device scope (`wsman_*` are device-only): use records `method = "POST" and uri ~ "/wsman"` (a pattern match, so `/wsman?PSVersion=...` is included) or `http_uri_detail.req` with `key1:'/wsman/'` (mechanism V, no WSMan traffic on the test console). SMB request and file-transfer counts: `new_smb_cifs_file_transfer` detection or `~cifs` records. Client attribution: `rdp_client_addr_detail`, `rpc_client_addr_detail`, `ssh_client_addr_detail` (all C). Username grouping needs records or detection participants. |
| 9 | Tool/User-Agent diversity | no metric | R | `POST /records/search` on `~http` with `aggregations:{fields:['clientAddr','userAgent']}` works (V). Count distinct `userAgent` per `clientAddr`, then match against curl, Wget, python-requests, Nmap Scripting Engine, Ruby WinRM Client, Go-http-client/1.1. Four or more distinct tools in an hour from one source is the working threshold. Add the Impacket/NetExec detections. |
| 10 | ARTEX console/artifact traffic | `http_uri_detail.req` with `key1` regex for the ARTEX paths (mechanism V; ARTEX paths untested) | V (mechanism) | Needs decrypted HTTP. Ports 8787 and 8082: `~flow` aggregation on `receiverPort` or `~http` `serverPort`. User-Agents: record aggregation as in item 9. |

## How to read the results

- Establish a baseline first: the same metric, same scope, same hour of day, previous 7 days (median). A bucket at more than about 3x the median, from a source that was quiet, is a candidate spike. Treat that as a starting point to tune per environment.
- A spike is not evidence by itself. It is a lead: attribute it to a source with the `*_addr_detail` metrics or records, then see whether detections (signal C) and LLM egress (signal B) line up on the same source and time.
- Volume rising together with fan-out across many destinations and ports, a TCP `aborted`/`expired` rise, a DNS NXDOMAIN rise, and LLM provider SNI from the same source is the metric profile of fast agent reconnaissance.
- Report which items were checked, which returned data, and which fell back to records or detections in the report's Coverage section. Never treat a failed or empty metric as "clear" without saying why.
