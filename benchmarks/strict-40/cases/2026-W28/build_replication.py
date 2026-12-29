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


W, H, DASH = 1300, 850, "Pareto"
COLORS = ["#ffcf9e", "#ffdea6", "#e6e6e6", "#e2fac3", "#bbe7be"]


def prepare(db, c, target):
    rows = c.execute_list_query(
        'SELECT "Customer ID",SUM("Sales") FROM "Extract"."Extract" GROUP BY 1 ORDER BY 2 DESC,1'
    )
    total = sum(v for k, v in rows)
    cumulative = 0
    points = [["0000", 0.0, 0.0]]
    for i, (cid, v) in enumerate(rows, 1):
        cumulative += v
        points.append([f"{i:04d}", i / len(rows), cumulative / total])
    create(db, target, [("Order key", "s"), ("Customers", "f"), ("Sales", "f")], points)
    return next(r[2] for r in points if r[1] >= 0.2), next(
        r[1] for r in points if r[2] >= 0.8
    )


def render(e, info):
    n = "Contribution"
    x = "MIN(Customers)"
    y = "MIN(Sales)"
    for f in ("Customers", "Sales"):
        e.set_field_format(f, "p0.0%")
    e.add_worksheet(n)
    e.configure_layered_chart(
        n,
        columns=[x],
        rows=[y, "MAX(Sales)"],
        panes=[
            dict(
                axis=y,
                mark_type="Area",
                path="Order key",
                mark_style={"mark-color": "#3e3e5a", "mark-transparency": "255"},
            ),
            dict(
                axis="MAX(Sales)",
                mark_type="Line",
                path="Order key",
                mark_style={"mark-color": "#ffffff", "size": "1.9"},
            ),
        ],
    )
    for lo, hi, color in zip([0, 0.1, 0.2, 0.8, 0.9], [0.1, 0.2, 0.8, 0.9, 1], COLORS):
        e.add_reference_band(
            n,
            axis_field=x,
            lower_value=lo,
            upper_value=hi,
            fill_color=color,
            scope="per-table",
        )
    for axis in [x, y]:
        for pct in [0.2, 0.8]:
            ref = e.add_reference_line(
                n,
                axis_field=axis,
                value_field=axis,
                scope="per-table",
                label_type="none",
                constant=pct,
            )
            e.configure_reference_line_style(
                n,
                ref.split("'")[1],
                {
                    "stroke-color": "#ffffff",
                    "stroke-size": "4",
                    "line-visibility": "on",
                    "line-pattern-only": "solid",
                },
            )
    axes = [
        (x, "cols", 1.0, "Running Sum of % of Customer IDs"),
        (y, "rows", 1.055, "Running Sum of % of Sales"),
    ]
    e.configure_worksheet_style(
        n,
        hide_gridlines=True,
        hide_zeroline=True,
        hide_borders=True,
        axis_style={
            "per_field": [
                dict(field=f, scope=sc, attr="title", value=title)
                for f, sc, _, title in axes
            ]
            + [dict(field="MAX(Sales)", scope="rows", attr="display", value="false")],
            "encodings": [
                {
                    "field": f,
                    "scope": sc,
                    "type": "space",
                    "attr": "space",
                    "class": "0",
                    "field-type": "quantitative",
                    "range-type": "fixed",
                    "min": 0,
                    "max": hi,
                }
                for f, sc, hi, title in axes
            ],
        },
    )
    e.configure_custom_tooltip(
        n,
        [
            dict(field=x, bold=True),
            dict(text=" of customers account for "),
            dict(field=y, bold=True),
            dict(text=" of sales"),
        ],
    )
    e.configure_custom_tooltip(
        n,
        [
            dict(field=x, bold=True),
            dict(text=" of customers account for "),
            dict(field="MAX(Sales)", bold=True),
            dict(text=" of sales"),
        ],
        pane_index=1,
    )
    for bounds, msg in [
        (
            [0.24, 0.455, 0.50, 0.345],
            f"20.0% of customers generate {info[0]:.1%} of sales",
        ),
        (
            [0.54, 0.65, 0.79, 0.54],
            f"80.0% of sales come from {info[1]:.1%} of customers",
        ),
    ]:
        e.add_area_annotation(n, x, y, bounds, [dict(text=msg, fontsize=10, bold=True)])
    dash(
        e,
        [
            text(
                "WOW 2026 Week 28 | Can you build a Pareto Chart with Colored Backgrounds?",
                18,
                10,
                1270,
                42,
                17,
                bold=True,
            ),
            text("Challenge by Lisa Hitch", 18, 52, 1220, 25, 10),
            sheet(n, 12, 80, 1276, 760),
        ],
    )


if __name__ == "__main__":
    print(build())
