"""Recompute the profile from the locked source, independently of the builder.

This checks the packaged model and workbook structure. Desktop loading, Cloud
exports and browser interactions are separate acceptance checks.
"""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
BOOK = CASE / "outputs/replicated-workbook.twbx"
METRICS = ("Sales", "Profit", "Margin", "Orders", "Discounts", "Units")
TABLE = '"Extract"."Extract"'


def display(metric, value):
    if metric in ("Sales", "Profit"):
        return f"${value:,.0f}".replace("$-", "-$")
    if metric in ("Margin", "Discounts"):
        return f"{value:.1%}"
    return format(value.normalize(), "f")


def aggregate(raw, orders):
    # Use fixed-point SQL aggregates to avoid floating-point midpoint drift.
    rows = raw.execute_list_query(f"""
        SELECT "Customer Name", SUM(CAST("Sales" AS NUMERIC(18,8))),
               SUM(CAST("Profit" AS NUMERIC(18,8))), COUNT(DISTINCT "Order ID"),
               SUM(CAST("Discount" AS NUMERIC(18,8))), COUNT(*), SUM("Quantity")
        FROM {orders} GROUP BY 1
    """)
    values = {
        name: (
            sales,
            profit,
            profit / sales,
            Decimal(count),
            discounts / lines,
            Decimal(units),
        )
        for name, sales, profit, count, discounts, lines, units in rows
    }
    assert len(values) == 800
    cards = defaultdict(list)
    for i, key in enumerate(METRICS):
        series = sorted(v[i] for v in values.values())
        median = (series[399] + series[400]) / 2
        # Alphabetical priority among ties gives one ordinal per customer.
        groups = defaultdict(list)
        for name, data in values.items():
            groups[round(data[i], 10)].append(name)
        rank = 0
        for bucket in sorted(groups, reverse=True):
            for name in sorted(groups[bucket]):
                rank += 1
                cards[name].extend(
                    (
                        display(key, values[name][i]),
                        f"#{rank} of 800",
                        "Total Median: " + display(key, median),
                    )
                )
    overall = sum(v[1] for v in values.values()) / sum(v[0] for v in values.values())
    return values, cards, overall


