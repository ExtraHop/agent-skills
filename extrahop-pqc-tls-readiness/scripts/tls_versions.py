"""Render the TLS 1.3 prerequisite section from version counts in the device inventories."""
from html import escape
import json
import re

from endpoint_rollups import percentage

ROLES = {"server": ("servers", "Servers"), "client": ("clients", "Clients")}
VERSIONS = {"tls-v13": "TLS 1.3", "tls-v12": "TLS 1.2", "tls-legacy": "Older than TLS 1.2", "tls-other": "Other versions"}
DEVICES = {"tls13-only": "TLS 1.3 only", "tls13-mixed": "TLS 1.3 and older versions", "tls13-none": "No TLS 1.3 observed"}
LEGACY = ("TLS 1.1", "TLS 1.0", "SSL 3.0")
# A legacy share this small has no visible width, so the caption carries its count.
DRAWN_SHARE = 0.005


def version_name(label):
    match = re.fullmatch(r"(D?TLS|SSL)\s*v?\s*(\d)(?:\.(\d))?", label.strip(), re.IGNORECASE)
    return f"{match[1].upper()} {match[2]}.{match[3] or 0}" if match else label.strip()


def version_family(label):
    name = version_name(re.split(r"[-\s]draft", label.strip(), maxsplit=1, flags=re.IGNORECASE)[0])
    if name == "TLS 1.3":
        return "tls-v13"
    if name == "TLS 1.2":
        return "tls-v12"
    return "tls-legacy" if name in (*LEGACY, "SSL 2.0") else "tls-other"


def version_counts(value, source):
    """Return {label: sessions} or None when the versions were not assessed."""
    if isinstance(value, str):
        if value.strip().lower() in {"", "unknown", "unavailable"}:
            return None
        value = json.loads(value)
    if value is None:
        return None
    if not isinstance(value, dict) or any(type(n) is not int or n < 0 for n in value.values()):
        raise ValueError(f"{source} needs a mapping of TLS version labels to non-negative session counts")
    return {label: n for label, n in value.items() if n}


def by_family(counts):
    totals = dict.fromkeys(VERSIONS, 0)
    for label, n in counts.items():
        totals[version_family(label)] += n
    return totals


def compact(n):
    if n < 10_000:
        return f"{n:,}"
    for size, suffix in ((1e3, "K"), (1e6, "M"), (1e9, "B")):
        if n < size * 999.95 or suffix == "B":
            return f"{n / size:.1f}{suffix}"


def plural(n, noun):
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def pick_chart(rows, labels, hint, selected):
    """Stacked bars whose counts appear when a segment or legend label is selected."""
    keys = [key for key in labels if any(track[key] for row in rows for _, track in row["tracks"])]
    if selected not in keys:
        selected = keys[-1]
    items = []
    for row in rows:
        tracks, readouts = [], []
        for thin, (unit, track) in enumerate(row["tracks"]):
            total = sum(track.values())
            segments = "".join(
                f'<button type="button" class="{key}" data-pick="{key}" style="width:{100 * track[key] / total:.5f}%" '
                f'aria-label="{row["name"]}, {labels[key]}: {plural(track[key], unit)} ({escape(percentage(track[key], total))})"></button>'
                for key in keys if track[key])
            tracks.append(f'<div class="pick-track{" thin" if thin else ""}">{segments}</div>')
        for key in keys:
            parts = [f"{compact(track[key])} {unit}{'' if track[key] == 1 else 's'} ({percentage(track[key], sum(track.values()))})"
                     for unit, track in row["tracks"]]
            readouts.append(f'<span data-pick="{key}"{"" if key == selected else " hidden"}><i class="{key}" aria-hidden="true"></i>'
                            f'<b>{labels[key]}:</b> {escape(", ".join(parts))}</span>')
        items.append(f'<li><div class="bar-label"><b>{row["name"]}</b><span>{escape(row["total"])}</span></div>'
                     f'{"".join(tracks)}<p class="readout" aria-live="polite">{"".join(readouts)}</p></li>')
    legend = "".join(f'<button type="button" class="{key}" data-pick="{key}" aria-pressed="{str(key == selected).lower()}">'
                     f'{labels[key]}</button>' for key in keys)
    hint = f'<p class="caption">{hint}</p>' if hint else ""
    return f'<div class="pick-chart">{hint}<ul class="bars">{"".join(items)}</ul><div class="pick-keys">{legend}</div></div>'


