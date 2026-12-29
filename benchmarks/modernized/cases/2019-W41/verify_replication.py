"""Check the packaged workbook and recompute expected values from locked data."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry


HERE = Path(__file__).resolve().parent
PACKAGE = HERE / "outputs" / "replicated-workbook.twbx"


def load_checked():
    lock = json.loads((HERE / "inputs" / "source-lock.json").read_bytes())
    source, = lock["extracted_data"]
    data = HERE / source["file"]
    assert hashlib.sha256(data.read_bytes()).hexdigest() == source["sha256"]
    with ZipFile(PACKAGE) as archive:
        assert archive.testzip() is None
        data_name, = (name for name in archive.namelist() if name.endswith(".hyper"))
        assert hashlib.sha256(archive.read(data_name)).hexdigest() == source["sha256"]
        assert sum(name.endswith(".twb") for name in archive.namelist()) == 1
    root = load_workbook_root(PACKAGE)
    report = validate_against_schema(root)
    assert report.schema_available and not report.errors, report.errors
    return root, data


def verify():
    root, data = load_checked()
    assert root.find("document-format-change-manifest/SortTagCleanup") is not None
    fields = {
        col.get("caption"): col
        for col in root.findall("./datasources/datasource/column")
        if col.get("caption")
    }
    formulas = {
        name: col.find("calculation").get("formula")
        for name, col in fields.items()
        if col.find("calculation") is not None
    }
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as service:
        with Connection(service.endpoint, str(data)) as connection:
            check(root, fields, formulas, connection.execute_list_query)


def check(root, fields, formulas, query):
    table = root.find("worksheets/worksheet[@name='Table']/table")
    widths = table.findall("style/style-rule[@element='header']/format[@attr='width']")
    assert any("Customer Name" in x.get("field", "") and int(x.get("value")) >= 160
               for x in widths), [x.attrib for x in widths]
    sort, = table.findall("view/manual-sort")
    assert sort.get("column").endswith(".[:Measure Names]")
    order = [json.loads(b.text) for b in sort.findall("dictionary/bucket")]
    keys = {col.get("name")[1:-1]: name for name, col in fields.items()}
    observed = []
    for ref in order:
        aggregation, key, kind = ref.rsplit(".[", 1)[1][:-1].split(":")
        assert kind == "qk"
        observed.append((aggregation, keys.get(key, key)))
    assert observed == [("sum", "Sales"), ("sum", "Full Retail Price"), ("usr", "Lost Sales"),
                        ("usr", "Weighted Discount"), ("usr", "Profit Ratio")]
    lost = fields["Lost Sales"].get("name")[1:-1]
    ranking, = table.findall("view/shelf-sorts/shelf-sort-v2")
    assert ranking.get("direction") == "DESC" and lost in ranking.get("measure-to-sort-by")
    assert ranking.get("dimension-to-sort").endswith("[none:Customer Name:nk]")
    assert formulas["Profit Ratio"] == "SUM([Profit])/SUM([Sales])"
    assert "FIXED [Customer Name]" in formulas["Total Customer Sales"]
    assert "MAX(INT([Selected Customer]))" in formulas["Show Selected Customer"]
    assert formulas["Full Retail Price"] == "[Sales]/(1-[Discount])"
    assert fields["Full Retail Price"].get("name") in formulas["Lost Sales"]
    scatter = root.find("worksheets/worksheet[@name='Scatter']/table")
    for sheet, name in ((scatter, "Sales > 500"), (table, "Sales > 500"), (table, "Show Selected Customer")):
        key = fields[name].get("name")[1:-1]
        assert any(key in f.get("column") for f in sheet.findall("view/filter"))
    action, = root.findall("actions/edit-group-action")
    assert action.get("caption") == "Select Customer"
    assert action.find("source").get("worksheet") == "Scatter"
    assert action.find("activation").get("type") == "on-select"
    params = {p.get("name"): p.get("value") for p in action.findall("params/param")}
    assert params["selection-clear-set-option"] == "exclude-all"
    assert params["target-group"].endswith("[Selected Customer]")

    rows = query(
        'SELECT SUM("Sales"), SUM("Sales"/(1-"Discount")), SUM("Profit"), '
        'SUM("Sales"*"Discount"/(1-"Discount")) AS lost '
        'FROM "Extract"."Extract" GROUP BY "Customer Name" '
        'HAVING SUM("Sales") > 500 ORDER BY lost DESC'
    )
    assert len(rows) == 720
    for sales, retail, profit, lost in rows:
        assert sales > 500 and abs((retail - sales) - lost) < 1e-6
        assert abs(lost / retail - (1 - sales / retail)) < 1e-9
    sales, retail, profit, lost = rows[0]
    assert (round(sales, 2), round(lost, 2), round(profit, 2)) == (25043.05, 23928.97, -1980.74)
    print("PASS: five measures in order, set and clear action, 720 customers over 500, max loss 23928.97")


if __name__ == "__main__":
    verify()
