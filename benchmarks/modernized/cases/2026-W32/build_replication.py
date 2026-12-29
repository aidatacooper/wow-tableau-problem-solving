"""Rebuild from a locked Hyper input using only the public cwtwb API."""

from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from collections import defaultdict
from datetime import date, timedelta
import json
from cwtwb import TWBEditor
from tableauhyperapi import (
    HyperProcess,
    Telemetry,
    Connection,
    SqlType,
    TableDefinition,
    TableName,
    CreateMode,
    Inserter,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs/replicated-workbook.twbx"
HYPER = next((ROOT / "inputs").glob("*.hyper"))


def create(db, target, fields, records):
    types = {
        "s": SqlType.text(),
        "i": SqlType.big_int(),
        "f": SqlType.double(),
        "d": SqlType.date(),
    }
    t = TableDefinition(
        TableName("Extract", "Extract"),
        [TableDefinition.Column(k, types[v]) for k, v in fields],
    )
    with Connection(db.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as c:
        c.catalog.create_schema("Extract")
        c.catalog.create_table(t)
        with Inserter(c, t) as i:
            i.add_rows(records)
            i.execute()


def zone(kind, x, y, w, h, **kwargs):
    return dict(
        type=kind,
        absolute=dict(
            x=round(x * 100000 / W),
            y=round(y * 100000 / H),
            w=round(w * 100000 / W),
            h=round(h * 100000 / H),
        ),
        **kwargs,
    )


def text(s, x, y, w, h, size=11, align="0", bold=False, color="#333333", bg="#ffffff"):
    return zone(
        "text",
        x,
        y,
        w,
        h,
        runs=[
            dict(
                text=s,
                font_alignment=align,
                font_size=size,
                bold=bold,
                font_color=color,
            )
        ],
        style={"background-color": bg},
    )


def sheet(name, x, y, w, h, **kwargs):
    return zone(
        "worksheet", x, y, w, h, name=name, fit="entire", show_title=False, **kwargs
    )


def dash(e, zones):
    e.add_dashboard(
        DASH, W, H, layout=dict(type="container", direction="floating", children=zones)
    )
    e.set_active_dashboard(DASH)


def build(path=OUT):
    assert sha256(HYPER.read_bytes()).hexdigest() in (
        ROOT / "inputs/source-lock.json"
    ).read_text("utf8")
    path.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        model = Path(tmp) / "model.hyper"
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as db:
            with Connection(db.endpoint, str(HYPER)) as c:
                info = prepare(db, c, model)
        e = TWBEditor("")
        e.set_hyper_connection(str(model if model.exists() else HYPER))
        render(e, info)
        dest = Path(tmp) / path.name
        e.save(dest)
        dest.replace(path)
    return path


W, H, DASH = 1000, 800, "Top and bottom performers"
country, state, city = "Country/Region", "State/Province", "City"


def prepare(db, c, target):
    assert c.execute_scalar_query('SELECT COUNT(*) FROM "Extract"."Extract"') == 10194


def render(e, _):
    for field, geo in [(country, "country"), (state, "state"), (city, "city")]:
        e.set_field_geographic_role(field, geo)
    e.set_field_format("Sales", "c$#,##0.00")
    for prefix, direction in [("Top", "DESC"), ("Bottom", "ASC")]:
        for n, label, dim in [
            (1, "State", state),
            (5, "States", state),
            (5, "Cities", city),
        ]:
            e.add_set(
                f"{prefix} {n} {label}",
                dim,
                basis_field="Sales",
                aggregation="Sum",
                top_n=n,
                direction=direction,
            )
    e.add_calculated_field(
        "State group",
        "IF [Top 1 State] THEN 'First' ELSEIF [Top 5 States] THEN 'Top' ELSEIF [Bottom 1 State] THEN 'Last' ELSEIF [Bottom 5 States] THEN 'Bottom' ELSE 'Other' END",
        datatype="string",
        role="dimension",
        field_type="nominal",
    )
    e.add_calculated_field(
        "City shape",
        "IF [Top 5 Cities] THEN 'Stars' ELSEIF [Bottom 5 Cities] THEN 'Crosses' ELSE 'Circle' END",
        datatype="string",
        role="dimension",
        field_type="nominal",
    )
    e.add_calculated_field(
        "City size",
        "IF [Top 5 Cities] THEN 2 ELSEIF [Bottom 5 Cities] THEN 1 ELSE 0 END",
        datatype="integer",
        role="dimension",
        field_type="ordinal",
    )
    counts = []
    for label, test in [
        ("Top", "[Top 5 Cities]"),
        ("Bottom", "[Bottom 5 Cities]"),
        ("Other", "NOT [Top 5 Cities] AND NOT [Bottom 5 Cities]"),
    ]:
        field = label + " Cities in State"
        e.add_calculated_field(
            field,
            "COUNTD(IF " + test + " THEN [City] END)",
            datatype="integer",
            role="measure",
        )
        counts.append(field)
    states = {
        "First": "#4e79a7",
        "Top": "#a0cbe8",
        "Last": "#f28e2b",
        "Bottom": "#ffbe7d",
        "Other": "#d3d3d3",
    }
    cities = {"Stars": "#5c6068", "Crosses": "#767f8b", "Circle": "#bab2ae"}
    e.set_datasource_color_palette("State group", states)
    e.set_datasource_color_palette("City shape", cities)
    e.set_shape_palette(
        "City shape",
        {
            "Stars": ":filled/asterisk",
            "Crosses": ":filled/times",
            "Circle": ":filled/circle",
        },
    )
    n = "Sales by state and city"
    e.add_worksheet(n)
    e.configure_chart(
        n,
        mark_type="Map",
        geographic_field=state,
        map_layer_mode="native",
        map_layers=[
            dict(
                name="State sales",
                mark_type="Multipolygon",
                map_fields=[country, state],
                color="State group",
                color_map=states,
                has_stroke=True,
                stroke_color="#666666",
                tooltip=["SUM(Sales)"] + counts,
            ),
            dict(
                name="City sales",
                mark_type="Shape",
                map_fields=[country, state, city],
                color="City shape",
                color_map=cities,
                shape="City shape",
                size="City size",
                mark_size_value="1.2254",
                tooltip=["SUM(Sales)"],
            ),
        ],
    )
    e.configure_worksheet_style(
        n,
        hide_borders=True,
        hide_gridlines=True,
        hide_axes=True,
        hide_zeroline=True,
        map_style=dict(washout=100),
    )
    for layer in ("State sales", "City sales"):
        runs = [
            dict(field=country, bold=True),
            dict(text=" | "),
            dict(field=state, bold=True),
        ]
        if layer == "City sales":
            runs.extend([dict(text=" | "), dict(field=city, bold=True)])
        runs.extend([dict(text="\nSales: "), dict(field="SUM(Sales)")])
        if layer == "State sales":
            for field in counts:
                runs.extend([dict(text="\n" + field + ": "), dict(field=field)])
        e.configure_custom_tooltip(n, runs, layer_name=layer, show_buttons=False)

    def key(y, words):
        return zone(
            "text",
            5,
            y,
            990,
            26,
            runs=[
                dict(
                    text=title,
                    font_size=12,
                    font_alignment="1",
                    font_color=color,
                    bold=color != "#666666",
                )
                for title, color in words
            ],
        )

    grey = "#666666"
    dash(
        e,
        [
            text(
                "#WOW2026 Week 32: Can you use Sets to highlight top and bottom performing States & Cities?",
                6,
                10,
                988,
                53,
                15,
                "1",
                color=grey,
            ),
            key(
                75,
                [
                    ("Highlight the ", grey),
                    ("Top", states["Top"]),
                    (" and ", grey),
                    ("Bottom", states["Bottom"]),
                    (" 5 States - with specific focus on the ", grey),
                    ("Top", states["First"]),
                    (" or ", grey),
                    ("Bottom", states["Last"]),
                    (" 1", grey),
                ],
            ),
            key(
                102,
                [
                    ("Highlight the ", grey),
                    ("Top (Stars)", cities["Stars"]),
                    (" and ", grey),
                    ("Bottom (Crosses)", cities["Crosses"]),
                    (" 5 Cities - without removing the ", grey),
                    ("rest (Circles)", cities["Circle"]),
                    (" from the view", grey),
                ],
            ),
            text(
                "In Tooltip for the States - Count Top 5, Bottom 5 and Other Cities",
                5,
                137,
                990,
                30,
                10,
                "1",
                color=grey,
            ),
            sheet(n, 25, 181, 950, 565),
            text(
                "Data: Sample Superstore | Challenge By Lorna",
                5,
                758,
                990,
                33,
                9,
                "1",
                color=grey,
            ),
        ],
    )


if __name__ == "__main__":
    print(build())
