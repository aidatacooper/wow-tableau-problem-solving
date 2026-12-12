"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
import re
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


W, H, DASH = 950, 1500, "Super Bowl Performance"


def roman(n):
    result = ""
    for value, token in (
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    ):
        count, n = divmod(n, value)
        result += token * count
    return result


def model(hp, db, target):
    records = []
    for final, line, game, teams in db.execute_list_query(
        'SELECT "Final", "O/U Line", "Super Bowl", "Teams" FROM "Extract"."Extract"'
    ):
        number, season = map(int, re.findall(r"\d+", game))
        actual = sum(map(int, final.split()[-1].split("-")))
        diff = actual - line if line is not None else None
        side = "N/A" if diff is None else "Over" if diff > 0 else "Under"
        records.append(
            (
                str(season),
                "SB " + roman(number),
                str(line) if line else "—",
                teams,
                line,
                actual if line else None,
                diff,
                side,
                {"Over": "▶", "Under": "◀", "N/A": ""}[side],
            )
        )
    extract(
        hp,
        target,
        [
            ("Season", "s"),
            ("Bowl", "s"),
            ("Line", "s"),
            ("Teams", "s"),
            ("Opening", "n"),
            ("Points", "n"),
            ("Difference", "n"),
            ("Result", "s"),
            ("Arrow", "s"),
        ],
        records,
    )


def render(e):
    colors = {"Over": "#53b6ad", "Under": "#f54c5e", "N/A": "#aaaaaa"}
    e.add_worksheet("Game results")
    e.configure_layered_chart(
        "Game results",
        columns=["SUM(Opening)", "SUM(Points)"],
        rows=["Season", "Bowl", "Line"],
        axis_shelf="cols",
        sort_descending="Season",
        sort_field="Season",
        panes=[
            dict(
                axis="SUM(Opening)",
                mark_type="GanttBar",
                size="SUM(Difference)",
                color="Result",
                color_map=colors,
                tooltip=["Teams", "SUM(Points)"],
                mark_style={"size": "0.18"},
            ),
            dict(
                axis="SUM(Points)",
                mark_type="Text",
                label="Arrow",
                color="Result",
                color_map=colors,
                tooltip=["Teams", "SUM(Difference)"],
            ),
        ],
    )
    e.add_worksheet("Variance")
    e.configure_chart(
        "Variance",
        columns=["SUM(Difference)"],
        rows=["Season"],
        mark_type="Bar",
        sort_descending="Season",
        sort_field="Season",
        tooltip=["Teams"],
    )
    for name in ["Game results", "Variance"]:
        e.configure_worksheet_style(
            name,
            hide_gridlines=True,
            hide_row_field_labels=True,
            hide_table_dividers=True,
            **(
                {"pane_mark_style": {"mark-color": "#b9b7b6", "size": "0.55"}}
                if name == "Variance"
                else {
                    "axis_style": {
                        "encodings": [
                            dict(
                                field=field,
                                scope="cols",
                                range_type="fixed",
                                min=0,
                                max=80,
                                **{"class": "0"},
                                **extra,
                            )
                            for field, extra in [
                                ("SUM(Opening)", {}),
                                (
                                    "SUM(Points)",
                                    {"synchronized": "true", "fold": "true"},
                                ),
                            ]
                        ]
                    }
                }
            ),
        )
    dashboard(
        e,
        [
            text("Super Bowl Performance vs the Over/Under", 20, 16, 900, 52, 23),
            text(
                "Each arrow starts at the betting line and ends at the combined score. The first game had no line.",
                22,
                75,
                906,
                55,
                13,
            ),
            text("29 games over the line", 22, 135, 295, 39, 14, "#289c95"),
            text("30 games under the line", 330, 135, 310, 39, 14, "#ed465b"),
            text(
                "Season       SB #          Line                     Combined score vs line",
                18,
                185,
                630,
                35,
                11,
            ),
            text("O/U difference", 690, 185, 239, 35, 11),
            sheet("Game results", 15, 223, 630, 1215),
            sheet("Variance", 650, 281, 283, 1157),
            text(
                "WORKOUT WEDNESDAY     /     SUPER BOWL I – LX", 20, 1454, 900, 32, 10
            ),
        ],
    )


if __name__ == "__main__":
    build()
