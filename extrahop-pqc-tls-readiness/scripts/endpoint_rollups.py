"""Render the three observed endpoint populations from their scoped CSV inventories."""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from html import escape
from ipaddress import ip_address
import json

PROTOCOLS = ("TLS", "SSH", "QUIC")
HEADINGS = {"servers": "Internal server devices", "clients": "Internal client devices", "ips": "Internal IPs"}
ROLES = ("server", "client")
FAMILIES = {"mlkem": "ML-KEM", "draft_kyber": "Draft Kyber", "ntru_prime": "NTRU Prime"}
CLASSES = {"pqc-only": "PQC only", "mixed": "Mixed", "classical-only": "Classical only", "unknown": "Unknown"}
IP_ROLES = {"server-role": "Server only", "both-roles": "Both roles", "client-role": "Client only"}


def period(start, end):
    bounds = []
    for value in (start, end):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            raise ValueError("endpoint window timestamps require an explicit UTC offset")
        bounds.append(stamp.astimezone(timezone.utc))
    if bounds[0] >= bounds[1]:
        raise ValueError("endpoint window start must precede its exclusive end")
    return tuple(bounds)


def window_duration(bounds):
    if bounds:
        start, end = bounds
        for unit, length in (("day", timedelta(days=1)), ("hour", timedelta(hours=1)), ("minute", timedelta(minutes=1))):
            n, remainder = divmod(end - start, length)
            if not remainder:
                return f"{n} {unit}{'s' if n != 1 else ''}"
    return ""


def window_label(bounds):
    if not bounds:
        return "Window unavailable"
    start, end = bounds

    def date(stamp):
        return f"{stamp:%b} {stamp.day}, {stamp.year}"

    def clock(stamp):
        precision = "auto" if stamp.second or stamp.microsecond else "minutes"
        return stamp.time().isoformat(timespec=precision)

    last_day = (end - timedelta(microseconds=1)).date()
    if start.time() == end.time() == time.min:
        span = date(last_day)
        if start.date() != last_day:
            first = date(start) if start.year != last_day.year else f"{start:%b} {start.day}"
            span = f"{first}–{span}"
    elif start.date() == last_day:
        until = "midnight" if end.time() == time.min else clock(end)
        span = f"{date(start)}, {clock(start)}–{until}"
    else:
        span = f"{date(start)}, {clock(start)} to {date(end)}, {clock(end)}"

    duration = window_duration(bounds)
    return f"{span} UTC ({duration})" if duration else f"{span} UTC"


def flag_value(value):
    value = value.strip().lower()
    if value not in {"yes", "none observed", "unknown", ""}:
        raise ValueError(f"invalid endpoint evidence value {value!r}")
    return value


class Population:
    def __init__(self):
        self.rows = {}
        self.signals = defaultdict(set)

    @property
    def ids(self):
        return self.rows.keys()

    def observe(self, identity, row):
        self.rows[identity] = row
        for signal in ("pqc", "classical", *FAMILIES):
            value = flag_value(row.get(signal + "_evidence", ""))
            if value in {"yes", "none observed"}:
                self.signals[signal + "_measured"].add(identity)
            if value == "yes":
                self.signals[signal].add(identity)
                if signal in FAMILIES and flag_value(row["pqc_evidence"]) != "yes":
                    raise ValueError("a positive key exchange family needs positive PQC evidence")
        counters = {}
        for key in ("quic_connected_observations", "quic_hello_messages"):
            cell = row.get(key, "").strip()
            if cell:
                if not cell.isdecimal():
                    raise ValueError(f"expected a non-negative integer in {key}")
                counters[key] = int(cell)
        connected = counters.get("quic_connected_observations")
        if connected:
            self.signals["connected"].add(identity)
        elif connected == 0 and counters.get("quic_hello_messages", 0) > 0:
            self.signals["hello_only"].add(identity)


