import os
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from decisions import WAREHOUSE, index, lots, supplier_report, transition
from source import FIELDS, insert_rows, read_csv, verify_receipts


def fixture():
    return dict(Supplier=[dict(uid="S", name="Test"), dict(uid="Z", name="No orders")],
                PurchaseOrder=[dict(uid="PO", supplierId="S", shipToLocationId=WAREHOUSE,
                                    requestedDeliveryDate="2026-12-10", orderPlacedDate="2026-12-02",
                                    orderStatus="Open")],
                PurchaseOrderLine=[dict(uid=i, purchaseOrderId="PO", productId=i, status="Active",
                                        quantity=10, unitOfMeasure="Each") for i in "AB"],
                SupplyShipment=[], SupplyShipmentLine=[])


def add(data, key, quantity, date, status="Delivered"):
    uid = str(len(data["SupplyShipment"]))
    data["SupplyShipment"].append(dict(uid=uid, status=status, supplierId="S",
                                       actualTimeOfArrival=date))
    data["SupplyShipmentLine"].append(dict(uid=uid, supplyShipmentId=uid, purchaseOrderId="PO",
                                           purchaseOrderLineId=key, productId=key,
                                           unitOfMeasure="Each", quantityShipped=quantity))


class SqlColumns(unittest.TestCase):
    def test_missing_delivery_uses_no_null_bind(self):
        db = sqlite3.connect(":memory:")
        db.execute("ATTACH ':memory:' AS SC_Data")
        db.execute("CREATE TABLE SC_Data.SupplyShipment (uid, supplierId, status, "
                   "committedTimeOfArrival, actualTimeOfArrival, requestedTimeOfArrival, destinationLocationId)")

        class Binding:
            def __init__(self, statement):
                self.statement = statement

            def execute(self, *args):
                if None in args:
                    raise ValueError("Missing timestamp bound as parameter")
                db.execute(self.statement, args)

        class Bridge:
            prepare = Binding

        common = dict(supplierId="S", committedTimeOfArrival="2026-12-10 09:00:00",
                      requestedTimeOfArrival="2026-12-09 09:00:00", destinationLocationId=WAREHOUSE)
        rows = [dict(common, uid="A", status="Shipped", actualTimeOfArrival=None),
                dict(common, uid="B", status="Delivered", actualTimeOfArrival="2026-12-11 09:00:00")]
        insert_rows(Bridge, "SupplyShipment", rows)
        results = db.execute("SELECT uid, actualTimeOfArrival FROM SC_Data.SupplyShipment ORDER BY uid")
        readback = [dict(uid=uid, actualTimeOfArrival=stamp) for uid, stamp in results]
        self.assertEqual(verify_receipts(rows, readback[::-1]), {"pending": 1, "received": 1})
        with self.assertRaises(ValueError):
            verify_receipts(rows, [dict(readback[0], uid="B"), dict(readback[1], uid="A")])
        with self.assertRaises(ValueError):
            verify_receipts(rows, [readback[0], dict(readback[1], actualTimeOfArrival="2026-12-11 09:00:01")])

    def test_location_projection_and_source_lot_key(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE Location (uid, name, type, city, stateProvince, country)")
        db.execute("CREATE TABLE ProductInventory "
                   "(uid, siteLocationId, productId, quantity, quantityUom, expirationDate, quantityReserved)")
        for name in ("Location", "ProductInventory"):
            columns = ",".join(FIELDS[name])
            markers = ",".join("?" for k in FIELDS[name])
            db.execute(f"INSERT INTO {name} ({columns}) VALUES ({markers})", [None] * len(FIELDS[name]))
        self.assertEqual(FIELDS["Location"]["name"], "Name")
        self.assertEqual(FIELDS["ProductInventory"]["uid"], "id")


class ServiceIdentity(unittest.TestCase):
    def test_ephemeral_provisioning_does_not_log_or_use_arguments(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout, redirect_stderr
        import io
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import launch

        marker = "offline_only_sentinel"
        for mode in ("create_error", "transfer_error", "success"):
            capture = io.StringIO()
            def command(args, data=None, **kwargs):
                self.assertNotIn(marker, " ".join(args))
                self.assertIn(marker, data)
                if "sco" in args:
                    self.assertIn("SC_SC_API_CRUD,SC_SC_API_Analytics", data)
                    self.assertNotIn("%All", data)
                    self.assertNotIn(".Modify(", data)
                    return marker if mode == "create_error" else marker + "RUSH:SERVICE"
                self.assertIn("O_EXCL", args[-1])
                self.assertIn("0o600", args[-1])
                if mode == "transfer_error":
                    raise RuntimeError("command returned 1")
                return ""
            with patch("launch.command", side_effect=command) as invoked, \
                    patch("launch.secrets.token_hex", return_value=marker), \
                    redirect_stdout(capture), redirect_stderr(capture):
                if mode == "success":
                    launch.provision()
                else:
                    with self.assertRaises(RuntimeError) as caught:
                        launch.provision()
                    self.assertNotIn(marker, str(caught.exception))
            self.assertNotIn(marker, capture.getvalue())
            self.assertEqual(invoked.call_count, 1 if mode == "create_error" else 2)


    def test_failed_fresh_boot_is_cleaned_existing_project_is_untouched(self):
        import io
        from unittest.mock import patch
        from contextlib import redirect_stdout
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import launch
        for existing in (False, True):
            commands = []
            def command(args, **kwargs):
                commands.append(args)
                return "existing" if existing and "ps" in args else ""
            with patch("launch.command", side_effect=command), patch("launch.sources"), \
                    patch("launch.configure", side_effect=RuntimeError("unavailable")), \
                    patch("sys.argv", ["launch.py"]), redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    launch.main()
            self.assertEqual(any("down" in args for args in commands), not existing)


class GatewayChecks(unittest.TestCase):
    def test_transport_and_response_categories(self):
        import io
        import socket
        from urllib.error import URLError, HTTPError
        from unittest.mock import patch
        import sco
        with patch("sco.Path.read_bytes", return_value=b"test"), patch.object(sco.gateway, "open") as send:
            for error, expected in ((socket.gaierror(), "dns"), (ConnectionRefusedError(), "refused"),
                                    (TimeoutError(), "timeout"), (ConnectionResetError(), "reset")):
                send.side_effect = URLError(error)
                with self.assertRaisesRegex(sco.ServiceError, "^" + expected + "$"):
                    sco.request("/rush/brief")
            send.side_effect = None
            for code, data, expected in [(200, b"<html>private</html>", "HTTP 200 nonjson"),
                                         (200, b"", "HTTP 200 empty"),
                                         (401, b"private", "HTTP 401 response"),
                                         (500, b'{"error":"iris_dispatch"}', "HTTP 500 iris_dispatch"),
                                         (500, b'{"stage":"brief","function":"private","line":5}',
                                          "HTTP 500 embedded other 5")]:
                if code >= 400:
                    send.side_effect = HTTPError("http://webgateway", code, "private", {}, io.BytesIO(data))
                else:
                    send.return_value.__enter__.return_value.status = code
                    send.return_value.__enter__.return_value.read.return_value = data
                with self.assertRaises(sco.ServiceError) as caught:
                    sco.request("/rush/brief")
                self.assertEqual(str(caught.exception), expected)
        self.assertIsNone(sco.LocalOnly().redirect_request())
        with self.assertRaisesRegex(sco.ServiceError, "route denied"):
            sco.request("//outside")

    def test_readiness_stops_on_denial(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        import check
        import sco
        with patch("sco.request", side_effect=sco.ServiceError("HTTP 401 response")) as request:
            with redirect_stdout(io.StringIO()), self.assertRaises(sco.ServiceError):
                check.readiness()
            self.assertEqual(request.call_count, 1)

    def test_controls_distinguish_custom_dispatch(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        import check
        import sco
        out = io.StringIO()
        responses = [(200, [{}]), (200, {"ready": True}), (200, {}),
                     sco.ServiceError("HTTP 500 iris_dispatch")]
        with patch("sco.request", side_effect=responses):
            with redirect_stdout(out), self.assertRaises(sco.ServiceError):
                check.readiness()
        self.assertIn("PROBE data HTTP 200 json", out.getvalue())
        self.assertIn("PROBE brief HTTP 500 iris_dispatch", out.getvalue())


class AnalyticsContract(unittest.TestCase):
    def test_collection_is_only_a_connectivity_check(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        import check
        import sco
        for body, kind in [([], "empty"), ({}, "empty"), (None, "empty"),
                           ({"definitions": []}, "collection"), ({"other": 1}, "unrecognized"),
                           ([{"name": "X"}], "definitions")]:
            with patch("sco.request", return_value=(200, body)), redirect_stdout(io.StringIO()):
                self.assertEqual(check.analytics_control(), kind)
        for body in (True, "unexpected", {"Status": "Error", "Message": "private"},
                     {"error": "unauthorized"}, {"Message": "Access denied"}, {"errors": [{"error": "private"}]}):
            with patch("sco.request", return_value=(200, body)), redirect_stdout(io.StringIO()):
                with self.assertRaises(sco.ServiceError) as caught:
                    check.analytics_control()
                self.assertNotIn("private", str(caught.exception))

    def test_named_readback_is_mandatory(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        import sco
        for body in (None, {}, [], {"name": "unrelated"}):
            with patch("sco.request", side_effect=[(201, {}), (200, body)]) as client:
                with self.assertRaises(sco.ServiceError):
                    sco.register()
                self.assertEqual(client.call_count, 2)
        results = [(201, {}), (200, {"name": sco.ORDERS}), (201, {}), (200, {"name": sco.DUE}),
                   (201, {}), (200, [{"name": sco.HUMIDITY}])]
        with patch("sco.request", side_effect=results), redirect_stdout(io.StringIO()):
            sco.register()


class SupplierGuard(unittest.TestCase):
    def test_exact_members_not_positional_alignment(self):
        import sco
        from unittest.mock import patch
        suppliers = [dict(id=f"SUP-{i:04d}", name=f"Supplier {i}", rate=90-i, due=i)
                     for i in range(1, 7)]
        rates = [dict(label=g["id"], value=g["rate"]) for g in suppliers]
        due = [dict(label=g["id"], value=g["due"]) for g in suppliers]

        def result(entries, denominators=due, dimension="supplier"):
            replies = [(200, {"suppliers": suppliers}),
                       (200, {"values": entries, "expandDimension": dimension}),
                       (200, {"values": denominators})]
            with patch("sco.request", side_effect=replies):
                return sco.checked_brief()["suppliers"]

        self.assertEqual([g["kpi"] for g in result(rates[::-1], due[::-1])], list(range(89, 83, -1)))
        for entries in (rates[1:], rates + rates[:1], [dict(rates[0], value=0)] + rates,
                        rates + [dict(label="SUP-9999", value=1)],
                        [dict(rates[0], label="SUP-9999")] + rates[1:],
                        [dict(rates[0], label="Supplier 2")] + rates[1:],
                        [dict(rates[0], value=rates[1]["value"]),
                         dict(rates[1], value=rates[0]["value"])] + rates[2:]):
            with self.assertRaises(sco.ServiceError):
                result(entries)
        for value in ("NaN", "inf", float("-inf"), None, False, -1, 89.1):
            with self.assertRaises(sco.ServiceError):
                result([dict(rates[0], value=value)] + rates[1:])
        with self.assertRaises(sco.ServiceError):
            result(rates, [dict(due[0], value=2)] + due[1:])
        with self.assertRaises(sco.ServiceError):
            result(rates, dimension="other")

    def test_storm_is_independent_only_after_business_mismatch(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        import check
        import sco
        for error, expected in [(sco.SupplierMismatch("values"), 1), (sco.ServiceError("HTTP 403"), 0)]:
            with patch("check.bootstrap"), patch("check.baseline", side_effect=error), \
                    patch("check.storm") as storm, redirect_stdout(io.StringIO()):
                with self.assertRaises(sco.ServiceError):
                    check.verify("install-ci")
                self.assertEqual(storm.call_count, expected)


class Orders(unittest.TestCase):
    def setUp(self):
        self.data = fixture()

    def result(self):
        return supplier_report(self.data)[1]["PO"]

    def test_splits_and_extra_do_not_mask_shortage(self):
        add(self.data, "A", 20, "2026-12-09")
        add(self.data, "B", 6, "2026-12-09")
        self.assertEqual(self.result(), "short")
        self.assertEqual(supplier_report(self.data)[0][0]["openUnits"], 4)
        add(self.data, "B", 4, "2026-12-10 23:59:59")
        self.assertEqual(self.result(), "onTime")
        add(self.data, "B", 8, "2026-12-11")
        self.assertEqual(self.result(), "onTime")

    def test_late_completion(self):
        add(self.data, "A", 10, "2026-12-09")
        add(self.data, "B", 10, "2026-12-11")
        self.assertEqual(self.result(), "late")

    def test_snapshot(self):
        add(self.data, "A", 10, "2026-12-12")
        add(self.data, "B", 10, "2026-12-10", "Shipped")
        self.assertEqual(self.result(), "missing")
        groups = supplier_report(self.data)[0]
        self.assertEqual(groups[0]["rate"], 0)
        self.assertIsNone(groups[1]["rate"])
        self.data["PurchaseOrder"][0]["requestedDeliveryDate"] = "2026-12-12"
        self.assertEqual(self.result(), "Excluded")

    def test_duplicate_fails_closed(self):
        add(self.data, "A", 6, "2026-12-09")
        self.data["SupplyShipmentLine"] *= 2
        with self.assertRaises(ValueError):
            self.result()


class Inventory(unittest.TestCase):
    products = {"X": {"name": "Ginger"}}

    def row(self, uid, expires="2027-01-02", q=10, reserved=0, loc=WAREHOUSE):
        return dict(productId="X", uid=uid, expirationDate=expires, quantity=q,
                    quantityReserved=reserved, quantityUom="Each", siteLocationId=loc)

    def test_boundary_and_tie(self):
        rows = [self.row("Z"), self.row("A", reserved=2), self.row("0", "2027-01-01 23:59:59"),
                self.row("1", "2026-12-10"), self.row("2", loc="OFFSITE"), self.row("3", None)]
        status, r = lots("X", self.products, rows)
        self.assertEqual(status, 200)
        self.assertEqual((r["pick"]["lot"], r["pick"]["quantity"]), ("A", 8))
        self.assertEqual(r["totals"], {"expired": 10, "hold": 10, "eligible": 18, "undated": 10})

    def test_same_date_and_date_projection(self):
        from datetime import date, datetime
        for earlier in [datetime(2027, 1, 2, 12, 46), date(2027, 1, 2),
                        (date(2027, 1, 2) - date(1840, 12, 31)).days]:
            rows = [self.row("A", "2027-01-02 12:48:00"),
                    dict(self.row("Z", earlier), originalExpiry="2027-01-02 12:46:00")]
            pick = lots("X", self.products, rows)[1]["pick"]
            self.assertEqual((pick["lot"], pick["expiresAt"]), ("Z", "2027-01-02T12:46:00"))
        row = dict(self.row("Z", "2027-01-01"), originalExpiry="2027-01-02 12:46:00")
        self.assertIsNone(lots("X", self.products, [row])[1]["pick"])

    def test_sco_readback_must_match_requested_item(self):
        import sco
        rows = [self.row("A", q=10, reserved=3)]
        body = lots("X", self.products, rows)[1]
        reference = rows + [{"productId": "Y"} for _ in range(119)]
        sco.verify_inventory("X", body, reference)
        sco.verify_inventory("X", body, [dict(rows[0], expirationDate="2027-01-02T00:00:00Z")]
                             + reference[1:])
        for update in ({"uid": "B"}, {"quantity": 9}, {"quantityReserved": 4},
                       {"expirationDate": "2027-01-02 00:01:00"},
                       {"expirationDate": "2027-01-03"}, {"siteLocationId": "OTHER"}):
            with self.assertRaises(sco.ServiceError):
                sco.verify_inventory("X", body, [dict(rows[0], **update)] + reference[1:])
        with self.assertRaises(sco.ServiceError):
            sco.verify_inventory("X", body, rows)

    def test_errors(self):
        for code in ("", "a/b", "x'", None, "X" * 41):
            self.assertEqual(lots(code, self.products, [])[0], 400)
        self.assertEqual(lots("Y", self.products, [])[1]["error"], "unknown_item")
        self.assertEqual(lots("X", self.products, [self.row("A", q=0), self.row("B", reserved=10)])
                         [1]["error"], "out_of_stock")
        self.assertEqual(lots("X", self.products, [self.row("A", "2026-12-11")])
                         [1]["error"], "no_eligible_lot")


class Weather(unittest.TestCase):
    def step(self, previous, at, rh, clock=None):
        ts = "2026-12-11T{}:00Z"
        return transition(previous, dict(location=WAREHOUSE, observed=ts.format(at), rh=rh),
                          ts.format(clock or at))

    def test_episode(self):
        a, state = self.step(None, "10:00", 75)
        self.assertEqual(state, "open")
        b, state = self.step(a, "10:01", 90)
        self.assertEqual((b["open"], state), (a["open"], "continue"))
        c, state = self.step(b, "10:05", 66)
        self.assertEqual((c["open"], state), (a["open"], "continue"))
        d, state = self.step(c, "10:09", 65)
        self.assertEqual((d["issue"], d["open"], state), (a["open"], None, "close"))
        e, state = self.step(d, "10:11", 75)
        self.assertNotEqual(e["open"], a["open"])

    def test_subsecond_recovery(self):
        previous = None
        ids = []
        for ms, rh, expected in [("100", 76, "open"), ("300", 61, "close"), ("700", 77, "open")]:
            ts = "2026-12-11T09:05:00." + ms + "Z"
            event = dict(location=WAREHOUSE, rh=rh, observed=ts)
            previous, action = transition(previous, event, ts)
            self.assertEqual(action, expected)
            self.assertEqual(transition(previous, event, ts), (previous, "duplicate"))
            ids.append(previous["issue"])
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])
        event["observed"] = "2026-12-11T09:05:00.7000001Z"
        self.assertEqual(transition(previous, event, ts)[1], "invalid")

    def test_bad_events_never_clear(self):
        a, _ = self.step(None, "10:00", 76)
        for val in (-1, float("nan"), True, "70", 101, None):
            self.assertEqual(self.step(a, "10:05", val), (a, "invalid"))
        for at, clock, reason in (("10:00", "10:02", "duplicate"), ("09:59", "10:04", "out_of_order"),
                                  ("10:01", "10:32", "stale"), ("10:04", "10:03", "future")):
            self.assertEqual(self.step(a, at, 50, clock), (a, reason))
        self.assertEqual(self.step(a, "10:02", 60, "10:32")[1], "close")


@unittest.skipUnless(os.getenv("RUSH_DATA"), "Set RUSH_DATA to the downloaded dataset for reconciliation")
class Snapshot(unittest.TestCase):
    def test_independent_sql(self):
        data = read_csv(os.environ["RUSH_DATA"])
        groups, facts = supplier_report(data)
        db = sqlite3.connect(":memory:")
        for table, rows in data.items():
            db.execute(f"CREATE TABLE {table} (" + ",".join(rows[0]) + ")")
            db.executemany(f"INSERT INTO {table} VALUES (" + ",".join("?" * len(rows[0])) + ")",
                           [tuple(row.values()) for row in rows])
        checks = db.execute("""
            WITH line AS (
              SELECT p.supplierId supplier, p.uid po, l.uid line,
              SUM(CASE WHEN s.status='Delivered' AND date(s.actualTimeOfArrival)<=date(p.requestedDeliveryDate)
                       THEN x.quantityShipped ELSE 0 END) >= l.quantity covered
              FROM PurchaseOrder p JOIN PurchaseOrderLine l ON l.purchaseOrderId=p.uid
              LEFT JOIN SupplyShipmentLine x ON x.purchaseOrderLineId=l.uid
              LEFT JOIN SupplyShipment s ON s.uid=x.supplyShipmentId
              WHERE date(p.requestedDeliveryDate)<='2026-12-11' AND l.status='Active'
              GROUP BY p.uid, l.uid
            ), completed AS (SELECT supplier, po, MIN(covered) ok FROM line GROUP BY po)
            SELECT supplier, COUNT(*), SUM(ok) FROM completed GROUP BY supplier
        """).fetchall()
        self.assertEqual(checks, sorted((g["id"], g["due"], g["onTime"]) for g in groups))
        self.assertEqual((len(facts), sum(g["due"] for g in groups), sum(g["onTime"] for g in groups)),
                         (1510, 1267, 1006))
        _, result = lots("PART004", index(data["Product"]), data["ProductInventory"])
        self.assertEqual((result["pick"]["expires"], result["pick"]["quantity"]), ("2027-01-04", 93))
        _, result = lots("PART006", index(data["Product"]), data["ProductInventory"])
        self.assertEqual((result["pick"]["expiresAt"], result["pick"]["quantity"]),
                         ("2027-01-10T12:46:00", 250))


if __name__ == "__main__":
    unittest.main()
