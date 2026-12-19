"""SCO client used by the single-process desk. All writes target the private CE network."""
import base64
from datetime import datetime, timezone
import json
import socket
import math
import re
from pathlib import Path
from threading import RLock
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from decisions import WAREHOUSE, units

BI = "/api/SC/scbi/v1"
DATA = "/api/SC/scdata/v1"
ORDERS = "RushOnTime"
DUE = "RushDueOrders"
HUMIDITY = "RushOutsideRH"
lock = RLock()


class ServiceError(Exception):
    pass


class SupplierMismatch(ServiceError):
    """Business reconciliation failed after an authenticated successful request."""


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


gateway = build_opener(ProxyHandler({}), LocalOnly())


def transport(error):
    cause = error.reason if isinstance(error, URLError) else error
    for kind, code in [(socket.gaierror, "dns"), (TimeoutError, "timeout"),
                       (ConnectionRefusedError, "refused"), (ConnectionResetError, "reset"),
                       (PermissionError, "denied")]:
        if isinstance(cause, kind):
            return code
    return "transport"


def private_hint(exc):
    """Classify custom IRIS error envelopes. Do not propagate exception text."""
    try:
        body = json.load(exc)
    except (ValueError, OSError):
        return "nonjson"
    if not isinstance(body, dict):
        return "response"
    if body.get("error") == "iris_dispatch":
        return "iris_dispatch"
    if body.get("stage") in ("brief", "poll", "lots", "weather"):
        name = body.get("function")
        where = name if name in ("run", "query", "poll", "build", "lots", "transition") else "other"
        line = body.get("line")
        return f"embedded {where} " + (str(line) if type(line) is int and 0 < line < 9999 else "")
    return "response"


def check_envelope(body):
    """HTTP success can still carry a SCO error. Only expose fixed diagnostics."""
    if not isinstance(body, dict):
        return
    fields = {str(k).lower(): v for k, v in body.items()}
    failed = (fields.get("error") or fields.get("errors") or fields.get("exception")
              or str(fields.get("status", "")).lower() in ("error", "failed", "failure", "denied")
              or fields.get("success") is False)
    text = str(body).lower()
    if not failed and not (fields.get("message") and any(term in text for term in (
            "error", "failure", "unauthorized", "permission", "protect", "denied", "forbidden"))):
        return
    reason = next((s for s in ("protect", "privilege", "permission", "unauthorized", "denied",
                                "forbidden", "invalid", "missing", "duplicate", "not found", "mdx")
                   if s in text), "error")
    match = re.search(r"#(\d{1,6})\b", text)
    raise ServiceError("SCO " + reason + (" code " + match[1] if match else ""))


def request(path, method="GET", body=None, allowed=(), timeout=60):
    if not path.startswith(("/rush/", BI + "/", DATA + "/")):
        raise ServiceError("route denied")
    try:
        auth = base64.b64encode(Path("/run/rush/access").read_bytes()).decode()
    except OSError:
        raise ServiceError("connection settings unreadable") from None
    headers = {"Authorization": "Basic " + auth, "Accept": "application/json",
               "Content-Type": "application/json"}
    payload = None if body is None else json.dumps(body).encode()
    req = Request("http://webgateway" + path, payload, headers, method=method)
    try:
        with gateway.open(req, timeout=timeout) as response:
            raw = response.read()
            try:
                if not raw.strip() and method == "GET":
                    raise ServiceError(f"HTTP {response.status} empty")
                parsed = json.loads(raw) if raw.strip() else {}
                if path.startswith((BI + "/", DATA + "/")):
                    check_envelope(parsed)
                return response.status, parsed
            except ValueError:
                raise ServiceError(f"HTTP {response.status} nonjson") from None
    except HTTPError as exc:
        if exc.code in allowed:
            try:
                return exc.code, json.load(exc)
            except ValueError:
                return exc.code, {}
        if path.startswith((BI + "/", DATA + "/")) and exc.code in (400, 500):
            try:
                check_envelope(json.load(exc))
            except ServiceError as error:
                raise ServiceError(f"HTTP {exc.code} {error}") from None
            except (ValueError, OSError):
                pass
        hint = private_hint(exc) if path.startswith("/rush/") and exc.code == 500 else "response"
        raise ServiceError(f"HTTP {exc.code} {hint}") from None
    except OSError as exc:
        raise ServiceError(transport(exc)) from None


