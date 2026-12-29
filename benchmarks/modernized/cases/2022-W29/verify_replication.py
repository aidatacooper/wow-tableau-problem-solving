"""核验已生成的 TWBX、锁定数据、逐期收益和作者默认导出。"""

import csv
from datetime import date, datetime
import hashlib
from importlib.metadata import version
import json
from math import isclose
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
from cwtwb import TWBEditor
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "outputs/replicated-workbook.twbx"
MEASURES = (
    "A: Flows", "B: Start Value", "C: End Value", "D: A+B", "E: C-D",
    "F: E/D", "G: 1+F", "H: Multiply G values", "I:TWR", "J: Latest TWR Value",
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def reference_values(source):
    with TemporaryDirectory(prefix="ww29-hyper-") as log_dir:
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={"log_dir": log_dir, "log_config": ""}) as process:
            with Connection(process.endpoint, source) as connection:
                rows = connection.execute_list_query('''
                    SELECT "Reporting Date", SUM("Flows"), SUM("Start Value"), SUM("End Value"), COUNT(*)
                    FROM "Extract"."Extract" GROUP BY 1 ORDER BY 1
                ''')
    result = {}
    product = 1.0
    for reporting_date, flows, start, end, count in rows:
        assert count == 1 and None not in (reporting_date, flows, start, end)
        day = date.fromisoformat(str(reporting_date))
        base = start + flows
        assert base > 0
        change = end - base
        period_return = change / base
        factor = end / base
        product *= factor
        result[day.isoformat()] = (flows, start, end, base, change, period_return, factor, product, product - 1)
    latest = max(values[-1] for values in result.values())
    return {day: (*values, latest) for day, values in result.items()}


def match_author(values, lock):
    directory = HERE / "evidence" / f"cloud-author-{lock['source_workbook']['sha256'][:12]}"
    receipt_path = directory / "receipt.json"
    if not receipt_path.exists():
        return {"status": "未提供作者 CSV"}
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["sha256"] == lock["source_workbook"]["sha256"]
    table = next(t for t in receipt["tables"].values() if t["name"] == "Data")
    path = HERE / table["path"]
    assert sha256(path.read_bytes()) == table["sha256"]
    found = set()
    max_error = 0.0
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source)
        assert next(reader)[0] == "Reporting Date"
        for raw_date, caption, raw_value in reader:
            day = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
            measure = caption.removeprefix("沿着 Reporting Date 的 ")
            expected = values[day][MEASURES.index(measure)]
            observed = float(raw_value.replace(",", ""))
            assert (day, measure) not in found
            assert isclose(observed, expected, abs_tol=1e-9, rel_tol=1e-13), (day, measure, observed, expected)
            max_error = max(max_error, abs(observed - expected))
            found.add((day, measure))
    assert len(found) == len(values) * len(MEASURES) == table["rows"]
    return {"status": "通过", "cells": len(found), "csv_sha256": table["sha256"], "max_abs_error": max_error}