def collect(group, fields, rows, windows):
    addresses = group == "ips"
    category = "records" if addresses else "metrics"
    id_field = "internal_ip" if addresses else "discovery_id"
    start, end = category + "_start_utc", category + "_end_exclusive_utc"
    required = {"protocol", id_field, start, end}
    if addresses:
        required.update(role + "_" + k for role in ROLES for k in ("seen", "pqc_evidence"))
    else:
        required.add("pqc_evidence")
    if not required.issubset(fields):
        raise ValueError(f"{group} CSV needs columns {', '.join(sorted(required - set(fields)))}")
    roles = ROLES if addresses else (group.removesuffix("s"),)
    result = {(p, role): Population() for p in PROTOCOLS for role in roles}
    seen_keys = set()
    for row in rows:
        protocol = row["protocol"].strip().upper()
        if protocol not in PROTOCOLS:
            raise ValueError(f"unexpected endpoint protocol {protocol!r}")
        key = row[id_field].strip()
        if addresses:
            key = str(ip_address(key))
        if not key or key.lower() in {"unknown", "unavailable"} or (protocol, key) in seen_keys:
            raise ValueError(f"missing or duplicate {group} identity for {protocol}")
        seen_keys.add((protocol, key))
        span = period(row[start], row[end])
        if windows.setdefault(category, span) != span:
            raise ValueError(f"endpoint {category} windows differ")
        if not addresses:
            role = group.removesuffix("s")
            if row.get("role", role) != role:
                raise ValueError(f"incorrect role in the {group} CSV")
            result[protocol, role].observe(key, row)
            continue
        roles_seen = []
        for role in ROLES:
            role_fields = {k.removeprefix(role + "_"): v for k, v in row.items() if k.startswith(role + "_")}
            seen = role_fields.pop("seen").strip().lower()
            if seen not in {"yes", "no"}:
                raise ValueError("the IP role seen fields require yes or no")
            if seen == "yes":
                roles_seen.append(role)
                result[protocol, role].observe(key, role_fields)
            elif any(v.strip() for v in role_fields.values()):
                raise ValueError(f"an unseen {role} role carries IP evidence")
        if not roles_seen:
            raise ValueError("an internal IP needs an observed server or client role")
    return result


def coverage_states(declared, observed):
    if not isinstance(declared, dict) or set(declared) - HEADINGS.keys():
        raise ValueError("endpoint_coverage accepts servers, clients and ips")
    states = {}
    for group, protocols in observed.items():
        requested = declared.get(group, {})
        if not isinstance(requested, dict) or set(requested) - set(PROTOCOLS):
            raise ValueError(f"endpoint_coverage.{group} accepts TLS, SSH and QUIC")
        states[group] = {}
        for protocol in PROTOCOLS:
            any_rows = any(pop.rows for (p, _), pop in protocols.items() if p == protocol)
            state = requested.get(protocol, "partial" if any_rows else "unavailable")
            if state not in {"complete", "partial", "unavailable"} or (state == "unavailable" and any_rows):
                raise ValueError(f"inconsistent endpoint coverage for {group} {protocol}")
            states[group][protocol] = state
    return states


def amount(identities, available=True):
    return f"{len(identities):,}" if available else "Unknown"


def numeric(value):
    value = str(value).strip()
    return int(value) if value.isdecimal() else None


def classify(populations):
    ids, pq, classical = set(), set(), set()
    for pop in populations:
        ids.update(pop.ids)
        pq.update(pop.signals["pqc"])
        classical.update(pop.signals["classical"])
    return {"pqc-only": pq - classical, "mixed": pq & classical,
            "classical-only": classical - pq, "unknown": ids - (pq | classical)}


def empty_message(state):
    if state == "unavailable":
        return "Collection unavailable"
    return "Partial collection returned no endpoints" if state == "partial" else "0 observed"


def percentage(numerator, denominator):
    # Keep a real but tiny share distinguishable from zero.
    pct = Decimal(numerator) * 100 / denominator
    if 0 < pct < Decimal("0.1"):
        return "<0.1%"
    if Decimal("99.9") < pct < 100:
        return ">99.9%"
    return f"{pct:.1f}%"


