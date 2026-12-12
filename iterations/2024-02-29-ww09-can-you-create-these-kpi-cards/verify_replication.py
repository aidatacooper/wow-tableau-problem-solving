"""Verify workbook wiring and independently recompute WW09 results from its Hyper lock."""

import argparse
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
METRICS = ("Sales", "Profit", "Quantity")
DEFAULT = "P12 Y2022/23"
DASHBOARD = "2024_02_28_WW09_KPI_Cards_Table_Calcs"


def digest(data):
    return sha256(data).hexdigest()


def source_totals():
    lock = json.loads((CASE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    item, = lock["extracted_data"]
    extract = CASE / item["file"]
    content = extract.read_bytes()
    assert len(content) == item["bytes"] and digest(content) == item["sha256"], "locked-data"
    totals = defaultdict(lambda: [Decimal(0), Decimal(0), Decimal(0)])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as hyper:
        with Connection(hyper.endpoint, str(extract)) as connection:
            rows = connection.execute_list_query('SELECT "Period", "Sales", "Profit", "Quantity" FROM "Extract"."Extract"')
    for period, *values in rows:
        for index, value in enumerate(values):
            totals[period][index] += Decimal(str(value))
    assert len(rows) == len(totals) == 12, "locked-data"
    assert set(totals) == {f"P{n} Y2022/23" for n in range(1, 13)}, "period-domain"
    return dict(totals), content


def expected_periods(totals):
    def fiscal_sort(period):
        month, fiscal_year = re.fullmatch(r"P(\d+) Y(\d{4}/\d{2})", period).groups()
        return fiscal_year, int(month)

    period_order = sorted(totals, key=fiscal_sort)
    expected = {}
    for index, period in enumerate(period_order):
        previous = period_order[index - 1] if index else None
        result = {}
        for metric, value, prior in zip(METRICS, totals[period], totals[previous] if previous else [None] * 3, strict=True):
            difference = (value - prior) / prior if prior else None
            result[metric] = {"current": value, "previous": prior, "difference": difference,
                              "arrow": None if difference is None else ("▲" if difference >= 0 else "▼")}
        expected[period] = {"previous_period": previous, "metrics": result}
    return expected


def verify(workbook):
    totals, content = source_totals()
    expected = expected_periods(totals)
    assert [str(expected[DEFAULT]["metrics"][metric]["current"]) for metric in METRICS] == ["85175.0328", "8655.8269", "1820"], "default-kpis"
    assert [str(expected[DEFAULT]["metrics"][metric]["previous"]) for metric in METRICS] == ["118454.505", "9692.1037", "1842"], "default-kpis"
    assert [f'{expected[DEFAULT]["metrics"][metric]["difference"]:.1%}' for metric in METRICS] == ["-28.1%", "-10.7%", "-1.2%"], "default-kpis"
    assert expected["P10 Y2022/23"]["previous_period"] == "P9 Y2022/23" and expected["P1 Y2022/23"]["previous_period"] is None, "period-domain"
    assert {item["arrow"] for entry in expected.values() for item in entry["metrics"].values()} == {None, "▲", "▼"}, "period-domain"

    with ZipFile(workbook) as package:
        assert package.testzip() is None, "locked-data"
        data, = [name for name in package.namelist() if name.endswith(".hyper")]
        twb, = [name for name in package.namelist() if name.endswith(".twb")]
        assert package.read(data) == content, "locked-data"
        twb_content = package.read(twb)
        root = ET.fromstring(twb_content)
    datasource, = root.findall("./datasources/datasource/connection/..")
    connection = datasource.find(".//connection[@class='hyper']")
    assert connection.get("dbname") == data and connection.get("schema") == "Extract", "locked-data"
    parameters = root.find("./datasources/datasource[@name='Parameters']")
    parameter, = parameters.findall("./column")
    assert parameter.get("value") == json.dumps(DEFAULT) and parameter.get("param-domain-type") == "list", "period-domain"
    assert [json.loads(node.get("value")) for node in parameter.findall(".//member")] == list(expected), "period-domain"

    calculations = {node.get("caption"): node for node in datasource.findall("./column") if node.find("calculation") is not None}
    names = {node.get("name"): f"[{label}]" for label, node in calculations.items()}
    names[parameter.get("name")] = "[pSelectedPeriod]"

    def formula(label):
        value = calculations[label].find("calculation").get("formula")
        return re.sub(r"\[[^\]]+\]", lambda match: names.get(match[0], match[0]), value)

    param = "[Parameters].[pSelectedPeriod]"
    assert formula("Selected Period") == f"MIN(IF [Period] = {param} THEN [Period] END)", "period-domain"
    assert formula("Previous Key") == (f"'P' + STR(INT(MID({param}, 2, FIND({param}, ' ') - 2)) - 1) "
                                        f"+ MID({param}, FIND({param}, ' '))"), "period-domain"
    assert formula("Previous Period") == "MIN(IF [Period] = [Previous Key] THEN [Period] END)", "period-domain"

    dashboard, = root.findall("./dashboards/dashboard")
    size = dashboard.find("size")
    assert dashboard.get("name") == DASHBOARD and size.attrib == {"maxheight": "300", "maxwidth": "600", "minheight": "300", "minwidth": "600", "sizing-mode": "fixed"}, "dashboard-wiring"
    window = root.find(f"./windows/window[@name='{DASHBOARD}']")
    assert window.get("maximized") == "true", "dashboard-wiring"
    control, = dashboard.findall(".//zone[@type-v2='paramctrl']")
    assert control.get("mode") == "compact" and control.get("param") == f"[Parameters].{parameter.get('name')}", "dashboard-wiring"
    card_zones = [zone for zone in dashboard.findall(".//zone") if zone.get("name") in METRICS]
    assert [zone.get("name") for zone in sorted(card_zones, key=lambda zone: int(zone.get("x")))] == list(METRICS), "dashboard-wiring"
    assert {zone.get("show-title") for zone in card_zones} == {"false"}, "dashboard-wiring"

    def refs(sheet, xpath):
        instances = {}
        for node in sheet.findall(".//column-instance"):
            column = node.get("column")
            instances[node.get("name")] = names.get(column, column).strip("[]")
        return {instances[token] for node in sheet.findall(xpath)
                for token in re.findall(r"\.(\[[a-z]+:[^\]]+\])",
                                        node.text or node.get("member") or node.get("column", ""))}

    sheets = {sheet.get("name"): sheet for sheet in root.findall("./worksheets/worksheet")}
    kpi_fields = {f"{prefix} {metric}{suffix}" for metric in METRICS
                  for prefix, suffix in (("Curr", ""), ("Prev", ""), ("Diff", " %"))}
    for metric in METRICS:
        assert formula(f"Curr {metric}") == f"SUM(IF [Period] = {param} THEN [{metric}] END)", "default-kpis"
        assert formula(f"Prev {metric}") == f"SUM(IF [Period] = [Previous Key] THEN [{metric}] END)", "default-kpis"
        assert formula(f"Diff {metric} %") == f"IF [Prev {metric}] <> 0 THEN ([Curr {metric}] - [Prev {metric}]) / [Prev {metric}] END", "default-kpis"
        assert formula(f"{metric} Up") == f"IF [Diff {metric} %] >= 0 THEN '▲' ELSE '' END", "default-kpis"
        assert formula(f"{metric} Down") == f"IF [Diff {metric} %] < 0 THEN '▼' ELSE '' END", "default-kpis"
        assert "No prior period" in formula(f"{metric} Comparison"), "default-kpis"
        sheet = sheets[metric]
        assert sheet.find(".//mark").get("class") == "Text" and not sheet.findall(".//filter"), "dashboard-wiring"
        assert refs(sheet, ".//customized-label/formatted-text/run") == {f"Curr {metric}", f"Prev {metric}", f"Diff {metric} %", f"{metric} Up", f"{metric} Down", f"{metric} Comparison"}, "dashboard-wiring"
        assert refs(sheet, ".//customized-tooltip/formatted-text/run") == {"Selected Period", "Previous Period", *kpi_fields}, "dashboard-wiring"
    measure_filter = ".//groupfilter[@function='member']"
    assert refs(sheets["Data"], measure_filter) == set(METRICS), "audit-views"
    assert refs(sheets["Data - Filtered"], measure_filter) == kpi_fields, "audit-views"
    return {"twbx_sha256": digest(workbook.read_bytes()), "package_twb_sha256": digest(twb_content),
            "locked_hyper_sha256": digest(content), "period_count": len(totals), "default": expected[DEFAULT],
            "all_periods": expected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", type=Path, default=CASE / "outputs/replicated-workbook.twbx")
    args = parser.parse_args()
    print(json.dumps(verify(args.workbook), default=str, ensure_ascii=False, indent=2))
