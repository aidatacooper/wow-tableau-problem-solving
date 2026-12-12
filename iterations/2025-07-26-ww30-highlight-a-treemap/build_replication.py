"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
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


W, H, DASH = 1000, 800, "Highlighted Treemap"


def model(hp, db, target):
    values = db.execute_list_query(
        'SELECT "Category", "Sub-Category", SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2 ORDER BY 3'
    )
    extract(
        hp,
        target,
        [("Category", "s"), ("Sub-Category", "s"), ("Sales", "n"), ("Shade", "s")],
        [(cat, sub, sales, str(i)) for i, (cat, sub, sales) in enumerate(values)],
    )


def render(e):
    e.add_parameter(
        "pSubCat", datatype="string", default_value="Bookcases", domain_type="any"
    )
    e.add_calculated_field(
        "Highlight",
        'IF [Sub-Category]=[Parameters].[pSubCat] THEN "Selected" ELSE [Shade] END',
        datatype="string",
        role="dimension",
    )
    e.add_calculated_field(
        "Selected sales",
        "IF [Sub-Category]=[Parameters].[pSubCat] THEN [Sales] END",
        default_format="c$#,##0",
    )
    e.set_field_format("Sales", "c$#,##0")
    colors = {
        str(i): "#%02x%02x%02x" % (72 + 5 * i, 116 + 5 * i, 161 + 4 * i)
        for i in range(17)
    }
    colors["Selected"] = "#f9a454"
    groups = ["Technology", "Furniture", "Office Supplies"]
    with (
        HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as hp,
        Connection(hp.endpoint, str(next((ROOT / "inputs").glob("*.hyper")))) as db,
    ):
        totals = dict(
            db.execute_list_query(
                'SELECT "Category",SUM("Sales") FROM "Extract"."Extract" GROUP BY 1'
            )
        )
    width = round(970 * (1 - totals[groups[2]] / sum(totals.values())))
    height = round(635 * totals[groups[0]] / (totals[groups[0]] + totals[groups[1]]))
    for group in groups:
        e.add_worksheet(group)
        e.configure_chart(
            group,
            mark_type="Automatic",
            size="SUM(Sales)",
            color="Highlight",
            detail="Category",
            label="Sub-Category",
            tooltip=["SUM(Sales)"],
            color_map=colors,
            filters=[dict(column="Category", values=[group])],
        )
        e.configure_worksheet_style(
            group,
            pane_mark_style={
                "mark-labels-show": "true",
                "has-stroke": "true",
                "stroke-color": "#ffffff",
            },
        )
    e.add_worksheet("Selected amount")
    e.configure_chart("Selected amount", mark_type="Text", label="SUM(Selected sales)")
    e.configure_worksheet_style(
        "Selected amount",
        pane_datalabel_style={
            "font-size": "16",
            "color": "#ec8c24",
            "color-mode": "user",
        },
    )
    dashboard(
        e,
        [
            text("Sales by Category & Sub-Category", 16, 8, 970, 48, 22),
            text("Click a sub-category to highlight its sales", 18, 58, 500, 35, 13),
            zone("paramctrl", 515, 40, 260, 68, parameter="pSubCat", mode="typein"),
            sheet("Selected amount", 780, 45, 200, 58),
            sheet(groups[0], 15, 112, width, height),
            sheet(groups[1], 15, 112 + height, width, 635 - height),
            sheet(groups[2], 15 + width, 112, 970 - width, 635),
            text(
                "WORKOUT WEDNESDAY    /    2025   WEEK 30                                      SAMPLE SUPERSTORE",
                18,
                758,
                965,
                32,
                10,
            ),
        ],
    )
    for group in groups:
        e.add_dashboard_action(
            DASH,
            "parameter",
            group,
            source_field="Sub-Category",
            target_parameter="pSubCat",
            aggregation="attr",
            caption="Highlight " + group,
        )


if __name__ == "__main__":
    build()
