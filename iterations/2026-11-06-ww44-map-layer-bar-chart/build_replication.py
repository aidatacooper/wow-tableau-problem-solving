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


from html import escape

W, H, DASH = 800, 600, "Regional sales"
COLORS = [
    ("#19b8a7", "#61cbbf", "#99dfd7"),
    ("#eba000", "#f6c655", "#ffdc95"),
    ("#fb6a9f", "#f699b9", "#ffbed2"),
    ("#4178b0", "#7e9fc9", "#acc2df"),
]


def model(hp, db, target):
    tables = {
        str(t).split(".")[1].strip('"').split("_")[0]: str(t)
        for t in db.catalog.get_table_names("Extract")
    }
    points = [
        r[0]
        for r in db.execute_list_query(
            'SELECT "Point" FROM ' + tables["Points"] + " ORDER BY 1"
        )
    ]
    if points != [1, 2, 3, 4, 5]:
        raise ValueError("Expected a closed five-point path")
    sales = db.execute_list_query(
        'SELECT "Region", SUM("Sales") FROM '
        + tables["Orders"]
        + " GROUP BY 1 ORDER BY 2 DESC"
    )
    with Connection(hp.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema("Extract")
        dest.execute_command(
            'CREATE TABLE "Extract"."Orders" ("Region" TEXT,"Sales" DOUBLE PRECISION)'
        )
        with Inserter(dest, TableName("Extract", "Orders")) as insert:
            insert.add_rows(
                db.execute_list_query(
                    'SELECT "Region","Sales" FROM ' + tables["Orders"]
                )
            )
            insert.execute()
        dest.execute_command(
            'CREATE TABLE "Extract"."Points" ("Area" TEXT,"Tone" TEXT,"Face" GEOGRAPHY,"Point" BIGINT,"Anchor" GEOGRAPHY)'
        )
        for i, (region, value) in enumerate(sales):
            x = 7.4 * value / sales[0][1]
            y = 3.5 - 1.15 * i
            corners = [(0, y), (x, y), (x, y + 0.91), (0, y + 0.91), (0, y)]
            path = [corners[k - 1] for k in points]
            outline = [
                (a + (0.026 if a else -0.026), b + (0.026 if b > y else -0.026))
                for a, b in path
            ]
            for j, vertices in enumerate(
                [
                    outline,
                    [path[k] for k in (0, 2, 3, 4)],
                    [path[k] for k in (0, 1, 2, 4)],
                ]
            ):
                coords = ",".join(f"{a:.7f} {b:.7f}" for a, b in vertices)
                # Keep the edge as a thin ring so the two fills never overlap.
                if j == 0:
                    coords += "),(" + ",".join(
                        f"{a:.7f} {b:.7f}" for a, b in reversed(path)
                    )
                anchor = f"'POINT(0.79 {y + 0.455})'" if j == 0 else "NULL"
                if region not in {"West", "East", "Central", "South"}:
                    raise ValueError(region)
                dest.execute_command(
                    f"""INSERT INTO "Extract"."Points" VALUES ('{region}','{i}-{j}',CAST('POLYGON(({coords}))' AS GEOGRAPHY),{points[j]},CAST({anchor} AS GEOGRAPHY))"""
                )


def connect(target):
    template = target.with_name("empty-spatial.txt")
    template.write_text(
        (ROOT / "evidence/empty-spatial-template.txt")
        .read_text(encoding="utf8")
        .replace("__LOCKED_HYPER_PATH__", escape(target.as_posix(), quote=True)),
        encoding="utf8",
    )
    return TWBEditor(template)


def render(e):
    e.set_datasource_color_palette(
        "Tone",
        {
            f"{i}-{j}": color
            for i, pair in enumerate(COLORS)
            for j, color in enumerate(pair)
        },
    )
    e.add_calculated_field(
        "Caption",
        'ATTR([Region])+": $"+STR(INT(ROUND(SUM([Sales])/1000,0)))+"K"',
        datatype="string",
        role="dimension",
    )
    e.add_worksheet("Regions")
    e.configure_chart(
        "Regions",
        mark_type="Map",
        geographic_field="COLLECT(Face)",
        map_layer_mode="native",
        map_layers=[
            dict(
                name="Shaded bars",
                geometry="COLLECT(Face)",
                detail=["COLLECT(Face)", "Region"],
                mark_type="Automatic",
                color="Tone",
                inert=True,
                has_stroke=False,
            ),
            dict(
                name="Regional totals",
                geometry="COLLECT(Anchor)",
                detail=["COLLECT(Anchor)", "Region"],
                mark_type="Text",
                label="Caption",
                inert=True,
            ),
        ],
    )
    e.configure_worksheet_style(
        "Regions",
        disable_tooltip=True,
        hide_table_dividers=True,
        map_style={
            "washout": 1,
            "layers": {
                "base": False,
                "landcover": False,
                "country-label": False,
                "water": False,
            },
        },
    )
    dashboard(
        e,
        [
            text("Can you use map layers to build this bar chart?", 15, 8, 775, 59, 19),
            sheet("Regions", 15, 70, 770, 455),
            text(
                "WORKOUT WEDNESDAY   /   2026 WEEK 44                                  SALES BY REGION",
                20,
                548,
                760,
                36,
                10,
            ),
        ],
    )


if __name__ == "__main__":
    build()
