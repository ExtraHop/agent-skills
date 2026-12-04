# QUIC connection volume and key agreement

## Collect

**Connection volume.** Find the built-in **QUIC Server Activity** and **QUIC Client
Activity** groups. Use the corresponding `quic_server:connected` or `quic_client:connected`
scalar in the estate query. Group membership depends on observed activity. Record the
query time and window. Report **group-member connection observations** for each sensor
and role. After seeing both Hellos, a sensor can count one connection for a device and
a matching custom device in the same role. The other role and other sensors can also
count it. The `hello` metric counts messages. Check coverage for the same interval and group. Count only
returned metric values and report missing intervals, including sensors with no returned
data. For each eligible role device, query both scalars by OID. Include an OID
with either positive value and distinguish Hello-only devices. These metrics have no group distribution or PQC counter on RevealX 26.3.
[Endpoint inventory](../SKILL.md#collect-the-endpoint-inventories) · [Metric coverage](metrics.md#cycle-and-result-limits)

**Key agreement.** Check `GET /records/formats` for `~quic_open`. Search all
opens in the requested locality and record interval before any key-agreement
filter. On REST, add `"aggregations":{"fields":["keyAgreement","isPostQuantumKeyAgreement"]}`
to the same search. Include absent fields and reconcile the cross-tabulation with the
matching total. For the endpoint report, partition by the internal role’s address
and apply the [role locality and address rules](scoping.md#internal-ips-from-open-records). Use same-scope field-presence or flag queries if the store omits null
keys. With raw pages, remove repeated `(appliance, record ID)` results from retries.
Label the unit *open records* when sensor copies may remain.
[Record coverage checks](classification.md#record-coverage-and-deduplication)

Classify the server-reported TLS group by name or verified codepoint. On 26.3 the
QUIC open format can capture the group a server requests in a HelloRetryRequest.
If a retry is unresolved, confirm the final ServerHello before reporting a negotiated
selection. An open can also be emitted when parsing ends before handshake completion.
[TLS group table](classification.md#negotiated-tls-groups) · [ServerHello](https://www.rfc-editor.org/rfc/rfc8446.html#section-4.1.3) · [TLS key shares](https://www.rfc-editor.org/rfc/rfc8446.html#section-4.2.8)

| Group and sensor PQC flag | Evidence |
|---|---|
| Verified ML-KEM or draft Kyber group | The group identifies the variant, including when the sensor flag is false or absent. Retain any discrepancy. |
| Verified classical group | The server reported a classical group. A true PQC flag on that same row is conflicting evidence and needs review. |
| Missing or unidentified group, true flag | The sensor indicated PQC. Its variant is unresolved. |
| Missing or unidentified group, false or absent flag | Key agreement is unknown. The sensor can emit false without a visible server key share. |

For each role, report opens with a group out of all matching opens and identify
any unexamined records. Compute the PQC share across opens with classifiable
evidence, including flag-only PQC indications.

When Unknown affects interpretation, explain it once for the affected role and
window in `data_limits`, the focused report’s `quic.coverage`, or the CSV delivery
note. Say what the device metrics measure or which handshake fields the records
lack. If using flow evidence, match the sensor, flow ID, UDP addresses and ports
in the same window. State which directions the sensors saw in the matched flows
and how many checked opens had no match. Client packets alone leave the
listener’s response and handshake outcome unresolved.

An open without a server key share cannot establish fallback. On 26.3 the QUIC
format exposes extension types and fingerprints but lacks the client's supported-group
list, certificate chain and CertificateVerify algorithm. Ciphers, QUIC versions and JA4
values cannot establish these properties. Use evidence from the affected QUIC listener for authentication
or handshake-completion claims. [TLS in QUIC](https://www.rfc-editor.org/rfc/rfc9001.html#section-4)

## QUIC-specific report input

The [standard endpoint report](output.md#standard-endpoint-report) already includes QUIC in the three primary sections. For a focused QUIC volume and selection dashboard, supply
`title`, `headline`, `scope`, `data_limits` and `quic`. The example shows different
metric and record windows and a record with an unreported group.

```json
{
  "metrics_window": "2026-04-01 00:00 to 2026-05-01 00:00 UTC",
  "metric_cycle": "1hr",
  "metrics": [
    {"sensor": "Sensor A", "role": "server", "connected": 650, "buckets": 720, "expected_buckets": 720}
  ],
  "records_window": "2026-04-30 18:00 to 2026-05-01 00:00 UTC",
  "record_scope": "All monitored QUIC opens",
  "records_total": 10,
  "groups": [
    {"group": "X25519MLKEM768", "family": "mlkem", "flag": true, "count": 7},
    {"group": "X25519", "family": "classical", "flag": false, "count": 2},
    {"group": null, "family": "unknown", "flag": false, "count": 1}
  ],
  "coverage": "The sensor returned all 720 hourly buckets and the record search covered the six-hour window."
}
```

Supply one row per sensor/role and one row per observed group/flag pair. Use JSON
booleans for `flag` and null for an unavailable value. Use `kyber_draft` for a
verified pre-standard Kyber group. Disjoint group/flag counts may cover fewer
records than `records_total` on partial results. Give the gap and search limits in
`coverage`. Omit the metric or record fields when only the other source was assessed.

Use `--quic-csv quic_evidence.csv` with the [dashboard renderer](../scripts/render_report.py)
to save a standalone copy of its embedded QUIC download. Both use the same bytes and
chosen filename. The CSV retains the windows, counts, sensor or record scope, bucket
coverage and group/flag pairs. Keep TLS and SSH sample populations in their own units.