def record_counts(row):
    named, total = (numeric(row.get(key)) for key in ("records_with_group", "records"))
    if named is not None and total is not None:
        if named > total:
            raise ValueError("records with a group exceed the role's open records")
        return named, total
    return None


def record_coverage(pop):
    pairs = [counts for row in pop.rows.values() if (counts := record_counts(row)) is not None]
    if not pairs:
        return "Unknown" if pop.rows else "No records"
    named = sum(n for n, _ in pairs)
    total = sum(n for _, n in pairs)
    label = f"{named:,} of {total:,}"
    if total:
        label += f" ({percentage(named, total)})"
    if len(pairs) < len(pop.rows):
        label += f" · counts for {len(pairs):,} of {len(pop.rows):,} IPs"
    return label


def named_groups(row):
    raw = row.get("groups_and_record_counts", "").strip()
    if raw.lower() in {"", "unknown", "unavailable", "none observed", "none_observed"}:
        return {}
    groups = json.loads(raw)
    if not isinstance(groups, dict) or any(numeric(n) is None for n in groups.values()):
        raise ValueError("expected a mapping of group names to non-negative record counts")
    return {name: int(count) for name, count in groups.items() if int(count) > 0}


def thin_quic_note(populations):
    """Flag PQC-only QUIC IPs whose records mostly omit the key exchange group."""
    notes = []
    for role in ROLES:
        pop = populations["QUIC", role]
        pq_only = pop.signals["pqc"] - pop.signals["classical"]
        thin = sum(1 for addr in pq_only if (pair := record_counts(pop.rows[addr])) and 2 * pair[0] < pair[1])
        if thin and len(pq_only) == 1:
            notes.append(f"The one PQC-only QUIC {role} IP named a key exchange group on fewer than half of its records.")
        elif thin:
            notes.append(f"{thin:,} of the {len(pq_only):,} PQC-only QUIC {role} IPs "
                         "named a key exchange group on fewer than half of their records.")
    return " ".join(notes)


def weak_ssh_steps(populations):
    findings = {}
    for role in ROLES:
        for addr, row in populations["SSH", role].rows.items():
            for group, count in named_groups(row).items():
                base = group.casefold().split("@", 1)[0]
                if base.startswith("diffie-hellman-") and (base.endswith("-sha1") or "-group1-" in base):
                    findings.setdefault((group, role), {})[addr] = count
    steps = []
    for group in sorted({group for group, _ in findings}):
        servers = findings.get((group, "server"), {})
        clients = findings.get((group, "client"), {})
        n = sum((servers or clients).values())
        observation = f"IP records showed {n:,} open{'s' if n != 1 else ''} using {group}"
        if servers:
            observation += f" on {len(servers):,} server IP{'s' if len(servers) != 1 else ''}"
        observation += "."
        if clients:
            addr = min(clients, key=lambda a: (-clients[a], a))
            observation += f" Internal client {addr} made {clients[addr]:,} of the client-side opens."
        steps.append(f'<li><strong>Retire the weak SSH exchange where peers support a replacement.</strong> '
                     f'{escape(observation)} Verify the negotiated group after upgrading the peers.</li>')
    return steps


