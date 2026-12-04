#!/usr/bin/env python3
"""Render a self-contained PQC dashboard from findings JSON and the original CSVs."""
import argparse
import base64
from collections import Counter
import csv
from html import escape
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from endpoint_rollups import HEADINGS, percentage, rollup_views, window_label
from tls_versions import version_views


TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "report-template.html"
PROFILE = "https://datatracker.ietf.org/doc/html/draft-becker-cnsa2-tls-profile-06#section-4"
FAQ = "https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/1/CSI_CNSA_2.0_FAQ_.PDF#page=7"
TRANSITION = ("https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/"
              "4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/")
COMPONENTS = {
    "cnsa2_key_establishment": "Key establishment",
    "cnsa2_tls_suite": "TLS cipher suite",
    "cnsa2_certificate_signature": "Leaf issuer signature",
    "cnsa2_handshake_signature": "Handshake signature",
}
SERVICES = ["service", "tls_leg", *COMPONENTS]
STATES = {
    "observed_mlkem": ("Negotiated ML-KEM", "#006e71"),
    "observed_kyber_draft": ("Negotiated draft Kyber", "#b15b16"),
    "observed_variant_unresolved": ("Negotiated PQC, variant unknown", "#535eaa"),
    "advertised_classical_negotiated": ("PQC offered, classical group selected", "#af5175"),
    "tls13_no_pqc": ("TLS 1.3 seen, no PQC negotiation observed", "#74869b"),
    "no_tls13": ("No TLS 1.3 seen", "#b7c2cd"),
    "unknown": ("Insufficient evidence", "#e0e4eb"),
}
PQC = {"observed_mlkem", "observed_kyber_draft", "observed_variant_unresolved"}
OFFER = "advertised_classical_negotiated"
UNKNOWN = {"", "unknown", "unavailable"}


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected non-empty report text")
    return escape(value)


def count(value):
    if value is None or str(value).lower() in UNKNOWN:
        return None
    if not re.fullmatch(r"[0-9]+", str(value)):
        raise ValueError(f"expected a non-negative count, got {value!r}")
    return int(value)


def number(value):
    return "Unknown" if value is None else f"{value:,}"


def load_csv(path):
    raw = path.read_bytes()
    csv.field_size_limit(max(csv.field_size_limit(), len(raw)))
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames
    if not fields or not all(fields) or len(fields) != len(set(fields)):
        raise ValueError(f"{path.name}: missing or duplicate column names")
    rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"{path.name}: a row does not match its header")
    return fields, rows, raw


def download(path, raw, label):
    payload = base64.b64encode(raw).decode("ascii")
    return (f'<a class="download" download="{text(path.name)}" '
            f'href="data:text/csv;charset=utf-8;base64,{payload}">{text(label)} <span aria-hidden="true">↓</span></a>')


def flag(row, key):
    return row.get(key, "").lower()


def classical_selection(row):
    return row["pqc_status"] == OFFER or flag(row, "has_classical_after_pqc_advert") == "true"


def offers_assessed(rows):
    return sum(classical_selection(row) or flag(row, "has_classical_after_pqc_advert") == "false" for row in rows)


def inventory_state(row):
    status = row["pqc_status"]
    if status not in PQC | {OFFER, "none_observed", "unknown"}:
        raise ValueError("unrecognized pqc_status on a measured row")
    if status in PQC:
        return status
    if classical_selection(row):
        return OFFER
    version = flag(row, "has_tls13_observed")
    if version == "false":
        return "no_tls13"
    if version == "true" and status == "none_observed":
        return "tls13_no_pqc"
    return "unknown"


def quantity(n, noun):
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def tile(label, value, detail=""):
    subtitle = f'<small>{text(detail)}</small>' if detail else ""
    return (f'<div class="tile"><strong>{number(value)}</strong>'
            f'<span>{text(label)}</span>{subtitle}</div>')


def posture(groups, total, role, mlkem, source_note=""):
    if not total:
        return f'<p class="empty">No measured TLS {role}s in this scope.</p>'
    legend, stops = [], []
    edge = 0
    for state, (label, color) in STATES.items():
        n = len(groups[state])
        if not n:
            continue
        start = edge
        edge += n
        stops.append(f"{color} {100*start/total:.5f}% {100*edge/total:.5f}%")
        legend.append(f'<li><i style="--color:{color}"></i>{label}<b>{n:,}</b></li>')
    share = escape(percentage(mlkem, total)) if mlkem is not None else "Unknown"
    caption = f"Each measured {role} appears once, under its best observed result."
    caption += escape(source_note)
    both = sum(flag(row, "has_kyber_draft_observed") == "true" for row in groups["observed_mlkem"])
    if both:
        caption += f" In the ML-KEM group, {quantity(both, role)} also negotiated draft Kyber."
    return (f'<div class="distribution"><div class="ring" role="img" aria-label="ML-KEM share: {share}" '
            f'style="--segments:{", ".join(stops)}"><div><strong>{share}</strong><small>ML-KEM</small></div></div>'
            f'<ul class="legend">{"".join(legend)}</ul></div><p class="caption">{caption}</p>')


def sensor_counts(sensor):
    tls, pqc = count(sensor.get("tls")), count(sensor.get("pqc"))
    if tls is not None and pqc is not None and pqc > tls:
        raise ValueError("sensor PQC count exceeds its TLS denominator")
    return tls, pqc


def sensor_caption(share_count, scope=None):
    notes = [text(scope)] if scope else []
    if share_count > 1:
        notes.append("If two sensors see the same traffic, both can count the same TLS session.")
    return f'<p class="caption">{" ".join(notes)}</p>' if notes else ""


def sensor_traffic(sensors, role):
    lines, limits = [], []
    for sensor in sensors:
        name = sensor["name"]
        tls, pqc = sensor_counts(sensor)
        if tls is None:
            limits.append(f"{name} returned no TLS session total for this window.")
        elif tls == 0:
            limits.append(f"{name} recorded zero TLS sessions in this window.")
        elif pqc is None:
            limits.append(f"{name} reported {quantity(tls, 'TLS session')} without a PQC count.")
        else:
            share = percentage(pqc, tls) if pqc else "0%"
            lines.append(f'<li><b>{text(name)}</b> · {pqc:,} of {tls:,} ({escape(share)})</li>')
    if not lines:
        return "", limits
    side = f"{role.title()}-side " if role else ""
    return (f'<aside class="sensor-traffic"><h3>{side}TLS sessions with PQC, by sensor</h3>'
            f'<ul>{"".join(lines)}</ul>{sensor_caption(len(lines))}</aside>'), limits


