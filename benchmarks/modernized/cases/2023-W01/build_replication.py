"""用锁定的赛事提取文件重建 Tableau 工作簿。"""

import hashlib
import json
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
DASHBOARD = "2023_01_04_WW01_ImageRole_DynamicZoneVisibility"
COLORS = {"Both": "#1b5595", "Game": "#797979", "Player": "#a2bcd6", "Neither": "#d6d6d6"}


def connect(editor):
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    source, = lock["extracted_data"]
    extract = HERE / source["file"]
    if hashlib.sha256(extract.read_bytes()).hexdigest() != source["sha256"]:
        raise ValueError("赛事提取文件与锁定哈希不符")
    # All 1,116 rows in this locked extract are World Cup fixtures.
    # Preserve games without a position record or an image.
    editor.set_hyper_join_connection(
        str(extract), left="Player Stats_0E451B0328DA4189A376C173C2EBC527",
        right="Player Positions_306860CA769147FC8C4635D9A41791AD",
        left_alias="Stats", right_alias="Positions", join_type="left",
        conditions=[
            {"left": "Game ID", "op": "=", "right": "Game ID"},
            {"left": "Name", "op": "=", "right": "Player Name"},
        ],
        field_overrides={"Stats.Game ID": {"role": "dimension", "field_type": "ordinal"}},
    )
    editor.set_field_image_role("Player Image", "url")


def add_fields(editor):
    for name, datatype, value in (
        ("pSelectedPlayer", "string", ""),
        ("pSelectedGameID", "integer", "0"),
        ("pShowPlayerDetail", "boolean", "false"),
    ):
        editor.add_parameter(name, datatype, value, domain_type="any")
    for name, formula, datatype in (
        ("Is Selected Player", "[Name] = [pSelectedPlayer]", "boolean"),
        ("Is Selected Game", "[Game ID] = [pSelectedGameID]", "boolean"),
        ("Colour : Scatter", "IF [Is Selected Game] AND [Is Selected Player] THEN 'Both' "
         "ELSEIF [Is Selected Player] THEN 'Player' ELSEIF [Is Selected Game] THEN 'Game' ELSE 'Neither' END", "string"),
        ("Highlight All Marks", "'All Marks'", "string"),
        ("Show Player Detail", "TRUE", "boolean"),
        ("Player Detail Visible", "[pShowPlayerDetail]", "boolean"),
    ):
        editor.add_calculated_field(name, formula, datatype=datatype, role="dimension", field_type="nominal")


def add_sheets(editor):
    editor.add_worksheet("Scatter")
    editor.configure_layered_chart(
        "Scatter", rows=["SUM(Passes)"], columns=["SUM(All Run Metres)"], fold_axes=False,
        panes=[{"axis": "SUM(Passes)", "mark_type": "Circle", "color": "[Colour : Scatter]",
                "color_map": COLORS, "size": "Is Selected Player", "detail": "Name",
                "detail_extra": ["Game ID", "Highlight All Marks", "Show Player Detail"],
                "mark_style": {"stroke-size": "0", "size": "0.7356"}}],
    )
    editor.configure_custom_tooltip("Scatter", [
        {"text": "Game ID:  "}, {"field": "Game ID", "bold": True}, {"text": "\n"},
        {"field": "Name", "bold": True}, {"text": "\nAll Run Metres:  "},
        {"field": "SUM(All Run Metres)"}, {"text": "\nPasses:  "}, {"field": "SUM(Passes)"},
    ])
    editor.configure_worksheet_style(
        "Scatter", hide_zeroline=True, hide_sort_controls=True,
        size_style={"field": "Is Selected Player", "type": "catsize", "min_size": 0.669466, "max_size": 1},
    )
    editor.add_worksheet("Bar")
    axes = ["SUM(All Run Metres)", "SUM(Passes)"]
    editor.configure_layered_chart(
        "Bar", rows=["Player Image", "Game ID"], columns=axes, axis_shelf="columns",
        fold_axes=False, filters=[{"column": "Is Selected Player", "values": [True]}],
        panes=[{"axis": axis, "mark_type": "Bar", "color": "Is Selected Game",
                "color_map": {"true": COLORS["Both"], "false": COLORS["Player"]},
                "label": axis, "detail": "Name",
                "mark_style": {"mark-labels-show": "true"}} for axis in axes],
    )
    editor.set_worksheet_rich_title("Bar", [{"text": "<[Parameters].[pSelectedPlayer]>", "fontsize": 15,
                                             "fontalignment": 1}])
    editor.configure_worksheet_style(
        "Bar", hide_gridlines=True, hide_zeroline=True, hide_borders=True,
        hide_table_dividers=True, hide_row_field_labels=True, disable_tooltip=True,
        hide_sort_controls=True, axis_style={"encodings": [
            {"field": axis, "scope": "cols", "major_show": False, "minor_show": False} for axis in axes
        ]},
    )