def verify_structure(workbook, source_hash):
    # portable-package
    with ZipFile(workbook) as package:
        assert package.testzip() is None
        twb, = (name for name in package.namelist() if name.endswith(".twb"))
        root = etree.fromstring(package.read(twb))
        connection, = root.xpath("./datasources//connection[@class='hyper']")
        extract = connection.get("dbname")
        assert not PurePosixPath(extract).is_absolute() and ":" not in extract
        assert set(package.namelist()) == {twb, extract}
        assert sha256(package.read(extract)) == source_hash
    schema = TWBEditor.open_existing(workbook).validate_schema()
    assert schema.schema_available and not schema.errors, schema

    # native-calculations
    datasource, = root.xpath("./datasources/datasource")
    ds = f"[{datasource.get('name')}]."
    fields = {column.get("caption"): column for column in datasource.findall("column") if column.get("caption")}
    base, change, rate, factor, running, cumulative, latest = (fields[measure].get("name") for measure in MEASURES[3:])
    formulas = (
        "SUM([Flows]) + SUM([Start Value])", f"SUM([End Value]) - {base}",
        f"{change} / {base}", f"1 + {rate}", f"{factor} * PREVIOUS_VALUE(1)",
        f"{running} - 1", f"WINDOW_MAX({cumulative})",
    )
    for measure, formula in zip(MEASURES[3:], formulas, strict=True):
        assert fields[measure].find("calculation").get("formula") == formula
    assert fields[MEASURES[8]].get("default-format") == "p0%"
    assert fields[MEASURES[9]].get("default-format") == "p0%"

    def instance(sheet, field):
        value, = sheet.xpath("./table/view/datasource-dependencies/column-instance[@column=$field]", field=field)
        return value

    chart, data = root.xpath("./worksheets/worksheet")
    assert (chart.get("name"), data.get("name")) == ("Chart", "Data")
    for sheet, shelf, suffix in [(chart, "cols", "qk"), (data, "rows", "ok")]:
        assert sheet.findtext(f"table/{shelf}") == ds + f"[none:Reporting Date:{suffix}]"
    for sheet, fields_to_check in [(chart, (cumulative, latest)), (data, (running, cumulative, latest))]:
        for field in fields_to_check:
            steps = instance(sheet, field).findall("table-calc")
            nested = {running} if field == cumulative else {running, cumulative} if field == latest else set()
            assert len(steps) == len(nested) + 1
            assert steps[0].get("field") is None
            assert {step.get("field") for step in steps[1:]} == {ds + name for name in nested}
            if sheet is chart:
                assert all(step.get("ordering-type") == "Field" and step.get("ordering-field") == ds + "[Reporting Date]" for step in steps)
            else:
                assert all(step.get("ordering-type") == "Columns" for step in steps)

    # dashboard-contract
    chart_ref = ds + instance(chart, cumulative).get("name")
    latest_ref = ds + instance(chart, latest).get("name")
    assert chart.findtext("table/rows") == chart_ref
    assert chart.find("table/panes/pane/mark").get("class") == "Line"
    assert chart.find("table/panes/pane/encodings/lod").get("column") == latest_ref
    assert latest_ref in chart.findtext("layout-options/title/formatted-text/run")
    tooltip = chart.xpath("./table/panes/pane/customized-tooltip//run/text()")
    assert f"<{chart_ref}>" in tooltip and f"<{ds}[min:Reporting Date:qk]>" in tooltip
    assert not chart.xpath("./table/view/filter") and not root.xpath("./actions/action")
    assert data.findtext("table/cols") == ds + "[:Measure Names]"
    assert data.find("table/panes/pane/encodings/text").get("column") == ds + "[Multiple Values]"
    assert data.xpath(".//format[@attr='mark-labels-show']/@value") == ["true"]
    measure_members = data.xpath("./table/view/filter//groupfilter[@function='member']/@member")
    physical = ("[Flows]", "[Start Value]", "[End Value]")
    computed = (base, change, rate, factor, running, cumulative, latest)
    assert measure_members == ['"' + ds + instance(data, field).get("name") + '"' for field in (*physical, *computed)]
    aliases = {node.get("key"): node.get("value") for node in datasource.xpath("./column[@name='[:Measure Names]']/aliases/alias")}
    assert aliases == dict(zip(measure_members[:3], MEASURES[:3], strict=True)), aliases
    board, = root.xpath("./dashboards/dashboard[@name='Time-Weighted Return']")
    assert board.find("size").get("maxwidth") == "500"
    assert board.find("size").get("maxheight") == "400"
    assert board.xpath("./zones//zone[@name='Chart']")
    assert board.xpath("./zones//run[contains(@hyperlink,'wow2022_w29')]")
    assert board.xpath("./devicelayouts/devicelayout[@name='Phone']//zone[@name='Chart']/@fixed-size") == ["280"]
    return {"extract_archive_path": extract, "schema_valid": True, "chart": "Chart", "data_sheet": "Data"}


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
    field = "Reporting Date"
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
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    record, = lock["extracted_data"]
    source = HERE / record["file"]
    assert source.stat().st_size == record["bytes"]
    assert sha256(source.read_bytes()) == record["sha256"]
    structure = verify_structure(OUTPUT, record["sha256"])
    values = reference_values(source)

    # source-readings
    dates = list(values)
    months = [date.fromisoformat(day).year * 12 + date.fromisoformat(day).month for day in dates]
    assert len(dates) == 88 and months == list(range(months[0], months[0] + 88))
    assert (dates[0], dates[-1]) == ("2014-09-30", "2021-12-31")
    assert isclose(values[dates[0]][8], -0.007104592736, abs_tol=1e-9)
    assert isclose(values[dates[-1]][8], 1.732774827, abs_tol=1e-9)
    assert values[dates[-1]][8] == values[dates[-1]][9]
    assert f"{values[dates[-1]][9]:.0%}" == "173%"
    for day, expected in {"2016-02-28": 0.353570541, "2020-02-28": 0.987282147}.items():
        assert isclose(values[day][8], expected, abs_tol=1e-9)
    checks = ("portable-package", "native-calculations", "dashboard-contract", "source-readings")
    evidence = {
        "verified_on": date.today().isoformat(),
        "workbook_sha256": sha256(OUTPUT.read_bytes()),
        "locked_extract_sha256": record["sha256"],
        "sdk": {"channel": "local SDK", "version": version("cwtwb"),
                "import_path": cwtwb.__file__, "module_sha256": sha256(Path(cwtwb.__file__).read_bytes())},
        "checks": dict.fromkeys(checks, "通过"),
        "package": structure,
        "author_csv_comparison": match_author(values, lock),
        "expected": {"months": len(dates), "first_date": dates[0], "last_date": dates[-1],
                     "first_twr": values[dates[0]][8], "last_twr": values[dates[-1]][8],
                     "title": "Time-Weighted Return: 173%"},
    }
    path = HERE / "evidence/offline-verification.json"
    path.parent.mkdir(exist_ok=True)
    csv_path = path.with_name("expected-monthly.csv")
    with csv_path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(("Reporting Date", *MEASURES))
        writer.writerows((day, *measurements) for day, measurements in values.items())
    evidence["expected_csv_sha256"] = sha256(csv_path.read_bytes())
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    verify()
