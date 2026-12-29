"""验证冻结 TWBX 的数据、计算和交互结构，输出可机器读取的证据。"""

import csv
import hashlib
import sys
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import cwtwb
from cwtwb import TWBEditor
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "outputs" / "replicated-workbook.twbx"
YEAR_ORDER = (2022, 2021, 2020, 2019)
START = date(2022, 1, 1)
END = date(2022, 10, 10)
PRECISION = Decimal("0.0001")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_package():
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    spec, = lock["extracted_data"]
    source = HERE / spec["file"]
    assert source.stat().st_size == spec["bytes"]
    assert sha(source.read_bytes()) == spec["sha256"]
    with ZipFile(OUTPUT) as package:
        assert package.testzip() is None
        filename, = [name for name in package.namelist() if name.endswith(".twb")]
        root = ET.fromstring(package.read(filename))
        conn, = [node for node in root.iter("connection") if node.get("class") == "hyper"]
        assert conn.get("authentication") == "auth-none"
        assert Path(conn.get("dbname")).name == conn.get("dbname")
        assert set(package.namelist()) == {filename, conn.get("dbname")}
        assert sha(package.read(conn.get("dbname"))) == spec["sha256"]
        table, = {node.get("table") for node in root.iter("relation")}
        assert table.startswith("[Extract].[Orders_")
    editor = TWBEditor.open_existing(OUTPUT)
    validation = editor.validate_schema()
    assert validation.schema_available and not validation.errors, validation
    for warning in validation.compatibility_warnings:
        assert "referenced-extensions, explain-data" in warning, warning
    return root, source, table.replace("[", '"').replace("]", '"'), spec["sha256"], validation


