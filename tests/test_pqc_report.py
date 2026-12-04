import csv
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPTS = Path(__file__).resolve().parents[1] / "extrahop-pqc-tls-readiness" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from endpoint_rollups import (
    Population, classify, collect, endpoint_charts, low_volume_note, period, protocol_row, record_coverage, rollup_views, thin_quic_note,
    weak_ssh_steps, window_label,
)
from render_report import draft_kyber_step, offer_step, profile_view, render, sensor_traffic
from tls_versions import device_groups, session_chart, version_family, version_steps, version_views


def endpoint_inputs():
    device = {"protocol": "SSH", "discovery_id": "a", "pqc_evidence": "yes",
              "metrics_start_utc": "2025-01-01T00:00Z", "metrics_end_exclusive_utc": "2025-01-02T00:00Z"}
    ip_fields = ["protocol", "internal_ip", "server_seen", "client_seen", "server_pqc_evidence", "client_pqc_evidence",
                 "records_start_utc", "records_end_exclusive_utc"]
    return {"servers": (list(device), [device]), "clients": (list(device), [dict(device, discovery_id="b")]), "ips": (ip_fields, [])}


class EndpointReportTests(unittest.TestCase):
    def test_window_labels_preserve_the_actual_utc_interval(self):
        windows = [
            ("2026-11-04T00:00Z", "2026-12-04T00:00Z", "Nov 4–Dec 3, 2026 UTC (30 days)"),
            ("2026-12-03T10:00-08:00", "2026-12-04T00:00Z", "Dec 3, 2026, 18:00–midnight UTC (6 hours)"),
            ("2026-12-31T00:00Z", "2027-01-01T00:00Z", "Dec 31, 2026 UTC (1 day)"),
            ("2026-12-31T00:00Z", "2027-01-02T00:00Z", "Dec 31, 2026–Jan 1, 2027 UTC (2 days)"),
            ("2026-12-03T23:45Z", "2026-12-04T00:15:02Z", "Dec 3, 2026, 23:45 to Dec 4, 2026, 00:15:02 UTC"),
        ]
        for start, end, label in windows:
            with self.subTest(start=start, end=end):
                self.assertEqual(window_label(period(start, end)), label)
        self.assertEqual(window_label(None), "Window unavailable")

    def test_ip_tile_names_the_records_window(self):
        inputs = endpoint_inputs()
        for end, duration in (("06:00", "6 hours"), ("00:45", "45 minutes")):
            data = {"endpoint_windows": {"records": ["2025-01-01T00:00Z", f"2025-01-01T{end}Z"]}}
            hero = rollup_views(data, inputs)[3]
            self.assertIn(f"<span>Internal IPs seen in {duration}</span>", hero)
        self.assertIn("<span>Internal IPs seen in the records window</span>", rollup_views({}, inputs)[3])

    def test_ip_and_handshake_windows_can_cover_different_parts_of_the_metrics_window(self):
        inputs = endpoint_inputs()
        full_day = ["2025-01-01T00:00Z", "2025-01-02T00:00Z"]
        first_hour = [full_day[0], "2025-01-01T01:00Z"]
        last_six = ["2025-01-01T18:00Z", full_day[1]]
        with TemporaryDirectory() as tmp:
            paths = {}
            for name, (fields, rows) in inputs.items():
                paths[name] = Path(tmp) / (name + ".csv")
                with paths[name].open("w", newline="") as output:
                    writer = csv.DictWriter(output, fields)
                    writer.writeheader()
                    writer.writerows(rows)
            for ip_window, tile, shared in ((full_day, "1 day", True), (last_six, "6 hours", False)):
                windows = {"metrics": full_day, "records": ip_window, "handshakes": first_hour}
                html = render({"scope": "Test", "endpoint_windows": windows}, None, None,
                              server_devices=paths["servers"], client_devices=paths["clients"], ips=paths["ips"])
                self.assertIn(f"<span>Internal IPs seen in {tile}</span>", html)
                self.assertEqual("<dt>Device metrics &amp; IP records</dt>" in html, shared)
                self.assertIn("<dt>Handshake sample</dt><dd>Jan 1, 2025, 00:00–01:00 UTC (1 hour)", html)
        for kind in ("records", "handshakes"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, kind + " window"):
                rollup_views({"endpoint_windows": {kind: [full_day[0], "2025-01-03T00:00Z"]}}, inputs)

    def test_one_address_can_have_opposite_results_in_its_two_roles(self):
        row = {
            "protocol": "TLS", "internal_ip": "2001:db8::1",
            "server_seen": "yes", "server_pqc_evidence": "unknown", "server_classical_evidence": "unknown",
            "client_seen": "yes", "client_pqc_evidence": "none observed", "client_classical_evidence": "yes",
            "records_start_utc": "2025-01-01T00:00Z", "records_end_exclusive_utc": "2025-01-02T00:00Z",
        }
        pops = collect("ips", row.keys(), [row], {})
        server, client = pops["TLS", "server"], pops["TLS", "client"]
        self.assertEqual(classify([server])["unknown"], {"2001:db8::1"})
        self.assertEqual(classify([client])["classical-only"], {"2001:db8::1"})
        self.assertEqual(len(server.ids | client.ids), 1)

    def test_flag_only_indications_and_missing_counts(self):
        pop = Population()
        pop.observe("192.0.2.1", {"pqc_evidence": "yes", "records": "10000", "records_with_group": "0"})
        pop.observe("192.0.2.2", {"pqc_evidence": "unknown", "records": "unavailable"})
        self.assertEqual(record_coverage(pop), "0 of 10,000 (0.0%) · counts for 1 of 2 IPs")
        self.assertEqual(classify([pop])["pqc-only"], {"192.0.2.1"})

    def test_sparse_sample_and_almost_full_sample_keep_their_exact_counts(self):
        pops = {("QUIC", role): Population() for role in ("server", "client")}
        for role, addr, n in (("server", "192.0.2.1", 9999), ("client", "192.0.2.2", 1)):
            pops["QUIC", role].observe(addr, {"pqc_evidence": "yes", "records": "10000", "records_with_group": str(n),
                                              "groups_and_record_counts": '{"example":' + str(n) + '}'})
        self.assertIn(">99.9%", record_coverage(pops["QUIC", "server"]))
        self.assertIn("<0.1%", record_coverage(pops["QUIC", "client"]))
        self.assertEqual(thin_quic_note(pops), "The one PQC-only QUIC client IP named a key exchange group on fewer than half of its records.")

    def test_low_volume_note_counts_pqc_only_devices_with_few_sessions(self):
        pop = Population()
        for i, n in enumerate((2, 9, 10, 500, None)):
            pop.observe(str(i), {"pqc_evidence": "yes", "observed_sessions_lower_bound": str(n or "")})
        members = classify([pop])["pqc-only"]
        self.assertEqual(low_volume_note(pop, members), "2 of the 4 PQC-only devices with session counts had fewer than 10 sessions.")
        row, _ = protocol_row("servers", "TLS", "server", pop, classify([pop]), "complete", "")
        self.assertIn("had fewer than 10 sessions.", row)
        self.assertEqual(low_volume_note(pop, {"3"}), "")

    def test_weak_ssh_uses_one_role_total_and_names_the_busiest_client(self):
        pops = {("SSH", role): Population() for role in ("server", "client")}
        group = "diffie-hellman-group14-sha1"
        for role, addr, n in (("server", "192.0.2.1", 1), ("server", "192.0.2.2", 8),
                             ("client", "192.0.2.3", 6), ("client", "192.0.2.4", 4)):
            pops["SSH", role].observe(addr, {"groups_and_record_counts": json.dumps({group: n})})
        step, = weak_ssh_steps(pops)
        self.assertIn(f"9 opens using {group} on 2 server IPs. Internal client 192.0.2.3 made 6 of the client-side opens.", step)
        self.assertNotIn("10 ", step)
        pops["SSH", "server"] = Population()
        step, = weak_ssh_steps(pops)
        self.assertIn(f"10 opens using {group}. Internal client 192.0.2.3", step)
        self.assertNotIn("server IP", step)

    def test_device_result_leads_with_and_without_a_tls_floor_finding(self):
        with TemporaryDirectory() as tmp:
            def write(name, fields, rows):
                path = Path(tmp) / (name + ".csv")
                with path.open("w", newline="") as fp:
                    writer = csv.DictWriter(fp, fields)
                    writer.writeheader()
                    writer.writerows(rows)
                return path

            endpoints = {key: write(key, *source) for key, source in endpoint_inputs().items()}
            args = {"server_devices": endpoints["servers"], "client_devices": endpoints["clients"], "ips": endpoints["ips"]}
            device = {"device_name": "test", "ip_address": "192.0.2.1", "inventory_basis": "measured", "pqc_status": "none_observed",
                      "total_tls_sessions_30d": "3", "has_tls13_observed": "false"}
            listener = dict(device, device_name="listener", ip_address="192.0.2.2", inventory_basis="records_only",
                            pqc_status="advertised_classical_negotiated", total_tls_sessions_30d="unavailable", has_tls13_observed="true")
            summary = {"scope": "Test", "cnsa": None, "metrics_window": "January 1 UTC"}
            for version in ("false", "true"):
                device["has_tls13_observed"] = version
                inv = write("tls", device, [device, listener])
                html = render(summary, inv, None, **args)
                headline = html.split('<p class="lede">')[1].split("</p>")[0]
                self.assertTrue(headline.startswith("2 of 2 observed internal devices showed PQC."))
                self.assertEqual("no TLS 1.3 traffic on 1 of 1 measured TLS server" in headline, version == "false")
                self.assertNotIn("requires TLS 1.3", headline)
                self.assertNotIn("test", headline)
                steps = html.split('<ol class="migration-steps">')[1].split("</ol>")[0]
                self.assertEqual("test (3 TLS sessions)" in steps, version == "false")
                self.assertEqual("requires TLS 1.3" in steps, version == "false")
                self.assertIn("Check why TLS connections selected", steps)
                first_action = "Check TLS 1.3 support" if version == "false" else "Check why TLS connections selected"
                self.assertTrue(steps.startswith("<li><strong>" + first_action))
            self.assertIn('<p class="lede">No ML-KEM negotiation was observed', render(summary, inv, None))
            summary.update(cnsa={}, method_notes=["Collection scratchpad."], data_limits=["Six-hour record sample."])
            full = render(summary, inv, None, **args)
            self.assertEqual(full.split("</header>")[0].count(" download="), 4)
            self.assertIn('<section id="cnsa"><h2>CNSA 2.0 TLS comparison</h2><dl class="components">', full)
            for omitted in ("Method notes", "More migration findings", "Supporting evidence", "Collection scratchpad."):
                self.assertNotIn(omitted, full)
            self.assertIn("Six-hour record sample.", full)

    def test_offer_step_counts_only_assessed_outcomes_in_each_population(self):
        def row(name, outcome, n="unknown", peers="unknown", status="none_observed"):
            return dict(device_name=name, ip_address="", pqc_status=status, has_classical_after_pqc_advert=outcome,
                        advertised_classical_handshakes=n, advertised_classical_peers=peers)
        measured = [row("a", "true", "4", "1", "observed_mlkem"), row("b", "true", "6", "1"),
                    row("c", "false"), row("d", "unknown")]
        records = [row("record-only", "true", "12", "1"), row("negative", "false"), row("unassessed", "unknown")]
        groups = {"offered": "X25519MLKEM768", "selected": "X25519"}
        args = ("server", "device_name", "ip_address", groups)
        step = offer_step(measured, records, *args, compact=True)
        self.assertIn("In the handshake sample, clients advertised X25519MLKEM768 and servers selected X25519 on 2 of the 3 servers "
                      "it could assess and 1 of 2 listeners seen only in TLS records.", step)
        self.assertIn("Start with b (6 handshakes), a (4 handshakes). Each named server’s matching handshakes came from one client IP.", step)
        self.assertNotIn("record-only (12", step)
        records[0]["advertised_classical_peers"] = ">=1"
        record_step = offer_step([], records, *args, compact=True)
        self.assertIn("servers selected X25519 on 1 of 2 listeners seen only in TLS records.", record_step)
        self.assertIn("record-only (12 handshakes)", record_step)
        self.assertNotIn("one client IP", record_step)
        self.assertFalse(offer_step(measured[2:], [], *args, compact=True))

    def test_sensor_shares_distinguish_a_measured_zero_and_missing_totals(self):
        rows = [{"name": name, "tls": tls, "pqc": pqc} for name, tls, pqc in
                [("west", 10, 2), ("east", 5, 0), ("empty", 0, 0), ("absent", None, None), ("unknown-pqc", 8, None)]]
        traffic, limits = sensor_traffic(rows, "server")
        self.assertIn("2 of 10 (20.0%)", traffic)
        self.assertIn("0 of 5 (0%)", traffic)
        self.assertNotIn("empty", traffic)
        self.assertNotIn("absent", traffic)
        self.assertNotIn("unknown-pqc", traffic)
        self.assertEqual(len(limits), 3)
        self.assertIn("absent returned no TLS session total for this window.", limits)
        with self.assertRaises(ValueError):
            sensor_traffic([{"name": "bad", "tls": 3, "pqc": 4}], "server")

    def test_sensor_overlap_note_depends_on_displayed_shares(self):
        note = "If two sensors see the same traffic, both can count the same TLS session."
        sensors = [{"name": "west", "tls": 8, "pqc": 2}, {"name": "east", "tls": 4, "pqc": 0},
                   {"name": "empty", "tls": 0, "pqc": 0}, {"name": "unknown", "tls": 7, "pqc": None}]
        scope = "Counts cover server-side sessions."
        summary = {"scope": "Test", "metrics_window": "January 1 UTC", "headline": "Test", "sensor_scope": scope}
        for start in (0, 1, 2):
            with self.subTest(displayed=2 - start):
                rows = sensors[start:]
                traffic, _ = sensor_traffic(rows, "server")
                focused = render(dict(summary, sensors=rows), None, None)
                self.assertEqual(traffic.count(note), int(start == 0))
                self.assertEqual(focused.count(note), int(start == 0))
                self.assertIn(scope, focused)

    def test_unknown_endpoints_count_toward_every_share(self):
        pop = Population()
        for i in range(5):
            pop.observe(str(i), {"pqc_evidence": "yes" if i < 2 else "unknown"})
        classes = classify([pop])
        row, dialog = protocol_row("servers", "SSH", "server", pop, classes, "complete", "")
        charts = endpoint_charts("servers", classes, {("SSH", "server"): classes}, {"SSH": "complete"})
        self.assertIn("width:40.000000%", row)
        self.assertIn("width:40.000000%", charts)
        self.assertIn("40.0%", row)
        self.assertIn("40.0%", charts)
        self.assertIn("Share of 5 observed", dialog)
        self.assertIn("PQC only</th><td>2</td><td>40.0%</td></tr>", dialog)
        self.assertIn("Unknown</th><td>3</td><td>60.0%</td></tr>", dialog)
        self.assertEqual(dialog.count('<th scope="col">'), 3)

    def test_counts_and_bar_segments_link_to_their_own_breakdown_rows(self):
        pop = Population()
        pop.observe("192.0.2.1", {"pqc_evidence": "none observed", "classical_evidence": "yes"})
        classes = classify([pop])
        for role in ("server", "client"):
            row, dialog = protocol_row("ips", "SSH", role, pop, classes, "complete", "")
            charts = endpoint_charts("ips", {}, {("SSH", role): classes}, {"SSH": "complete"})
            for key, members in classes.items():
                row_id = f"ips-SSH-{role}-{key}"
                self.assertIn(f'id="{row_id}"', dialog)
                self.assertEqual(row.count(f'data-row="{row_id}"'), 1)
                self.assertEqual(charts.count(f'data-row="{row_id}"'), int(bool(members)))

    def test_draft_clients_keep_addresses_and_sensor_attribution(self):
        sensor = {"name": "regional-core", "tls": 100, "kyber_draft": 10, "kyber_scope": "The server is unknown."}
        edge = {"name": "regional-edge", "tls": 100, "kyber_draft": 3}
        rows = [{"protocol": "TLS", "draft_kyber_evidence": "yes", "device_name": "laptop",
                 "ips_at_inventory": f"192.0.2.{i}", "sensors": "regional-edge"} for i in (5, 4, 3, 2, 1)]
        rows.extend([dict(rows[0], device_name="aaa", protocol="SSH"), dict(rows[0], device_name="bbb", draft_kyber_evidence="unknown")])
        step = draft_kyber_step([sensor, edge], "", client_rows=rows, sensor_role="server", compact=True)
        self.assertIn("regional-core recorded 10 server-side draft Kyber sessions. The server is unknown. "
                      "Separately, regional-edge recorded 3 server-side draft Kyber sessions. "
                      "The 5 TLS clients seen using draft Kyber there included", step)
        self.assertEqual(step.count("laptop ("), 4)
        self.assertIn("192.0.2.1", step)
        self.assertNotIn("192.0.2.5", step)
        self.assertNotIn("aaa", step)
        self.assertNotIn("bbb", step)
        self.assertIn("regional-edge", draft_kyber_step([], "", client_rows=rows, compact=True))

    def test_draft_client_list_distinguishes_complete_and_unattributable_examples(self):
        sensor = {"name": "edge", "tls": 50, "kyber_draft": 3}
        row = {"protocol": "TLS", "draft_kyber_evidence": "yes", "device_name": "a", "sensors": "edge"}
        clients = [row, dict(row, device_name="b"), dict(row, device_name="c", sensors="edge | core")]
        step = draft_kyber_step([sensor], "", client_rows=clients, compact=True)
        self.assertIn("2 TLS clients seen using draft Kyber on edge were a, b.", step)
        self.assertIn("without a single identified sensor was c.", step)
        self.assertEqual(step.count("edge recorded"), 1)
        self.assertNotIn("core recorded", step)
        clients.append(dict(row, device_name="", ips_at_inventory="unknown"))
        self.assertIn("3 TLS clients seen using draft Kyber on edge included a, b.",
                      draft_kyber_step([sensor], "", client_rows=clients, compact=True))

    def test_partial_coverage_keeps_empty_populations_distinct_from_zero(self):
        inputs = endpoint_inputs()
        def sections(coverage):
            return {k: html for k, _, html in rollup_views(coverage, inputs)[0]}
        default = sections({})
        self.assertIn("“PQC only” means PQC was seen and no classical exchange was.", default["servers"])
        self.assertNotIn("PQC only” means", default["ips"])
        self.assertNotIn("partial coverage", "".join(default.values()))
        explicit = sections({"endpoint_coverage": {"clients": {"TLS": "partial", "SSH": "partial", "QUIC": "complete"}}})
        self.assertNotIn("had partial coverage for", "".join(explicit.values()))
        self.assertIn('TLS</th><td colspan="6">Partial collection returned no endpoints', explicit["clients"])
        self.assertIn('QUIC</th><td>0</td>', explicit["clients"])

    def test_tls12_only_sample_cannot_assess_a_tls13_leaf(self):
        data = {"cnsa": {"cnsa2_certificate_signature": {"observed": "Observed RSA.", "profile": "ML-DSA-87."}},
                "certificate_sample": {"records": 1, "tls_versions": ["TLSv1.2"]}}
        self.assertIn("TLS 1.2 only, so the TLS 1.3 leaf signature is unknown", profile_view(data))
        data["certificate_sample"]["tls_versions"].append("TLS 1.3")
        self.assertNotIn("the TLS 1.3 leaf signature is unknown", profile_view(data))

    def test_tls_versions_group_devices_by_whether_tls13_was_seen(self):
        self.assertEqual([version_family(v) for v in ("TLSv1.3", "TLSv1.3-draft-26-fb", "TLS 1.2", "TLSv1.0", "SSLv3", "DTLSv1.2")],
                         ["tls-v13", "tls-v13", "tls-v12", "tls-legacy", "tls-legacy", "tls-other"])

        def device(name, versions, protocol="TLS"):
            return {"protocol": protocol, "device_name": name, "tls_version_sessions": versions}
        rows = [device("only", '{"TLSv1.3":10}'), device("mixed", '{"TLSv1.3":5,"TLSv1.2":15}'),
                device("quiet", '{"TLSv1.2":20}'), device("busy", '{"TLSv1.2":60,"TLSv1.0":0}'),
                device("gap", ""), device("ssh", "", "SSH")]
        fields = list(rows[0])
        groups, unassessed = device_groups(fields, rows)
        self.assertEqual({key: len(members) for key, members in groups.items()},
                         {"tls13-only": 1, "tls13-mixed": 1, "tls13-none": 2})
        self.assertEqual(unassessed, 1)
        clients = device_groups(fields, rows[2:3])
        steps = dict(version_steps({"server": (groups, unassessed), "client": clients}).values())
        self.assertEqual(steps["Check TLS 1.3 support on 2 servers"], "Start with busy (60 TLS sessions). Verify a TLS 1.3 "
                         "handshake after any changes to the server or its TLS-terminating proxy.")
        self.assertEqual(steps["Check TLS 1.3 support on 1 client, after the servers"], "Start with quiet (20 TLS sessions).")
        self.assertEqual(version_steps({"client": clients}), {"client": ("Check TLS 1.3 support on 1 client", "Start with quiet (20 TLS sessions).")})
        with self.assertRaisesRegex(ValueError, "non-negative session counts"):
            device_groups(fields, [device("bad", '{"TLSv1.3":"many"}')])
        # An inventory without the column yields no section and leaves the existing steps alone.
        legacy = [{"protocol": "TLS", "device_name": "old"}]
        tables = {"servers": (["protocol", "device_name"], legacy), "clients": (["protocol", "device_name"], legacy)}
        self.assertEqual(version_views({}, tables), ("", {}))

    def test_session_chart_uses_the_busiest_sensor_and_reports_undrawn_legacy_versions(self):
        declared = {"server": [{"sensor": "small", "versions": {"TLSv1.3": 5}},
                               {"sensor": "large", "versions": {"TLSv1.3": 600, "TLSv1.2": 399, "TLSv1.0": 1}}],
                    "client": [{"sensor": "large", "versions": {"TLSv1.3": 250, "TLSv1.2": 750}}]}
        chart = session_chart(declared)
        self.assertIn("1,000 sessions · large", chart)
        self.assertIn("<b>TLS 1.2:</b> 399 sessions (39.9%)", chart)
        self.assertIn("Not drawn: TLS 1.0, 1 server-side session. No TLS 1.1 or SSL 3.0 observed. Each row is the sensor with the "
                      "most TLS sessions and includes devices outside the device inventory.</p>", chart)
        self.assertNotIn("small", chart)
        self.assertNotIn('data-pick="tls-legacy"', chart)
        declared["client"][0]["versions"]["TLSv1.1"] = 100
        chart = session_chart(declared)
        self.assertIn("Below TLS 1.2: TLS 1.1, 100 client-side sessions; TLS 1.0, 1 server-side session.", chart)
        self.assertIn('<span data-pick="tls-legacy" hidden>', chart)
        self.assertEqual(session_chart({}), "")
        with self.assertRaisesRegex(ValueError, "server and client"):
            session_chart({"proxy": []})

    def test_version_counts_replace_the_inventory_tls13_step_in_the_general_report(self):
        window = {"metrics_start_utc": "2025-01-01T00:00Z", "metrics_end_exclusive_utc": "2025-01-02T00:00Z"}
        device = dict(window, protocol="TLS", discovery_id="a", device_name="alpha", pqc_evidence="none observed",
                      tls_version_sessions='{"TLSv1.2":7}')
        ip_fields = ["protocol", "internal_ip", "server_seen", "client_seen", "server_pqc_evidence", "client_pqc_evidence",
                     "records_start_utc", "records_end_exclusive_utc"]
        inventory = {"ip_address": "192.0.2.1", "device_name": "alpha", "inventory_basis": "measured", "total_tls_sessions_30d": "7",
                     "pqc_status": "none_observed", "has_tls13_observed": "false"}
        with TemporaryDirectory() as tmp:
            paths = {}
            for name, fields, rows in (("servers", list(device), [device]), ("clients", list(device), [dict(device, discovery_id="b")]),
                                       ("ips", ip_fields, []), ("inventory", list(inventory), [inventory])):
                paths[name] = Path(tmp) / (name + ".csv")
                with paths[name].open("w", newline="") as output:
                    writer = csv.DictWriter(output, fields)
                    writer.writeheader()
                    writer.writerows(rows)
            html = render({"scope": "Test", "cnsa": None}, paths["inventory"], None, server_devices=paths["servers"],
                          client_devices=paths["clients"], ips=paths["ips"])
        self.assertIn('<section id="tls13"><h2>TLS 1.3 prerequisite</h2>', html)
        self.assertLess(html.index('id="tls13"'), html.index('id="priorities"'))
        self.assertIn("<strong>Check TLS 1.3 support on 1 server.</strong>", html)
        self.assertIn("<strong>Check TLS 1.3 support on 1 client, after the servers.</strong>", html)
        self.assertEqual(html.count("requires TLS 1.3"), 1)
        self.assertEqual(html.count("Select a bar segment or a label for counts."), 1)
        self.assertNotIn("<strong>Check TLS 1.3 support.</strong>", html)
        self.assertIn("We saw no TLS 1.3 traffic on 1 of 1 measured TLS server.", html)
        # Without version counts for the server, the inventory keeps its own TLS 1.3 step.
        with TemporaryDirectory() as tmp:
            for name, rows in (("servers", [dict(device, tls_version_sessions="")]), ("clients", [dict(device, discovery_id="b")])):
                paths[name] = Path(tmp) / (name + ".csv")
                with paths[name].open("w", newline="") as output:
                    writer = csv.DictWriter(output, list(device))
                    writer.writeheader()
                    writer.writerows(rows)
            for name, fields, rows in (("ips", ip_fields, []), ("inventory", list(inventory), [inventory])):
                paths[name] = Path(tmp) / (name + ".csv")
                with paths[name].open("w", newline="") as output:
                    writer = csv.DictWriter(output, fields)
                    writer.writeheader()
                    writer.writerows(rows)
            html = render({"scope": "Test", "cnsa": None}, paths["inventory"], None, server_devices=paths["servers"],
                          client_devices=paths["clients"], ips=paths["ips"])
        self.assertIn("<strong>Check TLS 1.3 support on 1 client.</strong>", html)
        self.assertIn("<strong>Check TLS 1.3 support.</strong>", html)