def endpoint_charts(group, ring, entries, states):
    title = HEADINGS[group]
    ips = group == "ips"
    categories = IP_ROLES if ips else CLASSES
    total = sum(map(len, ring.values()))
    heading = "Roles of distinct IPs" if ips else "Across protocols"
    if total:
        stops, legend = [], []
        edge = 0
        for key, label in categories.items():
            n = len(ring[key])
            if n:
                stops.append(f"var(--{key}) {100*edge/total:.6f}% {100*(edge+n)/total:.6f}%")
                edge += n
            legend.append(f'<li><i class="{key}" aria-hidden="true"></i><span>{label}</span><b>{n:,}</b></li>')
        donut = (f'<div class="endpoint-donut-body"><div class="endpoint-donut" role="img" aria-label="{title}, '
                 f'{total:,} observed" aria-describedby="{group}-legend" style="--segments:{", ".join(stops)}">'
                 f'<div class="endpoint-donut-center"><strong>{total:,}</strong><small>{"IPs" if ips else "devices"}</small></div></div>'
                 f'<ul class="endpoint-legend" id="{group}-legend">{"".join(legend)}</ul></div>')
    else:
        distinct = set(states.values())
        msg = empty_message(distinct.pop()) if len(distinct) == 1 else "No endpoints returned across the available sources"
        donut = f'<p class="empty">{msg}.</p>'
    bars = []
    for (protocol, role), classes in entries.items():
        denom = sum(map(len, classes.values()))
        label = f"{protocol} {role}" if ips else protocol
        size = f"{denom:,} observed" if denom else empty_message(states[protocol])
        track = ""
        if denom:
            target = f"{group}-{protocol}-{role}"
            counts = ", ".join(f"{len(classes[k]):,} {name} ({percentage(len(classes[k]), denom)})" for k, name in CLASSES.items())
            segments = "".join(f'<span class="endpoint-segment {key}" data-row="{target}-{key}" '
                               f'title="{CLASSES[key]}: {escape(percentage(len(ids), denom))}" '
                               f'style="width:{100*len(ids)/denom:.6f}%"></span>'
                               for key, ids in classes.items() if ids)
            track = (f'<button type="button" class="chart-open" data-breakdown="{target}" aria-haspopup="dialog" '
                     f'aria-label="View breakdown for {protocol} {role}s, {denom:,} observed. {escape(counts)}.">'
                     f'<span class="endpoint-bar">{segments}</span></button>')
        bars.append(f'<li><div class="endpoint-bar-label"><b>{label}</b><small>{size}</small></div>{track}</li>')
    legend = ('<p class="bar-key">' + "".join(f'<span><i class="{k}"></i>{v}</span>' for k, v in CLASSES.items()) +
              '</p>') if ips else ""
    return (f'<div class="endpoint-charts"><article class="endpoint-donut-chart" aria-labelledby="{group}-distribution">'
            f'<h3 id="{group}-distribution">{heading}</h3>{donut}</article><article class="endpoint-bars-chart" '
            f'aria-labelledby="{group}-by-protocol"><h3 id="{group}-by-protocol">By protocol{" and role" if ips else ""}</h3>'
            f'{legend}<ul class="endpoint-bars">{"".join(bars)}</ul></article></div>')


def low_volume_note(pop, members, limit=10):
    """Say how many PQC-only devices rest on only a few sessions."""
    counts = [n for key in members if (n := numeric(pop.rows[key].get("observed_sessions_lower_bound"))) is not None]
    low = sum(n < limit for n in counts)
    if not low:
        return ""
    cohort = f"the {len(counts):,} PQC-only devices" + (" with session counts" if len(counts) < len(members) else "")
    return f"{low:,} of {cohort} had fewer than {limit} sessions."


def breakdown(target, label, classes, detail):
    total = sum(map(len, classes.values()))
    rows = []
    for key, name in CLASSES.items():
        n = len(classes[key])
        rows.append(f'<tr id="{target}-{key}" class="{key}"><th scope="row">{name}</th>'
                    f'<td>{n:,}</td><td>{escape(percentage(n, total))}</td></tr>')
    detail = f'<p>{escape(detail)}</p>' if detail else ""
    return (f'<dialog id="{target}" aria-labelledby="{target}-title"><form method="dialog"><h2 id="{target}-title">{label}</h2>'
            '<button autofocus>Close</button></form><table><thead><tr><th scope="col">Key exchange</th><th scope="col">Count</th>'
            f'<th scope="col">Share of {total:,} observed</th></tr></thead><tbody>{"".join(rows)}</tbody></table>{detail}</dialog>')


