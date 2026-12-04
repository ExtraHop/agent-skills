---
name: extrahop-pqc-tls-readiness
description: "Assess observed post-quantum cryptography in ExtraHop RevealX for TLS over TCP, SSH and QUIC. Inventory internal server devices, internal client devices and observed internal IPs. Use for crypto inventories, harvest-now-decrypt-later exposure, TLS migration priorities and service-scoped CNSA 2.0 TLS comparisons."
---

# ExtraHop PQC readiness

A general assessment covers **TLS over TCP, SSH and QUIC** in both endpoint roles.
Organize the report by **internal server devices**, then **internal client devices**,
then **internal IPs** observed in either role. A protocol, service or TLS migration
request can narrow the scope.

## Collect the endpoint inventories

Use read-only RevealX metrics, device metadata and records through MCP, `excli` or
`/api/v1` REST. Target the device metrics window (default 30 days) for internal
IPs unless the request specifies a shorter span. Start with the final six hours
or the whole target if shorter. Extend backward as grouped query times allow.
Use a bounded sample for handshake, certificate and flow checks. Record the
actual UTC windows, firmware and sensors.
An export or missing source can support a partial assessment.

1. For **each protocol and role**, find its built-in activity group by name. Query
   group totals and hourly coverage per sensor. Page its device members over the
   full metrics window, verify locality and eligibility, and query positive activity
   and key-agreement evidence by device OID. Check the independently enumerated
   internal roster and historical OIDs for active devices outside the group.
   Apply the [scope and identity rules](reference/scoping.md) before computing totals.
2. Use the role's metrics below. Keep named ML-KEM, draft Kyber, NTRU Prime,
   classical selections and unresolved evidence distinct. An endpoint can show
   both PQC and classical traffic. [Metric queries and coverage](reference/metrics.md)
   · [Algorithm classification](reference/classification.md)

   | Protocol | Device activity and key-agreement evidence |
   |---|---|
   | TLS over TCP | Positive `connected` in `ssl_server` / `ssl_client`, plus `post_quantum_kex`, negotiated `key_agreement` and session counts by `version` |
   | SSH | Positive `sessions` in `ssh_server` / `ssh_client`, plus negotiated `kex_algorithm` |
   | QUIC | Positive `connected` or `hello` in `quic_server` / `quic_client`. Distinguish both-Hello observations from Hello messages alone. The 26.3 device metrics leave key agreement unknown. [QUIC evidence](reference/quic.md) |

3. Enumerate the IPs independently from `~ssl_open`, `~ssh_open` and `~quic_open`.
   For each format, assess the internal server and internal client roles separately,
   including any external peers. Count a canonical address once across roles and
   protocols, retaining each role's evidence and window. Current device IP metadata
   requires independent in-window corroboration for historical attribution.
   [Record fields and enumeration](reference/scoping.md#internal-ips-from-open-records)
4. Produce the three [endpoint CSVs and standard report](reference/output.md#standard-endpoint-report).
   Count each device with PQC evidence once across roles and protocols. Keep device
   counts, observed IPs and traffic volumes in their own units. Classify IP exchanges
   within each protocol and role. Lead with an observed finding. Name affected
   endpoints in the migration steps when you can attribute the traffic to them.
   Give QUIC group visibility by role, explain gaps that affect the result, and
   identify where to verify the completed handshake.
   Show each sensor’s TLS session share beside the corresponding device role.
   Report TLS versions for both roles in the [TLS 1.3 prerequisite section](reference/output.md#tls-13-prerequisite),
   from per-device and per-sensor `version` counts over the metrics window.
   If the headline identifies a migration issue, address it in the first step.
   Prioritize confirmed public-internet paths carrying
   long-lived sensitive data and coordinate upgrades with the peer owner.

## Supporting TLS analysis

For migration findings and focused TLS assessments, use device `version`, `cipher`,
`weak_ciphers`, certificate indicators and the role's `_detail:key_agreement` peer
distribution. For an ML-KEM server, distinguish classical clients found, none found
in available detail, and unavailable detail. Check the [TLS advertisement criteria](reference/classification.md#advertised-pqc-and-classical-negotiation)
for PQC offers followed by a classical selection. Give affected and assessed
counts separately for measured devices and record-only listeners in the handshake sample.
Name the measured examples with the most matching handshakes. Check the client
key share and the TLS listener or proxy before assigning a cause.

Full readiness reports collect the four [CNSA 2.0 TLS components](reference/cnsa2.md)
and a bounded certificate sample by default. Give the comparison its own section
and put the sample limits beside the issuer signature.
Scope service findings to the same listener and TLS leg. Keep key agreement, version,
cipher, certificate issuer signature and CertificateVerify evidence separate. The
[focused TLS report](reference/output.md#focused-tls-inventory) retains the migration,
peer, certificate and service-level detail.
