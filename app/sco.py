"""SCO client used by the single-process desk. All writes target the private CE network."""
import base64
import json
from pathlib import Path
from threading import RLock
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from decisions import WAREHOUSE

BI = "/api/SC/scbi/v1"
DATA = "/api/SC/scdata/v1"
ORDERS = "RushOnTime"
HUMIDITY = "RushOutsideRH"
lock = RLock()


class ServiceError(Exception):
    pass


def request(path, method="GET", body=None, allowed=()):
    auth = base64.b64encode(Path("/run/ce.txt").read_bytes()).decode()
    headers = {"Authorization": "Basic " + auth, "Accept": "application/json",
               "Content-Type": "application/json"}
    payload = None if body is None else json.dumps(body).encode()
    req = Request("http://webgateway" + path, payload, headers, method=method)
    try:
        with urlopen(req, timeout=60) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw.strip() else {}
    except HTTPError as exc:
        if exc.code in allowed:
            try:
                return exc.code, json.load(exc)
            except ValueError:
                return exc.code, {}
        raise ServiceError(f"{method} {path.split('?')[0]} HTTP {exc.code}") from None


def definitions():
    def make(name, label, obj, spec, watch, warn):
        return dict(name=name, label=label, description=label, baseObject=obj, type="DeepSee",
                    status="Active", issueKpi=False, watchingThreshold=watch,
                    warningThreshold=warn, deepseeKpiSpec=dict(namespace="SC", **spec))
    yield make(ORDERS, "Due POs received in full by request date", "PurchaseOrder",
               dict(cube="RushOrders", valueType="percentage", kpiMeasure="%COUNT",
                    kpiConditions=["[outcome].[H1].[key].&[onTime]"],
                    baseConditions=["[scope].[H1].[key].&[Due]"],
                    kpiDimensions=[dict(name="supplier", label="Supplier",
                                        cubeDimension="[supplier].[H1].[key]")]), 95, 85)
    yield make(HUMIDITY, "Harrisburg outdoor relative humidity", "Location",
               dict(cube="RushWeather", valueType="raw", kpiMeasure="humidity",
                    kpiConditions=["[site].[H1].[key].&[" + WAREHOUSE + "]"],
                    kpiDimensions=[]), 65, 75)


def register():
    path = BI + "/kpi/definitions"
    for spec in definitions():
        key = path + "/" + spec["name"]
        status, existing = request(key, allowed=(404,))
        if status == 404:
            request(path, "POST", spec)
        elif existing.get("name") != spec["name"]:
            raise ServiceError("Unexpected KPI definition")
        if request(key)[1].get("name") != spec["name"]:
            raise ServiceError("KPI readback failed")


def values(name, by_supplier=False):
    suffix = "?expandDimension=supplier" if by_supplier else ""
    body = request(BI + "/kpi/values/" + name + suffix)[1]
    rows = body.get("values", [])
    if not rows or any(x.get("value") is None for x in rows):
        raise ServiceError("No KPI values for " + name)
    return {row.get("label", name): float(row["value"]) for row in rows}


def brief():
    body = request("/rush/brief")[1]
    rates = values(ORDERS, True)
    for supplier in body["suppliers"]:
        rate = rates.get(supplier["id"])
        if rate is None or abs(rate - supplier["rate"]) > 0.06:
            raise ServiceError("Supplier KPI did not reconcile")
        supplier["kpi"] = round(rate, 2)
    return body


def lookup(item):
    return request("/rush/lots?item=" + quote(item, safe=""), allowed=(400, 404))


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