def sensor_row(sensor):
    tls, pqc = sensor_counts(sensor)
    mlkem, kyber = count(sensor.get("mlkem")), count(sensor.get("kyber_draft"))
    both_known = mlkem is not None and kyber is not None
    named_total = sum(n for n in (mlkem, kyber) if n is not None)
    split = both_known and named_total == pqc
    mismatch = pqc is not None and (named_total > pqc or (both_known and named_total < pqc))
    share = "No sessions" if tls == 0 else "Unknown"
    segments = ""
    if tls and pqc is not None:
        share = percentage(pqc, tls)
        parts = [("mlkem", mlkem), ("kyber", kyber)] if split else [("total", pqc)]
        segments = "".join(f'<i class="{kind}" style="width:{100*n/tls:.5f}%"></i>' for kind, n in parts)
    detail = ""
    if mlkem is not None or kyber is not None:
        count_label = '<span>Negotiated groups</span>' if mismatch else ""
        detail = (f'<small class="variants{" keyed" if split and tls else ""}">'
                  f'{count_label}<span class="mlkem">ML-KEM {number(mlkem)}</span>'
                  f'<span class="kyber">Draft Kyber {number(kyber)}</span></small>')
        if mismatch:
            share = f"Sensor counter {share}"
            detail += '<small>Negotiated group counts differ from the sensor’s PQC counter.</small>'
    elif pqc:
        detail = '<small>Variant breakdown unavailable.</small>'
    if sensor.get("kyber_scope") and kyber:
        detail += f'<small>{text(sensor["kyber_scope"])}</small>'
    role = f' <span class="sensor-role">· {text(sensor["role"])}</span>' if sensor.get("role") else ""
    track = f'<div class="track" aria-hidden="true">{segments}</div>' if tls and pqc is not None else ""
    numerator_label = "on the PQC counter" if mismatch else "PQC"
    denominator = (f'{number(pqc)} {numerator_label} / {number(tls)} TLS sessions' if tls is not None or pqc is not None
                   else "TLS session totals unavailable")
    return (f'<li><div class="bar-label"><span><b>{text(sensor["name"])}</b>{role}</span>'
            f'<strong>{escape(share)}</strong></div>{track}<small>{denominator}</small>{detail}</li>')


def sensor_chart(series):
    bars = [sensor_row(sensor) for sensor in series]
    if not bars:
        return '<p class="empty">No sensor session totals available.</p>'
    top = f'<ul class="bars">{"".join(bars[:4])}</ul>'
    if len(bars) > 4:
        top += (f'<details><summary>{quantity(len(bars) - 4, "more sensor")}</summary>'
                f'<ul class="bars">{"".join(bars[4:])}</ul></details>')
    return top


def observation_count(row, key):
    # A clipped counter can still provide a lower bound for a ranked observation.
    raw = str(row.get(key, "")).strip()
    lower = raw.startswith((">=", "≥"))
    value = count(raw.removeprefix(">=").removeprefix("≥").strip())
    return (-1 if value is None else value, ("≥" if lower else "") + number(value))


def group_labels(value):
    return {label.strip() for label in value.split(";")
            if label.strip().lower() not in UNKNOWN | {"none_observed"}}


def classical_group_view(fields, measured, peer_limit):
    if not measured:
        return ""
    summary = '<details class="method"><summary>Classical key exchanges on measured TLS servers</summary>'
    peer_note = f'<p class="caption">{text(peer_limit)}</p>' if peer_limit else ""
    if "classical_groups" not in fields:
        return summary + '<p>Per-server classical group detail is unavailable in this inventory.</p>' + peer_note + '</details>'

    groups, coverage = Counter(), Counter()
    unidentified = 0
    for row in measured:
        cell = row["classical_groups"].strip()
        labels = group_labels(cell)
        groups.update(labels)  # Each reconciled host contributes once per observed label.
        state = flag(row, "classical_groups_coverage").strip()
        if state not in UNKNOWN | {"complete", "partial"}:
            raise ValueError("unrecognized classical_groups_coverage")
        if cell.lower() in UNKNOWN:
            state = "unavailable"
        elif state in UNKNOWN:
            state = "unverified"
        coverage[state] += 1
        unidentified += bool(group_labels(row.get("unidentified_groups", "")))

    scope = (f'Counts cover {quantity(len(measured), "measured server")} in the metrics window. '
             'A server can use more than one exchange.')
    rows = []
    for label, n in sorted(groups.items(), key=lambda item: (-item[1], item[0])):
        if label.upper() == "ECDHE-NONSTANDARD":
            label += " (curve unspecified)"
        elif re.fullmatch(r"RSA-\d+", label, re.IGNORECASE):
            label += " key transport"
        rows.append(f'<tr><th scope="row">{text(label)}</th><td>{n:,}</td></tr>')
    if rows:
        body = ('<table><thead><tr><th scope="col">Negotiated classical exchange</th>'
                '<th scope="col">Distinct servers</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table>')
    elif coverage["unavailable"] == len(measured):
        body = '<p>Per-server classical group detail is unavailable in this inventory.</p>'
    else:
        body = '<p>No named classical exchange was identified in the available group detail.</p>'
    notes = []
    for state, description in (("complete", "Group detail accounted for all measured TLS sessions"),
                               ("partial", "Group detail was partial"), ("unavailable", "Group detail was unavailable"),
                               ("unverified", "Group coverage was unverified")):
        if coverage[state]:
            notes.append(f"{description} on {quantity(coverage[state], 'server')}.")
    if unidentified:
        notes.append(f"The CSV retains unidentified group labels for {quantity(unidentified, 'server')}.")
    return f'{summary}<p>{scope}</p>{body}<p class="caption">{" ".join(notes)}</p>{peer_note}</details>'


def migration_examples(rows, metrics, limit, name_col, addr_col):
    if not rows:
        return None

    def rank(row):
        return (*(-observation_count(row, key)[0] for key in metrics), row[name_col], row[addr_col])
    ranked = sorted(rows, key=rank)
    top = ranked[:limit]
    if "advertised_classical_handshakes" in metrics and len(ranked) > limit:
        busiest = max(ranked, key=lambda row: observation_count(row, "advertised_classical_handshakes")[0])
        if busiest not in top:
            top[-1] = busiest
    names = []
    for row in top:
        name = row[name_col] or row[addr_col]
        details = []
        if row["inventory_basis"] == "records_only":
            details.append("records only")
        if "advertised_classical_handshakes" in metrics and row["pqc_status"] in PQC:
            details.append(STATES[row["pqc_status"]][0].replace("Negotiated", "also negotiated"))
        for key, label in metrics.items():
            value, display = observation_count(row, key)
            if value >= 0:
                if value == 1 and label != "distinct peers":
                    label = label.removesuffix("s")
                details.append(f"{display} {label}")
        names.append(f"{name} ({', '.join(details)})" if details else name)
    return "Start with " + ", ".join(names) + "."