def protocol_row(group, protocol, role, pop, classes, state, overlap):
    ips = group == "ips"
    label = f"{protocol} {role}" if ips else protocol
    total, unknown = len(pop.rows), len(classes["unknown"])
    head = f'<th scope="row">{label}</th>'
    if not total and state != "complete":
        return f'<tr>{head}<td colspan="6">{empty_message(state)}</td></tr>', ""
    target = f"{group}-{protocol}-{role}"
    title = f"{protocol} {role} IPs" if ips else f"{protocol} {role}s"

    def opener(value, kind, description, category=None):
        row = f' data-row="{target}-{category}"' if category else ""
        return (f'<button class="{kind}"{row} type="button" data-breakdown="{target}" aria-haspopup="dialog" '
                f'title="{escape(description)}" aria-label="{escape(description)}. View breakdown for {title}">{value}</button>') if total else value

    cells = [opener(f"{total:,}", "total-open", f"{total:,} observed")]
    if group == "servers" and total:
        cells[0] += f'<br><small>{overlap}</small>'
    for key, ids in classes.items():
        n = len(ids)
        value = f"{n:,}"
        if total > unknown and key != "unknown":
            value += (f'<span class="endpoint-cell-bar {key}" aria-hidden="true">'
                      f'<i style="width:{100*n/total:.6f}%"></i></span>')
        share = f" ({percentage(n, total)})" if total else ""
        cells.append(opener(value, "count-open", f"{CLASSES[key]}, {n:,}{share}", key))
    details = [f"{name} on {len(pop.signals[k]):,}." for k, name in FAMILIES.items() if pop.signals[k]]
    if ips:
        visible = record_coverage(pop)
        detail = f"Records that name the key exchange group · {visible}."
    elif protocol == "QUIC":
        visible = " ".join(details) or ("QUIC device metrics do not identify the key exchange." if total else "—")
        detail = ""
        for key, expr in (("connected", "both the client and server Hello"), ("hello_only", "Hello messages without a matched pair")):
            n = len(pop.signals[key])
            if n:
                detail += f"Sensors saw {expr} on {n:,} device{'s' if n != 1 else ''}. "
    else:
        visible = " ".join(filter(None, [*details, low_volume_note(pop, classes["pqc-only"])])) or "—"
        detail = ""
    cells.append(escape(visible))
    return (f'<tr>{head}' + "".join(f"<td>{v}</td>" for v in cells) + "</tr>",
            breakdown(target, title, classes, detail.strip()) if total else "")


