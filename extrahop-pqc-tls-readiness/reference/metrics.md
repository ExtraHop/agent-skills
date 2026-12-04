# RevealX metric names, response shapes and coverage

Verify each metric's coverage on the target sensor and window.

## Stats

Resolve the built-in group for each protocol and role. Use the same pinned window,
cycle and metric specs for group totals (`POST /metrics/total`, `object_type=device_group`)
and device measurements (`POST /metrics/totalbyobject`, `object_type=device`,
`object_ids` set to batched candidate OIDs). Inspect the group time series with
`POST /metrics` for previously active OIDs and missing buckets. In MCP or `excli`
use total, total-by-object and time-series bucketing respectively. Keep per-role
group denominators, eligible device identities and external or aggregate volume
distinct. A device with a returned zero and an OID with no response have different
coverage.


### TLS, device level

| Category | Stat | Dimension | Measures |
|---|---|---|---|
| `ssl_server` | `connected` | scalar | Sessions terminated by this server |
| `ssl_server` | `post_quantum_kex` | scalar | Sessions using a PQC group the sensor recognizes |
| `ssl_server` | `key_agreement` | topn / string | Sessions by named group (PQC + classical) |
| `ssl_server` | `version` | topn / string | Sessions by TLS version. Compare the sum with `connected` on the same object before reporting shares. |
| `ssl_server` | `cipher` | topn / string | Sessions by cipher suite — **not** key agreement |
| `ssl_server` | `weak_ciphers` | scalar | Sessions using a weak suite |
| `ssl_server` | `keysize` | topn / integer | Certificate public-key size in `key.intval` |
| `ssl_server` | `cert_pubkey_curve` | topn / string | Certificate public-key curve |
| `ssl_server_detail` | `key_agreement` | **topn_tset** string × ipaddr | Group × client IP |
| `ssl_server_detail` | `connected` | topn / ipaddr | Sessions per client IP |
| `ssl_server_detail` | `post_quantum_kex` | topn / ipaddr | PQC sessions per client IP |
| `ssl_server_detail` | `cert_pubkey_curve` | **topn_tset** string × ipaddr | Curve × client IP |

Every `ssl_server*` row above has an `ssl_client*` twin, where `_detail` keys are the
**server** IP rather than the client. `post_quantum_kex` exists as a scalar on
`ssl_client` too.

**Device-level protocol categories require the `_server` / `_client` suffix.** Bare `ssl`
works only for `application` and `capture` objects.

### TLS, application level

Only on `application` objects, and useful for service-oriented reporting:

| Category | Stat | Dimension |
|---|---|---|
| `ssl` | `post_quantum_kex` | scalar |
| `ssl_sni_detail` | `post_quantum_kex` | topn / string (SNI) |
| `ssl_certificate_detail` | `post_quantum_kex` | topn / string (cert subject) |
| `ssl_server_addr_detail` / `ssl_client_addr_detail` | `post_quantum_kex` | topn / ipaddr |

`ssl_sni_detail` is the closest thing to "PQC adoption per service name" the product
offers. It needs an Application object to exist, so it is opportunistic, not the default
path.

### SSH

| Category | Stat | Dimension | Measures |
|---|---|---|---|
| `ssh_server` / `ssh_client` | `sessions` | scalar | **The session denominator — not `connected`** |
| `ssh_server` / `ssh_client` | `kex_algorithm` | topn / string | Sessions by KEX algorithm |
| `ssh_server` / `ssh_client` | `cipher`, `mac`, `version`, `implementation` | topn / string | Peer cipher, MAC, banner and implementation |
| `ssh_server` | `server_cipher`, `server_mac`, `server_version`, `server_implementation` | topn / string | Server's own values |
| `ssh_client` | `client_cipher`, `client_mac`, `client_version`, `client_implementation` | topn / string | Client's own values |
| `ssh_server` / `ssh_client` | `auth_successes`, `auth_failures` | scalar | Authentication outcomes |
| `ssh_server_detail` / `ssh_client_detail` | `kex_algorithm` | **topn_tset** string × ipaddr | Algorithm × peer IP |

