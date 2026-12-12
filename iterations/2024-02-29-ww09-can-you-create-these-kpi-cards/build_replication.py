"""Build the WW09 KPI dashboard from its checked-in input lock and Hyper extract."""

import argparse
import hashlib
import json
from pathlib import Path

from cwtwb.twb_editor import TWBEditor

CASE = Path(__file__).resolve().parent
DASHBOARD = "2024_02_28_WW09_KPI_Cards_Table_Calcs"
PARAMETER = "pSelectedPeriod"
METRICS = ("Sales", "Profit", "Quantity")
BG = "#f5f5f5"


def text(value, size=8, align=0, **attrs):
    return {"type": "text", "runs": [{"text": value, "font_name": "Tableau Medium",
            "font_color": "#000000", "font_size": size, "font_alignment": align, **attrs}]}


def space(size, color=BG):
    return {"type": "empty", "fixed_size": size, "style": {"background_color": color}}


def row(height, children, color=BG):
    return {"type": "container", "direction": "horizontal", "fixed_size": height,
            "style": {"background_color": color}, "children": children}


def positioned(node, width):
    return {**node, "fixed_size": width}


def dashboard_layout():
    official = "https://www.workout-wednesday.com/2024w9tab/"
    card_items = [{"type": "worksheet", "name": metric, "fit": "entire", "show_title": False}
                  for metric in METRICS]
    top = row(61, [space(14), positioned(text("\nCan you create these KPI Cards?", 15, bold=True), 433),
                   {"type": "paramctrl", "parameter": PARAMETER, "mode": "compact",
                    "caption": "Select a Period", "fixed_size": 139, "style": {"background_color": BG}}, space(14)])
    cards = row(140, [space(14), space(5, "#ffffff"), card_items[0], space(5, "#ffffff"),
                      card_items[1], space(5, "#ffffff"), card_items[2], space(5, "#ffffff"), space(14)])
    white_rule = row(5, [space(14), space(572, "#ffffff"), space(14)])
    credits = row(34, [space(14), text("Challenge By : Lorna Brown"),
                       text("#WOW2024  |  WEEK 9", align=1),
                       text("Recreated By : Donna Coles", align=2), space(14)])
    source = row(26, [space(14), positioned(text(official, hyperlink=f'tabdoc:load-url url="{official}"'), 320),
                      text("DATA: Superstore (modified)", align=2), space(14)])
    return {"type": "container", "direction": "vertical", "style": {"background_color": BG},
            "children": [space(8), top, white_rule, cards, white_rule, space(17), credits, source]}


def add_metrics(editor):
    param = f"[Parameters].[{PARAMETER}]"
    editor.add_parameter(PARAMETER, "string", "P12 Y2022/23", domain_type="list",
                         allowed_values=[f"P{index} Y2022/23" for index in range(1, 13)])
    editor.add_calculated_field("Selected Period", f"MIN(IF [Period] = {param} THEN [Period] END)",
                                datatype="string", role="dimension", field_type="nominal")
    previous_key = (f"'P' + STR(INT(MID({param}, 2, FIND({param}, ' ') - 2)) - 1) "
                    f"+ MID({param}, FIND({param}, ' '))")
    editor.add_calculated_field("Previous Key", previous_key, datatype="string",
                                role="dimension", field_type="nominal")
    editor.add_calculated_field("Previous Period", "MIN(IF [Period] = [Previous Key] THEN [Period] END)",
                                datatype="string", role="dimension", field_type="nominal")
    for metric in METRICS:
        current, previous, difference = f"Curr {metric}", f"Prev {metric}", f"Diff {metric} %"
        datatype = "integer" if metric == "Quantity" else "real"
        for name, key in ((current, param), (previous, "[Previous Key]")):
            editor.add_calculated_field(name, f"SUM(IF [Period] = {key} THEN [{metric}] END)",
                                        datatype=datatype, default_format="n#,##0;-#,##0")
        editor.add_calculated_field(difference, f"IF [{previous}] <> 0 THEN ([{current}] - [{previous}]) / [{previous}] END",
                                    datatype="real", default_format="p0.0%")
        for sign, test, arrow in (("Up", ">=", "▲"), ("Down", "<", "▼")):
            editor.add_calculated_field(f"{metric} {sign}", f"IF [{difference}] {test} 0 THEN '{arrow}' ELSE '' END",
                                        datatype="string", role="dimension", field_type="nominal")
        editor.add_calculated_field(f"{metric} Comparison", f"IF ISNULL([{previous}]) THEN 'No prior period' ELSE 'vs ' END",
                                    datatype="string", role="dimension", field_type="nominal")


