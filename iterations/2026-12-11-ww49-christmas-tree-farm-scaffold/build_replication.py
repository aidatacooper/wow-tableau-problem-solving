"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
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


W, H, DASH = 1300, 900, "Christmas Tree Farm"
HEIGHT = {
    "Small": "#216f40",
    "Medium": "#4a9241",
    "Large": "#83be65",
    "Extra Large": "#bde197",
}


def model(hp, db, target):
    tables = {
        str(t).split(".")[1].strip('"').split(".")[0]: str(t)
        for t in db.catalog.get_table_names("Extract")
    }
    offsets = db.execute_list_query('SELECT "scaffold" FROM ' + tables["tree_scaffold"])
    sales = []
    for day, kind, height, units, price in db.execute_list_query(
        'SELECT "date_of_sale", "tree_type", "height_class", "units_sold", "unit_price" FROM '
        + tables["tree_sales"]
    ):
        when = date(day.year, day.month, day.day)
        monday = when - timedelta(days=when.weekday())
        sales.append(
            (
                1,
                when,
                when.strftime("%b"),
                str(1 + (monday - date(2025, 11, 17)).days // 7),
                when.isoweekday(),
                kind,
                height,
                units,
                price,
            )
        )
    s, i, d = SqlType.text(), SqlType.big_int(), SqlType.date()
    definitions = [
        (
            "Sales records",
            [
                ("Sales key", i),
                ("Sale date", d),
                ("Period", s),
                ("Week", s),
                ("Sale day", i),
                ("Tree Type", s),
                ("Height", s),
                ("Units", i),
                ("Price", i),
            ],
            sales,
        ),
        (
            "Scaffold",
            [("Scaffold key", i), ("Offset", i), ("Weekday", s)],
            [
                (
                    1,
                    k,
                    str(k)
                    + " "
                    + ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][k - 1],
                )
                for (k,) in offsets
            ],
        ),
    ]
    with Connection(hp.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema("Extract")
        for name, fields, records in definitions:
            table = TableDefinition(
                TableName("Extract", name),
                [TableDefinition.Column(k, t) for k, t in fields],
            )
            dest.catalog.create_table(table)
            with Inserter(dest, table) as insert:
                insert.add_rows(records)
                insert.execute()


def connect(target):
    e = TWBEditor("")
    e.set_hyper_connection(
        str(target),
        tables=[{"name": "Sales records"}, {"name": "Scaffold"}],
        relationships=[
            {
                "left": "Sales records",
                "right": "Scaffold",
                "keys": [["Sales key", "Scaffold key"]],
            }
        ],
    )
    return e


def render(e):
    e.add_parameter(
        "pMetric",
        datatype="string",
        default_value="Units",
        domain_type="list",
        allowed_values=["Units", "Sales"],
    )
    e.add_calculated_field(
        "Sales", "[Units]*[Price]", datatype="integer", default_format="c£#,##0"
    )
    e.add_calculated_field(
        "Selected value",
        'IF [Parameters].[pMetric]="Units" THEN [Units] ELSE [Sales] END',
        datatype="integer",
    )
    e.add_calculated_field(
        "Daily revenue",
        "IF [Sale day]=[Offset] THEN [Sales] ELSE 0 END",
        datatype="integer",
        default_format="c£#,##0",
    )
    e.add_calculated_field(
        "Daily quantity",
        "IF [Sale day]=[Offset] THEN [Units] ELSE 0 END",
        datatype="integer",
    )
    e.add_calculated_field(
        "Day",
        'STR(DAY(DATEADD("day",[Offset]-[Sale day],[Sale date])))',
        datatype="string",
        role="dimension",
    )
    e.add_calculated_field(
        "Revenue band",
        "STR(INT(MIN(8,CEILING(SUM([Daily revenue])/4375))))",
        datatype="string",
        role="dimension",
    )
    e.set_field_format("Units", "n#,##0")
    palette = {
        str(i): v
        for i, v in enumerate(
            [
                "#ffffff",
                "#d6f0c9",
                "#bee8ae",
                "#a6dd96",
                "#8dce80",
                "#74c16c",
                "#58ad58",
                "#378e46",
                "#1b6737",
            ]
        )
    }
    for key in ["Nov", "Dec"]:
        e.add_worksheet(key)
        e.configure_chart(
            key,
            mark_type="Circle",
            columns=["Weekday"],
            rows=["Week"],
            label="Day",
            color="Revenue band",
            color_map=palette,
            tooltip=["SUM(Daily revenue)", "SUM(Daily quantity)"],
            filters=[dict(column="Period", values=[key])],
        )
        e.configure_worksheet_style(
            key,
            hide_row_field_labels=True,
            hide_col_field_labels=True,
            hide_table_dividers=True,
            pane_mark_style={
                "size": "0.64",
                "mark-labels-show": "true",
                "has-stroke": "true",
                "stroke-color": "#77bc75",
            },
            pane_datalabel_style={
                "text-align": "center",
                "vertical-align": "center",
                "font-size": "10",
            },
            header_formats=[dict(field="Week", attr="width", value="24")],
        )
    for field in ["Sales", "Units"]:
        e.add_worksheet(field + " KPI")
        e.configure_chart(field + " KPI", mark_type="Text", label="SUM(" + field + ")")
        e.configure_worksheet_style(
            field + " KPI",
            pane_cell_style={
                "font-size": "21",
                "font-weight": "bold",
                "text-align": "center",
                "vertical-align": "center",
            },
        )
    e.add_worksheet("Tree mix")
    e.configure_chart(
        "Tree mix",
        mark_type="Bar",
        rows=["Tree Type"],
        columns=["SUM(Selected value)"],
        color="Height",
        color_map=HEIGHT,
        sort_descending="SUM(Selected value)",
        sort_field="Tree Type",
    )
    dashboard(
        e,
        [
            text(
                "Christmas Tree Farm Sales     /     2025",
                28,
                13,
                1110,
                67,
                23,
                "#32543e",
            ),
            text("November 2025", 30, 98, 600, 44, 16),
            sheet("Nov", 20, 152, 760, 180),
            text("December 2025", 30, 343, 650, 44, 16),
            sheet("Dec", 20, 398, 760, 342),
            text(
                "White = no sales       /       Green = daily revenue up to £35K",
                30,
                760,
                750,
                40,
                12,
                "#3e7745",
            ),
            sheet("Sales KPI", 810, 115, 227, 80),
            sheet("Units KPI", 1045, 115, 220, 80),
            text("Total sales", 875, 196, 150, 36),
            text("Trees sold", 1115, 196, 146, 36),
            text("Sales by tree type", 820, 268, 255, 56, 16),
            zone("paramctrl", 1080, 260, 185, 65, parameter="pMetric", mode="compact"),
            *[
                text("■ " + key, 820 + i * 112, 340, 115, 38, 10, value)
                for i, (key, value) in enumerate(HEIGHT.items())
            ],
            sheet("Tree mix", 805, 390, 470, 391),
            text(
                "WORKOUT WEDNESDAY    /    2026 WEEK 49",
                28,
                838,
                740,
                35,
                11,
                "#537c58",
            ),
        ],
    )


if __name__ == "__main__":
    build()