def check_workbook(root):
    params = {node.get("caption"): node for node in root.findall("./datasources/datasource[@name='Parameters']/column")}
    assert {name: node.get("value") for name, node in params.items()} == {
        "pToday": "#2022-10-10#", "pStartDate": "#2022-01-01#", "pEndDate": "#2022-10-10#",
        "pDatePart": '"month"', "pDateHovered": '""',
    }
    assert {node.get("value") for node in params["pDatePart"].findall("members/member")} == {'"day"', '"week"', '"month"'}
    fields = {node.get("caption"): node for node in root.findall("./datasources/datasource/column") if node.find("calculation") is not None}

    def formula(name):
        return fields[name].find("calculation").get("formula")

    def binding(name):
        return fields[name].get("name").strip("[]")

    def parameter(name):
        return "[Parameters]." + params[name].get("name")

    assert all(part in formula("Date of 1st weekday Per Year") for part in (
        "FIXED", binding("Order Date Year"), binding("Weekday of 1st Day Current Year"), "MIN(IF", "[Order Date]"))
    assert all(part in formula("Baseline Date") for part in ("DATEADD('day'", binding("Days from Date"), binding("First Day Current Year")))
    assert "DATEDIFF('day'" in formula("Days from Date")
    assert parameter("pDatePart") in formula("Date to Plot")
    assert all(part in formula("Date to Plot") for part in ("'week'", "'monday'", "'month'", binding("Baseline Date")))
    assert all(part in formula("Dates to Include") for part in (">=", "<=", parameter("pStartDate"), parameter("pEndDate")))
    assert all(part in formula("Filter On Hover") for part in ("= '' OR", binding("Date to Plot"), parameter("pDateHovered")))
    assert formula("YoY Sales Change").count("LOOKUP(SUM([Sales]), 1)") == 2

    sheets = {node.get("name"): node.find("table") for node in root.findall("./worksheets/worksheet")}
    assert sheets.keys() == {"Trend", "Bar", "CHK:Data"}
    for name, sheet in sheets.items():
        filters = [(node.get("column"), {part.get("member") for part in node.iter("groupfilter")}) for node in sheet.findall("view/filter")]
        assert any(binding("Dates to Include") in column and "true" in {str(member).lower() for member in members} for column, members in filters), name
        assert any(binding("Filter On Hover") in column for column, _ in filters) == (name == "Bar")
    trend = sheets["Trend"]
    assert trend.find("panes/pane/mark").get("class") == "Line"
    assert binding("Date to Plot") + ":qk]" in trend.findtext("cols")
    assert "sum:Sales:qk" in trend.findtext("rows")
    assert any(binding("Order Date Year") in node.get("column") for node in trend.findall("panes/pane/encodings/color"))
    hover_field, = [node.get("column") for node in trend.findall("panes/pane/encodings/lod") if binding("Date to Plot String") in node.get("column")]
    assert "[attr:" in hover_field
    tooltip = " ".join(trend.find("panes/pane/customized-tooltip").itertext())
    assert all(fragment in tooltip for fragment in ("Equalized Date", "Actual Date", "min:Order Date", "sum:Sales"))

    bar = sheets["Bar"]
    assert binding("Order Date Year") in bar.findtext("rows")
    sales, year = bar.findall("panes/pane")
    assert [pane.find("mark").get("class") for pane in (sales, year)] == ["Bar", "GanttBar"]
    sales_axis, year_axis = [pane.get("x-axis-name") for pane in (sales, year)]
    assert sales_axis.endswith("[sum:Sales:qk]") and year_axis.endswith("[Multiple Values]")
    assert bar.findtext("cols") == f"({year_axis} + {sales_axis})"
    assert formula("Year Label Position") == "MIN(0)"
    axis_style = bar.find("style/style-rule[@element='axis']")
    fold, = axis_style.findall("encoding[@attr='space'][@synchronized='true'][@fold='true']")
    assert (fold.get("field"), fold.get("class"), fold.get("scope")) == (sales_axis, "0", "cols")
    assert axis_style.find("format[@attr='render-fold-reversed']").get("value") == "true"
    assert {node.get("field") for node in axis_style.findall("format[@attr='display'][@value='false']")} == {sales_axis, year_axis}
    assert sales.find("style/style-rule[@element='cell']/format[@attr='text-orientation']").get("value") == "0"
    year_style = year.find("style/style-rule[@element='cell']")
    assert year_style.find("format[@attr='text-orientation']").get("value") == "90"
    assert year_style.find("format[@attr='text-align']").get("value") == "right"
    mark = year.find("style/style-rule[@element='mark']")
    assert mark.find("format[@attr='mark-labels-range-field']").get("value") == year_axis
    assert mark.find("format[@attr='mark-labels-range-min']").get("value") == "true"
    assert mark.find("format[@attr='mark-labels-range-max']").get("value") == "false"
    assert binding("Order Date Year") in year.find("encodings/text").get("column")

    def measure_members(sheet):
        filters = [node for node in sheet.findall("view/filter") if node.get("column").endswith("[:Measure Names]")]
        group, = filters
        return {node.get("member").strip('"') for node in group.findall("groupfilter/groupfilter")}

    members = measure_members(bar)
    assert len(members) == 2 and sales_axis in members
    assert any(binding("Year Label Position") in member for member in members)
    yoy_ref, = [node.get("column") for node in sales.findall("encodings/text") if binding("YoY Sales Change") in node.get("column")]
    runs = [node.text for node in sales.findall("customized-label/formatted-text/run")]
    assert [value.strip() for value in runs] == [f"<{sales_axis}>", "Æ", f"<{yoy_ref}>"]
    assert fields["YoY Sales Change"].get("default-format") == '*"(↑ "0.0%")";"(↓ "0.0%")"'
    sort = bar.find("view/shelf-sorts/shelf-sort-v2")
    assert sort.get("direction") == "DESC" and binding("Order Date Year") in sort.get("dimension-to-sort")
    addr = bar.find("view//table-calc[@ordering-type='Field']")
    assert binding("Order Date Year") in addr.get("ordering-field")
    diagnostics = sheets["CHK:Data"]
    assert "[none:Order Date:ok]" in diagnostics.findtext("rows")
    assert all(binding(name) in diagnostics.findtext("rows") for name in (
        "Order Date Year", "Weekday", "Weekday of 1st Day Current Year", "Date of 1st weekday Per Year", "Days from Date", "Baseline Date", "Date to Plot"))
    diagnostic_name = "Daily Aligned Sales Change"
    assert formula(diagnostic_name).count("LOOKUP(SUM([Sales]), -1)") == 2
    diagnostic_instance, = [node for node in diagnostics.findall("view/datasource-dependencies/column-instance")
                            if node.get("column") == fields[diagnostic_name].get("name")]
    order = diagnostic_instance.find("table-calc[@ordering-type='Field']")
    assert [node.get("field").rsplit(".", 1)[-1] for node in order.findall("order")] == [
        "[Order Date]", f"[none:{binding('Weekday')}:nk]",
        *(fields[name].get("name") for name in ("Weekday of 1st Day Current Year", "Date of 1st weekday Per Year", "Baseline Date", "Order Date Year")),
    ]
    assert measure_members(diagnostics) == {sales_axis, f"{sales_axis.rsplit('.', 1)[0]}.{diagnostic_instance.get('name')}"}

    dashboard, = root.findall("dashboards/dashboard")
    assert dashboard.get("name") == "Sales YoY by"
    assert dashboard.find("size").get("maxwidth") == "1150"
    assert dashboard.find("size").get("maxheight") == "600"
    assert {node.get("name") for node in dashboard.findall("zones//zone[@name]")} == {"Trend", "Bar"}
    controls = {node.get("param"): node for node in dashboard.findall("zones//zone[@type-v2='paramctrl']")}
    assert {key: node.get("mode") for key, node in controls.items()} == {
        parameter("pDatePart"): "compact", parameter("pStartDate"): "datetime", parameter("pEndDate"): "datetime",
    }
    title, = [node for node in dashboard.findall("zones//zone[@type-v2='text']")
              if node.findtext("formatted-text/run") == "Current Year Dates in View"]
    start, end = [controls[parameter(name)] for name in ("pStartDate", "pEndDate")]
    assert int(title.get("y")) + int(title.get("h")) < min(int(node.get("y")) for node in (start, end))
    assert int(title.get("x")) <= int(start.get("x"))
    assert int(title.get("x")) + int(title.get("w")) >= int(end.get("x")) + int(end.get("w"))
    highlight, edit = root.findall("actions/*")
    assert highlight.find("activation").attrib == {"auto-clear": "true", "type": "on-hover"}
    assert highlight.find("source").get("worksheet") == "Bar"
    assert highlight.find("command").get("command") == "tsc:brush"
    assert highlight.find("command/param[@name='field-captions']").get("value") == "Order Date Year"
    assert highlight.find("command/param[@name='exclude']").get("value") == "Bar"
    assert edit.tag == "edit-parameter-action" and edit.find("activation").get("type") == "on-hover"
    assert edit.find("source").get("worksheet") == "Trend" and edit.find("agg-type").get("type") == "attr"
    assert edit.find("clear-option").attrib == {"type": "assign-fixed-value", "value": "s:LROOT:"}
    assert edit.find("params/param[@name='source-field']").get("value") == hover_field
    assert edit.find("params/param[@name='target-parameter']").get("value") == parameter("pDateHovered")