def card(editor, metric):
    fields = [f"{metric} Down", f"{metric} Up", f"Diff {metric} %", f"Curr {metric}",
              f"{metric} Comparison", f"Prev {metric}"]
    audit_fields = [f"{prefix} {item}{suffix}" for item in METRICS
                    for prefix, suffix in (("Curr", ""), ("Diff", " %"), ("Prev", ""))]
    label = [
        {"text": metric, "fontsize": 15, "bold": True}, {"text": "\n"},
        {"field": fields[0], "fontcolor": "#b07aa1", "fontsize": 15},
        {"field": fields[1], "fontcolor": "#76b7b2", "fontsize": 15},
        {"text": " ", "fontsize": 15}, {"field": fields[2], "fontsize": 15, "bold": True},
        {"text": "\n"}, {"field": fields[3], "fontsize": 11, "bold": True}, {"text": "\n"},
        {"field": fields[4], "fontsize": 9}, {"field": fields[5], "fontsize": 9},
    ]
    for run in label:
        run.update(fontalignment="1", fontname="Tableau Book")
    editor.add_worksheet(metric)
    editor.configure_chart(metric, mark_type="Text", label=fields[3],
                           label_extra=[field for field in fields if field != fields[3]],
                           tooltip=["Selected Period", "Previous Period", *audit_fields], label_runs=label)
    tooltip = [{"text": "Current: ", "bold": True}, {"field": "Selected Period"},
               {"text": "  |  Previous: ", "bold": True}, {"field": "Previous Period"}]
    for item in METRICS:
        tooltip.extend([{"text": f"\n{item}: ", "bold": True}, {"field": f"Curr {item}"},
                        {"text": "  |  "}, {"field": f"Diff {item} %"},
                        {"text": "  |  "}, {"field": f"Prev {item}"}])
    editor.configure_custom_tooltip(metric, tooltip)
    editor.configure_worksheet_style(metric, background_color=BG, hide_axes=True, hide_gridlines=True,
                                     hide_zeroline=True, hide_borders=True, hide_table_dividers=True,
                                     pane_cell_style={"text-align": "center", "vertical-align": "center"},
                                     pane_mark_style={"mark-labels-show": "true", "mark-labels-cull": "false"})


def build(output):
    lock = json.loads((CASE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    item, = lock["extracted_data"]
    source = CASE / item["file"]
    if source.resolve().parent != CASE / "inputs" or hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]:
        raise ValueError("Hyper input does not match the case lock")
    editor = TWBEditor("")
    editor.set_hyper_connection(str(source), table_name="Extract")
    add_metrics(editor)
    for metric in METRICS:
        card(editor, metric)
    editor.add_worksheet("Data")
    editor.configure_chart("Data", mark_type="Text", rows=["Period"],
                           measure_values=[f"SUM({metric})" for metric in METRICS])
    editor.add_worksheet("Data - Filtered")
    audit = [f"{prefix} {metric}{suffix}" for prefix, suffix in (("Curr", ""), ("Prev", ""), ("Diff", " %"))
             for metric in METRICS]
    editor.configure_chart("Data - Filtered", mark_type="Text",
                           measure_values=audit, tooltip=["Selected Period", "Previous Period"])
    editor.add_dashboard(DASHBOARD, width=600, height=300, layout=dashboard_layout(), worksheet_names=list(METRICS))
    editor.set_active_dashboard(DASHBOARD)
    editor.save(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=CASE / "outputs/replicated-workbook.twbx")
    build(parser.parse_args().output)
