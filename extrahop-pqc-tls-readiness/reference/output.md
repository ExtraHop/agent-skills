# Report the readiness inventory

Use observed names, addresses, session counts and scope throughout. Report key
agreement, authentication and protocol version separately. Preserve mixed observations
and identify any evidence that was unavailable.

## Format

Deliver the requested formats. For a general report, use the standard endpoint report
and its three CSV files. For CSV-only delivery, return the same three inventories.
For PDF, build the HTML, render it with a headless browser or
WeasyPrint, and deliver both files. If rendering is unavailable, deliver the print-ready
HTML and identify the missing PDF.

## Standard endpoint report

Write the internal server devices, internal client devices and internal IPs to three
CSV files. In each, use the protocol labels `TLS` (TLS over TCP), `SSH` and `QUIC`.
Include rows for every observed member of the scoped population, including positive
activity with unresolved key exchange.

| File | Row key | Evidence |
|---|---|---|
| `internal_server_devices.csv` | `protocol, discovery_id` within the server role | Server activity and selected-group evidence on eligible server device OIDs over the metrics window |
| `internal_client_devices.csv` | `protocol, discovery_id` within the client role | Client activity and selected-group evidence on eligible client device OIDs over the same metrics window |
| `internal_ips.csv` | `protocol, internal_ip` | Canonical observed address with separate `server_` and `client_` fields for the records window |

