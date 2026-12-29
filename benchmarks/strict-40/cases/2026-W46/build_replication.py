"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import (
    Connection,
    CreateMode,
    HyperProcess,
    Inserter,
    SqlType,
    TableDefinition,
    TableName,
    Telemetry,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs/replicated-workbook.twbx"


def extract(source, target, fields, records):
    types = {
        "s": SqlType.text(),
        "d": SqlType.date(),
        "n": SqlType.double(),
        "i": SqlType.big_int(),
    }
    table = TableDefinition(
        TableName("Extract", "Extract"),
        [TableDefinition.Column(k, types[t]) for k, t in fields],
    )
    with Connection(
        source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE
    ) as dest:
        dest.catalog.create_schema("Extract")
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(
        type=kind,
        absolute=dict(
            x=round(100000 * x / W),
            y=round(100000 * y / H),
            w=round(100000 * w / W),
            h=round(100000 * h / H),
        ),
        **opts,
    )


def text(title, x, y, w, h, size=12, color="#253342"):
    return zone("text", x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone("worksheet", x, y, w, h, name=name, show_title=False, fit="entire")


def dashboard(e, zones):
    e.add_dashboard(
        DASH, W, H, layout=dict(type="container", direction="floating", children=zones)
    )
    e.set_active_dashboard(DASH)


def build():
    (lock,) = json.loads((ROOT / "inputs/source-lock.json").read_bytes())[
        "extracted_data"
    ]
    path = ROOT / lock["file"]
    if sha256(path.read_bytes()).hexdigest() != lock["sha256"]:
        raise ValueError("Input checksum changed")
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / "model.hyper"
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor("")
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 800, 800, "Monthly Sales"
CATEGORIES = {
    "Furniture": "#88bbef",
    "Office Supplies": "#bb98ee",
    "Technology": "#64d6d2",
}


def model(hp, db, target):
    totals = defaultdict(dict)
    for year, month, cat, sales in db.execute_list_query(
        'SELECT EXTRACT(YEAR FROM "Order Date"),EXTRACT(MONTH FROM "Order Date"),"Category",SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2,3'
    ):
        totals[int(year), int(month)][cat] = sales
    records = []
    for (year, month), categories in sorted(totals.items()):
        for i, cat in enumerate(CATEGORIES):
            records.append(
                (
                    str(year),
                    date(year, month, 1).strftime("%b %y"),
                    date(year, month, 1) + timedelta(days=(i - 1) * 7),
                    cat,
                    categories[cat],
                    sum(categories.values()) / 3 if i == 1 else None,
                    year * 12 + month if i == 1 else None,
                )
            )
    extract(
        hp,
        target,
        [
            ("Year", "s"), ("Reporting month", "s"),
            ("Month", "d"),
            ("Category", "s"),
            ("Sales", "n"),
            ("Average", "n"),
            ("Order", "i"),
        ],
        records,
    )


def render(e):
    e.set_field_format("Month", "*mmm yy")
    e.set_field_format("Sales", "n#,##0.000")
    e.add_worksheet("Clusters")
    e.configure_layered_chart(
        "Clusters",
        columns=["EXACTDATE(Month)"],
        rows=["SUM(Sales)", "SUM(Average)"],
        panes=[
            dict(
                axis="SUM(Sales)",
                mark_type="Bar", tooltip=["Reporting month"],
                color="Category",
                color_map=CATEGORIES,
                mark_style={
                    "size": "0.94",
                    "has-stroke": "true",
                    "stroke-color": "#455065",
                },
            ),
            dict(
                axis="SUM(Average)",
                mark_type="Line", tooltip=["Reporting month"],
                path="MIN(Order)",
                mark_style={
                    "mark-color": "#181818",
                    "size": "0.87",
                    "mark-markers-mode": "all",
                    "line-interpolation": "linear",
                },
            ),
        ],
        filters=[dict(column="Year", values=["2026"], ui_domain="database")],
    )
    for pane, field in enumerate(("Sales", "Average")):
        parts=[dict(text="Month: "),dict(field="Reporting month")]
        if not pane:parts.extend([dict(text="\nCategory: "),dict(field="Category")])
        parts.extend([dict(text="\n"+field+": "),dict(field=f"SUM({field})")])
        e.configure_custom_tooltip("Clusters",parts,pane_index=pane)
    e.configure_worksheet_style(
        "Clusters",
        hide_table_dividers=True,
        hide_zeroline=True,
        label_formats=[
            dict(field="EXACTDATE(Month)", attr="text-format", value="*mmm yy"),
            dict(field="SUM(Sales)", attr="text-format", value="n#,##0, K"),
        ],
        axis_style={
            "per_field": [
                dict(field="SUM(Average)", scope="rows", attr="display", value="false"),
                dict(
                    field="EXACTDATE(Month)", scope="cols", attr="title", value="Month"
                ),
            ]
        },
    )
    dashboard(
        e,
        [
            text("Can you build a clustered bar chart?", 144, 12, 620, 50, 19),
            *[
                text("■  " + k, 18 + i * 175, 76, 175, 38, 13, col)
                for i, (k, col) in enumerate(CATEGORIES.items())
            ],
            zone(
                "filter",
                590,
                59,
                193,
                68,
                worksheet="Clusters",
                field="Year",
                mode="checkdropdown",
                values="database",
            ),
            sheet("Clusters", 10, 130, 778, 610),
            text(
                "WORKOUT WEDNESDAY   /   2026 WEEK 46                        ●   Monthly category average",
                18,
                758,
                765,
                32,
                10,
            ),
        ],
    )


if __name__ == "__main__":
    build()