def offer_step(measured, records_only, role, name_col, addr_col, selection_groups, *, compact):
    matches = [r for r in measured if classical_selection(r)]
    record_matches = [r for r in records_only if classical_selection(r)]
    if not (matches or record_matches):
        return ""
    offered, selected = ("a PQC group", "a classical group")
    if selection_groups:
        offered, selected = selection_groups["offered"], selection_groups["selected"]
        if not all(isinstance(group, str) and group.strip() for group in (offered, selected)):
            raise ValueError("selection_groups needs the verified offered and selected group names")
    finding = f"Clients advertised {offered} and servers selected {selected}"
    action = f"Check why TLS connections selected {selected}"
    check = "Check which key share the client sent, then check the listener or TLS proxy configuration."
    success = "Verify ML-KEM selection on the same client/server paths in the next record sample."
    if compact:
        entity = "listener" if role == "server" else "client"
        scopes = []
        if matches:
            scopes.append(f"{len(matches):,} of the {quantity(offers_assessed(measured), role)} it could assess")
        if record_matches:
            scopes.append(f"{len(record_matches):,} of {quantity(offers_assessed(records_only), entity)} seen only in TLS records")
        parts = [f"In the handshake sample, {finding[0].lower()}{finding[1:]} on {' and '.join(scopes)}."]
        named = [r for r in (matches or record_matches) if r[name_col] or r[addr_col]]
        named.sort(key=lambda r: (-observation_count(r, "advertised_classical_handshakes")[0], r[name_col], r[addr_col]))
        names = []
        for row in named[:3]:
            n, display = observation_count(row, "advertised_classical_handshakes")
            suffix = f" ({display} handshake{'s' if n != 1 else ''})" if n >= 0 else ""
            names.append((row[name_col] or row[addr_col]) + suffix)
        if names:
            parts.append("Start with " + ", ".join(names) + ".")
            if role == "server" and all(observation_count(r, "advertised_classical_peers")[1] == "1" for r in named[:3]):
                parts.append("Each named server’s matching handshakes came from one client IP.")
        return migration_step(action, " ".join([*parts, check]), success, compact=True)
    evidence = []
    if matches:
        assessed = offers_assessed(measured)
        affected = f"on that {role}" if assessed == 1 else f"on {len(matches):,} of those {assessed:,}"
        evidence.append(f"The handshake sample showed the client offer and server selection for {assessed:,} of "
                        f"{quantity(len(measured), 'measured ' + role)}. {finding} {affected}.")
    if record_matches:
        subject = "The same pattern appeared" if matches else finding
        entity = "listener" if role == "server" else "client"
        evidence.append(f"{subject} on {len(record_matches):,} of {quantity(offers_assessed(records_only), 'assessable ' + entity)} "
                        "seen only in TLS records.")

    mixed = sum(r["pqc_status"] in PQC for r in matches)
    if mixed:
        evidence.append(f"{quantity(mixed, 'affected measured ' + role)} also negotiated PQC.")
    metrics = {"advertised_classical_peers": "distinct peers", "advertised_classical_handshakes": "handshake observations"}
    examples = migration_examples(matches + record_matches, metrics, 3, name_col, addr_col)
    return migration_step(action, " ".join([*evidence, check]), success, examples)


def migration_steps(groups, measured, records_only, tls_col, name_col, addr_col, role, selection_groups, *, compact=False,
                    floor_step=True):
    volume = {tls_col: "TLS sessions"}

    steps, peer_limit = [], ""
    offer = offer_step(measured, records_only, role, name_col, addr_col, selection_groups, compact=compact)
    if offer:
        steps.append(offer)

    mlkem = groups["observed_mlkem"]
    if not compact and role == "server" and mlkem:
        key = "unique_clients_with_classical_observation"
        peers = [(row, observation_count(row, key)[0]) for row in mlkem]
        positive = [row for row, n in peers if n > 0]
        unattributed = sum(n <= 0 and bool(group_labels(row.get("classical_groups", ""))) for row, n in peers)
        mixed_count = len(positive) + unattributed
        zero = sum(n == 0 for _, n in peers)
        missing = len(mlkem) - len(positive) - zero
        evidence = (f"Of {quantity(len(mlkem), 'measured server')} that negotiated ML-KEM, peer detail identified "
                    f"classical clients on {len(positive):,}, identified none on {zero:,} and was unavailable on {missing:,}. "
                    "Client counts are lower bounds.")
        if unattributed:
            evidence += (f" Device metrics recorded classical key exchange on {quantity(unattributed, 'additional server')} "
                         "without identifying a classical client.")
        if mixed_count:
            action = ("Validate client compatibility before restricting key exchange" if positive else
                      "Identify the clients making classical connections to ML-KEM servers")
            evidence += " Trace those connections to the clients and test any required upgrades before restricting classical groups."
            metrics = {key: "classical clients"}
            steps.append(migration_step(
                action, evidence,
                "Verify ML-KEM on the affected client/server pairs and recheck remaining classical clients with comparable traffic.",
                migration_examples(positive, metrics, 2, name_col, addr_col)))
        else:
            peer_limit = evidence

    floor = groups["no_tls13"]
    floor_headline = ""
    if floor:
        owner = ("the server or its TLS-terminating proxy" if role == "server" else
                 "the client TLS library and the servers it contacts")
        scope = f"No TLS 1.3 sessions were observed on {quantity(len(floor), role)}."
        success = "Verify TLS 1.3 traffic on these endpoints in the next metrics window."
        if compact:
            total = sum(map(len, groups.values()))
            floor_headline = f"We saw no TLS 1.3 traffic on {len(floor):,} of {quantity(total, 'measured TLS ' + role)}."
            scope = "PQC key exchange in TLS requires TLS 1.3."
            ranked = [(observation_count(row, tls_col), row[name_col] or row[addr_col]) for row in floor]
            (volume_count, display), name = max(ranked)
            if name and volume_count > 0:
                scope += f" Start with {name} ({display} TLS session{'s' if volume_count != 1 else ''})."
            if floor_step:
                steps.insert(0, migration_step("Check TLS 1.3 support", f"{scope} Verify a TLS 1.3 handshake after any changes to {owner}.", success, compact=True))
        else:
            steps.append(migration_step("Check TLS 1.3 support", f"{scope} Check {owner} and enable TLS 1.3 where needed.",
                                        success, migration_examples(floor, volume, 2, name_col, addr_col)))

    tls13 = groups["tls13_no_pqc"]
    if tls13 and not compact:
        unassessed = sum(flag(row, "has_classical_after_pqc_advert") != "false" for row in tls13)
        evidence = f"{quantity(len(tls13), role)} used TLS 1.3 with no PQC negotiation recorded."
        if unassessed:
            evidence += f" The records could not establish client offers for {unassessed:,} of them."
        steps.append(migration_step(
            "Check whether clients offer ML-KEM", evidence,
            "Look for an ML-KEM offer and selection on these paths in the next record sample.",
            migration_examples(tls13, volume, 2, name_col, addr_col)))
    return steps, peer_limit, floor_headline