def definitions():
    def make(name, label, obj, spec, watch, warn):
        return dict(name=name, label=label, description=label, baseObject=obj, type="DeepSee",
                    status="Active", issueKpi=False, watchingThreshold=watch,
                    warningThreshold=warn, deepseeKpiSpec=dict(namespace="SC", **spec))
    scope = dict(cube="RushOrders", valueType="raw",
                 kpiConditions=["[scope].[H1].[key].&[Due]"],
                 kpiDimensions=[dict(name="supplier", label="Supplier",
                                     cubeDimension="[supplier].[H1].[key]")])
    yield make(ORDERS, "On-time delivery percent of due POs", "PurchaseOrder",
               dict(scope, kpiMeasure="onTimePercent"), 95, 85)
    yield make(DUE, "Orders due by snapshot close", "PurchaseOrder",
               dict(scope, kpiMeasure="%COUNT"), 250, 300)
    yield make(HUMIDITY, "Harrisburg outdoor relative humidity", "Location",
               dict(cube="RushWeather", valueType="raw", kpiMeasure="humidity",
                    kpiConditions=["[site].[H1].[key].&[" + WAREHOUSE + "]"],
                    kpiDimensions=[]), 65, 75)


def register():
    path = BI + "/kpi/definitions"
    for spec in definitions():
        key = path + "/" + spec["name"]
        # Registration only runs in a new instance. POST once, never overwrite.
        try:
            request(path, "POST", spec)
            found = request(key)[1]
        except ServiceError as exc:
            raise ServiceError(spec["name"] + " registration " + str(exc)) from None
        if isinstance(found, list) and len(found) == 1:
            found = found[0]
        if not isinstance(found, dict) or found.get("name") != spec["name"]:
            raise ServiceError(spec["name"] + " named readback failed")
        print("CHECK registered", spec["name"])


def values(name, by_supplier=False):
    suffix = "?expandDimension=supplier" if by_supplier else ""
    body = request(BI + "/kpi/values/" + name + suffix)[1]
    error = SupplierMismatch if by_supplier else ServiceError
    if not isinstance(body, dict):
        raise error("Invalid KPI envelope " + name)
    if body.get("kpiName", name) != name:
        raise error("Unexpected KPI identity")
    if by_supplier and body.get("expandDimension", "supplier") != "supplier":
        raise error("Unexpected supplier dimension")
    rows = body.get("values")
    if not isinstance(rows, list) or not rows or any(not isinstance(x, dict)
            or type(x.get("value")) not in (str, float, int) for x in rows):
        raise error("No KPI values for " + name)
    if len(rows) != (6 if by_supplier else 1):
        raise error(f"{name} unexpected member count {len(rows)}")
    result = {}
    for row in rows:
        label = str(row.get("label", name)).strip()
        try:
            number = float(row["value"])
        except (ValueError, TypeError):
            raise error("Non-numeric KPI " + name) from None
        if not math.isfinite(number) or label in result:
            raise error("Invalid or duplicate KPI " + name)
        result[label] = number
    return result


def align(rows, suppliers, measure):
    keys = {g["id"].casefold(): g["id"] for g in suppliers}
    names = {g["name"].casefold(): g["id"] for g in suppliers if g.get("name")}
    if len(keys) != 6 or len(suppliers) != 6 or len(names) != sum(bool(g.get("name")) for g in suppliers):
        raise SupplierMismatch("Ambiguous supplier directory")
    result = {}
    for label, number in rows.items():
        key = label.strip().casefold()
        match = re.fullmatch(r"(?:\[supplier\]\.\[h1\]\.\[key\]\.)?&?\[(sup-\d+)\]", key)
        if match:
            key = match[1]
        uid = keys.get(key) or names.get(key)
        if not uid or uid in result:
            raise SupplierMismatch(f"{measure} matched {len(result)} of {len(rows)} labels")
        result[uid] = number
    if len(result) != len(suppliers):
        raise SupplierMismatch(f"{measure} member count {len(rows)}")
    return result


