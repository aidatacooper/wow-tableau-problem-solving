"""离线检查当前包、数据读取与独立日期筛选预期。"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import validate_against_schema, validate_twb
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "outputs" / "replicated-workbook.twbx"
DASHBOARD = "2022_06_29_WW26_Dynamic_Relative_Date_Filter"
LOCK = HERE / "inputs" / "source-lock.json"
USER = "http://www.tableausoftware.com/xml/user"


def digest(data):
    return sha256(data).hexdigest()


def captions(source):
    return {column.get("caption"): column for column in source.findall("column") if column.get("caption")}


def formula(column):
    return " ".join(column.find("calculation").get("formula").split())


def instance(column, kind):
    return f"[none:{column.get('name')[1:-1]}:{kind}]"


def check_package():
    # acceptance: portable-package
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    assert not lock["source_workbook_used_by_builder"]
    with ZipFile(OUTPUT) as package:
        assert package.testzip() is None
        names = package.namelist()
        assert len(names) == len(set(names)) == 4
        for item in lock["extracted_data"]:
            path = HERE / item["file"]
            data = path.read_bytes()
            assert len(data) == item["bytes"] and digest(data) == item["sha256"]
            assert package.read(path.name) == data
        root = etree.fromstring(package.read("replicated-workbook.twb"))
        assert set(root.xpath('//connection[@class="hyper"]/@dbname')) == set(names) - {"replicated-workbook.twb"}
        assert set(root.xpath('//connection[@class="federated"]/relation/@table')) == {
            "[Extract].[Extract]", "[Extract].[Orders_ECFCA1FB690A41FE803BC071773BA862]",
        }
    assert validate_twb(root) == []
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    return root, schema


def check_workbook(root):
    # acceptance: default-state, date-boundaries, precision-independent, native-interactions
    sources = root.findall("datasources/datasource")
    params = captions(sources[0])
    assert {k: v.get("value") for k, v in params.items()} == {
        "Display precision": '"week"', "Relative unit": '"quarter"', "Relative option": "2",
        "Anchor date": "#2022-12-31#", "Period count": "5",
    }
    assert [(m.get("value"), m.get("alias")) for m in params["Display precision"].findall("members/member")] == [
        (f'"{part.lower()}"', part) for part in ("Day", "Week", "Month", "Quarter", "Year")
    ]
    ref = {key: f"[Parameters].{column.get('name')}" for key, column in params.items()}
    sales, parts, options = sources[1:]
    sales_fields = captions(sales)
    order_date = "[Order Date]"
    assert formula(sales_fields["Display Date"]) == f"DATE(DATETRUNC({ref['Display precision']}, {order_date}))"
    unit = ref["Relative unit"]
    anchor = ref["Anchor date"]
    assert formula(sales_fields["Period Start"]) == f"DATE(DATETRUNC({unit}, {anchor}))"
    assert sales.find("date-options").get("start-of-week") == "sunday"
    start = sales_fields["Period Start"].get("name")
    count = ref["Period count"]

    def shift(amount):
        return f"DATEADD({unit}, {amount}, {start})"

    rules = [(">=", shift(-1), "<", start), (">=", start, "<", shift(1)),
             (">=", shift(1), "<", shift(2)), (">", shift(f"-{count}"), "<=", start),
             (">=", start, "<", shift(count)), (">=", start, "<=", anchor)]
    cases = [f"WHEN {i} THEN {order_date} {lower_op} {lower} AND {order_date} {upper_op} {upper}"
             for i, (lower_op, lower, upper_op, upper) in enumerate(rules, 1)]
    assert formula(sales_fields["Dates To Show"]) == f"CASE {ref['Relative option']} {' '.join(cases)} ELSE FALSE END"
    worksheets = {node.get("name"): node for node in root.findall("worksheets/worksheet")}
    assert set(worksheets) == {"Chart", "Date Part Selector", "Relative Date Selector", "Date Range", "Relative Date Input Display"}
    for sheet_name in ("Chart", "Date Range"):
        selection = worksheets[sheet_name].find("table/view/filter/groupfilter")
        assert selection.get("member") == "true" and selection.get("level") == instance(sales_fields["Dates To Show"], "nk")
    chart = worksheets["Chart"]
    assert chart.find(".//mark").get("class") == "Line"
    assert chart.findtext("table/cols").endswith(instance(sales_fields["Display Date"], "qk"))
    assert chart.findtext("table/rows").endswith("[sum:Sales:qk]")
    ranges = "".join(worksheets["Date Range"].xpath('.//customized-label//run/text()'))
    assert "min:Order Date:" in ranges and "max:Order Date:" in ranges and " to " in ranges
    choice = captions(options)
    choice_column = instance(choice["Selected Relative Date Option"], "nk")
    assert formula(choice["Selected Relative Date Option"]).endswith(f"= {ref['Relative option']}")
    assert formula(captions(parts)["Selected Date Part"]).endswith(f"= {unit}")
    label = formula(choice["Option Label"])
    assert all(text in label for text in ("'Yesterday'", "'Today'", "'Tomorrow'", count, unit))
    summary = worksheets["Relative Date Input Display"].find("table/view/filter/groupfilter")
    assert summary.get("member") == "true" and summary.get("level") == choice_column
    assert worksheets["Relative Date Selector"].find(".//encodings/shape").get("column").endswith(choice_column)
    assert len(root.findall("external/shapes/shape")) == 2

    actions = root.findall("actions/edit-parameter-action")
    assert len(actions) == 2
    for action, sheet_name, source, field, kind, target in zip(actions,
        ("Date Part Selector", "Relative Date Selector"), (parts, options), ("Datepart Lower", "Option Key"),
        ("nk", "ok"), ("Relative unit", "Relative option"), strict=True):
        assert action.find("activation").get("type") == "on-select"
        assert action.find("source").get("worksheet") == sheet_name
        bindings = {p.get("name"): p.get("value") for p in action.findall("params/param")}
        assert bindings["target-parameter"] == ref[target]
        assert bindings["source-field"] == f"[{source.get('name')}].{instance(captions(source)[field], kind)}"
        assert worksheets[sheet_name].find(f'.//encodings/lod[@column="{bindings["source-field"]}"]') is not None

    deselects = root.findall("actions/action")
    assert len(deselects) == 2
    for action, source in zip(deselects, (parts, options), strict=True):
        sheet_name = action.find("source").get("worksheet")
        assert action.find("activation").get("auto-clear") == "true"
        assert action.find('command/param[@name="target"]').get("value") == sheet_name
        assert action.find('command/param[@name="on-empty"]').get("value") == "all"
        link = unquote(action.find("link").get("expression"))
        click_fields = captions(source)
        assert f"{click_fields['Click False'].get('name')}~s0=" in link
        assert f"{click_fields['Click True'].get('name')}~na>" in link
        initial = worksheets[sheet_name].find("table/view/filter/groupfilter")
        assert initial.get("member") == "false" and initial.get(f"{{{USER}}}ui-action-filter") == action.get("name")

    dashboard = root.find(f'dashboards/dashboard[@name="{DASHBOARD}"]')
    zones = dashboard.find("zones")
    panel = zones.find('zone[@hidden-by-user="true"]')
    assert {z.get("name") for z in panel.xpath('.//zone[@name]')} == {"Date Part Selector", "Relative Date Selector", "Date Range"}
    assert {z.get("param"): z.get("mode") for z in panel.findall('.//zone[@type-v2="paramctrl"]')} == {
        ref["Anchor date"]: "datetime", ref["Period count"]: "type_in",
    }
    assert zones.find(f'.//zone[@param="{ref["Display precision"]}"]').get("mode") == "compact"
    button = zones.find("zone/button")
    assert button.get("active-visual-state-index") == "1"
    assert f'zone-ids=[{panel.get("id")}]' in button.findtext("toggle-action")


def truncate(day, unit):
    if unit == "day":
        return day
    if unit == "week":
        return day - timedelta(days=(day.weekday() + 1) % 7)
    stride = {"month": 1, "quarter": 3, "year": 12}[unit]
    return day.replace(month=(day.month - 1) // stride * stride + 1, day=1)


def advance(start, unit, offset):
    if unit in ("day", "week"):
        return start + timedelta(days=offset * (7 if unit == "week" else 1))
    month_offset = offset * {"month": 1, "quarter": 3, "year": 12}[unit]
    years, month_index = divmod(start.month - 1 + month_offset, 12)
    return start.replace(year=start.year + years, month=month_index + 1)


def interval(unit, anchor, option, periods):
    """返回包含两端的日历日期区间。"""
    start = truncate(anchor, unit)
    if option == 4:
        return advance(start, unit, -periods) + timedelta(days=1), start
    if option == 6:
        return start, anchor
    offsets = {1: (-1, 0), 2: (0, 1), 3: (1, 2), 5: (0, periods)}
    low, high = offsets[option]
    return advance(start, unit, low), advance(start, unit, high) - timedelta(days=1)


def source_data():
    lock = json.loads(LOCK.read_text(encoding="utf-8"))["extracted_data"]
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as process:
        for i, item in enumerate(lock):
            with Connection(process.endpoint, str(HERE / item["file"])) as connection:
                tables = connection.catalog.get_table_names("Extract")
                if i == 0:
                    orders = next(t for t in tables if t.name.unescaped.startswith("Orders_"))
                    raw = connection.execute_list_query(f'SELECT "Order Date", "Sales" FROM {orders}')
                elif i == 1:
                    options = connection.execute_list_query(f'SELECT * FROM {tables[0]} ORDER BY "Option ID"')
                    assert options == [[1, "date part", "Last"], [2, "date part", "This"], [3, "date part", "Next"],
                                       [4, "n periods", "Last"], [5, "n periods", "Next"], [6, "to date", "to date"]]
                else:
                    parts = connection.execute_list_query(f'SELECT * FROM {tables[0]}')
                    assert {part[0] for part in parts} == {"Day", "Week", "Month", "Quarter", "Year"}
    # 销售额以四位小数保存，消除 Hyper DOUBLE 的二进制尾差。
    return [(date(day.year, day.month, day.day), Decimal(str(sale)).quantize(Decimal("0.0001")))
            for day, sale in raw]


def check_readings():
    rows = source_data()
    assert len(rows) == 9994 and sum(sale for _, sale in rows) == Decimal("2297200.8603")
    scenarios = [
        # 名称、过滤单位、锚点、选项、N、图表精度、源行、实际首尾日期、未舍入销售额。
        ("default", "quarter", "2022-12-31", 2, 5, "week", 1219, "2022-10-01", "2022-12-30", "280054.067"),
        ("monthly-chart", "quarter", "2022-12-31", 2, 5, "month", 1219, "2022-10-01", "2022-12-30", "280054.067"),
        ("last-quarter", "quarter", "2022-12-31", 1, 5, "week", 903, "2022-07-01", "2022-09-30", "196251.956"),
        ("next-quarter-empty", "quarter", "2022-12-31", 3, 5, "week", 0, None, None, "0"),
        ("last-two-months", "month", "2022-12-15", 4, 2, "day", 779, "2022-10-02", "2022-12-01", "198577.4602"),
        ("next-two-months", "month", "2022-12-15", 5, 2, "day", 462, "2022-12-01", "2022-12-30", "83829.3188"),
        ("next-one-month-from-november", "month", "2022-11-15", 5, 1, "month", 459, "2022-11-01", "2022-11-30", "118447.825"),
        ("next-two-months-from-november", "month", "2022-11-15", 5, 2, "month", 921, "2022-11-01", "2022-12-30", "202277.1438"),
        ("month-to-date", "month", "2022-12-15", 6, 5, "day", 270, "2022-12-01", "2022-12-15", "48302.663"),
        ("yesterday", "day", "2022-12-30", 1, 5, "day", 12, "2022-12-29", "2022-12-29", "2915.534"),
        ("today", "day", "2022-12-30", 2, 5, "day", 7, "2022-12-30", "2022-12-30", "713.79"),
        ("tomorrow-empty", "day", "2022-12-30", 3, 5, "day", 0, None, None, "0"),
        ("anchor-without-orders", "day", "2022-12-31", 2, 5, "day", 0, None, None, "0"),
        ("this-week", "week", "2022-12-31", 2, 5, "day", 67, "2022-12-25", "2022-12-30", "8977.8318"),
        ("this-year", "year", "2022-12-31", 2, 5, "month", 3312, "2022-01-01", "2022-12-30", "733215.2552"),
        ("zero-periods", "month", "2022-12-15", 5, 0, "day", 0, None, None, "0"),
    ]
    results = {}
    for name, unit, anchor, option, periods, precision, count, first, last, sales in scenarios:
        low, high = interval(unit, date.fromisoformat(anchor), option, periods)
        selected = [(day, sale) for day, sale in rows if low <= day <= high]
        dates = sorted(day.isoformat() for day, _ in selected)
        total = sum((sale for _, sale in selected), Decimal(0))
        actual = (len(dates), dates[0] if dates else None, dates[-1] if dates else None, total)
        assert actual == (count, first, last, Decimal(sales)), (name, actual)
        buckets = defaultdict(lambda: Decimal(0))
        for day, sale in selected:
            buckets[truncate(day, precision).isoformat()] += sale
        results[name] = {"calendar_interval": [low.isoformat(), high.isoformat()], "row_count": count,
                         "actual_date_range": [first, last], "sales": str(total),
                         "mark_count": len(buckets), "buckets": {key: str(buckets[key]) for key in sorted(buckets)}}
    default = results["default"]
    assert default["mark_count"] == 14
    assert Decimal(default["buckets"]["2022-09-25"]) == Decimal("2978.466")
    assert Decimal(default["buckets"]["2022-12-25"]) == Decimal("8977.8318")
    assert results["monthly-chart"]["mark_count"] == 3
    return results


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Chart']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Display Date"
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
    workbook, schema = check_package()
    check_workbook(workbook)
    return {"workbook_sha256": digest(OUTPUT.read_bytes()), "source_lock_sha256": digest(LOCK.read_bytes()),
            "cwtwb_version": version("cwtwb"), "cwtwb_path": str(Path(cwtwb.__file__).resolve()),
            "source_channel": "local SDK", "module_sha256": digest(Path(cwtwb.__file__).read_bytes()),
            "gates": {"portable-package": "pass", "structure": "pass", "xsd_version": schema.schema_version,
                      "xsd_strict_errors": schema.errors, "xsd_compatibility_warnings": schema.compatibility_warnings,
                      "source-data-oracle": "pass", "desktop": "pending", "cloud": "pending"},
            "source_data": check_readings()}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
