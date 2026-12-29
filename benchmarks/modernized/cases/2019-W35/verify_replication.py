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
    # Reject the original SUM(Max Level) source. The 2018 Binders mark
    # contains 500 rows, but the parameter accepts one integer (1 or 2).
    step = fields["Max Level"]
    assert (step.get("role"), step.get("type"), step.get("datatype")) == ("dimension", "ordinal", "integer")
    assert formulas["Max Level"] == "IIF([Parameters].[Parameter 2] = 1, 2, 1)"
    bounds = fields["Level Param"].find("range")
    assert [bounds.get(v) for v in ("min", "max", "granularity")] == ["1", "2", "1"]
    source, = [deps for deps in table.findall("view/datasource-dependencies")
               if deps.get("datasource") != "Parameters"]
    instances = [item for item in source.findall("column-instance") if item.get("column") == step.get("name")]
    assert all(item.get("derivation") in ("None", "Attribute") for item in instances)
    pill, = [item for item in instances if item.get("derivation") == "None"]
    assert (pill.get("derivation"), pill.get("type")) == ("None", "ordinal")
    expected_step = f"[{source.get('datasource')}].{pill.get('name')}"
    marks = table.findall("panes/pane/encodings/lod")
    assert [m.get("column") for m in marks] == [expected_step]
    source_fields = {node.get("caption"): node.find("params/param[@name='source-field']").get("value")
                     for node in root.findall("actions/edit-parameter-action")}
    assert source_fields["Drill Up or Down"] == expected_step
    assert source_fields["Select Category"] == f"[{source.get('datasource')}].[none:Category:nk]"
    assert source_fields["Select Category"] in table.findtext("rows")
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
    binder, = query("""
        SELECT COUNT(*), SUM("Sales") FROM "Extract"."Extract"
        WHERE "Category"='Office Supplies' AND "Sub-Category"='Binders'
          AND EXTRACT(YEAR FROM "Order Date")=2018""")
    assert binder[0] == 500 and abs(binder[1] - 72788.045) < 1e-6
    # A click must supply exactly one distinct target for each collapsed
    # category or expanded sub-category. A second click returns to its start.
    for current, target in ((2, 1), (1, 2)):
        addressing = query(f"""
            SELECT "Category", EXTRACT(YEAR FROM "Order Date"),
                   CASE WHEN {current}=2 THEN "Sub-Category" ELSE '' END AS label,
                   MIN(CASE WHEN {current}=1 THEN 2 ELSE 1 END),
                   MAX(CASE WHEN {current}=1 THEN 2 ELSE 1 END)
            FROM "Extract"."Extract" GROUP BY 1,2,3""")
        assert len(addressing) == (51 if current == 2 else 9)
        assert all(lo == hi == target for _, _, _, lo, hi in addressing)
    print("PASS: category order, two parameter actions, 9 annual category totals and 51 details")


if __name__ == "__main__":
    verify()