def as_date(value):
    return date(value.year, value.month, value.day)


def sales_text(value):
    return str(value.quantize(PRECISION)) if value is not None else None


def read_data(source, table):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as process:
        with Connection(process.endpoint, source) as conn:
            rows = conn.execute_list_query(f'SELECT "Order Date", "Sales" FROM {table}')
    return [(as_date(day), Decimal(str(sales))) for day, sales in rows]


def first_saturdays(rows):
    anchors = {}
    for day, _ in sorted(rows):
        if day.weekday() == START.weekday():
            anchors.setdefault(day.year, day)
    return anchors


def source_values(rows, anchors, start, end):
    actual = defaultdict(Decimal)
    month = defaultdict(Decimal)
    week = defaultdict(Decimal)
    day = defaultdict(Decimal)
    totals = defaultdict(Decimal)
    count = 0
    for actual_day, sales in rows:
        year = actual_day.year
        baseline = START + (actual_day - anchors[year])
        if start <= baseline <= end:
            count += 1
            actual[actual_day] += sales
            month[year, baseline.replace(day=1)] += sales
            week[year, baseline - timedelta(days=baseline.weekday())] += sales
            day[year, baseline] += sales
            totals[year] += sales
    return count, actual, month, week, day, totals


def check_author_days(actual, anchors):
    path = HERE / "evidence/cloud-author-f0f4135cf09c/sheet-2.csv"
    if not path.exists():
        return {"status": "未提供作者导出"}
    aligned = defaultdict(list)
    for day in sorted(actual):
        aligned[START + (day - anchors[day.year])].append(day)
    changes = {}
    for days in aligned.values():
        previous = None
        for day in days:
            sales = actual[day]
            changes[day] = (sales - previous) / abs(previous) if previous else None
            previous = sales
    checked_sales, checked_changes = set(), set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file)
        next(rows)
        for row in rows:
            baseline, anchor, bucket, offset, actual_day = row[:5]
            day = datetime.strptime(actual_day, "%m/%d/%Y").date()
            compare = START + (day - anchors[day.year])
            assert baseline == f"{compare.month}/{compare.day}/{compare.year}"
            assert anchor == f"1/{anchors[day.year].day}/{day.year}"
            assert bucket == f"{compare.month}/1/{compare.year}"
            assert int(offset) == (compare - START).days
            value = Decimal(row[-1].replace(",", "")) if row[-1] else None
            if row[-2] == "Sales":
                assert day not in checked_sales
                assert abs(value - actual[day]) <= Decimal("0.0005")
                checked_sales.add(day)
            else:
                assert "差异 %" in row[-2] and day not in checked_changes
                expected = changes[day]
                if expected is None:
                    assert value is None
                else:
                    assert value is not None and abs(value - expected) <= Decimal("0.000000001")
                checked_changes.add(day)
    assert checked_sales == checked_changes == actual.keys()
    populated = sum(value is not None for value in changes.values())
    assert populated == 653
    return {"status": "独立复算与作者导出一致", "matched_sales_rows": len(checked_sales),
            "matched_change_rows": len(checked_changes), "populated_change_rows": populated,
            "null_change_rows": len(checked_changes) - populated, "sha256": sha(path.read_bytes())}