def session_chart(declared):
    """One bar per role, from the sensor that counted the most TLS sessions in that role."""
    if not isinstance(declared, dict) or set(declared) - ROLES.keys():
        raise ValueError("tls_version_sessions accepts server and client")
    rows, legacy = [], {}
    for role, (_, title) in ROLES.items():
        best = None
        for item in declared.get(role, []):
            counts = version_counts(item.get("versions"), "tls_version_sessions")
            if counts and (best is None or sum(counts.values()) > sum(best[1].values())):
                best = item["sensor"], counts
        if not best:
            continue
        sensor, counts = best
        if not isinstance(sensor, str) or not sensor.strip():
            raise ValueError("tls_version_sessions needs a sensor name for each entry")
        rows.append({"name": title, "total": f"{compact(sum(counts.values()))} sessions · {sensor}",
                     "tracks": [("session", by_family(counts))]})
        for label, n in counts.items():
            if version_family(label) == "tls-legacy":
                legacy.setdefault(version_name(label), {})[role] = n
    if not rows:
        return ""
    drawn = any(row["tracks"][0][1]["tls-legacy"] >= DRAWN_SHARE * sum(row["tracks"][0][1].values()) for row in rows)
    if not drawn:
        for row in rows:
            row["tracks"][0][1]["tls-legacy"] = 0
    notes = []
    for name in sorted(legacy, reverse=True):
        sides = " and ".join(f"{n:,} {role}-side" for role, n in legacy[name].items())
        notes.append(f"{name}, {sides} session{'' if sum(legacy[name].values()) == 1 else 's'}")
    if notes:
        notes = [("Below TLS 1.2: " if drawn else "Not drawn: ") + "; ".join(notes) + "."]
    absent = [name for name in LEGACY if name not in legacy]
    if absent:
        notes.append("No " + (" or ".join(absent) if len(absent) < 3 else f"{absent[0]}, {absent[1]} or {absent[2]}") + " observed.")
    notes.append("Each row is the sensor with the most TLS sessions and includes devices outside the device inventory.")
    chart = pick_chart(rows, VERSIONS, "", "tls-v12")
    return f'<article><h3>Sessions by TLS version</h3>{chart}<p class="caption">{escape(" ".join(notes))}</p></article>'


def device_groups(fields, rows):
    """Group one role's TLS device rows by whether TLS 1.3 was observed."""
    groups = {key: [] for key in DEVICES}
    unassessed = 0
    for row in rows:
        if row["protocol"].strip().upper() != "TLS":
            continue
        counts = version_counts(row.get("tls_version_sessions", ""), "tls_version_sessions") if "tls_version_sessions" in fields else None
        if not counts:
            unassessed += 1
            continue
        families = by_family(counts)
        total, modern = sum(families.values()), families["tls-v13"]
        key = "tls13-only" if modern == total else "tls13-mixed" if modern else "tls13-none"
        groups[key].append((total, row))
    return groups, unassessed


def device_chart(observed):
    rows, gaps = [], []
    for role, (groups, unassessed) in observed.items():
        devices = {key: len(members) for key, members in groups.items()}
        total = sum(devices.values())
        if unassessed:
            gaps.append(f"{unassessed:,} of {plural(total + unassessed, role + ' device')}")
        if not total:
            continue
        sessions = {key: sum(n for n, _ in members) for key, members in groups.items()}
        rows.append({"name": ROLES[role][1], "total": f"{plural(total, 'device')} · {compact(sum(sessions.values()))} sessions",
                     "tracks": [("device", devices), ("session", sessions)]})
    if not rows:
        return ""
    hint = "Thick bar: share of devices. Thin bar: share of their sessions."
    note = f'<p class="caption">TLS versions were unavailable for {escape(" and ".join(gaps))}.</p>' if gaps else ""
    return f'<article><h3>Devices by TLS 1.3 use</h3>{pick_chart(rows, DEVICES, hint, "tls13-none")}{note}</article>'


def version_steps(observed):
    """Return {role: (action, scope)} for each role with devices that showed no TLS 1.3."""
    steps = {}
    for role, (groups, _) in observed.items():
        floor = groups["tls13-none"]
        if not floor:
            continue
        volume, row = max(floor, key=lambda item: (item[0], item[1].get("device_name", "")))
        name = row.get("device_name", "").strip() or row.get("ips_at_inventory", "").strip()
        scope = f"Start with {name} ({plural(volume, 'TLS session')})." if name else "The device inventory lists them."
        if role == "server":
            scope += " Verify a TLS 1.3 handshake after any changes to the server or its TLS-terminating proxy."
        # A client can only negotiate TLS 1.3 with servers that offer it.
        order = ", after the servers" if role == "client" and steps else ""
        steps[role] = f"Check TLS 1.3 support on {plural(len(floor), role)}{order}", scope
    return steps


def version_views(data, tables):
    """Return the section HTML and the migration steps by role, or ("", {}) without version evidence."""
    observed = {role: device_groups(*tables[group]) for role, (group, _) in ROLES.items()}
    charts = session_chart(data.get("tls_version_sessions") or {}) + device_chart(observed)
    if not charts:
        return "", {}
    content = ('<p>PQC key exchange in TLS requires TLS 1.3. Select a bar segment or a label for counts.</p>'
               f'<div class="charts">{charts}</div>')
    return content, version_steps(observed)
