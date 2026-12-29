"""从锁定的 Hyper 输入独立构建 WW29。"""

import json
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
CHART = "Chart"
DATA = "Data"
DASHBOARD = "Time-Weighted Return"
DATE = "Reporting Date"
EXACT_DATE = "EXACTDATE(Reporting Date)"
D = "D: A+B"
E = "E: C-D"
F = "F: E/D"
G = "G: 1+F"
H = "H: Multiply G values"
I = "I:TWR"
J = "J: Latest TWR Value"
CHALLENGE_URL = "https://www.workout-wednesday.com/wow2022_w29/"


def footer(text, x, y, width, height, *, right=False, link=False):
    run = {
        "text": text, "bold": not link, "font_size": 8,
        "font_color": "#006b95" if link else "#333333",
        "font_alignment": "2" if right else "0",
    }
    if link:
        run["hyperlink"] = f"tabdoc:load-url url=&quot;{text}&quot;"
    return {
        "type": "text", "runs": [run],
        "absolute": {"x": x, "y": y, "w": width, "h": height},
    }


def build() -> Path:
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    source = HERE / lock["extracted_data"][0]["file"]
    editor = TWBEditor("")
    editor.set_hyper_connection(str(source))

    editor.add_calculated_field(D, "SUM([Flows]) + SUM([Start Value])")
    editor.add_calculated_field(E, f"SUM([End Value]) - [{D}]")
    editor.add_calculated_field(F, f"[{E}] / [{D}]", default_format="n#,##0.000;-#,##0.000")
    editor.add_calculated_field(G, f"1 + [{F}]", default_format="n#,##0.000;-#,##0.000")
    # Tableau 的 Columns 表示沿每一列向下遍历本表的日期行。
    editor.add_calculated_field(H, f"[{G}] * PREVIOUS_VALUE(1)",
                                table_calc="Columns", default_format="n#,##0.000;-#,##0.000")
    editor.add_calculated_field(I, f"[{H}] - 1", table_calc="Columns", default_format="p0%")
    editor.add_calculated_field(J, f"WINDOW_MAX([{I}])", table_calc="Columns", default_format="p0%")

    editor.add_worksheet(CHART)
    chart_date_order = {"ordering_type": "Field", "ordering_field": EXACT_DATE}
    editor.configure_chart(
        CHART, mark_type="Line", columns=[EXACT_DATE], rows=[I], detail=J, tooltip=[f"MIN({DATE})"],
        table_calc_overrides={
            I: [chart_date_order, {**chart_date_order, "field": H}],
            J: [chart_date_order, {**chart_date_order, "field": H}, {**chart_date_order, "field": I}],
        },
    )
    editor.configure_worksheet_style(CHART, axis_style={"per_field": [
        {"field": I, "attr": "title", "class": "0", "scope": "rows", "value": "Time-Weighted Return"},
        {"field": EXACT_DATE, "attr": "title", "class": "0", "scope": "cols", "value": DATE},
    ]})
    editor.set_worksheet_rich_title(CHART, [{"text": f"Time-Weighted Return: <{J}>", "fontsize": 15}])
    editor.configure_custom_tooltip(CHART, [
        {"text": "Reporting Date:  ", "fontcolor": "#787878"},
        {"field": f"MIN({DATE})", "bold": True}, {"text": "\n"},
        {"text": "Time-Weighted Return:  ", "fontcolor": "#787878"}, {"field": I, "bold": True},
    ])
    editor.set_worksheet_selection_relaxation(CHART, enabled=False)

    editor.add_worksheet(DATA)
    editor.configure_chart(
        DATA, mark_type="Text", rows=["[Reporting Date]"], columns=["Measure Names"],
        measure_values=["SUM(Flows)", "SUM(Start Value)", "SUM(End Value)", D, E, F, G, H, I, J],
    )
    editor.configure_worksheet_style(DATA, pane_mark_style={"mark-labels-show": "true"})
    editor.set_worksheet_selection_relaxation(DATA, enabled=True)
    editor.set_measure_name_aliases(DATA, {
        "SUM(Flows)": "A: Flows", "SUM(Start Value)": "B: Start Value", "SUM(End Value)": "C: End Value",
    })

    children = [
        {"type": "worksheet", "name": CHART, "fit": "entire", "show_title": True,
         "absolute": {"x": 1600, "y": 2000, "w": 96800, "h": 85539}},
        footer("CHALLENGE BY: LUKE STANKE", 1600, 87539, 48400, 5030),
        footer("RECREATED BY: DONNA COLES", 50000, 87539, 48400, 5030, right=True),
        footer("#WOW2022 | WEEK 29", 1600, 92569, 31600, 5431),
        footer(CHALLENGE_URL, 33200, 92569, 65200, 5431, right=True, link=True),
    ]
    editor.add_dashboard(DASHBOARD, width=500, height=400, worksheet_names=[CHART],
                         layout={"type": "container", "direction": "floating", "children": children})
    editor.enable_automatic_phone_layout(DASHBOARD, worksheet_height=280)
    editor.set_worksheet_hidden(CHART)
    editor.set_active_dashboard(DASHBOARD)
    output = HERE / "outputs" / "replicated-workbook.twbx"
    output.parent.mkdir(exist_ok=True)
    editor.save(output)
    return output


if __name__ == "__main__":
    print(build())
