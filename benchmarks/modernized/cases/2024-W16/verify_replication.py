"""Independently derive the regional dashboard's expected data and check package wiring."""

from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from cwtwb.validator import validate_against_schema
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
PRIMARY = HERE / "outputs/replicated-workbook.twbx"


def input_records():
    lock = json.loads((HERE / "inputs/source-lock.json").read_bytes())["extracted_data"]
    entry, = lock
    path = HERE / entry["file"]
    assert sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as process:
        with Connection(process.endpoint, path) as conn:
            rows = conn.execute_list_query('SELECT "Order Date", "Region", "Category", "Sales" FROM "Extract"."Extract"')
    return path, rows


def expected(rows, selected_start, expanded_region):
    monthly = defaultdict(Decimal)
    for date, region, category, sales in rows:
        start = date.year - (date.month < 4)
        if start in (selected_start, selected_start - 1):
            category = category if region == expanded_region else ""
            monthly[start, region, category, date.month] += Decimal(str(sales))
    running = defaultdict(Decimal)
    totals = defaultdict(Decimal)
    end_months = {}
    points = {}
    for key in sorted(monthly, key=lambda key: (*key[:3], (key[3] - 4) % 12)):
        start, region, category, month = key
        panel = region, category
        amount = monthly[key]
        running[start, *panel] += amount
        fiscal_label = f"FY{start}-{(start + 1) % 100:02}"
        points[fiscal_label, *panel, month] = (amount, running[start, *panel])
        if start == selected_start:
            totals[panel] += amount
            end_months[panel] = month
    return points, dict(totals), end_months


