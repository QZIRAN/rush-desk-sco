"""In-container checks. Exit nonzero on an unavailable or inconsistent live service."""
import sys
import time

import sco


def ensure(value, message):
    if not value:
        raise sco.ServiceError(message)


def readiness():
    """Compare two vendor resources, ObjectScript dispatch and the Python bridge."""
    probes = [
        ("data", sco.DATA + "/productinventories?productId=PART006&pageSize=1",
         lambda b: isinstance(b, list) and bool(b)),
        ("dispatch", "/rush/ready", lambda b: b == {"ready": True}),
        ("state", "/rush/weather", lambda b: isinstance(b, dict)),
        ("brief", "/rush/brief", lambda b: isinstance(b, dict) and "suppliers" in b),
    ]
    failed = False
    for label, path, valid in probes:
        attempts = 6 if label == "data" else 1
        for n in range(attempts):
            try:
                status, body = sco.request(path, timeout=8)
                if not valid(body):
                    raise sco.ServiceError(f"HTTP {status} shape")
                print("PROBE", label, "HTTP", status, "json")
                break
            except sco.ServiceError as exc:
                if n + 1 < attempts and str(exc) in (
                        "dns", "refused", "reset", "HTTP 502 response", "HTTP 503 response"):
                    time.sleep(2)
                    continue
                print("PROBE", label, str(exc))
                if str(exc).startswith(("HTTP 401 ", "HTTP 403 ", "SCO ")) or str(exc) in (
                        "dns", "refused", "timeout", "connection settings unreadable"):
                    raise sco.ServiceError("Access check stopped") from None
                failed = True
                break
    ensure(not failed, "REST readiness")


def analytics_control():
    # No list schema is specified for the collection. Identity and values are
    # validated separately by the named definition and value endpoints.
    status, body = sco.request(sco.BI + "/kpi/definitions", timeout=8)
    sco.check_envelope(body)
    if body is None or body == {} or body == []:
        kind = "empty"
    elif isinstance(body, list) and all(isinstance(x, dict) and x.get("name") for x in body):
        kind = "definitions"
    elif isinstance(body, dict) and any(isinstance(body.get(k), list)
                                        for k in ("definitions", "kpiDefinitions", "items")):
        kind = "collection"
    elif isinstance(body, (dict, list)):
        # Unspecified envelopes supply no evidence of a working KPI.
        kind = "unrecognized"
    else:
        kind = "invalid"
    print("PROBE bi HTTP", status, kind)
    ensure(status == 200 and kind != "invalid", "BI control")
    return kind


def bootstrap():
    readiness()
    lot_checks()
    analytics_control()
    initial = sco.request("/rush/weather/0", "POST", {})[1]
    ensure(initial["sample"]["rh"] == 58, "First external sample")
    print("PASS FEED")
    sco.register()
    ensure(sco.weather()["kpi"] == 58, "First RH value")
    print("PASS KPI")


def baseline():
    body = sco.checked_brief()
    groups = body["suppliers"]
    ensure(len(groups) == 6 and sum(g["due"] for g in groups) == 1267
           and sum(g["onTime"] for g in groups) == 1006
           and sum(g["missing"] for g in groups) == 32
           and body["rows"]["ProductInventory"] == 120, "Snapshot totals")
    print("PASS BRIEF")


def lot_checks():
    for item, stamp, qty in [("PART004", "2027-01-04T16:46:00", 93),
                            ("PART006", "2027-01-10T12:46:00", 250)]:
        code, result = sco.lookup(item)
        ensure(code == 200 and result["pick"]["expiresAt"] == stamp
               and result["pick"]["quantity"] == qty, "FEFO " + item)
    for item, code, why in [("", 400, "invalid_item"), ("BAD!", 400, "invalid_item"),
                            ("X999", 404, "unknown_item"), ("PROD001", 404, "out_of_stock")]:
        status, result = sco.lookup(item)
        ensure(status == code and result.get("error") == why, "Lot input handling")
    print("PASS LOTS")


def storm():
    ensure(sco.weather()["step"] == 0, "Use a fresh install before storm test")
    first = None
    expected = [("monitor", 71), ("open", 81), ("continue", 86), ("duplicate", 86),
                ("stale", 86), ("continue", 70), ("close", 65), ("monitor", 62),
                ("open", 79), ("continue", 77), ("close", 61)]
    for step, (action, rh) in enumerate(expected, 1):
        current = sco.weather(step)
        ensure(current["action"] == action and current["kpi"] == rh, "Weather transition")
        ticket = current.get("ticket", {})
        if step == 2:
            first = ticket["id"]
            ensure(sco.weather(step)["ticket"]["id"] == first, "Idempotent retry")
        if 2 <= step <= 7:
            ensure(ticket["id"] == first, "Single issue per storm")
        if step == 9:
            ensure(ticket["id"] != first, "New episode")
        if action == "close":
            ensure(ticket["state"].lower() == "closed", "Closed issue")
        print("PASS weather", step, action, rh)
    rows = sco.request(sco.DATA + "/issues?impactedObjectId=LOC-WARE-001")[1]
    owned = [row for row in rows if row.get("uid", "").startswith("RUSH-RH-")]
    ensure(len(owned) == 2 and all(r["status"].lower() == "closed" for r in owned),
           "Issue count or final state")
    print("PASS two independent closed SCO issues")


def verify(mode):
    if mode in ("install", "install-ci"):
        bootstrap()
    else:
        lot_checks()
    try:
        baseline()
    except sco.SupplierMismatch as exc:
        if mode == "install-ci":
            # Only an authenticated business mismatch allows the independent
            # weather test to proceed. The failed supplier check still fails CI.
            print("CHECK", str(exc))
            storm()
        raise
    if mode == "storm":
        storm()
    print("PASS READY")


if __name__ == "__main__":
    try:
        mode = sys.argv[1] if len(sys.argv) > 1 else "baseline"
        verify(mode)
    except Exception as exc:
        print("CHECK", str(exc) if isinstance(exc, sco.ServiceError) else type(exc).__name__)
        sys.exit(1)
