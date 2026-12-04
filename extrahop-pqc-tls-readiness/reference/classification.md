# Classify negotiated algorithms and TLS advertisements

## Negotiated TLS groups

`post_quantum_kex` counts sessions using groups the sensor recognizes as PQC.
Classify the negotiated `key_agreement` metric or record's `keyAgreement` independently.
Resolve numeric labels against the [group table below](#advertised-pqc-and-classical-negotiation).
For example, `UNKNOWN:0x11ed` establishes a P-384/ML-KEM-1024 hybrid even if the
counter is zero. Keep the observed counter and explain any discrepancy.

| Negotiated group examples | Interpretation |
|---|---|
| `PQC-ECDHE-ML-KEM-768-x25519`, `X25519MLKEM768`, `SecP384r1MLKEM1024`, `MLKEM1024` | ML-KEM (FIPS 203 primitive). Preserve the full group to distinguish the hybrid and standalone forms. |
| `PQC-ECDHE-Kyber-768-x25519`, `X25519Kyber768Draft00` | Pre-standard Kyber. Record it separately even when the service also negotiates ML-KEM. |
| `ECDHE-x25519`, `X25519`, `ECDHE-secp384r1`, `ECDHE-curveSM2`, `DHE-2048` | Classical ephemeral key agreement. |
| `RSA-2048`, `RSA-4096` in the negotiated group | Classical RSA key transport. It lacks forward secrecy and exposes recorded traffic to later recovery of the private key. |
| `ECDHE-NONSTANDARD` | Classical ECDHE with an unspecified curve. Keep the observed label. |

A positive counter with missing or ambiguous group detail establishes PQC use with an
unresolved variant. An unrecognized label alone leaves classification unknown. The
certificate's signing algorithm and the TLS 1.3 cipher suite cannot identify the group.

## Protocol and authentication

The TLS 1.3 PQC groups require a TLS 1.3 session. Use “no TLS 1.3 observed” only when
the version data establishes zero TLS 1.3 sessions for the host. Preserve mixed versions
even when TLS 1.2 accounts for most sessions. Flag obsolete TLS 1.0 and 1.1. The endpoint
owner can verify the configured maximum version.

| Signal | RevealX field | Interpretation |
|---|---|---|
| Certificate public key | `ssl_server:keysize` (`key.intval`), `cert_pubkey_curve` | Corroborate size with curve or record public-key type. Values such as 256, 384 and 521 are common EC key sizes. Flag confirmed RSA keys below 2048 bits. |
| Certificate and issuer | `ssl_server_detail:cert_subject`, `cert_expiration`, `cert_not_before`; record fields `certificatePublicKeyType`, `certificateKeySize`, `certificateSignatureAlgorithm` | The record can identify the issuer's signature on the observed certificate. The subject's public key, the issuer's signature and the peer's CertificateVerify signature are separate evidence. |
| Weak exchange or suite | `key_agreement`, `weak_ciphers` | Flag TLS finite-field DHE below 2048 bits and sessions counted by the weak-cipher metric. [RFC 9325 §4.5](https://www.rfc-editor.org/rfc/rfc9325.html#section-4.5) |

Sample certificate-bearing TLS records within scope regardless of the negotiated group.
Count the certificate-bearing records actually sampled after removing repeated record
IDs. Count distinct leaf certificates by fingerprint and list the TLS versions in that
same sample. Report missing fingerprints or version fields as coverage gaps. Keep
any larger issuer-signature search and its population separate. A visible leaf
signature alone cannot establish a complete certificate chain or a CertificateVerify signature.

## SSH

Classify the negotiated `ssh_server:kex_algorithm` or `ssh_client:kex_algorithm` by
name. For observed IPs use `~ssh_open.kexAlgorithm`. SSH has no PQC counter.
Preserve the raw names and normalize verified vendor-suffixed aliases for family counts.
Compare named counts with `sessions` on each contributing device OID, or with the
number of same-role opens for an IP. A gap leaves those sessions unresolved.
A missing name supplies no positive classical evidence.

| Prefix | Negotiated exchange |
|---|---|
| `sntrup*` | Post-quantum NTRU Prime hybrid, e.g. `sntrup761x25519-sha512@openssh.com` |
| `mlkem*` | Post-quantum ML-KEM hybrid, e.g. `mlkem768x25519-sha256` |
| `curve25519-*`, `ecdh-sha2-*` | Classical elliptic-curve exchange |
| `diffie-hellman-*` | Classical finite-field DH. Flag `*-sha1` and `*-group1-*`. |

## Advertised PQC and classical negotiation

Use these arguments with `search_records` or `POST /records/search`. Pin the record
window. Search codepoints separately or combine their substring rules with `or`,
then check each codepoint's alignment within the retrieved rows.

```json
{
  "types": ["~ssl_open"], "from": "-6h", "until": 0, "limit": 1000,
  "filter": {"operator": "and", "rules": [
    {"field": "serverIsExternal", "operator": "=", "operand": "false"},
    {"field": "version", "operator": "=", "operand": "TLSv1.3"},
    {"field": "isAborted", "operator": "=", "operand": "false"},
    {"field": "isPostQuantumKeyAgreement", "operator": "=", "operand": "false"},
    {"field": "keyAgreement", "operator": "exists"},
    {"field": "supportedGroupsHex", "operator": "~", "operand": "11ec"}
  ]}
}
```

Count observed TLS 1.3 ServerHello selections with a recognized classical group and an
aligned PQC offer. The selected group also supplies the evidence in exports without the
PQC flag. An open can precede Finished, so `isAborted=false` describes the state at
open. A claim of handshake completion needs separate evidence.
Split `supportedGroupsHex` into four-hex-digit groups starting at the first character.
For example, `0011ec00` contains `11ec` across a boundary and has no such group.

| Codepoint | Advertised group |
|---|---|
| `11eb`, `11ec`, `11ed` | `SecP256r1MLKEM768`, `X25519MLKEM768`, `SecP384r1MLKEM1024` |
| `11e9`, `11ea` | `SecP256r1MLKEM512`, `MLKEM512X25519` |
| `11ee`, `11ef` | `curveSM2MLKEM768`, `MLKEM1024X448` |
| `0200`, `0201`, `0202` | Standalone `MLKEM512`, `MLKEM768`, `MLKEM1024` |
| `6399`, `639a` | Obsolete `X25519Kyber768Draft00`, `SecP256r1Kyber768Draft00` |

Identify the groups scanned. For deployments using vendor or compatibility codes,
include the applicable standalone (`0247`–`0249`) or hybrid (`2f47`–`2f49`) codes
separately. For current assignments, check the [IANA TLS Supported Groups](https://www.iana.org/assignments/tls-parameters/tls-parameters.xhtml#tls-parameters-8).

Report “PQC advertised in the visible ClientHello, classical group selected.” With
Encrypted ClientHello (`fe0d` in `clientExtensionsHex`), the visible offers and SNI
can be outer values. ECH acceptance and inner offers require separate evidence.
[RFC 9849 §6](https://www.rfc-editor.org/rfc/rfc9849.html#section-6)

A client can advertise a group
without sending a key share for it. RevealX 26.3 exposes extension types in
`clientExtensionsHex` but does not expose the groups in `key_share` or a HelloRetryRequest
flag. Confirm the endpoint's configured groups before attributing the selection to
server policy. [TLS 1.3 key shares, RFC 8446 §4.2.8](https://www.rfc-editor.org/rfc/rfc8446.html#section-4.2.8)

For a server investigation, group by server and rank by distinct clients and by sessions.
For a client investigation, replace the server locality predicate with `clientIsExternal=false`.
Group by client and rank by distinct server addresses and by sessions, including external
servers. Include in-scope candidates outside the device inventory and label them.
For TLS over QUIC, use the [QUIC open-record fields and connection metrics](quic.md).

### Record coverage and deduplication

- On cursor-capable REST stores, set `context_ttl=600000` on `POST /records/search`
  and pass the returned `{"cursor":"…"}` to `POST /records/cursor`. On offset-capable
  stores, keep `offset + limit` within 10,000. Reconcile distinct `(appliance, record ID)`
  rows with each query's `total`. Split the window into disjoint slices if paging stops early.
- Check `lookback_truncated`, `lookback_exceeded` and `terminated_early`. Before reporting
  zero candidates, compare TLS 1.3 opens with `isAborted=false` in the same locality and window with
  those carrying `supportedGroupsHex`, `keyAgreement` and the PQC flag used by the filter.
  Report missing field or time coverage as unassessed.
- Establish the denominator for each inventory row. For a measured device, attribute
  eligible opens by the record's role-specific discovery identity and observed address.
  For an address-only listener, attribute by the observed address and locality in that
  role. An aggregate by address and device identity can establish this denominator
  when its bucket counts reconcile with the independent eligible-record total.
- Report a negative offer finding only when the row has at least one attributable,
  non-aborted TLS 1.3 open, every eligible open can be assessed from its visible
  four-hex-digit group codes and classified selection, and the complete candidate
  search has no attributable match. Check the PQC flag wherever the query uses it.
  Record zero eligible opens, missing identities, malformed vectors, unclassified
  selections or incomplete searches as limits on the affected rows. Preserve
  attributable positive findings even when other opens are unassessed.
- MCP derives `has_more` from page length and omits REST totals, cursors and coverage flags.
  Some stores reject `offset` even when MCP returns `next_offset`. Give the sample size
  and window and identify any unverified coverage.
- First deduplicate rows repeated across codepoints, pages and retries by
  `(appliance, record ID)` when available. Use `(flowId, clientPort)` as a candidate
  key for cross-sensor copies. Merge complementary fields when the client and server
  endpoints match and timestamps align within the observed sensor timing variation.
  Retain clearly time-separated occurrences of a reused key. Report raw coverage,
  distinct keys and handshake occurrences separately. Identify ambiguous occurrences
  and counts that missing identifiers, addresses or timestamps leave unresolved.