def inventory_view(fields, rows, records_sample=None, population=None, selection_groups=None, *, prose=False, floor_step=True):
    client = "client_ip" in fields
    name_col, addr_col, role = ("client_name", "client_ip", "client") if client else ("device_name", "ip_address", "server")
    totals = [s for s in fields if s.startswith("total_tls_sessions_")]
    if len(totals) != 1 or not {name_col, addr_col, "inventory_basis", "pqc_status"} <= set(fields):
        raise ValueError("inventory needs identity, inventory_basis, pqc_status and one total_tls_sessions_<window> column")
    if any(r["inventory_basis"] not in {"measured", "records_only", "unknown_scope", "unmeasured"} for r in rows):
        raise ValueError("unrecognized inventory_basis")
    if "offer_eligible_opens" in fields:
        for row in rows:
            eligible = count(row["offer_eligible_opens"])
            if eligible == 0 and classical_selection(row):
                raise ValueError("a positive TLS offer finding requires an attributable eligible open")
            if not eligible and flag(row, "has_classical_after_pqc_advert") == "false":
                raise ValueError("a negative TLS offer finding requires a verified nonzero eligible sample")
    measured = [r for r in rows if r["inventory_basis"] == "measured"]
    total = len(measured)
    groups = {state: [] for state in STATES}
    for row in measured:
        groups[inventory_state(row)].append(row)
    records_only = [r for r in rows if r["inventory_basis"] == "records_only"]
    steps, peer_limit, floor_headline = migration_steps(
        groups, measured, records_only, totals[0], name_col, addr_col, role, selection_groups, compact=prose, floor_step=floor_step)
    draft = draft_examples(measured, records_only, totals[0], name_col, addr_col, role, compact=prose)
    if prose:
        return floor_headline, "", "", steps, draft, ""

    assessed = any(r["pqc_status"] not in {"unknown", "observed_variant_unresolved"} for r in measured)
    mlkem = len(groups["observed_mlkem"]) if assessed else None
    assessed_offers = offers_assessed(measured)
    versions_assessed = sum(flag(r, "has_tls13_observed") in {"true", "false"} for r in measured)
    offer_count = len(groups[OFFER]) if assessed_offers else None
    floor_count = len(groups["no_tls13"]) if versions_assessed else None
    if sum(len(group) for group in groups.values()) != total or any(
            n is not None and not 0 <= n <= total for n in (mlkem, offer_count, floor_count)):
        raise ValueError("inventory chart and tiles must reconcile to the measured population")

    population = population or f"TLS {role}s"
    population_text = population[:1].lower() + population[1:] if population[:2].istitle() else population
    if total == 1 and population_text.endswith(role + "s"):
        population_text = population_text[:-1]
    cohort = f"{total:,} measured {population_text}"
    if not total:
        headline = f"The inventory contains no measured TLS {role}s."
    elif mlkem:
        headline = f"{mlkem:,} of {cohort} negotiated ML-KEM."
    elif groups["observed_kyber_draft"]:
        headline = f"{len(groups['observed_kyber_draft']):,} of {cohort} negotiated draft Kyber, with no ML-KEM negotiation observed."
    elif groups["observed_variant_unresolved"]:
        headline = f"{len(groups['observed_variant_unresolved']):,} of {cohort} negotiated PQC with the variant unresolved."
    elif mlkem is None:
        headline = f"The available evidence could not establish key exchange for the {cohort}."
    else:
        headline = f"No ML-KEM negotiation was observed among the {cohort}."

    window = re.fullmatch(r"total_tls_sessions_(\d+)([dhw])", totals[0])
    duration = {"d": "day", "h": "hour", "w": "week"}
    metric_detail = f"Metrics in the {window[1]}-{duration[window[2]]} window" if window else "Metrics in the report window"
    selection_label = "Chose classical after a client PQC offer" if not client else "Offered PQC, server chose classical"
    selection_detail = "Client offers unassessed"
    if assessed_offers:
        selection_detail = (records_sample or "TLS record sample") + " · No PQC negotiation seen"
        if assessed_offers < total:
            selection_detail += f" · Offers assessed for {assessed_offers:,} of {total:,}"
    version_detail = "" if versions_assessed else "Version evidence unavailable"
    if 0 < versions_assessed < total:
        version_detail = f"Versions assessed for {versions_assessed:,} of {total:,}"
    tiles = (tile(population, total, metric_detail)
             + tile(STATES["observed_mlkem"][0], mlkem)
             + tile(selection_label, offer_count, selection_detail)
             + tile(STATES["no_tls13"][0], floor_count, version_detail))
    notes = []
    record_offers = [r for r in records_only if classical_selection(r)]
    if records_only:
        note = f"The CSV also includes {quantity(len(records_only), 'listener' if role == 'server' else role)} seen only in TLS records"
        if record_offers:
            note += f", including {len(record_offers):,} with a client PQC offer and a classical server selection"
        notes.append(note + ".")
    basis = Counter(r["inventory_basis"] for r in rows)
    opens_only = sum(r["inventory_basis"] == "unmeasured" and r["pqc_status"] == "unknown"
                     and r.get("record_sensors", "").strip().lower() not in UNKNOWN for r in rows)
    if opens_only:
        endpoint = "additional source" if client else "additional destination"
        notes.append(f"TLS records identified {quantity(opens_only, endpoint)} with unknown key exchange "
                     "and no verified device metrics.")
        basis["unmeasured"] -= opens_only
    for key, reason in (("unknown_scope", "unresolved scope"), ("unmeasured", "no verified measurement basis")):
        if basis[key]:
            notes.append(f"The CSV lists {quantity(basis[key], 'additional row')} with {reason}.")
    note_html = f'<p class="inventory-note"><b>Note:</b> {" ".join(notes)}</p>' if notes else ""
    tile_html = f'<div class="tiles">{tiles}</div>' if total else ""
    sources = Counter(row.get("metric_sensor", "").strip() for row in measured)
    source_note = ""
    if sources:
        sensor, n = sources.most_common(1)[0]
        if sensor.lower() not in UNKNOWN and n > total / 2:
            source_note = f" The inventory lists {sensor} as the metric source for {n:,} of {total:,}."
    chart = posture(groups, total, role, mlkem, source_note)
    return (headline, tile_html + note_html, chart, steps, draft,
            classical_group_view(fields, measured, peer_limit) if not client else "")


