"""Only fields used by Rush Desk. Column names follow the SCO 2026.1 data API."""
import csv
from pathlib import Path
from decisions import units

# SQL identifiers are fixed here. CSV cells are always values, never SQL.
MAP = {
    "Location": ("locations", "uid:ID locationName:Name type:Type city:City stateProvince:State country:Country"),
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
                         "lotNumber:id quantity:Quantity quantityUom:UoM expirationDate:ExpirationDate"),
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


def load(sql, folder):
    data = read_csv(folder)
    for table, rows in data.items():
        fields = list(FIELDS[table])
        before = next(iter(sql.exec("SELECT COUNT(*) FROM SC_Data." + table)))[0]
        if int(before):
            raise ValueError("Use a new CE instance with empty contest tables: " + table)
        stmt = sql.prepare("INSERT INTO SC_Data." + table + " (" + ",".join(fields)
                           + ") VALUES (" + ",".join("?" for f in fields) + ")")
        for row in rows:
            stmt.execute(*(row[f] for f in fields))
        after = next(iter(sql.exec("SELECT COUNT(*) FROM SC_Data." + table)))[0]
        if int(after) != len(rows):
            raise RuntimeError("Row count mismatch: " + table)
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