def rollup_views(data, inputs):
    declared_windows = data.get("endpoint_windows", {})
    if not isinstance(declared_windows, dict) or set(declared_windows) - {"metrics", "records", "handshakes"}:
        raise ValueError("endpoint_windows accepts metrics, records and handshakes")
    windows = {}
    for kind, values in declared_windows.items():
        if not isinstance(values, list) or len(values) != 2:
            raise ValueError(f"endpoint_windows.{kind} needs a start and exclusive end")
        windows[kind] = period(*values)
    observed = {group: collect(group, *inputs[group], windows) for group in HEADINGS}
    if "metrics" in windows:
        start, end = windows["metrics"]
        for kind in ("records", "handshakes"):
            if kind in windows and not (start <= windows[kind][0] < windows[kind][1] <= end):
                raise ValueError(f"endpoint {kind} window must fall within the metrics window")
    declared = data.get("endpoint_coverage", {})
    coverage = coverage_states(declared, observed)
    ids = {group: set().union(*(p.ids for p in ps.values())) for group, ps in observed.items()}
    positive = {group: set().union(*(p.signals["pqc"] for p in ps.values())) for group, ps in observed.items()}
    measured = {group: any(p.signals["pqc_measured"] for p in ps.values()) for group, ps in observed.items()}
    complete = {group: all(s == "complete" for s in states.values()) for group, states in coverage.items()}
    available = {group: bool(ids[group]) or complete[group] for group in HEADINGS}
    overlap = ids["servers"] & ids["clients"]
    sections = []
    for group, title in HEADINGS.items():
        ips = group == "ips"
        population = observed[group]
        entries = {key: classify((pop,)) for key, pop in population.items()}
        ring = classify(population.values()) if not ips else {}
        roles = ""
        if ips:
            server, client = (set().union(*(pop.ids for (p, r), pop in population.items() if r == role)) for role in ROLES)
            ring = {"server-role": server-client, "both-roles": server & client, "client-role": client-server}
            roles = (f"{len(server):,} server IPs, {len(client):,} client IPs, {len(server & client):,} in both roles."
                     if server or client else "")
        elif group == "servers" and available["servers"] and available["clients"]:
            roles = f'{len(overlap):,} devices appeared in both roles'
            both_pqc = positive["servers"] & positive["clients"]
            roles += (f", including {len(both_pqc):,} with PQC in both." if both_pqc else ".")
        if group == "servers":
            # Define the term in the first section that uses it.
            roles = " ".join(filter(None, (roles, "“PQC only” means PQC was seen and no classical exchange was.")))
        cols = ("Protocol / role" if ips else "Protocol", "Observed IPs" if ips else "Observed devices",
                *CLASSES.values(), "Records that name the key exchange group" if ips else "Protocol details")
        head = "".join(f'<th scope="col">{label}</th>' for label in cols)
        charts = endpoint_charts(group, ring, entries, coverage[group])
        rows, dialogs = [], []
        for (protocol, role), pop in population.items():
            shared = ""
            if group == "servers":
                clients = observed["clients"][protocol, "client"]
                shared = (f"{len(pop.ids & clients.ids):,} also clients" if clients.rows or coverage["clients"][protocol] == "complete"
                          else "Role overlap unknown")
            row, dialog = protocol_row(group, protocol, role, pop, entries[protocol, role], coverage[group][protocol], shared)
            rows.append(row)
            dialogs.append(dialog)
        notes = ["An IP can appear in both roles. Sensors can record the same connection."] if ips else []
        if ips and (thin := thin_quic_note(population)):
            notes.append(thin)
        if ips and any(pop.rows for (p, _), pop in population.items() if p == "QUIC"):
            notes.append("A QUIC record can name a retry group. Check the final ServerHello to confirm the selection.")
        category = "records" if ips else "metrics"
        span = window_label(windows.get(category))
        caption = f'<p class="caption">{escape(roles)}</p>' if roles else ""
        coverage_note = f'<p class="caption">{" ".join(notes)}</p>' if notes else ""
        content = (f'{caption}{charts}<p class="endpoint-window">{category.title()} · {escape(span)}</p>'
                   f'<div class="scroll" tabindex="0" role="region" aria-label="{title} by protocol"><table class="endpoint-table"><thead><tr>{head}</tr></thead>'
                   f'<tbody>{"".join(rows)}</tbody></table></div>{coverage_note}{"".join(dialogs)}')
        sections.append((group, title, content))
    devices = ids["servers"] | ids["clients"]
    complete_devices = complete["servers"] and complete["clients"]
    assessed = measured["servers"] or measured["clients"] or (not devices and complete_devices)
    device_pq = amount(positive["servers"] | positive["clients"], assessed)
    if devices or complete_devices:
        device_pq += f" <small>of {len(devices):,}</small>"
    ip_window = window_duration(windows.get("records")) or "the records window"
    hero_values = [(device_pq, "Internal devices that showed PQC"),
                   (amount(ids["servers"], available["servers"]), "Internal devices seen as servers"),
                   (amount(ids["clients"], available["clients"]), "Internal devices seen as clients"),
                   (amount(ids["ips"], available["ips"]), f"Internal IPs seen in {ip_window}")]
    hero = '<div class="endpoint-heroes">' + "".join(
        f'<div class="endpoint-hero"><strong>{value}</strong><span>{label}</span></div>'
        for value, label in hero_values) + "</div>"
    if devices and assessed:
        headline = f"{len(positive['servers'] | positive['clients']):,} of {len(devices):,} observed internal devices showed PQC."
    elif devices:
        headline = f"Key exchange remains unknown for all {len(devices):,} observed internal devices."
    elif ids["ips"]:
        headline = f"The records identified {len(ids['ips']):,} internal IPs."
    else:
        headline = "No internal endpoints were identified in the available data."
    return sections, windows, headline, hero, weak_ssh_steps(observed["ips"])