Device rows carry `device_name`, `ips_at_inventory`, `device_oids`, `sensors`,
`assessment`, `pqc_evidence`, `mlkem_evidence`, `draft_kyber_evidence`,
`ntru_prime_evidence`, `classical_evidence` and `named_groups`. Use
`observed_sessions_lower_bound` for TLS or SSH. On TLS rows, `tls_version_sessions`
carries the [session counts by version](#tls-13-prerequisite). For QUIC keep
`quic_connected_observations` and `quic_hello_messages` in their own units.
Include `metrics_start_utc` and `metrics_end_exclusive_utc`.

IP rows carry `records_start_utc` and `records_end_exclusive_utc` for the actual
IP inventory window. Set
`server_seen` and `client_seen` independently to `yes` or `no`. For each observed
role, record the fields below with its `server_` or `client_` prefix.

- `records`, `assessment`, `pqc_evidence`, `mlkem_evidence`, `draft_kyber_evidence`,
  `ntru_prime_evidence` and `classical_evidence`.
- `records_with_group` and `groups_and_record_counts` for positive observed labels.
  Use a JSON object mapping each label to its raw open-record count.
- `sensor_pqc_flag_true`, `sensor_pqc_flag_false` and `sensor_pqc_flag_missing`
  when the record format supplies a PQC flag. Leave role-specific evidence empty
  for an unseen role.

Use `yes` for affirmative PQC evidence, `none observed` for an assessed signal
with no positive observation and `unknown` for unassessed key exchange. Leave
inapplicable family fields blank. Retain positive classical and PQC evidence when
both are observed. For TLS or SSH activity with only absent or unclassified
KEX evidence and no affirmative PQC signal, write `pqc_evidence=unknown`. A
positively identified classical selection can support `none observed` for PQC
within the assessed evidence. For QUIC device metrics with activity and no KEX field, use
`pqc_evidence=unknown`. Determine QUIC IP evidence from the corresponding opens.
Use a CSV writer and neutralize untrusted spreadsheet formulas in text cells.

Run the bundled renderer from the skill directory.

```sh
python3 scripts/render_report.py summary.json \
  --server-devices internal_server_devices.csv \
  --client-devices internal_client_devices.csv \
  --ips internal_ips.csv --output report.html
```

Pass all three endpoint files together. The renderer derives the three primary
sections from those same files and embeds them for download. A full general report
adds `--inventory tls_pqc_readiness.csv` for its [TLS migration evidence](#focused-tls-inventory)
and puts all four downloads in the header. Supply each sensor’s TLS and PQC session
counts for the same role and window. Use zero for a measured zero and null for a
missing count. The renderer shows each available share beside that role and lists
missing totals in Data limits.

For measured devices and record-only listeners separately, report how many showed
a PQC offer and a classical selection. The denominator includes every endpoint
whose records established whether this happened. Name up to three measured examples
with their matching handshake counts. The inventory CSV carries the detailed
peer, curve and legacy TLS evidence. Include the four `cnsa` components, scope and
certificate sample in the [summary](#focused-tls-dashboard) for the
[CNSA 2.0 TLS comparison](cnsa2.md). Focused requests may omit unrelated sections.

The required summary field `scope` is the monitored environment. For example, a
minimal endpoint summary with a coverage note is
`{"scope":"Internal production networks","data_limits":"Record retention limited IP coverage to the final two days."}`.
Replace both values with the actual scope and limits. Optional `title` overrides
the dashboard title. The `endpoint_windows.metrics` and `endpoint_windows.records` fields take
`[start_utc, end_exclusive_utc]` ISO timestamps for device metrics and IP records.
Supply the actual bounds even for a successful empty inventory. Use
`endpoint_windows.handshakes` for detailed handshake and certificate checks.
Label any flow or certificate finding from a different sample with its own window.

Use `endpoint_coverage` to describe each population by protocol. The keys are
`servers`, `clients` and `ips`. Each maps protocol labels to `complete`, `partial`
or `unavailable`. Complete means that the scoped enumeration finished. A successful
empty result then yields zero observed identities. Partial data gives an observed
lower bound. Unavailable has no observed rows. If an entry is omitted the renderer
uses partial for a populated result and unavailable for an empty one. State which
sensors, time intervals or KEX fields are missing in `data_limits`. A completely
enumerated population can still have unresolved key exchange.

Check the distinct identities for each role, each protocol, and any cross-protocol
totals against the files. A device or address can use several protocols and act in
both roles. Derive the headline numbers, charts and tables from the inventories.
Device donuts count distinct devices across protocols. The IP donut counts addresses
seen as servers, clients or both. Classify each IP independently in each protocol
and role. A client exchange supplies no evidence about the listener at that address.
Show how many records name a key exchange group alongside the sampled total.
Counts of endpoints and group coverage answer different questions. Preserve unknown
and missing counts when coverage is partial. Use the clickable breakdown for bar
percentages and QUIC Hello detail. Verify each download against its CSV.

### TLS 1.3 prerequisite

PQC key exchange in TLS requires TLS 1.3. The general report shows how much of the
TLS traffic and how many devices already use it, for servers and clients.

- On each TLS row of the two device CSVs, write `tls_version_sessions` as a JSON object
  mapping each observed `version` label to its session count, e.g.
  `{"TLSv1.2":120,"TLSv1.3":4800}`. Take the counts from the same device OID and
  window as `observed_sessions_lower_bound`. Leave the cell empty when the device
  returned no version counts or they do not sum to its sessions.
- In the summary, `tls_version_sessions` maps `server` and `client` to a list of
  `{"sensor": name, "versions": {label: sessions}}` from each sensor's activity-group
  totals. The chart shows the sensor with the most TLS sessions in each role.

The renderer groups devices as TLS 1.3 only, TLS 1.3 and older versions, or no
TLS 1.3 observed, and counts draft TLS 1.3 labels as TLS 1.3. It lists TLS 1.1 and
older sessions under the session chart. A server step and a client step each give the
number of devices with no TLS 1.3 sessions and name the busiest one. They replace the
TLS 1.3 step derived from the focused inventory. A client can show no TLS 1.3 because
its servers do not offer it, so the client step follows the server step. Without
version counts the section is omitted.

## Focused TLS inventory

For detailed TLS migration or service analysis, write one row per assessed server to `tls_pqc_readiness_<YYYY-MM-DD>.csv`. Use the
actual window in the session column names when it differs from 30 days. If a row is
supported only by records, identify its source and observation window on the row and
mark long-window session counters `unavailable`.

| Column | Source |
|---|---|
| `ip_address` | `ipaddr4`, else `ipaddr6`, else `display_name` |
| `device_name` | `display_name` |
| `sensors_seen` | Names/ids of sensors that saw this host. When one sensor supplies the displayed device metrics, identify it in `metric_sensor`. Use `record_sensors` for sensors contributing in-window records. |
| `inventory_basis` | `measured` for in-scope long-window metric rows, `records_only` for in-scope listeners seen only in records, `unknown_scope` for unresolved locality, or `unmeasured` for other unassessed rows |
| `total_tls_sessions_30d` | `ssl_server:connected` across sensor copies, using the per-host maximum |
| `total_pqc_sessions_30d` | `ssl_server:post_quantum_kex` across sensor copies, using the per-host maximum |
| `has_mlkem_observed` | ML-KEM (FIPS 203 primitive) key agreement seen |
| `has_kyber_draft_observed` | pre-standard Kyber-768-draft seen |
| `has_classical_after_pqc_advert` | `true` for an attributable [offer and classical selection](classification.md#advertised-pqc-and-classical-negotiation), `false` for a verified negative in the row's eligible sample, and `unknown` for unassessed offer behavior. |
| `advertised_classical_peers`, `advertised_classical_handshakes` | Distinct peers and deduplicated handshake observations for that endpoint in the handshake sample. Use `0` for a verified negative and `unknown` when the corresponding count is unavailable. Label positive counts as lower bounds when coverage is partial. |
| `offer_eligible_opens` | Raw attributable non-aborted TLS 1.3 sensor opens with interpretable offer and selection evidence in the records window. Overlapping sensors can count the same handshake. Use `0` for a verified empty sample and `unknown` when the count is unavailable. |
| `has_tls13_observed` | any TLS 1.3 session seen |
| `variant_resolution` | `resolved` / `unresolved` — `unresolved` when `post_quantum_kex > 0` but the variant cannot be identified |
| `pqc_status` | Derived key-agreement status using the precedence below |
| `pqc_groups` | Named groups, `;`-separated (`PQC-ECDHE-ML-KEM-768-x25519;…`) |
| `classical_groups` | Distinct positively observed classical exchanges in the per-server metrics window, `;`-separated (e.g. `ECDHE-x25519;RSA-2048`). Preserve the curve or transport size. Use `none_observed` when available detail identifies none and `unavailable` when group detail is missing or the row is record-only. |
| `classical_groups_coverage` | `complete`, `partial` or `unavailable` for the server's [negotiated group distribution](metrics.md#what-truncation-does-to-each-number). Partial detail still supports positive observations. |
| `unidentified_groups` | Distinct unclassified negotiated labels from that distribution, `;`-separated. Use the same missing-data conventions as `classical_groups`. |
| `tls_versions` | Version breakdown, `;`-separated — flags the TLS-1.2 floor |
| `unique_clients_pqc_observed` | Distinct client `addr` with a PQC group — **lower bound** |
| `unique_clients_with_classical_observation` | Distinct client `addr` observed with a classical group — **lower bound** |

Derive `pqc_status` from the first applicable observation below. Keep every underlying
flag and named PQC group on the row. A host may negotiate both variants or have a
classical-after-advertisement finding alongside a positive PQC observation.

1. `has_mlkem_observed` → `observed_mlkem`
2. `has_kyber_draft_observed` → `observed_kyber_draft`
3. A positive PQC counter with unresolved variant → `observed_variant_unresolved`
4. `has_classical_after_pqc_advert` → `advertised_classical_negotiated`
5. Otherwise, when key agreement was assessed → `none_observed`

A false flag describes the observations within the stated coverage. Use `unknown` for
an unassessed flag or status. Key agreement is unknown when the only evidence is a
zero PQC counter and missing or unidentified groups. Apply the [row-level offer
coverage checks](classification.md#record-coverage-and-deduplication) to all three
advertisement fields. Use `unknown` in each when the row has no attributable
interpretable TLS 1.3 opens, including a metrics-only device or an opens-only
destination without a selected group. Report `offer_eligible_opens` alongside
the records window. A zero eligible sample leaves the offer behavior unknown.
Leave the TLS 1.3 floor
unknown when the version data is incomplete and supplies no positive evidence. For both
client counts, mark lower bounds with `>=` or a delivery note and use `unavailable` for
missing peer detail.
[Metric coverage](metrics.md#what-truncation-does-to-each-number)

When rendering an older inventory, add `inventory_basis` on a copy using its locality,
source and window evidence. Keep all rows and original columns. Use `unknown_scope`
for unresolved locality and `unmeasured` when the measurement basis is unverified.
An older CSV can be rendered without the classical group columns. To add those
columns, use per-device group evidence from the matching window.

Use an RFC 4180 CSV writer. For every non-numeric cell beginning with `=`, `+`, `-`,
`@`, tab or CR, prepend an apostrophe to neutralize spreadsheet formulas.

For a focused TLS client migration inventory, write `tls_pqc_client_readiness_<YYYY-MM-DD>.csv`
with `client_ip`, `client_name`, `sensors_seen`, `inventory_basis`, the TLS and PQC session counts,
`pqc_status` and `pqc_groups`. Include the same observation flags and two ranking counts when assessed, counting distinct server peers. Use the same coverage and escaping rules.

For a per-service CNSA comparison, use the same six columns and
one row per service and TLS leg in the report table and CSV. The columns are `service`
(hostname or verified listener, with port), `tls_leg` and the four [component fields](cnsa2.md).
Join multiple values of a component with `;` only within that row. Device-wide session
totals belong in the inventory. Give coverage and same-handshake findings in the
delivery note and any requested HTML or PDF.
For client comparisons, give visible ClientHello preferences and identify the signer
of any observed CertificateVerify. A client certificate's issuer signature needs separate
evidence even when `clientCertificateRequested` is true.


For a focused QUIC volume and selection report, see the [QUIC evidence schema](quic.md#quic-specific-report-input).

## Focused TLS dashboard

In a focused TLS report, lead with the measured population and the first migration checks. For each step, show
who or what needs attention, examples when attributable, and what a follow-up should
show. Include concentration only if it changes which endpoints to work on. The
[renderer](../scripts/render_report.py) uses the [template](../assets/report-template.html)
and embeds the original CSV bytes for offline download. Generate an inventory CSV even
for an HTML-only inventory. For PDF, also deliver the companion HTML.

```sh
python3 scripts/render_report.py summary.json --inventory inventory.csv --output report.html
```

Run from the skill directory or use the script's absolute path. Add `--services service.csv`
for a requested six-column comparison. A service-only report can omit `--inventory`.
Use the operator's actual report and CSV filenames. The JSON is render input and does not
need to be delivered. All its values are plain text or data.

| JSON field | Content |
|---|---|
| `scope`, `inventory_population` | Name the monitored environment and, for an inventory, its population (e.g. “Internal TLS servers”). The renderer derives the inventory headline from the CSV. Supply a `headline` for a report without an inventory. Optional `title` overrides the default. |
| `metrics_window`, `records_window`, `records_sample` | Exact UTC start and end for each source used. Give the short sample label when applicable, e.g. “6-hour TLS record sample”. |
| `selection_groups` | Optional `{"offered":"X25519MLKEM768","selected":"X25519"}` when the same pair is verified for all candidates described in the step, including any mixed or record-only examples. |
| `sensors` | One object per sensor, e.g. `{"name":"Sensor A","tls":1000,"pqc":250,"mlkem":200,"kyber_draft":50}`. Count [negotiated groups](classification.md) for the PQC counter's population and window. Use null for unavailable counts. Optional `role` describes verified coverage or contribution. Use `kyber_scope` for any limit on attributing draft traffic to a service. |
| `sensor_role`, `sensor_scope`, `context` | Set `sensor_role` to `server` or `client`. Use `sensor_scope` if the session denominator needs explaining. The renderer adds the overlap note when it shows shares for two or more sensors. In `context`, give material client TLS and SSH shares in a line that names each sensor and role. |
| `legacy_step`, `program_step` | Optional steps for a focused TLS dashboard covering legacy TLS or program-specific PKI and vendor follow-up. Each has plain-text `action`, `scope` and `success` fields, plus an optional `examples` string. The general endpoint report derives its actions from the inventories and sensor counts. |
| `cnsa`, `cnsa_scope` | For a full TLS report, supply the four [profile fields](cnsa2.md), each with `observed` (one short finding) and `profile` (text following “The profile specifies”). Name the actual hybrid groups and keep the issuer and handshake signatures separate. `cnsa_scope` identifies the revision and where it applies. The renderer links the profile and NSA guidance. Supply `profile_url` for a different revision. Use `cnsa: null` to omit the comparison in a narrowly scoped inventory. |
| `certificate_sample` | For a full TLS report, supply e.g. `{"records":80,"unique_leaves":12,"tls_versions":["TLSv1.2"]}`. Give the actual record count, distinct leaf fingerprints and sampled TLS versions. Use null for unavailable fields. The comparison shows the sample beside the leaf issuer signature. |
| `data_limits` | Describe material gaps once, naming the affected measurements, sensors and duration. Use a short list or a single sentence. The renderer adds missing per-sensor TLS totals from `sensors`. Keep exact collection and deduplication details in the run log. Missing hourly metrics alone cannot establish an outage or lost traffic volume. |

Keep device and group identifiers as plain text. Use `true`, `false` or `unknown` for
flags. Interpret the traffic as a configuration lead. A classical selection can
coexist with ML-KEM on another handshake, and the TLS 1.3 prerequisite can only be
assessed where version measurements are adequate. For CNSA, compare observed
components and identify any endpoint or vendor evidence needed for confirmation.

For servers that negotiated ML-KEM, prioritize clients observed using classical
exchange. A zero lower bound means the available peer detail identified none. Keep
missing peer detail separate. Locate the clients on the affected paths, test upgrades
before restricting classical groups, and verify ML-KEM on comparable traffic.
The group breakdown after the migration steps counts each measured server once per
observed classical label. Counts across labels can overlap. Keep record-only
observations in their own window.

For a CSV-only delivery, summarize each sensor's share and concentration, mixed variants,
offer/classical candidates, the TLS 1.3 floor, and material certificate, cipher and TLS client
observations for the requested scope. Include the same four-component CNSA
comparison with its profile and FAQ links for full TLS reports. State the windows,
denominators and material coverage limits once. Before delivering the HTML, reconcile
repeated figures for the same population, window and unit, and verify the CSV download.
