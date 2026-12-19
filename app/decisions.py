"""Snapshot policies shared by IRIS Embedded Python and the offline tests."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re

DAY = date(2026, 12, 11)
LAST_HOLD = DAY + timedelta(days=21)
WAREHOUSE = "LOC-WARE-001"


def day(value):
    if not value:
        return None
    # Logical IRIS %Date values are days since 1840-12-31.
    if isinstance(value, int) or str(value).isdigit():
        return date(1840, 12, 31) + timedelta(days=int(value))
    return date.fromisoformat(str(value)[:10])


def expiration(value, original=None):
    """Warehouse local ISO timestamp. Restore lost precision only for a date-only column."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date) or str(value).isdigit() or len(str(value)) == 10:
        reference = day(value)
        if original and day(original) == reference:
            return datetime.fromisoformat(original).isoformat()
        return reference.isoformat() + "T00:00:00"
    return datetime.fromisoformat(str(value)).isoformat()


def units(number):
    n = Decimal(str(number))
    if not n.is_finite() or n < 0 or n != int(n):
        raise ValueError("Expected a non-negative whole number of Each")
    return int(n)


def index(rows):
    result = {}
    for row in rows:
        key = row["uid"]
        if not key or key in result:
            raise ValueError("Empty or duplicate source key")
        result[key] = row
    return result


def supplier_report(data):
    orders = index(data["PurchaseOrder"])
    lines = index(data["PurchaseOrderLine"])
    shipments = index(data["SupplyShipment"])
    expected = defaultdict(dict)
    for key, line in lines.items():
        oid = line["purchaseOrderId"]
        if oid not in orders or line["unitOfMeasure"] != "Each":
            raise ValueError("Unmatched PO line or unsupported unit")
        if line["status"] == "Active" and units(line["quantity"]):
            expected[oid][key] = units(line["quantity"])

    receipts = defaultdict(list)
    for x in index(data["SupplyShipmentLine"]).values():
        ship = shipments[x["supplyShipmentId"]]
        key = x["purchaseOrderLineId"]
        line = lines[key]
        oid = line["purchaseOrderId"]
        if (oid != x["purchaseOrderId"] or line["productId"] != x["productId"]
                or orders[oid]["supplierId"] != ship["supplierId"]
                or x["unitOfMeasure"] != "Each"):
            raise ValueError("Inconsistent shipment reference")
        arrived = day(ship["actualTimeOfArrival"])
        if ship["status"] == "Delivered" and arrived and arrived <= DAY:
            receipts[oid].append((arrived, key, units(x["quantityShipped"]), ship["uid"]))

    groups = {}
    for uid, supplier in index(data["Supplier"]).items():
        groups[uid] = dict(id=uid, name=supplier["name"], due=0, onTime=0,
                           late=0, short=0, missing=0, cases=[], openUnits=0)
    facts = {}
    for oid, order in orders.items():
        g = groups[order["supplierId"]]
        due = day(order["requestedDeliveryDate"])
        if (not due or due > DAY or order["orderStatus"].lower() in ("canceled", "cancelled")
                or day(order["orderPlacedDate"]) > DAY
                or order["shipToLocationId"] != WAREHOUSE or not expected[oid]):
            facts[oid] = "Excluded"
            continue
        remaining = expected[oid].copy()
        completed = None
        proof = []
        for when, key, qty, shipid in sorted(receipts[oid]):
            if not qty or not remaining.get(key):
                continue
            remaining[key] = max(0, remaining[key] - qty)
            proof.append(dict(date=str(when), shipment=shipid, item=lines[key]["productId"], units=qty))
            if not any(remaining.values()):
                completed = when
                break
        state = ("onTime" if completed <= due else "late") if completed else (
            "short" if proof else "missing")
        facts[oid] = state
        g["due"] += 1
        g[state] += 1
        if state != "onTime":
            gaps = Counter()
            for key, qty in remaining.items():
                if qty:
                    gaps[lines[key]["productId"]] += qty
            g["openUnits"] += sum(gaps.values())
            g["cases"].append(dict(order=oid, due=str(due), state=state,
                                   completed=str(completed) if completed else None,
                                   days=((completed or DAY) - due).days,
                                   gaps=dict(gaps), receipts=proof))
    for g in groups.values():
        g["rate"] = round(100 * g["onTime"] / g["due"], 2) if g["due"] else None
        g["cases"].sort(key=lambda c: (not c["gaps"], c["due"], c["order"]))
    return sorted(groups.values(), key=lambda g: (-g["openUnits"], g["rate"] is None,
                                                 g["rate"], g["id"])), facts


def lots(code, products, inventory):
    if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,39}", code):
        return 400, {"error": "invalid_item"}
    if code not in products:
        return 404, {"error": "unknown_item", "item": code}
    rows, counts = [], Counter()
    for x in inventory:
        if x["productId"] != code or x["siteLocationId"] != WAREHOUSE:
            continue
        if x["quantityUom"] != "Each":
            raise ValueError("Unsupported inventory unit")
        qty = max(0, units(x["quantity"]) - units(x.get("quantityReserved") or 0))
        stamp = expiration(x["expirationDate"], x.get("originalExpiry"))
        expires = day(stamp)
        if not qty:
            continue
        status = ("undated" if not expires else "expired" if expires < DAY else
                  "hold" if expires <= LAST_HOLD else "eligible")
        counts[status] += qty
        rows.append(dict(lot=x.get("lotNumber") or x["uid"], uid=x["uid"], quantity=qty, expiresAt=stamp,
                         expires=str(expires) if expires else None,
                         days=(expires - DAY).days if expires else None, status=status))
    rows.sort(key=lambda r: (r["expiresAt"] or "9999-12-31", r["lot"], r["uid"]))
    pick = next((row for row in rows if row["status"] == "eligible"), None)
    body = dict(item=code, name=products[code]["name"], warehouse=WAREHOUSE, asOf=str(DAY),
                expiresAfter=str(LAST_HOLD), unit="Each", pick=pick, totals=dict(counts), lots=rows)
    if not pick:
        return 404, dict(body, error="no_eligible_lot" if rows else "out_of_stock")
    return 200, body


def utc(value):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value):
        raise ValueError("Expected ISO timestamp with at most six fractional digits")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Missing time zone")
    return parsed.astimezone(timezone.utc)


def transition(previous, event, clock):
    """One incident per excursion. Only fresh, strictly newer samples can change state."""
    try:
        rh = event["rh"]
        at = utc(event["observed"])
        now = utc(clock)
        if (event["location"] != WAREHOUSE or type(rh) not in (int, float)
                or not 0 <= rh <= 100 or now.date() != DAY or at.date() != DAY):
            raise ValueError("Invalid observation")
    except (KeyError, TypeError, AttributeError, ValueError):
        return previous, "invalid"
    if at > now:
        return previous, "future"
    if now - at > timedelta(minutes=30):
        return previous, "stale"
    if previous and at <= utc(previous["observed"]):
        return previous, "duplicate" if at == utc(previous["observed"]) else "out_of_order"
    prior = (previous or {}).get("open")
    active, action = prior, "monitor"
    if not prior and rh >= 75:
        active, action = at.strftime("RUSH-RH-%Y%m%d-%H%M%S-%f"), "open"
    elif prior and rh <= 65:
        active, action = None, "close"
    elif prior:
        action = "continue"
    return dict(observed=at.isoformat(), rh=rh, open=active, issue=active or prior,
                trend=([*(previous or {}).get("trend", []), rh])[-12:]), action
