"""Build the regional sales dashboard using the locked Superstore extract."""

import hashlib
import json
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
DASHBOARD = "WW2024 W16 Regional Sales"
SHEET = "Regional Sales"
USD = 'n"$"#,##0;-"$"#,##0'
MONTH = "MONTH(Order Date)"
YTD = "AGG(Running Sum Sales)"
AREA = "AGG(YTD Area)"
END = "AGG(Last Sales Value)"
BAR = "SUM(Sales - CY)"
PREV = "SUM(Sales - PY)"
TEAL = "#499894"
GRAY = "#d3d3d3"


def locked_extract():
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    item, = lock["extracted_data"]
    path = HERE / item["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    return path


def build():
    extract = locked_extract()
    e = TWBEditor("")
    e.set_hyper_connection(str(extract))
    e.set_field_fiscal_year_start("Order Date", 4)
    e.set_field_format("Sales", USD)
    fy_label = '"FY" + STR([FY Start]) + "-" + RIGHT(STR([FY Start] + 1), 2)'
    e.add_calculated_field("FY Start", 'YEAR(DATEADD("month", -3, [Order Date]))',
                           "integer", role="dimension", field_type="ordinal", internal_name="[FY Start]")
    e.add_calculated_field("FY Display", fy_label, "string", role="dimension",
                           field_type="nominal", internal_name="[FY Display]")
    e.add_calculated_field("Latest FY", "{ FIXED : MAX([FY Display]) }", "string",
                           role="dimension", field_type="nominal", internal_name="[Latest FY]")
    e.add_parameter("Select FY", "string", "FY2024-25", "list", source_field="FY Display",
                    default_value_field="Latest FY", internal_name="[Selected FY]")
    e.add_parameter("Selected Region", "string", "East", "any", internal_name="[Selected Region]")
    prior_label = ('"FY" + STR([Selected FY Start] - 1) + "-" + '
                   'RIGHT(STR([Selected FY Start]), 2)')
    dimensions = [
        ("Selected FY Start", 'INT(MID([Parameters].[Selected FY], 3, 4))', "integer"),
        ("FY Display Prev Year", prior_label, "string"),
        ("Is Current Year", '[FY Start] = [Selected FY Start]', "boolean"),
        ("Dates to Display", '[FY Start] = [Selected FY Start] OR [FY Start] = [Selected FY Start] - 1', "boolean"),
        ("Region To Display", 'IF [Region] = [Parameters].[Selected Region] THEN "▼" ELSE "►" END + [Region]', "string"),
        ("Category To Display", 'IF [Region] = [Parameters].[Selected Region] THEN [Category] ELSE "" END', "string"),
        ("Total Label", '"Total Sales"', "string"),
        ("Year Order Date", 'STR(YEAR([Order Date]))', "string"),
        ("Month Order Date", 'RIGHT("0" + STR(MONTH([Order Date])), 2)', "string"),
        ("Category Separator", 'IF [Category To Display] <> "" THEN "|" ELSE "" END', "string"),
    ]
    for name, formula, datatype in dimensions:
        e.add_calculated_field(name, formula, datatype, role="dimension", field_type="ordinal" if datatype == "integer" else "nominal",
                               internal_name=f"[{name}]")

    measures = [
        ("Region Sort", 'CASE [Region] WHEN "Central" THEN 4 WHEN "East" THEN 3 WHEN "South" THEN 2 ELSE 1 END'),
        ("Sales - CY", 'IF [Is Current Year] THEN [Sales] END'),
        ("Sales - PY", 'IF [FY Start] = [Selected FY Start] - 1 THEN [Sales] END'),
    ]
    for name, formula in measures:
        e.add_calculated_field(name, formula, role="measure", default_format=USD, internal_name=f"[{name}]")
    e.add_calculated_field("Current Year Sales", '{FIXED [Region], [Category To Display] : SUM([Sales - CY])}',
                           role="dimension", field_type="ordinal", default_format=USD,
                           internal_name="[Current Year Sales]")
    e.add_calculated_field(
        "Last Fiscal Panel Date", '{FIXED [FY Start], [Region], [Category To Display] : MAX([Order Date])}',
        "date", role="dimension", field_type="ordinal", internal_name="[Last Fiscal Panel Date]",
    )
    running = 'RUNNING_SUM(SUM([Sales]))'
    for name in ("Running Sum Sales", "YTD Area", "Last Sales Value"):
        condition = 'COUNT([Order Date]) > 0'
        if name == "Last Sales Value":
            condition += (' AND ATTR([Is Current Year]) AND '
                          'DATETRUNC("month", MAX([Order Date])) = '
                          'DATETRUNC("month", MAX([Last Fiscal Panel Date]))')
        formula = f'IF {condition} THEN {running} END'
        e.add_calculated_field(name, formula, table_calc="Rows", default_format=USD, internal_name=f"[{name}]")

    e.add_worksheet(SHEET)
    tooltip = ["ATTR(FY Display)", "ATTR(Region)", "ATTR(Category Separator)", "ATTR(Category To Display)",
               "ATTR(Year Order Date)", "ATTR(Month Order Date)", YTD, "SUM(Sales)"]
    pane = dict(color="Is Current Year", color_map={"true": TEAL, "false": GRAY},
                detail_extra=["FY Start", "FY Display Prev Year", "Region"], tooltip=tooltip,
                selection_relaxation="selection-relaxation-disallow", mark_sizing_off=True, breakdown="off")
    month_address = {"ordering_type": "Field", "ordering_field": MONTH}
    e.configure_layered_chart(
        SHEET,
        columns=["Region To Display", "Category To Display", "Total Label", "Current Year Sales", MONTH],
        rows=["Multiple Values", AREA, BAR],
        panes=[dict(pane, mark_type="Line"),
               dict(pane, mark_type="Line", axis="Multiple Values", size="Measure Names",
                    measure_values=[YTD, END], mark_style={"mark-markers-mode": "all", "size": "0.65"}),
               dict(pane, mark_type="Bar", axis=BAR, detail_extra=[*pane["detail_extra"], PREV], mark_style={"mark-color": TEAL, "size": "1.25"}),
               dict(pane, mark_type="Area", axis=AREA, mark_style={"mark-transparency": "86"})],
        fold_axes=False,
        sort_field="Region To Display", sort_descending="MIN(Region Sort)", sort_mode="computed",
        filters=[{"column": "Dates to Display", "values": [True]}],
        table_calc_overrides={field: [month_address] for field in (YTD, AREA, END)},
    )
    e.add_reference_line(SHEET, axis_field=BAR, value_field=PREV, scope="per-cell", label_type="none")
    e.configure_reference_line_style(SHEET, "refline0", {
        "fill-above": "#00000000", "fill-below": "#f5f5f5", "stroke-color": "#a9a9a9", "stroke-size": "2",
    })
    tooltip_runs = [
        {"field": tooltip[0], "bold": True}, {"text": " | "}, {"field": tooltip[1]},
        {"text": " "}, {"field": tooltip[2]}, {"text": " "}, {"field": tooltip[3]},
        {"text": "\n"}, {"field": tooltip[4]}, {"text": "/"}, {"field": tooltip[5]},
        {"text": "\nYTD Sales: "}, {"field": YTD}, {"text": "\nMonthly Sales: "}, {"field": "SUM(Sales)"},
    ]
    for index in range(4):
        e.configure_custom_tooltip(SHEET, tooltip_runs, pane_index=index)
    e.configure_worksheet_style(
        SHEET, background_color="#ffffff", hide_gridlines=True, hide_zeroline=True,
        hide_col_field_labels=True, hide_sort_controls=True,
        table_formats=[{"attr": "show-null-value-warning", "value": "false"}],
        axis_style={"encodings": [{"field": AREA, "class": "0", "scope": "rows", "fold": True, "synchronized": True}],
                    "per_field": [{"field": field, "class": "0", "scope": "rows", "attr": attr, "value": value}
                                  for field, attr, value in [(AREA, "display", "false"),
                                                             ("Multiple Values", "title", "YTD Sales"),
                                                             (BAR, "title", "Monthly Sales")]]},
        header_formats=[{"field": "Region To Display", "height": "32", "background-color": "#1b2156"},
                        {"field": "Category To Display", "height": "36"},
                        {"field": "Current Year Sales", "height": "32"}],
        label_formats=[{"field": "Region To Display", "font-size": "12", "font-weight": "bold", "color": "#ffffff"},
                       {"field": "Category To Display", "font-size": "12", "color": "#000000"},
                       {"field": "Current Year Sales", "font-size": "14", "font-weight": "bold", "color": TEAL},
                       {"field": MONTH, "text-format": "iLLLLL", "font-size": "8"},
                       {"field": "Multiple Values", "text-format": USD, "font-size": "8"},
                       {"field": BAR, "font-size": "8"}],
        size_style={"field": "Measure Names", "type": "catsize", "min_size": 0.36, "max_size": 1},
    )
    e.set_worksheet_rich_title(SHEET, [
        {"text": "Regional Sales Comparison: ", "fontsize": 16, "fontalignment": "1"},
        {"text": "<[Parameters].[Select FY]>", "fontsize": 16, "bold": True, "fontcolor": TEAL},
        {"text": " and ", "fontsize": 16},
        {"text": "<FY Display Prev Year>", "fontsize": 16, "bold": True, "fontcolor": "#aaaaaa"},
        {"text": "\n(Click on the Region name to display by Category)", "fontsize": 10, "fontalignment": "1"},
    ])
    zones = [
        {"type": "text", "text": "Can you create a sales dashboard by effectively utilising headers?",
         "font_size": 18, "bold": True, "absolute": {"x": 700, "y": 1000, "w": 98600, "h": 6300}},
        {"type": "worksheet", "name": SHEET, "show_title": True, "fit": "entire",
         "absolute": {"x": 2350, "y": 15000, "w": 95300, "h": 72000}},
        {"type": "paramctrl", "parameter": "Select FY", "mode": "compact",
         "absolute": {"x": 81900, "y": 7600, "w": 14500, "h": 6600}},
        {"type": "text", "text": "CHALLENGE BY: Chasoso (Hideaki Yamamoto)", "font_size": 8,
         "absolute": {"x": 700, "y": 90100, "w": 35000, "h": 3400}},
        {"type": "text", "text": "#WOW2024  |  WEEK 16  |  LEVEL 3", "font_size": 8,
         "absolute": {"x": 43500, "y": 90100, "w": 27000, "h": 3400}},
        {"type": "text", "text": "https://workout-wednesday.com/2024w16tab/", "font_size": 8,
         "absolute": {"x": 39800, "y": 95100, "w": 32000, "h": 3900}},
    ]
    e.add_dashboard(DASHBOARD, width=1200, height=750, worksheet_names=[SHEET],
                    layout={"type": "container", "direction": "floating", "children": zones})
    e.add_dashboard_action(DASHBOARD, "parameter", SHEET, caption="Set Region", source_field="Region",
                           target_parameter="Selected Region", clear_behavior="set-value", clear_value="s:LROOT:")
    e.set_active_dashboard(DASHBOARD)
    out = HERE / "outputs/replicated-workbook.twbx"
    out.parent.mkdir(exist_ok=True)
    e.save(out)
    return out


if __name__ == "__main__":
    print(build())
