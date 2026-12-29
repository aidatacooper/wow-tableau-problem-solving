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


W, H, DASH = 1500, 900, "Explore dashboards"
EMBED = "&:embed=yes&:showVizHome=no"


def prepare(db, c, target):
    from textwrap import fill

    rows = c.execute_list_query(
        'SELECT "Viz Title","Viz Link","Tag" FROM "Extract"."Extract"'
    )
    links = [(title, link) for title, link, tag in rows]
    create(
        db,
        target,
        [("Viz Title", "s"), ("Viz Link", "s"), ("Tag", "s"), ("Menu", "s")],
        [[title, link, tag, fill(title, width=29)] for title, link, tag in rows],
    )
    if not all(
        link.startswith("https://public.tableau.com/views/") for title, link in links
    ):
        raise ValueError("Unexpected external destination")
    return next(link for title, link in links if "W33" in title) + EMBED


def render(e, initial):
    for name, value in [("Reset source", "TRUE"), ("Reset target", "FALSE")]:
        e.add_calculated_field(
            name, value, datatype="boolean", role="dimension", field_type="nominal"
        )
    e.add_calculated_field("Span", "1.0", datatype="real", role="measure")
    s = "Selector"
    e.add_worksheet(s)
    e.configure_layered_chart(
        s,
        rows=["Tag", "Viz Title"],
        columns=["MIN(Span)"],
        axis_shelf="cols",
        panes=[
            dict(
                axis="MIN(Span)",
                mark_type="Bar",
                label="Menu",
                detail="Viz Link",
                detail_extra=["Reset source", "Reset target"],
                color="Tag",
                color_map={"Maps": "#005d7d", "Bars": "#8ba427", "Others": "#328d89"},
            )
        ],
    )
    e.configure_worksheet_style(
        s,
        hide_gridlines=True,
        hide_axes=True,
        hide_zeroline=True,
        hide_table_dividers=True,
        hide_borders=True,
        hide_row_field_labels=True,
        hide_col_field_labels=True,
        disable_tooltip=True,
        label_formats=[dict(field="Viz Title", attr="display", value="false")],
        pane_mark_style={
            "size": "1.90",
            "mark-labels-show": "true",
            "mark-labels-mode": "all",
        },
        pane_datalabel_style={
            "text-align": "center",
            "vertical-align": "center",
            "font-weight": "bold",
            "font-size": "8",
            "color": "#ffffff",
        },
        axis_style={
            "encodings": [
                {
                    "field": "MIN(Span)",
                    "scope": "cols",
                    "type": "space",
                    "attr": "space",
                    "class": "0",
                    "field-type": "quantitative",
                    "range-type": "fixed",
                    "min": 0,
                    "max": 1,
                }
            ]
        },
    )
    title = text(
        "#WOW2026 Week 38 | Embedded dashboard portal",
        0,
        0,
        W,
        52,
        17,
        bold=True,
        color="#ffffff",
        bg="#000000",
    )
    title.pop("absolute")
    title["fixed_size"] = 55
    grid = dict(
        type="container",
        direction="horizontal",
        children=[
            dict(
                type="worksheet", name=s, fit="entire", show_title=False, fixed_size=325
            ),
            dict(type="web", url=initial),
        ],
    )
    e.add_dashboard(
        DASH,
        W,
        H,
        layout=dict(type="container", direction="vertical", children=[title, grid]),
    )
    e.set_active_dashboard(DASH)
    e.add_dashboard_action(
        DASH,
        "url",
        source_sheet=s,
        url="<[Viz Link]>" + EMBED,
        event_type="on-select",
        caption="Open in this dashboard",
    )
    e.add_dashboard_action(
        DASH,
        "filter",
        source_sheet=s,
        target_sheet=s,
        field_mappings={"Reset source": "Reset target"},
        caption="Release selected title",
    )


if __name__ == "__main__":
    print(build())
