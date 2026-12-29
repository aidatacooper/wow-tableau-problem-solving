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
    from calendar import month_name

    assert {"Viz", "Date Selector", "Pick Time Selector", "Title"} <= {
        sheet.get("name") for sheet in root.findall("worksheets/worksheet")
    }
    assert "DATEADD" in formulas["Start Date Prior Period"]
    assert "DATENAME('month'" in formulas["Month Label"]
    assert fields["Date"].get("value") == "#2019-10-01#"
    assert fields["Time Range"].get("value") == '"LAST 9 MONTHS"'
    assert all(f"LAST {n} MONTHS" in formulas["Time Value"] for n in [3, 6, 9, 12])
    selector = root.find("worksheets/worksheet[@name='Date Selector']/table/view")
    sort, = selector.findall("manual-sort")
    assert fields["Month Label"].get("name")[1:-1] in sort.get("column")
    assert selector.find("shelf-sorts") is None
    expected = {
        "Set Date": ("Date Selector", "Order Date Month", "Date"),
        "Pick Time Range": ("Pick Time Selector", "Pick Time Range", "Time Range"),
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

    rows = query(
        'SELECT EXTRACT(YEAR FROM "Order Date"), EXTRACT(MONTH FROM "Order Date"), '
        'SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2 ORDER BY 1 DESC,2 DESC'
    )
    months = [f"{month_name[int(m)]} {int(y)}" for y, m, _ in rows]
    assert len(months) == 48 and months[0] == "December 2019" and months[-1] == "January 2016"
    assert [json.loads(b.text) for b in sort.findall("dictionary/bucket")] == months
    assert round(sum(s for _, _, s in rows), 2) == 2297200.86
    # Default October 2019 selection compares Feb-Oct 2019 with May 2018-Jan 2019.
    current, prior = query(
        'SELECT SUM(CASE WHEN "Order Date" >= DATE \'2019-02-01\' AND "Order Date" < DATE \'2019-11-01\' '
        'THEN "Sales" END), SUM(CASE WHEN "Order Date" >= DATE \'2018-05-01\' AND "Order Date" < DATE \'2019-02-01\' '
        'THEN "Sales" END) FROM "Extract"."Extract"'
    )[0]
    assert abs(sum(s for _, _, s in rows[2:11]) - current) < 1e-6
    assert abs(sum(s for _, _, s in rows[11:20]) - prior) < 1e-6
    print(f"PASS: 48 months, two parameter actions, 9-month sales {current:.2f} vs {prior:.2f}")


if __name__ == "__main__":
    verify()
