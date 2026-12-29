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
    assert root.find("dashboards/dashboard[@name='WW35 Drill Up and Down']") is not None
    table = root.find("worksheets/worksheet[@name='Viz']/table")
    sort, = table.findall("view/manual-sort")
    assert sort.get("column").endswith("[none:Category:nk]")
    categories = [json.loads(b.text) for b in sort.findall("dictionary/bucket")]
    assert categories == ["Technology", "Office Supplies", "Furniture"]
    assert table.xpath("./style/style-rule[@element='axis']/format[@attr='display'][@value='false']")
    assert fields["Select Category"].get("value") == '"Office Supplies"'
    assert fields["Level Param"].get("value") == "2"
    assert "FIXED YEAR([Order Date]), [Category]" in formulas["Sales Per Year Per Category"]
    detail = "Sales Per Year Per Category Per Sub Cat"
    assert "FIXED YEAR([Order Date]), [Category], [Sub-Category]" in formulas[detail]
    assert "[Parameters].[Parameter 2] = 2" in formulas["Level"]
    assert "[Sub-Category]" in formulas["Display"]
    assert fields[detail].get("name") in formulas["Display Sales"]
    assert fields["Sales Per Year Per Category"].get("name") in formulas["Display Sales"]
    expected = {
        "Select Category": ("Viz", "Category", "Select Category"),
        "Drill Up or Down": ("Viz", "Max Level", "Level Param"),
    }
    actions = root.findall("actions/edit-parameter-action")
    assert len(actions) == 2
    for action in actions:
        assert action.find("activation").get("type") == "on-select"
        assert action.find("agg-type").get("type") == "attr"
        params = {p.get("name"): p.get("value") for p in action.findall("params/param")}
        source, field, target = expected.pop(action.get("caption"))
        assert action.find("source").get("worksheet") == source
        key = fields[field].get("name")[1:-1] if field in fields else field
        assert f":{key}:" in params["source-field"]
        assert params["target-parameter"] == "[Parameters]." + fields[target].get("name")
    assert not expected

    totals = query('SELECT EXTRACT(YEAR FROM "Order Date"), "Category", SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2')
    leaves = query(
        'SELECT EXTRACT(YEAR FROM "Order Date"), "Category", "Sub-Category", SUM("Sales") '
        'FROM "Extract"."Extract" GROUP BY 1,2,3'
    )
    assert len(totals) == 9 and len(leaves) == 51
    assert round(sum(sales for _, _, sales in totals), 2) == 1812953.36
    for year, category, total in totals:
        detail_total = sum(value for y, c, _, value in leaves if (y, c) == (year, category))
        assert abs(detail_total - total) < 1e-6
    # For each selection, replace that category with its subcategories.
    for selected, marks in zip(categories, (18, 33, 18)):
        visible = [s for _, c, s in totals if c != selected] + [s for _, c, _, s in leaves if c == selected]
        assert len(visible) == marks and round(sum(visible), 2) == 1812953.36
    print("PASS: category order, two parameter actions, 9 annual category totals and 51 details")


if __name__ == "__main__":
    verify()