def brief():
    body = request("/rush/brief")[1]
    suppliers = body["suppliers"]
    rates = align(values(ORDERS, True), suppliers, ORDERS)
    for supplier in suppliers:
        uid = supplier["id"]
        rate = rates[uid]
        if not 0 <= rate <= 100 or abs(rate - supplier["rate"]) > 0.06:
            raise SupplierMismatch(f"Rate mismatch expected {supplier['rate']} actual {rate:.4f}")
        supplier["kpi"] = round(rate, 2)
    return body


def checked_brief():
    body = brief()
    suppliers = body["suppliers"]
    due = align(values(DUE, True), suppliers, DUE)
    for supplier in suppliers:
        count = due[supplier["id"]]
        if count != supplier["due"]:
            raise SupplierMismatch(f"Due count mismatch expected {supplier['due']} actual {count:.3f}")
    return body


def expiry_agrees(value, lot):
    if not value:
        return not lot["expiresAt"]
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo:
        stamp = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    if len(value) == 10:
        return stamp.date().isoformat() == lot["expires"]
    return stamp.isoformat() == lot["expiresAt"]


def verify_inventory(item, body, rows):
    """Do not release a snapshot pick if the authorized SCO Data API disagrees."""
    if not isinstance(rows, list) or len(rows) != 120:
        raise ServiceError("SCO inventory population")
    remaining = {lot["uid"]: lot for lot in body["lots"]}
    for row in rows:
        if row.get("siteLocationId") != WAREHOUSE or row.get("productId") != item:
            continue
        available = max(0, units(row["quantity"]) - units(row.get("quantityReserved") or 0))
        if not available:
            continue
        lot = remaining.pop(row["uid"], None)
        if not lot or lot["quantity"] != available:
            raise ServiceError("SCO inventory quantity mismatch")
        if not expiry_agrees(row.get("expirationDate"), lot):
            raise ServiceError("SCO inventory expiry mismatch")
    if remaining:
        raise ServiceError("SCO inventory lot missing")


def lookup(item):
    status, body = request("/rush/lots?item=" + quote(item, safe=""), allowed=(400, 404))
    if status == 200 or body.get("error") in ("out_of_stock", "no_eligible_lot"):
        _, rows = request(DATA + "/productinventories?pageSize=1000")
        try:
            verify_inventory(item, body, rows)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
            raise ServiceError("Invalid inventory data") from None
    return status, body


def reconcile(current):
    """Retry by stable UID after timeout. A rejected sample cannot close an issue."""
    if not current:
        return {}
    sample = current["sample"]
    rh = next(iter(values(HUMIDITY).values()))
    if rh != sample["rh"]:
        raise ServiceError("Humidity KPI mismatch")
    current["kpi"] = rh
    uid = sample.get("issue")
    if not uid:
        return current
    path = DATA + "/issues/" + quote(uid, safe="")
    status, record = request(path, allowed=(404,))
    if sample["open"] and status == 404:
        request(DATA + "/issues", "POST", dict(
            uid=uid, description=f"Outdoor RH {rh:g}%. Check seals and inspect cookie stock before release.",
            triggerType="externalEvent", triggerObjectId=uid, impactedObjectType="Location",
            impactedObjectId=WAREHOUSE, severity=2, status="open"))
        record = request(path)[1]
    if record.get("uid") != uid or record.get("impactedObjectId") != WAREHOUSE:
        raise ServiceError("Issue readback failed")
    if not sample["open"] and record["status"].lower() != "closed":
        request(BI + "/closeissue/" + quote(uid, safe=""), "POST",
                {"comment": "Outdoor humidity recovered. Check stock separately before release."})
        record = request(path)[1]
    if (record["status"].lower() == "closed") == bool(sample["open"]):
        raise ServiceError("Issue state mismatch")
    current["ticket"] = {"id": uid, "state": record["status"]}
    return current


def weather(step=None):
    with lock:
        current = reconcile(request("/rush/weather")[1])
        if step is None or step == current.get("step"):
            return current
        if step != current.get("step", -1) + 1 or current.get("last"):
            raise ValueError("Refresh the desk")
        return reconcile(request("/rush/weather/" + str(step), "POST", {})[1])
