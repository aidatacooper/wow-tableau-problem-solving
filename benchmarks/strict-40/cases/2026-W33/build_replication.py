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


W, H, DASH = 1000, 800, "Weekly Orders"
A, B = "Common starting point", "Current time view"


def prepare(db, c, target):
    totals = defaultdict(int)
    for dt, product, count in c.execute_list_query(
        'SELECT "date","product","daily_orders" FROM "Extract"."Extract"'
    ):
        day = dt.to_date()
        week = day - timedelta(days=(day.weekday() + 1) % 7)
        totals[product, week] += count
    first = {p: min(t for u, t in totals if u == p) for p, _ in totals}
    last = max(t for p, t in totals) - timedelta(weeks=1)
    fields = [
        ("Product", "s"),
        ("Sunday", "d"),
        ("Start date", "s"),
        ("Age", "i"),
        ("Orders", "i"),
        ("Period", "s"),
    ]
    data = []
    for (p, t), value in sorted(totals.items()):
        age = (t - first[p]).days // 7
        for period, keep in [(A, 0 <= age < 52), (B, 0 <= (last - t).days < 364)]:
            if keep:
                data.append([p, t, t.isoformat(), age, value, period])
    create(db, target, fields, data)


def render(e, _):
    e.set_date_options(start_of_week="sunday")
    e.set_field_format("Orders", "c#,##0")
    e.add_parameter(
        "Date View",
        datatype="string",
        domain_type="list",
        allowed_values=[A, B],
        default_value=A,
    )
    zones = [
        text(
            "#WOW2026 Week 33 | Can you visualize a common starting point?",
            12,
            8,
            800,
            50,
            17,
            bold=True,
        ),
        zone("paramctrl", 831, 11, 156, 46, parameter="Date View", mode="compact"),
    ]
    colors = dict(
        zip(
            ["Product " + l for l in "ABCDE"],
            ["#66c2a5", "#fc8d62", "#8da0cb", "#e78ac3", "#a6d854"],
        )
    )
    for i, (name, axis) in enumerate([(A, "MIN(Age)"), (B, "EXACTDATE(Sunday)")]):
        flag = "Visible " + str(i)
        e.add_calculated_field(
            flag,
            "[Parameters].[Date View] = '" + name + "'",
            datatype="boolean",
            role="dimension",
        )
        e.add_worksheet(name)
        e.configure_layered_chart(
            name,
            columns=[axis],
            rows=["SUM(Orders)"],
            panes=[
                dict(
                    axis="SUM(Orders)",
                    mark_type="Line",
                    path="Start date",
                    color="Product",
                    label="Product",
                    color_map=colors,
                )
            ],
            filters=[dict(column="Period", values=[name])],
        )
        e.configure_custom_tooltip(
            name,
            [
                dict(field="Product"),
                dict(text="\nWeek of "),
                dict(field="Start date"),
                dict(text="\nOrders: "),
                dict(field="SUM(Orders)"),
            ],
        )
        e.configure_worksheet_style(
            name,
            hide_gridlines=True,
            hide_borders=True,
            hide_zeroline=True,
            pane_mark_style={
                "size": "1.3",
                "mark-labels-show": "true",
                "mark-labels-mode": "line-ends",
                "mark-labels-line-first": "false",
                "mark-labels-line-last": "true",
            },
            axis_style={
                "per_field": [
                    dict(field="SUM(Orders)", scope="rows", attr="title", value=""),
                    dict(
                        field=axis,
                        scope="cols",
                        attr="title",
                        value="Weeks from launch" if not i else "Week of order",
                    ),
                ]
            },
        )
        zones.append(
            sheet(
                name,
                12,
                66,
                975,
                692,
                visibility=dict(field=flag, initially_visible=i == 0),
            )
        )
    zones.append(text("Challenge by Kyle Yetter", 730, 765, 252, 31, 10, "2"))
    dash(e, zones)


if __name__ == "__main__":
    print(build())