def certificate_versions(sample):
    versions = sample.get("tls_versions")
    if versions is not None and (not isinstance(versions, list) or
                                 not all(isinstance(v, str) and v.strip() for v in versions)):
        raise ValueError("certificate_sample.tls_versions must be a list of TLS version labels or null")
    return list(dict.fromkeys(re.sub(r"^TLSv?\s*(?=\d)", "TLS ", v.strip(), flags=re.I) for v in versions or []))


def profile_view(data):
    url = data.get("profile_url", PROFILE)
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("profile_url must be an absolute HTTPS URL")
    scope = f'<p class="profile-scope">{text(data["cnsa_scope"])}</p>' if data.get("cnsa_scope") else ""
    rows = []
    for key, label in COMPONENTS.items():
        component = data["cnsa"].get(key, "Unknown")
        if isinstance(component, dict):
            detail = (f'<p>{text(component["observed"])}</p>'
                      f'<p class="profile-target">The profile specifies {text(component["profile"])}</p>')
        else:
            detail = f'<p>{text(component)}</p>'
        if key == "cnsa2_certificate_signature" and data.get("certificate_sample") is not None:
            detail = certificate_coverage(data["certificate_sample"]) + detail
        rows.append(f'<div><dt>{label}</dt><dd>{detail}</dd></div>')
    return (f'{scope}<dl class="components">{"".join(rows)}</dl><p class="sources">'
            f'<a href="{text(url)}">TLS profile</a> · <a href="{FAQ}">NSA CNSA 2.0 FAQ</a> · '
            f'<a href="{TRANSITION}">NSA transition guidance</a></p>')


def service_view(fields, rows):
    if fields != SERVICES:
        raise ValueError("service CSV must have the six documented columns in order")
    header = "".join(f'<th scope="col">{label}</th>' for label in ["Service", "TLS leg", *COMPONENTS.values()])
    body = "".join("<tr>"+"".join(f"<td>{escape(r[k])}</td>" for k in SERVICES)+"</tr>" for r in rows)
    opened = " open" if len(rows) <= 5 else ""
    return (f'<details{opened}><summary>View {quantity(len(rows), "service and TLS leg row")}</summary>'
            '<div class="scroll" role="region" aria-label="Service observations" tabindex="0">'
            f'<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div></details>')


def migration_step(action, scope, success, examples=None, *, compact=False):
    if compact:
        return f'<li><strong>{text(action).removesuffix(".")}.</strong> {text(scope)}</li>'
    evidence = f'<p class="examples">{text(examples)}</p>' if examples else ""
    return (f'<li><h3>{text(action)}</h3><p>{text(scope)}</p>{evidence}'
            f'<p class="verify"><b>Success check</b> {text(success)}</p></li>')


def draft_examples(measured, records_only, tls_col, name_col, addr_col, role, *, compact=False):
    groups = []
    for rows, basis in ((measured, "measured"), (records_only, "record-only")):
        draft = [r for r in rows if r["pqc_status"] == "observed_kyber_draft" or flag(r, "has_kyber_draft_observed") == "true"]
        if not draft:
            continue
        group = quantity(len(draft), f"{basis} {role}")
        if not compact:
            # Monthly traffic prioritizes measured endpoints. Record-only rows have no monthly counts.
            draft.sort(key=lambda r: (-observation_count(r, tls_col)[0] if basis == "measured" else 0,
                                      r[name_col], r[addr_col]))
            names = [r[name_col] or r[addr_col] for r in draft if r[name_col] or r[addr_col]][:2]
            if names:
                prefix = "including " if len(draft) > len(names) else ""
                group += f" ({prefix}{', '.join(names)})"
        groups.append(group)
    return "In the inventory, " + " and ".join(groups) + " negotiated draft Kyber." if groups else ""


def draft_sensor_total(sensor, role):
    noun = "session" if count(sensor.get("tls")) is not None else "observation"
    side = f"{role}-side " if role else ""
    return f'{sensor["name"]} recorded {quantity(count(sensor["kyber_draft"]), side + "draft Kyber " + noun)}.'


def draft_client_examples(rows, sensor_totals, leading_sensor, role):
    clients = []
    totals = Counter()
    for row in rows:
        if row["protocol"].strip().upper() != "TLS" or row.get("draft_kyber_evidence", "").strip().lower() != "yes":
            continue
        name, ips, sensors = (row.get(k, "").strip() for k in ("device_name", "ips_at_inventory", "sensors"))
        name = "" if name.lower() in UNKNOWN else name
        ips = "" if ips.lower() in UNKNOWN else ips
        label = f"{name} ({ips})" if name and ips else name or ips
        # A device row can combine several feeds without identifying which saw Kyber.
        sensor = sensors
        if sensors not in sensor_totals and (sensors.lower() in UNKNOWN or re.search(r"[|;,]", sensors)):
            sensor = ""
        totals[sensor] += 1
        if label:
            clients.append((label, sensor))
    by_sensor = {}
    for label, sensor in sorted(clients)[:4]:
        by_sensor.setdefault(sensor, []).append(label)
    notes = []
    for sensor, names in by_sensor.items():
        n = totals[sensor]
        verb = "was" if n == 1 else "were"
        if len(names) < n:
            verb = "included"
        where = f"on {sensor}" if sensor else "without a single identified sensor"
        separate = "Separately, " if sensor and leading_sensor and leading_sensor != sensor else ""
        totals_row = sensor_totals.get(sensor, {})
        if sensor != leading_sensor and count(totals_row.get("kyber_draft")) is not None:
            notes.append(separate + draft_sensor_total(totals_row, role))
            separate, where = "", "there"
        article = "the" if separate else "The"
        notes.append(f"{separate}{article} {quantity(n, 'TLS client')} seen using draft Kyber {where} {verb} {', '.join(names)}.")
    return " ".join(notes)


