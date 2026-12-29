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
    assert root.find("dashboards/dashboard[@name='WW37 Rounded Bar Chart']") is not None
    table = root.find("worksheets/worksheet[@name='Viz']/table")
    sort, = table.findall("view/manual-sort")
    assert sort.get("column").endswith(".[:Measure Names]")
    order = [json.loads(b.text) for b in sort.findall("dictionary/bucket")]
    keys = {col.get("name")[1:-1]: name for name, col in fields.items()}
    observed = []
    for ref in order:
        aggregation, key, kind = ref.rsplit(".[", 1)[1][:-1].split(":")
        assert kind == "qk"
        observed.append((aggregation, keys.get(key, key)))
    assert observed == [("usr", "Region % of Sales"), ("min", "Rounded Bar Start"), ("min", "Full Bar")]
    assert formulas["Rounded Bar Start"] == "0" and formulas["Full Bar"] == "1"
    assert "[Parameters].[Parameter 1]" in formulas["Region Sales"]
    assert formulas["Region % of Sales"] == f'SUM({fields["Region Sales"].get("name")}) / SUM([Sales])'
    assert table.findtext("cols").count("[Multiple Values]") == 2
    assert table.xpath("./style/style-rule[@element='axis']/encoding[@fold='true'][@synchronized='true'][@class='1']")
    assert table.xpath("./style/style-rule[@element='axis']/encoding[@min='-0.01'][@class='0']")
    panes = table.findall("panes/pane")
    assert [p.find("mark").get("class") for p in panes] == ["Automatic", "Bar", "Circle"]
    for i, pane in enumerate(panes[1:]):
        assert pane.get("x-index") == str(i) and pane.get("x-axis-name").endswith("[Multiple Values]")
        assert pane.find("encodings/color").get("column") == sort.get("column")
    assert panes[1].xpath("./style/style-rule[@element='cell']/format[@attr='text-align'][@value='right']")
    assert fields["LABEL: % Sales"].get("name")[1:-1] in panes[1].find("encodings/text").get("column")
    palette = root.xpath('./datasources//encoding[@field="[:Measure Names]"]/map')
    assert [(json.loads(m.findtext("bucket")), m.get("to")) for m in palette] == list(
        zip(order, ["#ed7370", "#ed7370", "#d3d3d3"])
    )
    regions = [json.loads(m.get("value")) for m in fields["Region Param"].findall("members/member")]
    assert regions == ["Central", "East", "South", "West"]
    assert fields["Region Param"].get("value") == '"East"'
    data = query(
        'SELECT "Region", "Sub-Category", SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2'
    )
    totals = query('SELECT "Sub-Category", SUM("Sales") FROM "Extract"."Extract" GROUP BY 1')
    assert len(data) == 68 and len(totals) == 17
    for item, total in totals:
        shares = [s / total for r, sub, s in data if sub == item]
        assert len(shares) == 4 and all(0 <= x <= 1 for x in shares)
        assert abs(sum(shares) - 1) < 1e-9
    for region, expected in zip(regions, (501239.8908, 678781.2400, 391721.9050, 725457.8245)):
        assert abs(sum(s for r, _, s in data if r == region) - expected) < 1e-6
    print("PASS: synchronized bar and cap, measure order and colors, 68 regional sales shares")


if __name__ == "__main__":
    verify()
