"""Only fields used by Rush Desk. Use SQL projection names in SC_Data, which can differ from REST."""
import csv
from datetime import datetime
from pathlib import Path
from decisions import units

# SQL identifiers are fixed here. CSV cells are always values, never SQL.
MAP = {
    "Location": ("locations", "uid:ID name:Name type:Type city:City stateProvince:State country:Country"),
    "Product": ("products", "uid:ID name:Name type:Type productCategory:Category"),
    "Supplier": ("suppliers", "uid:ID name:Name primaryLocationId:PrimaryLocation"),
    "PurchaseOrder": ("purchaseOrders", "uid:ID supplierId:SupplierId orderStatus:Status "
                      "orderPlacedDate:PlacedDate requestedDeliveryDate:RequestedDeliveryDate shipToLocationId:ShipTo"),
    "PurchaseOrderLine": ("purchaseOrderLines", "uid:ID purchaseOrderId:OrderId lineNumber:lineNumber "
                          "productId:ProductId quantity:Quantity unitOfMeasure:UoM status:Status"),
    "SupplyShipment": ("supplyShipments", "uid:ID supplierId:SupplierId status:Status "
                       "actualTimeOfArrival:DeliveryDate requestedTimeOfArrival:RequestedDeliveryDate "
                       "committedTimeOfArrival:CommittedDeliveryDate destinationLocationId:DestinationId"),
    "SupplyShipmentLine": ("supplyShipmentLines", "uid:ID supplyShipmentId:ShipmentId purchaseOrderId:OrderId "
                           "purchaseOrderLineId:OrderLineId purchaseOrderLineNumber:OrderLineNumber "
                           "lineNumber:lineNumber productId:ProductId quantityShipped:Quantity unitOfMeasure:UoM"),
    "ProductInventory": ("productInventory", "uid:id siteLocationId:LocationId productId:ProductId "
                         "quantity:Quantity quantityUom:UoM expirationDate:ExpirationDate"),
}
FIELDS = {table: dict(pair.split(":") for pair in spec.split()) for table, (_, spec) in MAP.items()}


def read_csv(folder):
    data = {}
    for table, (stem, _) in MAP.items():
        data[table] = []
        with (Path(folder) / (stem + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                obj = {col: row[key] or None for col, key in FIELDS[table].items()}
                for key in ("quantity", "quantityShipped"):
                    if key in obj:
                        obj[key] = units(obj[key])
                for key in ("requestedDeliveryDate", "orderPlacedDate"):
                    if key in obj and obj[key] and len(obj[key]) == 10:
                        obj[key] += " 00:00:00"
                data[table].append(obj)
    return data


def insert_rows(sql, table, rows):
    """Cache by the set of populated columns. Leave absent receipt times unset in SQL."""
    statements = {}
    for ordinal, row in enumerate(rows, 1):
        present = tuple(key for key in FIELDS[table] if row[key] is not None)
        phase = "prepare"
        if present not in statements:
            statements[present] = sql.prepare(
                "INSERT INTO SC_Data." + table + " (" + ",".join(present)
                + ") VALUES (" + ",".join("?" for key in present) + ")")
        phase = "execute"
        statements[present].execute(*(row[key] for key in present))


def verify_receipts(expected, actual):
    """Match every shipment UID to its exact receipt timestamp, including SQL NULL."""
    def times(rows):
        result = {}
        for row in rows:
            stamp = row["actualTimeOfArrival"]
            if row["uid"] in result:
                raise ValueError("Duplicate shipment UID")
            result[row["uid"]] = datetime.fromisoformat(str(stamp)) if stamp else None
        return result

    original, loaded = times(expected), times(actual)
    if original != loaded:
        raise ValueError("Shipment timestamps changed during import")
    pending = sum(t is None for t in loaded.values())
    return {"pending": pending, "received": len(loaded) - pending}


def load(sql, folder):
    data = read_csv(folder)
    for table, rows in data.items():
        before = next(iter(sql.exec("SELECT COUNT(*) FROM SC_Data." + table)))[0]
        if int(before):
            raise ValueError("Use a new CE instance with empty contest tables: " + table)
        insert_rows(sql, table, rows)
        after = next(iter(sql.exec("SELECT COUNT(*) FROM SC_Data." + table)))[0]
        if int(after) != len(rows):
            raise RuntimeError("Row count mismatch: " + table)
    counts = verify_receipts(data["SupplyShipment"], query(sql, "SupplyShipment"))
    if counts != {"pending": 110, "received": 1667}:
        raise ValueError("Unexpected shipment population in fixed snapshot")
    return {x["uid"]: x["expirationDate"] for x in data["ProductInventory"]}


def query(sql, table, item=None, original=None):
    fields = list(FIELDS[table])
    if table == "ProductInventory":
        fields.append("quantityReserved")
    statement = "SELECT " + ",".join(fields) + " FROM SC_Data." + table
    if item is not None:
        statement += " WHERE productId = ?"
    rows = [dict(zip(fields, row)) for row in sql.exec(statement, *(() if item is None else (item,)))]
    if original and table == "ProductInventory":
        for row in rows:
            row["originalExpiry"] = original.get(row["uid"])
    return rows
