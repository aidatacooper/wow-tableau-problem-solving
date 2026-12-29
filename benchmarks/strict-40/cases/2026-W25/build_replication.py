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


W, H, DASH = 1000, 800, "Sales Comparison"
RESET = "No Comparison"


def prepare(db, c, target):
    ranked = c.execute_list_query(
        'SELECT "Sub-Category",SUM("Sales") FROM "Extract"."Extract" GROUP BY 1 ORDER BY 2 DESC,1'
    )
    values = [[RESET, 0.0]] + ranked
    create(
        db,
        target,
        [("Position", "s"), ("Category", "s"), ("Sales", "f"), ("Block", "i")],
        [
            [str(i).zfill(2), category, amount, 1]
            for i, (category, amount) in enumerate(values)
        ],
    )
    return values


def render(e, values):
    e.add_parameter(
        "Compare to",
        datatype="string",
        domain_type="list",
        allowed_values=[c for c, v in values],
        default_value="Copiers",
    )
    for name, f in [("Reset source", "TRUE"), ("Reset target", "FALSE")]:
        e.add_calculated_field(name, f, datatype="boolean", role="dimension")
    basis = (
        "CASE [Parameters].[Compare to] "
        + " ".join(
            "WHEN '" + c.replace("'", "''") + "' THEN " + format(sales, ".6f")
            for c, sales in values
        )
        + " ELSE 0 END"
    )
    e.add_calculated_field("Baseline", basis, datatype="real", role="measure")
    e.add_calculated_field(
        "Compared sales",
        "IF [Position]<>'00' THEN ROUND([Sales]-[Baseline],3) END",
        datatype="real",
        role="measure",
    )
    e.add_calculated_field(
        "Active",
        "IF [Category]=[Parameters].[Compare to] THEN 'Active' ELSE 'Normal' END",
        datatype="string",
        role="dimension",
    )
    e.add_calculated_field(
        "Menu title",
        "IF [Active]='Active' THEN '●    ' ELSE '○    ' END + [Category]",
        datatype="string",
        role="dimension",
    )
    for field in ("Sales", "Compared sales"):
        e.set_field_format(field, "c£#,##0;-£#,##0;")
    names = ["Select a category", "Difference"]
    for name in names:
        e.add_worksheet(name)
    e.configure_layered_chart(
        names[0],
        rows=["Position"],
        columns=["MIN(Block)"],
        axis_shelf="cols",
        panes=[
            dict(
                axis="MIN(Block)",
                mark_type="Bar",
                label="Menu title",
                detail="Category",
                color="Active",
                color_map={"Active": "#f6ac50", "Normal": "#f7f8fa"},
                detail_extra=["Reset source", "Reset target"],
            )
        ],
    )
    e.configure_layered_chart(
        names[1],
        rows=["Position"],
        columns=["SUM(Compared sales)"],
        axis_shelf="cols",
        panes=[
            dict(
                axis="SUM(Compared sales)",
                mark_type="Bar",
                label="SUM(Compared sales)",
                detail="Category",
                tooltip=["SUM(Sales)"],
                detail_extra=["Reset source", "Reset target"],
            )
        ],
    )
    e.configure_custom_tooltip(
        names[1],
        [
            dict(field="Category", bold=True),
            dict(text="\nSales: £"),
            dict(field="SUM(Sales)"),
            dict(text="\nDisplayed: "),
            dict(field="SUM(Compared sales)"),
        ],
    )
    for i, name in enumerate(names):
        style = {
            "size": "1.87" if not i else "1.43",
            "mark-labels-show": "true",
            "mark-labels-mode": "all",
        }
        if i:
            style["mark-color"] = "#676767"
        e.configure_worksheet_style(
            name,
            hide_axes=True,
            hide_row_field_labels=True,
            hide_gridlines=True,
            hide_zeroline=True,
            hide_table_dividers=True,
            hide_band_color=True,
            hide_borders=True,
            disable_tooltip=not i,
            label_formats=[dict(field="Position", attr="display", value="false")]
            + (
                [
                    dict(
                        field="SUM(Compared sales)",
                        attr="text-format",
                        value='*"£"#,##0,.00K;-"£"#,##0,.00K; ',
                    )
                ]
                if i
                else []
            ),
            pane_mark_style=style,
            pane_datalabel_style={
                "font-size": "9",
                "vertical-align": "center",
                **({} if i else {"text-align": "center"}),
            },
            axis_style=None
            if i
            else {
                "encodings": [
                    {
                        "type": "space",
                        "scope": "cols",
                        "field": "MIN(Block)",
                        "attr": "space",
                        "field-type": "quantitative",
                        "class": "0",
                        "range-type": "fixed",
                        "min": 0,
                        "max": 1,
                    }
                ]
            },
        )
    dash(
        e,
        [
            text(
                "#WOW2026 W25 | Can you show difference from selected Sales?",
                19,
                10,
                960,
                50,
                18,
            ),
            text(
                "Choose a subcategory to compare sales. Choose No Comparison to display the original totals.",
                19,
                61,
                960,
                42,
                11,
            ),
            sheet(names[0], 19, 112, 164, 635),
            sheet(names[1], 195, 112, 786, 635),
            text("Superstore  |  Challenge by Lorna", 19, 758, 960, 32, 10, "1"),
        ],
    )
    for i, n in enumerate(names):
        e.add_dashboard_action(
            DASH,
            "parameter",
            source_sheet=n,
            source_field="Category",
            target_parameter="Compare to",
            event_type="on-select",
            caption="Update comparison " + str(i),
            aggregation="attr",
            clear_behavior="keep-current",
        )
        e.add_dashboard_action(
            DASH,
            "filter",
            source_sheet=n,
            target_sheet=n,
            field_mappings={"Reset source": "Reset target"},
            caption="Release highlight " + str(i),
        )


if __name__ == "__main__":
    print(build())
