# Compare RevealX TLS evidence with CNSA 2.0

This offline mapping follows the draft CNSA 2.0 TLS profile, revision 06 (October 2026).
It applies to U.S. National Security Systems using TLS 1.3. The authors also consider
it appropriate for other U.S. government systems handling high-value information.
When applicability is unknown, make any PKI or vendor follow-up conditional on
the program or contract requiring the profile. [Draft TLS profile](https://datatracker.ietf.org/doc/html/draft-becker-cnsa2-tls-profile-06) · [NSA CNSA 2.0 FAQ v2.2, pp. 7–8](https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/1/CSI_CNSA_2.0_FAQ_.PDF#page=7) · [NSA transition guidance](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/)

Use the program's specified revision when supplied. When an assessment needs current
guidance, check the profile's revision history. If the revision differs, consult its
algorithm and negotiation sections before classifying. If the source is unavailable,
deliver the observations, cite the revision actually used and state that its current
status is unverified. [TLS profile revision history](https://datatracker.ietf.org/doc/draft-becker-cnsa2-tls-profile/history/)

| Report field | RevealX evidence | Revision 06 selection | What the observation establishes |
|---|---|---|---|
| `cnsa2_key_establishment` | `key_agreement` metric or `~ssl_open.keyAgreement` | Standalone `MLKEM1024` (`0x0202`) | RevealX labels both `0x0202` and `0x0249` as `PQC-ML-KEM-1024`. Report `unknown=PQC-ML-KEM-1024` unless the selected codepoint is established. Selected `0x11ed` identifies the P-384/ML-KEM-1024 hybrid. A PQC counter alone leaves the group unknown. |
| `cnsa2_tls_suite` | `cipher` metric or `~ssl_open.cipherSuite` | `TLS_AES_256_GCM_SHA384` (`0x1302`) | The peers selected AES-256-GCM and HKDF-SHA-384. Match the full suite name or codepoint. A TLS 1.2 suite can contain the same AES and hash names. |
| `cnsa2_certificate_signature` | `~ssl_open.certificateSignatureAlgorithm` | ML-DSA-87, OID `2.16.840.1.101.3.4.3.19` | Issuer signature on the server leaf associated with this session. A resumed session can carry cached certificate metadata. [X.509 identifier, RFC 9881 §2](https://www.rfc-editor.org/rfc/rfc9881.html#section-2) |
| `cnsa2_handshake_signature` | TLS handshake signature | `mldsa87` (`0x0906`) in the peer's CertificateVerify | Report `unknown` with the documented RevealX 26.3 fields. Endpoint diagnostics identifying the selected signature scheme can establish how the peer signed the handshake. |

ML-KEM is standardized in FIPS 203. RFC 10024 specifies three TLS hybrid groups using
ML-KEM. The draft CNSA profile selects the standalone 1024 group. A negotiated hybrid
counts as ML-KEM in the general inventory. [FIPS 203](https://doi.org/10.6028/NIST.FIPS.203) · [RFC 10024 §4](https://www.rfc-editor.org/rfc/rfc10024.html#section-4)

## Per-service comparisons

For a client comparison, decode `cipherSuitesHex` and `supportedGroupsHex` in aligned
four-hex-digit values. The profile puts `1302` and `0202` first in their respective
offers. RevealX removes GREASE placeholders. Report first visible, later (visible
position), absent or unknown for missing or incomplete lists. An exact wire position
requires an unfiltered ClientHello. Compare the selected suite and group separately.
The profile also puts TLS 1.3 first in `supported_versions`
and ML-DSA-87 first in `signature_algorithms` and, if present, `signature_algorithms_cert`.
Leave those preferences unknown unless the ordered offers are available. RevealX 26.3
does not expose the offered key shares or their order. [ClientHello requirements, §§6–8.2](https://datatracker.ietf.org/doc/html/draft-becker-cnsa2-tls-profile-06#section-6)

For a named service, identify the TLS leg (for example, client to proxy or proxy to
backend), `serverAddr`, `serverPort` and SNI (`host`) or a verified application/listener mapping
unique to that service. Match records to that scope and window before attributing
selections or certificates. A public outer SNI under Encrypted ClientHello needs
independent mapping to identify a private service. Keep its inner preferences unknown
without the effective ClientHello. Keep shared-device aggregates device-wide.
If the service cannot be distinguished, mark its components unknown.

To establish use together in TLS 1.3, read `version=TLSv1.3`, `keyAgreement` and
`cipherSuite` from the same `~ssl_open` handshake. Search across all negotiated groups.
Retain incomplete records for the fields they do establish. [Record coverage and deduplication](classification.md#record-coverage-and-deduplication)

Preserve each raw value, including mixed use. Emit `match=<raw value>` for an exact
selection or unambiguous alias, `hybrid=<raw group>` for a different group pairing
ML-KEM-1024 with a classical exchange, and `other=<raw value>` for a known alternative.
Use `unknown` for missing evidence or `unknown=<raw value>` for an ambiguous label.
Report the TLS leg, sensor and window. The endpoint owner can confirm configured modes
that did not appear in traffic.

For software or firmware signing, consult a signed release, signed manifest or vendor evidence for the version under review.
