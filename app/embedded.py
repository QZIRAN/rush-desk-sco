"""This module runs inside the SC namespace, never in the dashboard service."""
import json
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

import iris

from decisions import expiration, index, lots, supplier_report, transition, units
from source import FIELDS, load, query

state = iris.cls("Rush.State")


def dump(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False)


def build(cube):
    if not state.Build(cube):
        raise RuntimeError("Cube build failed: " + cube)


def install():
    if state.Fetch("installed") == "yes":
        return {"ready": True}
    original = load(iris.sql, "/rush/data")
    source = {name: query(iris.sql, name, original=original) for name in FIELDS}
    groups, facts = supplier_report(source)
    for key, result in facts.items():
        state.Classify(key, result)
    build("RushOrders")
    products = index(source["Product"])
    # This immutable warehouse close is projected from SC_Data readback. The
    # authenticated web worker needs no direct SQL grants on the vendor tables.
    inventory = {}
    for row in source["ProductInventory"]:
        record = {key: row[key] for key in ("uid", "productId", "siteLocationId", "quantityUom")}
        record.update(quantity=units(row["quantity"]), quantityReserved=units(row["quantityReserved"] or 0),
                      expirationDate=expiration(row["expirationDate"], row.get("originalExpiry")))
        inventory.setdefault(row["productId"], []).append(record)
    state.Put("catalog", dump({k: {"name": v["name"]} for k, v in products.items()}))
    state.Put("inventory", dump(inventory))
    items = []
    for code in sorted(products):
        _, result = lots(code, products, source["ProductInventory"])
        items.append({k: result[k] for k in ("item", "name", "totals", "pick")})
    state.Put("brief", dump(dict(suppliers=groups, items=items, rows={k: len(v) for k, v in source.items()})))
    state.Put("installed", "yes")
    return {"ready": True}


class StationOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def poll(arg):
    old = json.loads(state.Fetch("weather") or "{}")
    if not arg.isdecimal() or len(arg) > 2:
        return 400, {"error": "invalid_step"}
    step = int(arg)
    if step == old.get("step"):
        return 200, old
    if step != old.get("step", -1) + 1 or old.get("last"):
        return 409, {"error": "refresh_required"}
    # The URL and route are fixed. No input can change the destination.
    station = build_opener(ProxyHandler({}), StationOnly())
    with station.open("http://desk:8080/feed/" + str(step), timeout=5) as response:
        event = json.load(response)
    sample, result = transition(old.get("sample"), event, event["clock"])
    if not sample:
        return 400, {"error": result}
    unchanged = sample == old.get("sample")
    current = dict(step=step, clock=event["clock"], sample=sample, action=result,
                   last=event["last"], rejected=unchanged, inputRh=event["rh"],
                   inputTime=event["observed"])
    if not unchanged:
        state.Put("rh", str(sample["rh"]))
        state.Put("risk", "Investigate" if sample["open"] else "Normal")
        build("RushWeather")
    state.Put("weather", dump(current))
    return 200, current


def run(task, arg):
    try:
        if task == "install":
            code, body = 200, install()
        elif task == "brief":
            return "200" + state.Fetch("brief")
        elif task == "lots":
            arg = arg or ""
            catalog = json.loads(state.Fetch("catalog"))
            inventory = json.loads(state.Fetch("inventory"))
            code, body = lots(arg, catalog, inventory.get(arg, []))
        elif task == "weather":
            return "200" + (state.Fetch("weather") or "{}")
        elif task == "poll":
            code, body = poll(arg)
        else:
            return '400{"error":"bad_task"}'
        return str(code) + dump(body)
    except Exception as exc:
        import traceback
        state.Put("failure", traceback.format_exc()[-4000:])
        import re
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        table = next((f.f_locals.get("table") for f, _ in traceback.walk_tb(exc.__traceback__)
                      if f.f_locals.get("table") in FIELDS), "none")
        # Only counters, numeric codes and fixed categories leave the instance.
        ordinal = next((f.f_locals.get("ordinal", 0) for f, _ in traceback.walk_tb(exc.__traceback__)
                        if f.f_code.co_name == "insert_rows"), 0)
        phase = next((f.f_locals.get("phase", "none") for f, _ in traceback.walk_tb(exc.__traceback__)
                      if f.f_code.co_name == "insert_rows"), "none")
        message = str(exc)
        match = re.search(r"(?:SQLCODE[ =:]*|#|(?<![\w-])(?=-\d))(-?\d{1,7})\b", message, re.I)
        reasons = ("constraint", "duplicate", "unique", "foreign", "null", "maxlen",
                   "length", "time", "date", "conversion", "datatype", "invalid", "required")
        reason = next((key for key in reasons if key in message.lower()), "unknown")
        return "500" + dump(dict(error=type(exc).__name__, stage=task, table=table,
                                 code=match[1] if match else "none", row=ordinal, phase=phase, reason=reason,
                                 function=frame.name, line=frame.lineno))