def draft_kyber_step(sensors, inventory_evidence, *, client_rows=(), sensor_role=None, compact=False):
    # Sensor feeds can overlap. Follow the largest observed count without summing them.
    top = max(sensors, key=lambda sensor: count(sensor.get("kyber_draft")) or 0, default={})
    observed = count(top.get("kyber_draft"))
    client_evidence = draft_client_examples(client_rows, {s["name"]: s for s in sensors},
                                            top.get("name") if observed else None, sensor_role)
    inventory_evidence = " ".join(filter(None, (inventory_evidence, client_evidence)))
    if not observed and not inventory_evidence:
        return ""
    success = "Confirm X25519MLKEM768 or another supported ML-KEM group on upgraded connections."
    if not observed:
        return migration_step("Migrate compatible draft Kyber peers to ML-KEM", inventory_evidence, success, compact=compact)
    scope = draft_sensor_total(top, sensor_role) + " " + (top.get("kyber_scope") or "Identify the peers at TLS termination.")
    if compact:
        scope = " ".join(filter(None, (scope, inventory_evidence, success)))
    return migration_step("Trace draft Kyber traffic and migrate compatible peers to ML-KEM", scope,
                          success + " Verify draft Kyber use falls on this sensor in the next comparable window.",
                          inventory_evidence, compact=compact)


def report_windows(data):
    source = data
    labels = ("Metrics", "TLS records")
    if data.get("quic") and not (data.get("metrics_window") or data.get("records_window")):
        source = data["quic"]
        labels = ("QUIC metrics", "QUIC records")
    windows = "".join(f'<div><dt>{label}</dt><dd>{text(source[key])}</dd></div>'
                      for key, label in zip(("metrics_window", "records_window"), labels) if source.get(key))
    if not windows:
        raise ValueError("supply the metrics_window or records_window actually assessed")
    return windows


def quic_table(headers, rows):
    headings = "".join(f'<th scope="col">{text(h)}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{text(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table>"


def quic_metrics(quic, csv_rows):
    window = quic["metrics_window"]
    cycle = quic.get("metric_cycle")
    parts = [f'<h3>QUIC activity by sensor and role</h3><p class="caption">{text(window)}</p>']
    rows = []
    seen = set()
    for item in quic.get("metrics", []):
        sensor, role = item["sensor"], item["role"]
        if role not in ("client", "server") or (sensor, role) in seen:
            raise ValueError("QUIC metrics need one row per sensor and client/server role")
        seen.add((sensor, role))
        connected = count(item.get("connected"))
        buckets, expected = count(item.get("buckets")), count(item.get("expected_buckets"))
        if buckets is not None and expected is not None and buckets > expected:
            raise ValueError("QUIC returned buckets exceed expected buckets")
        if buckets == 0:
            if connected:
                raise ValueError("QUIC connections require observed metric buckets")
            connected = None
        rows.append((sensor, role.title(), number(connected), f"{number(buckets)} / {number(expected)}"))
        csv_rows.append(dict(measure=f"quic_{role}:connected", window=window, scope=sensor, count=connected, metric_cycle=cycle,
                             returned_buckets=buckets, expected_buckets=expected))
    if rows:
        intervals = "Observed / expected hours" if cycle == "1hr" else "Returned / expected intervals"
        parts.append(quic_table(("Sensor", "Role", "Group-member connection observations", intervals), rows))
        parts.append('<p class="caption">After seeing both Hellos, a sensor can count one connection for a device '
                     'and a matching custom device in the same role. The other role and other sensors can also count it.</p>')
    else:
        parts.append('<p class="empty">QUIC connection counts are unavailable.</p>')
        csv_rows.append(dict(measure="QUIC connections", window=window, scope="unavailable", count=None))
    return "".join(parts)


def quic_records(quic, csv_rows):
    window, scope = quic["records_window"], quic["record_scope"]
    total = count(quic.get("records_total"))
    base = dict(window=window, scope=scope, all_open_records=total)
    csv_rows.append(dict(base, measure="~quic_open total", count=total))
    rows, tally, seen = [], Counter(), set()
    families = {"mlkem": "ML-KEM", "kyber_draft": "Draft Kyber", "classical": "Classical", "unknown": "Unresolved"}
    for item in quic.get("groups", []):
        group, family, flag = item["group"], item["family"], item["flag"]
        n = count(item["count"])
        if family not in families or type(flag) not in (bool, type(None)) or n is None:
            raise ValueError("invalid QUIC group family, flag or record count")
        if group is None and family != "unknown":
            raise ValueError("a known QUIC group family requires a selected group")
        if (group, flag) in seen:
            raise ValueError("duplicate QUIC selected group and PQC flag")
        seen.add((group, flag))
        assessment = families[family]
        if family == "unknown" and flag is True:
            assessment = "PQC, variant unresolved"
        if family == "classical" and flag is True:
            assessment = "Unresolved (group and flag conflict)"
        tally[assessment] += n
        if family in ("mlkem", "kyber_draft") and flag is False:
            tally["flag_disagrees"] += n
        if group is None:
            tally["missing_group"] += n
        flag_text = {True: "True", False: "False", None: "Unreported"}[flag]
        rows.append(("Unreported" if group is None else group, flag_text, assessment, number(n)))
        csv_rows.append(dict(base, measure="~quic_open group and flag", server_reported_group=group,
                             group_family=family, pqc_flag=flag_text.lower(), count=n))
        tally["tabulated"] += n
    sample = tally["tabulated"]
    if total is not None and sample > total:
        raise ValueError("QUIC group and flag counts exceed all matching open records")
    pqc = tally["ML-KEM"] + tally["Draft Kyber"] + tally["PQC, variant unresolved"]
    classified = pqc + tally["Classical"]
    population = "QUIC open record" if total == sample else "tabulated QUIC open record"
    if classified:
        finding = f'{pqc:,} of {quantity(classified, "classified QUIC open record")} ({percentage(pqc, classified)}) carried a PQC indication.'
        if classified < sample or (total is not None and classified < total):
            denominator = quantity(sample, "tabulated record") if total is None else quantity(total, "matching open record")
            finding += f' Key-agreement evidence was classifiable on {classified:,} of {denominator}.'
    elif sample and tally["missing_group"] == sample:
        finding = (f'None of the {quantity(sample, population)} named the selected group, so the PQC share is unknown.'
                   if sample > 1 else 'The one tabulated QUIC open record omitted the selected group, so the PQC share is unknown.')
    elif sample:
        finding = f'The available evidence leaves key agreement unresolved on all {quantity(sample, population)}.'
    elif total == 0:
        finding = "No QUIC open records matched this scope."
    else:
        finding = "The selected-group and flag breakdown is unavailable."
    parts = [f'<h3>Key agreement in QUIC open records</h3><p><strong>{text(finding)}</strong></p>',
             f'<p class="caption">{text(window)} · {text(scope)}</p>']
    if total is None:
        parts.append('<p class="caption">The total number of matching open records is unavailable.</p>')
    elif sample < total:
        parts.append(f'<p class="caption">The breakdown covers {sample:,} of {quantity(total, "matching open record")}.</p>')
    if rows:
        parts.append(quic_table(("Server-reported group", "Sensor PQC flag", "Indication", "Open records"), rows))
    if classified or sample > tally["missing_group"]:
        parts.append('<p class="caption">A HelloRetryRequest can request a group. Confirm the final ServerHello '
                     'before treating a reported group or PQC flag as a negotiated exchange.</p>')
    if tally["flag_disagrees"]:
        parts.append(f'<p class="caption">The server-reported group indicated PQC on '
                     f'{quantity(tally["flag_disagrees"], "open record")} where the sensor flag was false.</p>')
    if tally["missing_group"]:
        if (None, False) in seen:
            parts.append('<p class="caption">The sensor can emit a false flag without a visible server key share.</p>')
        parts.append('<p class="context"><strong>Next check.</strong> Compare a QUIC listener’s TLS handshake logs '
                     'with a new open-record sample to identify the server-selected group where it was missing.</p>')
    parts.append('<p class="caption">Client offers, leaf issuer signatures and handshake signatures require '
                 'separate evidence from the QUIC handshake.</p>')
    return "".join(parts)


def quic_view(quic):
    rows, panels = [], []
    if quic.get("metrics_window") or "metrics" in quic:
        panels.append(quic_metrics(quic, rows))
    if quic.get("records_window") or "groups" in quic or "records_total" in quic:
        panels.insert(0, quic_records(quic, rows))
    elif panels:
        panels[0] += '<p class="context">Key agreement is unassessed without a QUIC open-record sample.</p>'
    if not panels:
        raise ValueError("supply a QUIC metric or record window")
    cards = "".join(f"<article>{panel}</article>" for panel in panels)
    parts = [f'<div class="charts">{cards}</div>']
    coverage = quic.get("coverage")
    if coverage:
        parts.append(f'<p class="caption">{text(coverage)}</p>')
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, ("measure", "window", "scope", "count", "metric_cycle", "returned_buckets", "expected_buckets",
                                     "server_reported_group", "group_family", "pqc_flag", "all_open_records", "coverage"))
    writer.writeheader()
    for row in rows:
        if coverage:
            row["coverage"] = coverage
        for key, value in row.items():
            if value is None:
                row[key] = "unavailable"
            elif isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
                row[key] = "'" + value
        writer.writerow(row)
    return "".join(parts), output.getvalue().encode("utf-8")