def verify():
    extract, rows = input_records()
    fiscal_years = sorted({date.year - (date.month < 4) for date, *_ in rows})
    start = fiscal_years[-1]
    fiscal_label = f"FY{start}-{(start + 1) % 100:02}"
    points, totals, end_months = expected(rows, start, "East")
    assert len(rows) == 10_194 and len(points) == 126, "fiscal-data"
    assert len(totals) == 6 and set(end_months.values()) == {12}, "fiscal-data"
    assert {round(amount) for amount in totals.values()} == {107324, 56789, 60332, 80493, 109264, 206077}
    _, west_totals, _ = expected(rows, start, "West")
    assert {region for region, category in west_totals if category} == {"West"}
    _, collapsed, _ = expected(rows, start, "")
    assert len(collapsed) == 4 and all(not category for _, category in collapsed)
    older_points, _, older_end = expected(rows, start - 1, "East")
    assert len(older_points) == 144 and set(older_end.values()) == {3}
    assert sum(totals.values()) == sum(collapsed.values()) == sum(west_totals.values())

    with ZipFile(PRIMARY) as archive:
        workbook, = [name for name in archive.namelist() if name.endswith(".twb")]
        embedded, = [name for name in archive.namelist() if name.endswith(".hyper")]
        assert Path(embedded).name == extract.name and archive.read(embedded) == extract.read_bytes()
        root = etree.fromstring(archive.read(workbook), etree.XMLParser(resolve_entities=False, no_network=True))
    xsd = validate_against_schema(root)
    assert xsd.schema_available and not xsd.errors, xsd.errors
    dashboard, = root.xpath("./dashboards/dashboard")
    sheet, = root.xpath("./worksheets/worksheet")
    assert dashboard.get("name") == "WW2024 W16 Regional Sales" and sheet.get("name") == "Regional Sales"
    assert dashboard.find("size").get("maxheight") == "750" and dashboard.find("size").get("maxwidth") == "1200"
    assert root.xpath("./windows/window[@class='dashboard' and @maximized='true']/@name") == [dashboard.get("name")]
    table = sheet.find("table")
    assert [pane.find("mark").get("class") for pane in table.findall("panes/pane")] == ["Line", "Line", "Bar", "Area"], "native-layout"
    assert all(field in table.findtext("cols") for field in ("Region To Display", "Category To Display", "Total Label", "Current Year Sales", "mn:Order Date"))
    assert all(field in table.findtext("rows") for field in ("Multiple Values", "YTD Area", "Sales - CY"))
    fold, = table.xpath("./style/style-rule[@element='axis']/encoding[@fold='true' and @synchronized='true']")
    assert "YTD Area" in fold.get("field")
    line, = table.xpath("./panes/pane/reference-line[@scope='per-cell']")
    assert "Sales - CY" in line.get("axis-column") and "Sales - PY" in line.get("value-column")
    assert len(table.xpath("./panes/pane/customized-tooltip")) == 4
    assert root.xpath("./datasources/datasource/column[@name='[Order Date]']/@fiscal-year-start") == ["4"]
    for field in ("Running Sum Sales", "YTD Area", "Last Sales Value"):
        addressed, = table.xpath(".//column-instance[@column=$field]/table-calc[@ordering-field]", field=f"[{field}]")
        assert "mn:Order Date" in addressed.get("ordering-field")
        formula, = root.xpath("./datasources/datasource/column[@name=$field]/calculation/@formula", field=f"[{field}]")
        assert "COUNT([Order Date]) > 0" in formula
        if field == "Last Sales Value":
            assert "ATTR([Is Current Year])" in formula and "MAX([Last Fiscal Panel Date])" in formula
    last_date, = root.xpath("./datasources/datasource/column[@name='[Last Fiscal Panel Date]']/calculation/@formula")
    assert last_date == "{FIXED [FY Start], [Region], [Category To Display] : MAX([Order Date])}"
    period_filter, = table.xpath("./view/filter[contains(@column,'Dates to Display')]/groupfilter")
    assert period_filter.get("member") == "true"
    parameters = root.find("datasources/datasource[@name='Parameters']")
    fy = parameters.find("column[@name='[Selected FY]']")
    assert fy.get("value") == f'"{fiscal_label}"', "controls-wiring"
    assert fiscal_years == list(range(2020, 2025))
    assert not fy.xpath("members|range")
    ds, = root.xpath('./datasources/datasource[column[@name="[FY Display]"]]')
    assert fy.get("source-field") == f"[{ds.get('name')}].[FY Display]"
    assert fy.get("default-value-field") == f"[{ds.get('name')}].[Latest FY]"
    assert ds.xpath('./column[@name="[Latest FY]"]/calculation/@formula') == ["{ FIXED : MAX([FY Display]) }"]
    assert parameters.find("column[@name='[Selected Region]']").get("value") == '"East"'
    assert dashboard.xpath("./zones//zone[@type-v2='paramctrl']/@param") == ["[Parameters].[Selected FY]"]
    control, = dashboard.xpath("./zones//zone[@type-v2='paramctrl']")
    sheet_zone, = dashboard.xpath("./zones//zone[@name='Regional Sales']")
    assert int(control.get("y")) + int(control.get("h")) <= int(sheet_zone.get("y"))
    title = "".join(sheet.xpath("./layout-options/title//run/text()"))
    assert "[Parameters].[Selected FY]" in title and "FY Display Prev Year" in title
    action, = root.xpath("./actions/edit-parameter-action")
    assert action.find("activation").get("type") == "on-select"
    assert action.find("clear-option").get("value") == "s:LROOT:"
    assert action.xpath("./params/param[@name='target-parameter']/@value") == ["[Parameters].[Selected Region]"]
    assert ":Region:" in action.find("params/param[@name='source-field']").get("value")
    print(json.dumps({"result": "pass", "sha256": sha256(PRIMARY.read_bytes()).hexdigest(),
                      "source_rows": len(rows), "default_fy": fiscal_label, "default_regional_months": len(points),
                      "totals": {" / ".join(key).rstrip(" / "): str(value) for key, value in totals.items()},
                      "acceptance": ["fiscal-data", "native-layout", "controls-wiring"]}, ensure_ascii=False))


if __name__ == "__main__":
    verify()
