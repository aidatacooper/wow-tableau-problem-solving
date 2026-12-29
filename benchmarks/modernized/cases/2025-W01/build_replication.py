"""Author the two native table calculations and their default view."""
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
MONTH = "MONTHTRUNC(Order Date)"
RUNNING = "Running Total"
MOVING = "3 Month Moving Average"
DASHBOARD = "2025_01_01_WW01_Table_Calcs"
OFFICIAL = "https://workout-wednesday.com/2025w1tab/"
YEARS = range(2021, 2025)


def add_year_markers(editor):
    for index, year in enumerate(YEARS):
        editor.add_reference_line(
            "Viz", axis_field=MONTH, value_field=MONTH,
            date_constant=f"{year}-01-01", shared=True,
            label_type="custom", label=str(year), probability=None, tooltip="",
        )
        style = {
            "fill-above": "#00000000", "fill-below": "#00000000",
            "stroke-color": "#ffffff", "line-visibility": "on",
            "line-pattern-only": "dashed", "vertical-align": "top", "text-align": "right",
        }
        if year < 2023:
            style["stroke-size"] = "2"
        if year > 2021:
            style["background-color"] = "#ffffff00"
        editor.configure_reference_line_style("Viz", f"refline{index}", style)


def text(label, size, alignment="1", **style):
    return {"type": "text", "runs": [{"text": label, "font_size": size, "font_alignment": alignment,
                                     "font_color": "#000000", **style}]}


def build():
    e = TWBEditor("")
    e.set_hyper_connection(str(HERE / "inputs" / "Orders (Sample - Superstore).hyper"))
    e.add_calculated_field(RUNNING, "SUM([Sales]) + PREVIOUS_VALUE(0)", table_calc="Rows")
    e.add_calculated_field(MOVING, "WINDOW_AVG(SUM([Sales]), -2, 0)", table_calc="Rows")

    e.add_worksheet("Data")
    e.configure_layered_chart(
        "Data", columns=["Measure Names"], rows=[f"DISCRETE({MONTH})"],
        panes=[{"mark_type": "Text", "label": "Multiple Values", "measure_values": ["SUM(Sales)", RUNNING, MOVING]}],
        fold_axes=False,
        table_calc_overrides={field: [{"ordering_type": "Columns"}] for field in (RUNNING, MOVING)},
        table_calc_context=True,
    )
    e.configure_worksheet_style("Data", label_formats=[{"field": f"DISCRETE({MONTH})", "text-format": "*mmmm yyyy"}])

    e.add_worksheet("Viz")
    panes = []
    for kind, opacity in (("Area", 65), ("Line", 255)):
        for field, color in ((RUNNING, "#a16eaf"), (MOVING, "#67c79c")):
            panes.append({"axis": field, "mark_type": kind, "selection_relaxation": "disallow",
                          "tooltip": ["MIN(Order Date)", RUNNING, MOVING],
                          "mark_style": {"mark-color": color, "mark-transparency": opacity, "has-stroke": "false"}})
    axes = [RUNNING, MOVING]
    e.configure_layered_chart(
        "Viz", columns=[MONTH], rows=[RUNNING, RUNNING, MOVING, MOVING],
        panes=panes, fold_axes=False,
        table_calc_overrides={field: [{"ordering_type": "Rows"}] for field in axes},
    )
    e.configure_worksheet_style(
        "Viz", hide_col_field_labels=True, hide_table_dividers=True,
        label_formats=[{"field": "MIN(Order Date)", "text-format": "*mmmm yyyy"},
                       {"field": MONTH, "text-format": "*MMMMM"}],
        axis_style={
            "encodings": [
                {"field": field, "scope": "rows", "class": 1, "fold": True, "synchronized": True}
                for field in axes
            ] + [{"field": MONTH, "scope": "cols", "class": 0, "range_type": "fixed",
                  "min": "#2021-01-01 00:00:00#", "max": "#2024-12-31 00:00:00#",
                  "major_origin": "#2021-01-01 00:00:00#", "major_spacing": "1.0", "major_units": "months"}],
            "per_field": [
                {"field": field, "scope": "rows", "class": 1, "attr": "display", "value": "false"}
                for field in axes
            ] + [{"field": MONTH, "scope": "cols", "class": 0, "attr": "title", "value": ""},
                 {"scope": "cols", "attr": "line-visibility", "value": "off"},
                 {"scope": "rows", "attr": "line-visibility", "value": "on"},
                 {"scope": "rows", "attr": "stroke-color", "value": "#d4d4d4"}],
        },
    )
    tooltip = [{"field": "MIN(Order Date)", "bold": True}, {"text": "\tSales\nRunning Total:\t$"},
               {"field": RUNNING, "bold": True}, {"text": "\n3 Month Moving Average:\t$"},
               {"field": MOVING, "bold": True}]
    for index in range(len(panes)):
        e.configure_custom_tooltip("Viz", tooltip, pane_index=index)
    add_year_markers(e)

    header = text("Can you replicate Quick Table Calcs?", 20, bold=True)
    header["fixed_size"] = 52
    footer = {"type": "container", "direction": "horizontal", "fixed_size": 32, "children": [
        text("CHALLENGE BY: Erica Hughes", 8, "0"), text("#WOW2025  |  WEEK 1", 8),
        text("AUTHOR REFERENCE: Donna Coles", 8, "2"),
    ]}
    link = text(OFFICIAL, 8, hyperlink=f'tabdoc:load-url url="{OFFICIAL}"')
    link["fixed_size"] = 32
    e.add_dashboard(DASHBOARD, width=1000, height=700, worksheet_names=["Viz"], layout={
        "type": "container", "direction": "vertical", "style": {"margin": 8},
        "children": [header, {"type": "worksheet", "name": "Viz", "show_title": False, "fit": "entire"}, footer, link],
    })
    e.set_worksheet_hidden("Viz")
    e.set_active_dashboard(DASHBOARD)
    output = HERE / "outputs" / "replicated-workbook.twbx"
    output.parent.mkdir(exist_ok=True)
    e.save(output)
    return output


if __name__ == "__main__":
    print(build())