def certificate_coverage(sample):
    records = count(sample.get("records"))
    leaves = count(sample.get("unique_leaves"))
    versions = certificate_versions(sample)
    if records is not None and leaves is not None and leaves > records:
        raise ValueError("distinct sampled leaf certificates exceed the certificate-bearing record count")
    if records == 0 and versions:
        raise ValueError("certificate sample versions require certificate-bearing records")
    parts = []
    if records is not None:
        parts.append(quantity(records, "certificate-bearing record"))
    if leaves is not None:
        parts.append(quantity(leaves, "distinct leaf certificate"))
    detail = "The sample contained " + " and ".join(parts) + "." if parts else "Certificate sample counts are unavailable."
    if leaves is None and records:
        detail += " The number of distinct leaves is unknown."
    if versions and set(versions) <= {"TLS 1", "TLS 1.0", "TLS 1.1", "TLS 1.2", "SSLv3"}:
        detail += f" The sample covered {', '.join(versions)} only, so the TLS 1.3 leaf signature is unknown."
    elif versions:
        detail += " Sampled versions included " + ", ".join(versions) + "."
    elif records != 0:
        detail += " The TLS versions are unknown."
    return f'<p>{text(detail)}</p>'


def limits_view(data, sensor_limits):
    limits = data.get("data_limits") or []
    if not isinstance(limits, (str, list)):
        raise ValueError("data_limits must be text or a list of text")
    items = [limits] if isinstance(limits, str) else list(limits)
    items.extend(note for note in sensor_limits if note not in items)
    content = '<ul class="limit-list">' + "".join(f"<li>{text(item)}</li>" for item in items) + '</ul>' if items else ""
    if data.get("cnsa") is None and data.get("certificate_sample") is not None:
        content += certificate_coverage(data["certificate_sample"])
    return content