def check_data(rows):
    assert len(rows) == 9994
    anchors = first_saturdays(rows)
    assert anchors == {year: date(year, 1, day) for year, day in ((2019, 5), (2020, 4), (2021, 2), (2022, 1))}
    count, actual, month, week, day, totals = source_values(rows, anchors, START, END)
    assert (count, len(actual), len(month), len(week), len(day)) == (6594, 935, 40, 168, 935)

    def values(series, bucket):
        return [sales_text(series.get((year, bucket))) for year in YEAR_ORDER]

    total_sales = [sales_text(totals[year]) for year in YEAR_ORDER]
    assert total_sales == ["477359.9172", "403163.0932", "296601.2557", "318057.0129"]
    yoy = {year: (totals[year] / totals[year - 1] - 1) * 100 for year in YEAR_ORDER[:-1]}
    assert [str(value.quantize(Decimal("0.1"))) for value in yoy.values()] == ["18.4", "35.9", "-6.7"]
    september = values(month, date(2022, 9, 1))
    october = values(month, date(2022, 10, 1))
    last_day = values(day, END)
    first_week = values(week, date(2021, 12, 27))
    oct_week = values(week, date(2022, 10, 3))
    assert september == ["87866.6520", "68425.2869", "64656.0340", "80225.9698"]
    assert october == ["24198.7290", "29274.8350", "9638.3925", "11547.4680"]
    assert last_day == ["239.3580", "33.0640", "2390.7580", "4525.4840"]
    assert first_week == ["3561.3820", "2501.7500", "559.7320", "4426.6360"]
    assert oct_week == ["15562.8830", "9108.1030", "6466.8365", "6335.3740"]
    assert all(sales_text(sum(sales for (y, _), sales in month.items() if y == year)) == sales_text(totals[year]) for year in YEAR_ORDER)
    single = source_values(rows, anchors, END, END)
    assert [sales_text(single[-1][year]) for year in YEAR_ORDER] == last_day
    assert source_values(rows, anchors, END, START)[0] == 0
    assert max(baseline for _, baseline in day) == END
    return {
        "year_order": YEAR_ORDER,
        "first_saturday": {year: anchor.isoformat() for year, anchor in anchors.items()},
        "source_rows": len(rows), "default_order_rows": count, "daily_rows": len(actual),
        "trend_marks": {"month": len(month), "week": len(week), "day": len(day)},
        "default_sales": total_sales, "default_yoy_pct": [sales_text(yoy.get(year)) for year in YEAR_ORDER],
        "september_hover_sales": september, "october_hover_sales": october,
        "october_10_day_sales": last_day, "week_of_2021_12_27_sales": first_week, "week_of_2022_10_03_sales": oct_week,
        "october_10_actual_dates": [(anchors[year] + (END - START)).isoformat() for year in YEAR_ORDER],
        "single_day_sales": last_day, "reversed_interval_rows": 0,
        "author_daily_sales_export": check_author_days(actual, anchors),
    }


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Trend']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Date to Plot"
    # The primary data source can share the field caption with a blended source.
    refs = []
    for source in data:
        for col in source.findall("column"):
            if (col.get("caption") or col.get("name").strip("[]")) != field:
                continue
            key = col.get("name")[1:-1]
            prefix = f"[{source.get('name')}]."
            exact = f"{prefix}[none:{key}:qk]"
            if table.findtext("cols") == exact:
                assert col.get("datatype") in ("date", "datetime")
                refs.append((source.get("name"), key, exact))
    assert len(refs) == 1, refs
    source, key, exact = refs[0]
    instances = table.findall(f"view/datasource-dependencies[@datasource='{source}']/column-instance")
    bindings = {
        f"[{source}].{i.get('name')}": i.get("derivation")
        for i in instances if i.get("column") == f"[{key}]" and i.get("type") == "quantitative"
    }
    assert bindings[exact] == "None"
    ref = f"[{source}].[min:{key}:qk]"
    assert bindings[ref] == "Min"
    for pane in panes:
        assert ref in [e.get("column") for e in pane.findall("encodings/tooltip")]
        runs = pane.findall("customized-tooltip/formatted-text/run")
        dates = [r.text for r in runs if r.text and r.text.startswith("<[") and f":{key}:" in r.text]
        assert dates == [f"<{ref}>"], dates


