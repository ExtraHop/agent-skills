# Scope devices and observed IPs

## Enumerate devices for each protocol and role

Find each built-in activity group by name. The names follow **TLS Server Activity**,
**SSH Client Activity** and **QUIC Server Activity** for the corresponding protocol
and role. Verify the group's activity filter, e.g. `ssl_server`, `ssh_client` or
`quic_server`. IDs vary by deployment.

1. Page `GET /devicegroups/{id}/devices` with the full metrics window in
   `active_from` and `active_until`. Advance `offset` by the count returned until a
   short or empty page. With MCP, use `list_devices_in_devicegroup`, `limit=5000`
   and the returned `next_offset` while `has_more`. Compare a paged
   `POST /devices/search` with the same window and activity filter. It can also
   supply candidate OIDs when the group is absent. Record the enumeration time.
2. Page separate internal and external `network_locality_type` searches independently
   of activity and time filters. For the internal roster, use
   `{"field":"network_locality_type","operator":"=","operand":"internal"}`.
   Check eligible internal OIDs outside the activity inventory and available
   historical OIDs against the same role's metrics for the assessment window. This catches activity
   omitted by a dynamic group. On large estates batch object queries and disclose
   any part of the roster left unassessed.
3. Verify a candidate's locality by OID or unambiguous address. Label any address
   inference from the operator's CIDRs or `GET /networklocalities` as such.
   `device_class=remote` can be internal. For addresses absent from the current
   inventory, retain a dated earlier device and independent locality observation
   when available. Preserve its original observation time and any later change.
   Keep unresolved scope out of internal totals.
4. Before reconciling copies, exclude gateways, unaddressed L2 objects
   (`is_l3=false` and no IP) and custom devices that aggregate endpoints. Fetch
   `GET /devices/{id}` when eligibility depends on a missing field. Leave excluded
   traffic unattributed even if an eligible host shares its MAC or discovery ID.

## Reconcile device identities and sensor coverage

For each role, retain positive activity on any eligible copy using its protocol's
[activity metric](../SKILL.md#collect-the-endpoint-inventories). Group confirmed
sensor copies by `discovery_id` or corresponding stable `extrahop_id`. A MAC match
requires corroborating device identity. Preserve contributing OIDs and sensors
(`node_id`, or `OID >> 32` on a console). If a stable cross-sensor identity cannot
be resolved, report the affected OIDs and the limitation on the distinct count.

- Use the highest-activity eligible copy as the display representative. Union
  positive KEX labels across all eligible copies. Report the maximum per-sensor
  count for each scalar as a conservative floor. Give estate totals by sensor.
- For peer detail, union addresses separately within each negotiated-group
  partition. Use the maximum per-peer count across overlapping feeds. Adding
  counts requires independent evidence of disjoint coverage.
- Count a discovery identity once in each role even when it used multiple protocols.
  A cross-role unique-device total is the union of the role identity sets.
  Group-member shares use only that group's members and its own denominator.
  Show historical and independently discovered additions as supplemental.

Report assessed identities as an observed lower bound. Give excluded external and
unresolved populations, returned metric rows, explicit zeros, missing rows and
sensor coverage. Distinguish missing intervals from observed inactivity.

## Internal IPs from open records

Read `GET /records/formats`. Include opens without a key exchange field when
enumerating addresses. Time the first address-and-key-exchange queries for each
scoped protocol and role. Use their latency, retries and available run time to
size the next interval. Work backward in adjacent, non-overlapping intervals,
increasing the span when queries finish comfortably. For inclusive millisecond
API bounds, use the next interval’s start minus one millisecond as the earlier
interval’s end. Reuse verified results.

| Format | Role address and locality | Key-agreement evidence |
|---|---|---|
| `~ssl_open` (TLS over TCP) | `serverAddr`, `serverIsExternal` or `clientAddr`, `clientIsExternal` | `keyAgreement`, `isPostQuantumKeyAgreement` |
| `~ssh_open` | Same role-matched fields | `kexAlgorithm` |
| `~quic_open` | Same role-matched fields | `keyAgreement`, `isPostQuantumKeyAgreement`, subject to [QUIC selection limits](quic.md#collect) |

For example, count SSH server addresses with the following REST request body and
replace the example bounds with the pinned record interval.

```json
{"types":["~ssh_open"],"from":"-6h","until":0,"limit":1000,
 "filter":{"field":"serverIsExternal","operator":"=","operand":"false"},
 "aggregations":{"fields":["serverAddr"]}}
```

Run the client query with `clientIsExternal=false` and `clientAddr` independently.
Traffic with an external peer belongs to the internal endpoint's role. When using
one query with an OR across both flags, test each role's flag on every returned row.
A missing role flag or address leaves that endpoint's scope or IP unresolved.

For each interval, reconcile address-only counts with the scoped record total,
then reconcile key-exchange groups with each address count and the total with a
named group. A group limit (1,000 on the tested REST API) can omit results even
when truncation flags are clear. Split a capped address query into smaller intervals. If only group detail
is short, requery the affected IPs in batches and replace their incomplete counts.
Add counts across disjoint intervals and union canonical addresses and positive
exchange evidence before classifying each protocol and role.

Extend the reported IP window only after the earlier interval reconciles for all
available protocols and roles in scope. Check the returned bounds, retention
and termination flags. If retention, repeated throttling or slow queries
make another interval impractical, report the contiguous span
already verified and explain the shorter coverage in Data limits. If the first
interval itself is incomplete, mark that source partial or unavailable.
Keep per-role raw record counts in their own scope. Both-internal rows can appear
in both scopes, and sensors can report copies. Disclose incomplete query coverage.
[Record paging and deduplication](classification.md#record-coverage-and-deduplication)

The IP inventory depends on addresses actually recorded during this interval.
A current management IP, device display name or monthly peer top-N cannot add an
address to it. To associate a device with a historical listener, corroborate its
identity and address in the correct role and window using records or address history.
DHCP, NAT and VIPs can change the relationship.