def business(raw, built):
    tables = raw.catalog.get_table_names("Extract")
    (orders,) = [t for t in tables if "Orders_" in str(t)]
    (returns,) = [t for t in tables if "Returns_" in str(t)]
    values, cards, overall = aggregate(raw, orders)
    returned = {
        row[0]
        for row in raw.execute_list_query(
            f"""SELECT "Order ID" FROM {returns} WHERE "Returned" = 'Yes'"""
        )
    }
    ids, segments, dates = (defaultdict(set) for _ in range(3))
    expected = Counter()
    for (
        name,
        cid,
        seg,
        order,
        day,
        city,
        state,
        ship,
        sub,
        sale,
        profit,
    ) in raw.execute_list_query(f"""
            SELECT "Customer Name", "Customer ID", "Segment", "Order ID", "Order Date",
                   "City", "State/Province", "Ship Mode", "Sub-Category", "Sales", "Profit"
            FROM {orders}"""):
        ids[name].add(cid)
        segments[name].add(seg)
        dates[name].add(day.to_date())
        flag = "Yes" if order in returned else "No"
        expected[
            name,
            order,
            day.to_date(),
            f"{city}, {state}",
            ship,
            flag,
            sub,
            round(sale, 8),
            round(profit, 8),
        ] += 1
    assert expected.total() == 10194
    assert len({r[1] for r in expected}) == 5111
    assert sum(map(len, ids.values())) == 804
    assert sum(map(len, dates.values())) == 5066
    shares = {
        (name, sub): f"{amount / values[name][0]:.1%}"
        for name, sub, amount in raw.execute_list_query(f"""SELECT "Customer Name", "Sub-Category",
                  SUM(CAST("Sales" AS NUMERIC(18,8))) FROM {orders} GROUP BY 1, 2""")
    }
    assert len(shares) == 6014
    actual = Counter()
    for (
        name,
        order,
        day,
        label,
        location,
        mode,
        flag,
        sub,
        sales,
        profit,
        share,
        mark,
    ) in built.execute_list_query(f"""SELECT "Customer", "Order ID", "Day", "Order Date",
                "Ship To", "Ship Mode", "Returned", "Subcategory", "Revenue", "Earnings",
                "Share", "Point" FROM {TABLE}"""):
        assert mark == 1 and day.to_date().strftime("%m/%d/%Y") == label, order
        assert share == shares[name, sub], (name, sub, share, shares[name, sub])
        actual[
            name,
            order,
            day.to_date(),
            location,
            mode,
            flag,
            sub,
            round(sales, 8),
            round(profit, 8),
        ] += 1
    assert actual == expected, (
        list((expected - actual).items())[:1],
        list((actual - expected).items())[:1],
    )

    fields = ", ".join(
        f'"{key}{suffix}"' for key in METRICS for suffix in ("Value", "Rank", "Median")
    )
    profiles = built.execute_list_query(
        f'SELECT DISTINCT "Customer", "Heading", "Info", "GlobalMargin", {fields} FROM {TABLE}'
    )
    assert len(profiles) == 800
    for name, heading, info, global_margin, *observed in profiles:
        assert heading == "Customer Profile for: " + name
        period = f"{min(dates[name]):%Y-%m} - {max(dates[name]):%Y-%m}"
        assert info == " | ".join(
            (
                " / ".join(sorted(ids[name])),
                "Segment: " + " / ".join(sorted(segments[name])),
                period,
            )
        ), (name, info)
        assert global_margin.endswith(f"{overall:.1%}"), global_margin
        wanted = cards[name]
        for i, (got, want) in enumerate(zip(observed, wanted, strict=True)):
            assert got == want, (name, METRICS[i // 3], got, want)
    return set(values)


def structure(root, customers):
    dashboard = root.find('./dashboards/dashboard[@name="Profile"]')
    size = dashboard.find("size")
    assert all(
        size.get(k + "width") == "1300" and size.get(k + "height") == "1000"
        for k in ("min", "max")
    )
    assert (
        root.find(".//add-in") is None
        and root.find('.//mark[@class="VizExtension"]') is None
    )
    for calc in root.iter("calculation"):
        assert "{" not in calc.get("formula", ""), "Unexpected LOD expression"
    param = root.find(
        './datasources/datasource[@name="Parameters"]/column[@caption="Select a Customer"]'
    )
    assert param.get("value") == '"Sean Miller"'
    assert Counter(m.get("value") for m in param.findall("members/member")) == Counter(
        f'"{name}"' for name in customers
    )
    control = dashboard.find('.//zone[@type-v2="paramctrl"]')
    assert control.get("mode") == "compact" and control.get(
        "param"
    ) == "[Parameters]." + param.get("name")
    selected = root.find('./datasources/datasource/column[@caption="Selected"]')
    formula = selected.find("calculation").get("formula")
    assert "[Customer]" in formula and control.get("param") in formula
    token = ":" + selected.get("name")[1:-1] + ":"
    sheets = {
        sheet.get("name"): sheet for sheet in root.findall("./worksheets/worksheet")
    }
    visible = {
        zone.get("name")
        for zone in dashboard.iter("zone")
        if zone.get("name") in sheets
    }
    assert (
        set(METRICS)
        | {"Timeline", "Treemap", "Order Detail", "Customer Details", "Customer Info"}
        <= visible
    )
    for name in visible:
        sheet = sheets[name]
        assert any(
            member.get("member") == '"Yes"'
            for node in sheet.iter("filter")
            if token in node.get("column", "")
            for member in node.iter("groupfilter")
        ), name
    for key in METRICS:
        labels = "".join(sheets[key].itertext())
        assert all(key + suffix in labels for suffix in ("Value", "Rank", "Median")), (
            key
        )
    assert "[none:Day:qk]" in sheets["Timeline"].findtext("table/cols")
    assert sheets["Timeline"].find('.//mark[@class="Circle"]') is not None
    tree = sheets["Treemap"].find(".//encodings")
    assert tree.find("color").get("column").endswith("[sum:Earnings:qk]")
    assert tree.find("size").get("column").endswith("[sum:Revenue:qk]")
    assert "Subcategory" in "".join(sheets["Treemap"].itertext())
    assert "[:Measure Names]" in sheets["Order Detail"].findtext("table/cols")
    order = ET.tostring(sheets["Order Detail"], encoding="unicode")
    assert all(
        key in order
        for key in (
            "Order ID",
            "Order Date",
            "Ship To",
            "Ship Mode",
            "Returned",
            "Revenue",
            "Earnings",
        )
    )


def verify():
    if not __debug__:
        raise RuntimeError("Run without -O to enable verification assertions")
    (source,) = json.loads((CASE / "inputs/source-lock.json").read_bytes())[
        "extracted_data"
    ]
    data = (CASE / source["file"]).read_bytes()
    assert sha256(data).hexdigest() == source["sha256"]
    result = validate_against_schema(load_workbook_root(BOOK))
    assert result.schema_available and not result.errors, result.errors
    with TemporaryDirectory() as tmp, ZipFile(BOOK) as archive:
        assert archive.testzip() is None
        root = ET.fromstring(archive.read("replicated-workbook.twb"))
        model = archive.extract("model.hyper", tmp)
        raw_path = Path(tmp) / "input.hyper"
        raw_path.write_bytes(data)
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as hp:
            with (
                Connection(hp.endpoint, str(raw_path)) as raw,
                Connection(hp.endpoint, model) as built,
            ):
                customers = business(raw, built)
        structure(root, customers)
    print(
        "PASS | XSD, native controls, no LOD | 800 customers, 4800 KPI triples, "
        "10194 lines, 5111 orders, 5066 customer-days, 6014 customer-subcategories"
    )


if __name__ == "__main__":
    verify()