Classify SSH PQC by the [negotiated KEX name](classification.md#ssh).

### QUIC

Use `quic_server` and `quic_client`. A positive `connected` counts a role-device
connection observation after both Hellos were seen. `hello` counts messages and can
identify additional active devices. The 26.3 metrics supply activity for both roles
and leave per-device KEX unassessed. [QUIC records and coverage](quic.md#collect)

---

## Reading the values

Each completed REST block has `node_id` and `stats[]`. MCP/excli uses
`sensors[].sensor_id` and `sensors[].response.stats[]`. In both, `stats[].values`
follows `metric_specs` in order. Counts are numbers and detail values are lists.
Inside a list, read each entry's `key` and `value`. Its `vtype` can distinguish
a count, a nested list (`tset`) or a timestamp (`time`, epoch seconds).
Read `str`, `addr` or `intval` according to the key type.

### The nested `topn_tset` — two unwraps, not one

`ssl_server_detail:key_agreement` is `topn_tset`: **each outer key is a group string, and
its `value` is itself a list of per-client entries.** Verified live:

```json
[{"key": {"key_type": "string", "str": "ECDHE-x25519"},
  "value": [{"key": {"addr": "10.32.1.48", "device_oid": 8589934685,
                     "host": "corp.ad.example.com", "key_type": "ipaddr"}, "value": 23},
            {"key": {"addr": "10.32.1.48", "device_oid": 8589935714,
                     "host": "corp.ad.example.com", "key_type": "ipaddr"}, "value": 26}],
  "vtype": "tset"},
 {"key": {"key_type": "string", "str": "PQC-ECDHE-Kyber-768-x25519"},
  "value": [{"key": {"addr": "10.4.10.43", "device_oid": 8589935282,
                     "host": "kvm-lab-3.internal.example.com", "key_type": "ipaddr"},
             "value": 51145057}],
  "vtype": "tset"}]
```

Walk the outer groups and then their peer entries. In the example, two rows for
`10.32.1.48` describe one client address.

## Cycle and result limits

Use `cycle="1hr"` for days-to-weeks windows. On 26.3, the same 30-day query at
`cycle="24hr"` returned zeros at group level and an empty `sensors[]` by device.
Retry an unexpected empty result at another supported cycle and check sensor roles.

Pin the same absolute measurement window across queries. Inspect timestamps and durations
in an untruncated time series (`bucketing="timeseries"` or `POST /metrics`). For bounds
aligned to the cycle, use `from=start, until=end-1` for start labels (`[start, end)`) or
`from=start+1, until=end` for closing labels (`(start, end]`), in epoch milliseconds.
Verify label orientation against records around a bucket boundary. If uncertain, disclose the
convention and any material difference. If an edge falls inside a bucket, use a finer
supported cycle or report the actual interval the buckets cover.

Report returned buckets and gaps against the possible slots per sensor. Before adding
finer bins, reconcile them with adjacent coarse buckets on the same sensor, object and
stat. Add only disjoint coverage and label its cycle and interval. Query dynamic groups
over the full window and record when you queried them. Shorter windows and later reruns
of the same window can resolve different members. Use one group snapshot for each share.

MCP defaults to 100 result cells and caps `limit` at 5000. Set `limit=5000` even on
scalar requests. The cap counts scalar values and immediate detail entries across
objects, sensors and time buckets. Batch roughly 100 OIDs at a time and reduce the batch size as
needed. Inspect the raw response for every batch.
For a bounded `excli` query, `limit=-1` removes the client cap. Stored top-N limits still apply.

| Signal | What to check |
|---|---|
| `clamped_limit` | Use the effective limit in coverage checks. |
| `limit_truncation` | Check omitted objects, sensors, time buckets and inner keys. |
| A detail list reaches the effective limit | Flag possible truncation. Check both outer groups and each nested peer list, even when `limit_truncation` is absent. |
| Scalar `connected` greatly exceeds the sum of detail on the same OID | Peer detail is incomplete. |
| Clean response | RevealX stores only the top detail keys per cycle. Peers can still be missing. |

### What truncation does to each number

- **Additive scalars** (`connected`, `post_quantum_kex` per object) — reportable as a
  **lower bound** if still truncated after chunking, labelled as such.
- **Client counts** are always lower bounds. Partition the `key_agreement` tset by
  negotiated group and union peer addresses within each partition across the host's
  OIDs. A client can appear in both. Subtracting the PQC peers from all peers would
  misclassify clients whose PQC detail dropped out. Use `unavailable` if the needed
  peer data is missing.
- **Distributions** are top-N. Report named groups and versions as observed. Check the
  corresponding scalar denominator before claiming the distribution is complete.
- For each measured TLS role device, union the positive `ssl_server:key_agreement` or
  `ssl_client:key_agreement` labels from eligible OIDs, preserving the classical curve or RSA transport size and any unidentified
  labels. Normalize verified aliases to one label per group. Mark group detail complete
  only when all group counts, including PQC and unidentified entries, reconcile with
  `connected` on each contributing copy for the same period and no group data is
  known to be missing. Keep positive observations from partial detail. Peer counts
  and sensor-wide totals cannot supply the per-device group breakdown.
- **Per-host PQC status** follows the scalar and the non-detail group names, independently
  of peer detail. A positive scalar with no resolvable PQC group gives
  `observed_variant_unresolved`.

## Multi-sensor responses

Report which sensors returned data for each query. Even a metric-enabled sensor can
supply TLS records without a TLS activity-group block. Use the
[device scoping rules](scoping.md) for host totals.

## Console REST calls

Use `/api/v1` for API resources. For OAuth2 client credentials, request
`POST /oauth2/token` with `grant_type=client_credentials` and HTTP Basic
`client_id:client_secret`. Use the bearer token for API calls and refresh it before expiry.

| Operation | REST behavior |
|---|---|
| Metric time series and totals | `POST /metrics`, `/metrics/total` and `/metrics/totalbyobject` can return blocks inline. For `{xid, num_results}`, poll `GET /metrics/next/{xid}` until you have `num_results` blocks. On `"again"`, wait and retry the same poll. |
| Record search filters | Encode operands, including booleans and numbers, as strings. |
| HTTP 429 | Retry the same request with backoff. Preserve the cursor and completed pages. |

For record results, apply the [coverage and deduplication rules](classification.md#record-coverage-and-deduplication).