def render(data, inventory, services, quic_csv=None, *, server_devices=None, client_devices=None, ips=None):
    sections, links = [], []
    def section(anchor, heading, content):
        links.append(f'<a href="#{anchor}">{heading}</a>')
        sections.append(f'<section id="{anchor}"><h2>{heading}</h2>{content}</section>')

    endpoint_paths = {"servers": server_devices, "clients": client_devices, "ips": ips}
    general = any(endpoint_paths.values())
    downloads, sensor_limits = [], []
    client_rows = []
    headline, windows, hero = data.get("headline"), "", ""
    version_section, version_steps = "", {}
    if general:
        if not all(endpoint_paths.values()) or len({p.resolve() for p in endpoint_paths.values()}) != 3:
            raise ValueError("supply three distinct files with --server-devices, --client-devices and --ips")
        tables = {}
        for group, path in endpoint_paths.items():
            fields, rows, raw = load_csv(path)
            tables[group] = fields, rows
            downloads.append(download(path, raw, HEADINGS[group] + " CSV"))
        endpoint_sections, bounds, headline, hero, ssh_steps = rollup_views(data, tables)
        client_rows = tables["clients"][1]
        version_section, version_steps = version_views(data, tables)
        labels_by_window = {}
        for kind, label in (("metrics", "Device metrics"), ("records", "IP records"), ("handshakes", "Handshake sample")):
            if kind in bounds or kind != "handshakes":
                labels_by_window.setdefault(bounds.get(kind), []).append(label)
        windows = "".join(f"<div><dt>{' &amp; '.join(labels)}</dt><dd>{text(window_label(span))}</dd></div>"
                          for span, labels in labels_by_window.items())
    else:
        windows = report_windows(data)

    panels, steps = [], []
    overview, inventory_draft, classical_detail = "", "", ""
    sensor_role = data.get("sensor_role")
    if inventory:
        fields, rows, raw = load_csv(inventory)
        role = "client" if "client_ip" in fields else "server"
        inventory_headline, overview, chart, steps, inventory_draft, classical_detail = inventory_view(
            fields, rows, data.get("records_sample"), data.get("inventory_population"), data.get("selection_groups"), prose=general,
            floor_step=role not in version_steps)
        if general and inventory_headline:
            headline += " " + inventory_headline
        elif not general:
            headline = inventory_headline
        if not general:
            panels.append(f'<article class="posture-card"><h3>Key exchange on measured {role}s</h3>{chart}</article>')
        downloads.append(download(inventory, raw, f"TLS inventory CSV ({len(rows):,} rows)"))
        if sensor_role is None:
            sensor_role = role
    if sensor_role not in (None, "server", "client"):
        raise ValueError("sensor_role must be server or client")
    # Version counts in the device inventories supersede the focused inventory's TLS 1.3 step.
    steps[:0] = [migration_step(action, scope, "", compact=True) for action, scope in version_steps.values()]
    sensors = data.get("sensors", [])
    if general:
        traffic, sensor_limits = sensor_traffic(sensors, sensor_role)
        if not sensors and "sensors" in data:
            sensor_limits.append("No per-sensor TLS session totals were available for this window.")
        for anchor, heading, content in endpoint_sections:
            if sensor_role and anchor == sensor_role + "s":
                content += traffic
            section(anchor, heading, content)
        if traffic and not sensor_role:
            sections.append(traffic)
        if version_section:
            section("tls13", "TLS 1.3 prerequisite", version_section)
    else:
        heading = f"{sensor_role.title()}-side TLS sessions" if sensor_role else "TLS sessions"
        if "sensors" in data:
            shares = sum(1 for tls, pqc in map(sensor_counts, sensors) if tls and pqc is not None)
            caption = sensor_caption(shares, data.get("sensor_scope"))
            panels.append(f'<article><h3>{heading} with PQC, by sensor</h3>{sensor_chart(sensors)}{caption}</article>')
        if panels or overview or data.get("context"):
            panel_html = f'<div class="charts">{"".join(panels)}</div>' if panels else ""
            context = f'<p class="context">{text(data["context"])}</p>' if data.get("context") else ""
            section("overview", "Overview", overview + panel_html + context)

    inventory_examples = bool(steps or inventory_draft)
    draft_step = draft_kyber_step(sensors, inventory_draft, client_rows=client_rows, sensor_role=sensor_role, compact=general)
    if draft_step:
        steps.append(draft_step)
    if general:
        steps.extend(ssh_steps)
    else:
        for key in ("legacy_step", "program_step"):
            if data.get(key):
                step = data[key]
                steps.append(migration_step(step["action"], step["scope"], step["success"], step.get("examples")))
    steps_html = '<ol class="migration-steps">' + "".join(steps) + '</ol>' if steps else ""
    if not general and inventory_examples:
        steps_html += '<p class="caption">The full endpoint list is in the TLS inventory CSV.</p>'
    if general:
        if steps_html:
            section("priorities", "Next steps", steps_html)
    elif steps_html:
        section("priorities", "Prioritized migration steps", steps_html + classical_detail)
    elif classical_detail:
        sections.append(classical_detail)

    if data.get("quic") is not None:
        content, quic_raw = quic_view(data["quic"])
        section("quic", "QUIC key agreement", content)
        downloads.append(download(quic_csv or Path("quic_evidence.csv"), quic_raw, "QUIC evidence CSV"))
    elif quic_csv:
        raise ValueError("--quic-csv requires QUIC observations in the summary")
    if inventory and "cnsa" not in data:
        raise ValueError("supply cnsa for a full report, or explicit null for a narrowly scoped report")
    if data.get("cnsa") is not None:
        profile = profile_view(data)
        section("cnsa", "CNSA 2.0 TLS comparison" if general else "CNSA 2.0 comparison", profile)
    if services:
        fields, rows, raw = load_csv(services)
        section("services", "Service observations", service_view(fields, rows))
        downloads.append(download(services, raw, "Service CSV"))
    limits = limits_view(data, sensor_limits)
    if limits or not general:
        section("coverage", "Data limits", limits)
    default_title = "Post-quantum cryptography by internal endpoint" if general else "TLS post-quantum readiness"
    values = dict(title=text(data.get("title", default_title)), scope=text(data["scope"]),
                  headline=text(headline), hero=hero, windows=windows, downloads="".join(downloads),
                  nav="".join(links), sections="".join(sections))
    report = re.sub(r"{{(\w+)}}", lambda m: values[m[1]], TEMPLATE.read_text(encoding="utf-8"))
    if quic_csv:
        quic_csv.write_bytes(quic_raw)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--server-devices", type=Path, help="internal server-device protocol CSV")
    parser.add_argument("--client-devices", type=Path, help="internal client-device protocol CSV")
    parser.add_argument("--ips", type=Path, help="internal protocol/IP CSV with both observed roles")
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--services", type=Path)
    parser.add_argument("--quic-csv", type=Path, help="also write the embedded QUIC evidence CSV to this path")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        inputs = {p.resolve() for p in (args.summary, args.inventory, args.services, args.server_devices, args.client_devices, args.ips) if p}
        outputs = [p.resolve() for p in (args.output, args.quic_csv) if p]
        if inputs.intersection(outputs) or len(outputs) != len(set(outputs)):
            raise ValueError("choose separate report input and output paths")
        data = json.loads(args.summary.read_text(encoding="utf-8"))
        report = render(data, args.inventory, args.services, args.quic_csv, server_devices=args.server_devices,
                        client_devices=args.client_devices, ips=args.ips)
        args.output.write_text(report, encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error) as err:
        parser.exit(1, f"Cannot render report: {err}\n")


if __name__ == "__main__":
    main()