def verify():
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
    root, source, table, source_hash, validation = read_package()
    check_workbook(root)
    data = check_data(read_data(source, table))
    lock_path = HERE / "inputs/source-lock.json"
    source_lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert version("cwtwb") == "0.29.0a4"
    return {
        "week": 41,
        "artifact": "outputs/replicated-workbook.twbx", "sha256": sha(OUTPUT.read_bytes()),
        "cwtwb": {"channel": "local SDK", "version": version("cwtwb"), "import": str(Path(cwtwb.__file__).resolve()),
                  "module_sha256": sha(Path(cwtwb.__file__).read_bytes())},
        "source_hyper_sha256": source_hash,
        "source_lock_sha256": sha(lock_path.read_bytes()),
        "author_workbook_sha256": source_lock["source_workbook"]["sha256"],
        "interpreter": sys.executable,
        "xsd": {"version": validation.schema_version, "strict_valid": validation.valid,
                "errors": validation.errors, "compatibility_warnings": validation.compatibility_warnings},
        "gates": {"package-schema": "SDK 兼容警告" if not validation.valid else "通过",
                  "default-and-boundaries": "通过", "native-configuration": "通过",
                  "desktop": "待验收", "cloud": "待验收", "browser-interactions": "待验收"},
        "source_data": data,
    }


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