def centered(text, *, size=9, **style):
    return {"text": text, "font_size": size, "font_alignment": 1, **style}


def add_dashboard(editor):
    header = [centered("Can you use Image Role & Dynamic Zone Visibility?", size=15, bold=True),
              centered("\nHow do All Run Metres compare to Number of Passes for the Men’s Rugby League World Cup 2021?", size=11),
              centered("\nSelect a circle for more information")]
    legend = []
    for index, (category, label) in enumerate((
        ("Both", "Selected Player & Game"), ("Player", "Selected Player’s Other Games"),
        ("Game", "Selected Game"), ("Neither", "Other"),
    )):
        if index:
            legend.append(centered("  |  "))
        legend.append(centered(label, font_color=COLORS[category]))
    layout = {
        "type": "container", "direction": "vertical", "children": [
            {"type": "text", "fixed_size": 76, "runs": header},
            {"type": "worksheet", "name": "Bar", "fixed_size": 222, "fit": "entire", "show_title": True,
             "visibility": {"field": "Player Detail Visible", "initially_visible": False}},
            {"type": "worksheet", "name": "Scatter", "fit": "entire", "show_title": False},
            {"type": "text", "fixed_size": 29, "runs": legend},
            {"type": "container", "direction": "horizontal", "fixed_size": 30, "children": [
                {"type": "text", "text": "CHALLENGE BY : LORNA BROWN", "font_size": 8, "font_color": COLORS["Both"]},
                {"type": "text", "runs": [centered("#WOW2023  |  WEEK 01", size=8, font_color=COLORS["Both"])]},
                {"type": "text", "runs": [{"text": "DATA : RLWC2021", "font_size": 8,
                                             "font_color": COLORS["Both"], "font_alignment": 2}]},
            ]},
            {"type": "text", "fixed_size": 28, "text": "https://www.workout-wednesday.com/2023w1tab/",
             "font_size": 8, "font_color": COLORS["Both"]},
        ],
    }
    editor.add_dashboard(DASHBOARD, width=800, height=800, worksheet_names=["Scatter", "Bar"], layout=layout)
    editor.set_active_dashboard(DASHBOARD)
    for field, parameter, clear_value, aggregation in (
        ("Name", "pSelectedPlayer", "s:LROOT:", "attr"),
        ("Game ID", "pSelectedGameID", "i:0", "sum"),
        ("Show Player Detail", "pShowPlayerDetail", "b:false", "attr"),
    ):
        editor.add_dashboard_action(DASHBOARD, "parameter", "Scatter", source_field=field,
                                    caption="Select " + field, target_parameter=parameter,
                                    aggregation=aggregation, clear_behavior="set-value", clear_value=clear_value)
    editor.add_dashboard_action(DASHBOARD, "highlight", "Scatter", target_sheet="Scatter",
                                fields=["Highlight All Marks"], caption="Keep all marks visible")


def build():
    outputs = HERE / "outputs"
    outputs.mkdir(exist_ok=True)
    target = outputs / "replicated-workbook.twbx"
    if target.exists() and (HERE / "evidence/batch-ready.json").exists():
        raise RuntimeError("工作簿已冻结，请在新副本中构建")
    editor = TWBEditor("")
    connect(editor)
    editor.clear_worksheets()
    add_fields(editor)
    add_sheets(editor)
    add_dashboard(editor)
    editor.save(target, validate=False)
    return target


if __name__ == "__main__":
    print(build())
