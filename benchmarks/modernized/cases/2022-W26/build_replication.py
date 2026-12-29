"""从三份锁定 Hyper 数据和公开 cwtwb 接口构建 WW26。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
OUTPUT = HERE / "outputs" / "replicated-workbook.twbx"
DASHBOARD = "2022_06_29_WW26_Dynamic_Relative_Date_Filter"
ORDERS = "Orders_ECFCA1FB690A41FE803BC071773BA862"
DATE_PARTS = "federated_0hg1wr00pm4u99121eqho1.hyper"
OPTIONS = "federated_1kok2zv06r68s61cj032r0.hyper"
PARTS = ["day", "week", "month", "quarter", "year"]
SHEETS = ["Chart", "Date Part Selector", "Relative Date Selector", "Date Range", "Relative Date Input Display"]


def dimension(editor, name, formula, datatype="string", field_type="nominal"):
    editor.add_calculated_field(name, formula, datatype=datatype, role="dimension", field_type=field_type)


def measure(editor, name, formula):
    editor.add_calculated_field(name, formula, datatype="real", role="measure", field_type="quantitative")


def parameters(editor):
    editor.add_parameter("Display precision", "string", '"week"', "list",
                         allowed_values=PARTS,
                         allowed_aliases={part: part.title() for part in PARTS}, alias="Week")
    editor.add_parameter("Relative unit", "string", '"quarter"', "any")
    editor.add_parameter("Relative option", "integer", "2", "any")
    editor.add_parameter("Anchor date", "date", "#2022-12-31#", "any")
    editor.add_parameter("Period count", "integer", "5", "any")


def add_sales_views(editor):
    editor.set_hyper_connection(str(INPUTS / "Sample _ Superstore.hyper"), table_name=ORDERS)
    editor.set_date_options(start_of_week="sunday")
    dimension(editor, "Display Date", "DATE(DATETRUNC([Parameters].[Display precision], [Order Date]))", "date", "quantitative")
    dimension(editor, "Period Start", "DATE(DATETRUNC([Parameters].[Relative unit], [Parameters].[Anchor date]))", "date", "ordinal")
    dimension(editor, "Dates To Show", """CASE [Parameters].[Relative option]
WHEN 1 THEN [Order Date] >= DATEADD([Parameters].[Relative unit], -1, [Period Start])
    AND [Order Date] < [Period Start]
WHEN 2 THEN [Order Date] >= [Period Start]
    AND [Order Date] < DATEADD([Parameters].[Relative unit], 1, [Period Start])
WHEN 3 THEN [Order Date] >= DATEADD([Parameters].[Relative unit], 1, [Period Start])
    AND [Order Date] < DATEADD([Parameters].[Relative unit], 2, [Period Start])
WHEN 4 THEN [Order Date] > DATEADD([Parameters].[Relative unit], -[Parameters].[Period count], [Period Start])
    AND [Order Date] <= [Period Start]
WHEN 5 THEN [Order Date] >= [Period Start]
    AND [Order Date] < DATEADD([Parameters].[Relative unit], [Parameters].[Period count], [Period Start])
WHEN 6 THEN [Order Date] >= [Period Start] AND [Order Date] <= [Parameters].[Anchor date]
ELSE FALSE END""", "boolean")
    dates = [{"column": "Dates To Show", "values": [True]}]
    editor.set_field_format("Sales", 'n"$"#,##0')
    editor.add_worksheet("Chart")
    editor.configure_chart("Chart", mark_type="Line", columns=["EXACTDATE(Display Date)"], tooltip=["MIN(Display Date)"],
                           rows=["SUM(Sales)"], filters=dates)
    editor.configure_worksheet_style("Chart", pane_mark_style={"mark-color": "#555555"},
                                    axis_style={"per_field": [
                                        {"field": "EXACTDATE(Display Date)", "attr": "title", "class": 0, "scope": "cols", "value": ""},
                                    ]})
    editor.configure_custom_tooltip("Chart", [{"field": "MIN(Display Date)", "bold": True},
                                               {"text": "\nSales: "}, {"field": "SUM(Sales)", "bold": True}])
    editor.add_worksheet("Date Range")
    editor.configure_chart("Date Range", mark_type="Text", filters=dates, label="MIN(Order Date)",
                           label_extra=["MAX(Order Date)"], label_runs=[{"field": "MIN(Order Date)"},
                                {"text": " to "}, {"field": "MAX(Order Date)"}])
    editor.configure_worksheet_style("Date Range", disable_tooltip=True,
                                     pane_cell_style={"text-align": "center", "vertical-align": "center"})


def selector_constants(editor):
    dimension(editor, "Click True", "TRUE", "boolean")
    dimension(editor, "Click False", "FALSE", "boolean")


def hide_discrete_headers(editor, sheet, fields):
    editor.configure_worksheet_style(sheet, disable_tooltip=True, hide_table_dividers=True,
                                     hide_col_field_labels=True, hide_row_field_labels=True,
                                     hide_gridlines=True, hide_zeroline=True, hide_axes=True,
                                     label_formats=[{"field": field, "attr": "display", "value": "false"} for field in fields])


def add_date_parts(editor):
    editor.add_hyper_datasource("Relative Date Parts", str(INPUTS / DATE_PARTS))
    dimension(editor, "Datepart Lower", "LOWER([Datepart])")
    ranking = " ".join(f"WHEN '{p.title()}' THEN {i}" for i, p in enumerate(reversed(PARTS), 1))
    dimension(editor, "Tab Order", f"CASE [Datepart] {ranking} END", "integer", "ordinal")
    dimension(editor, "Selected Date Part", "[Datepart Lower] = [Parameters].[Relative unit]", "boolean")
    measure(editor, "Tab Height", "MIN(1)")
    selector_constants(editor)
    sheet = "Date Part Selector"
    editor.add_worksheet(sheet)
    editor.configure_layered_chart(sheet, columns=["Tab Order"], rows=["AGG(Tab Height)"],
        panes=[{"mark_type": "Bar", "color": "Selected Date Part", "label": "Datepart",
                "detail_extra": ["Datepart Lower", "Click True", "Click False"],
                "mark_style": {"size": "1", "mark-labels-show": "true"},
                "cell_style": {"text-align": "center", "vertical-align": "center"}}])
    editor.set_datasource_color_palette("Selected Date Part", {"true": "#d3d3d3", "false": "#ffffff"})
    hide_discrete_headers(editor, sheet, ["Tab Order"])
    editor.configure_worksheet_style(sheet, pane_cell_style={"text-align": "center", "vertical-align": "center"},
                                     axis_style=selector_axis("AGG(Tab Height)", "rows", 0, 1))


def selector_axis(field, scope, minimum, maximum):
    return {"per_field": [{"field": field, "attr": "display", "class": 0, "scope": scope, "value": "false"}],
            "encodings": [{"field": field, "attr": "space", "class": 0, "scope": scope, "field-type": "quantitative",
                           "type": "space", "range-type": "fixed", "min": minimum, "max": maximum}]}


def radio_shapes(editor, directory):
    filenames = {}
    for state in ("true", "false"):
        image = Image.new("RGBA", (32, 32))
        ImageDraw.Draw(image).ellipse((4, 4, 27, 27), outline="#898989", width=3,
                                      fill="#898989" if state == "true" else None)
        path = directory / f"radio-{state}.png"
        image.save(path)
        filenames[state] = str(path)
    editor.set_shape_palette("Selected Relative Date Option", filenames, palette="WW26 Radio")


def add_relative_options(editor, directory):
    editor.add_hyper_datasource("Relative Date Options", str(INPUTS / OPTIONS))
    dimension(editor, "Option Key", "INT([Option ID])", "integer", "ordinal")
    dimension(editor, "Option Column", "INT([Option Key] > 3)", "integer", "ordinal")
    dimension(editor, "Option Row", "([Option Key] - 1) % 3 + 1", "integer", "ordinal")
    dimension(editor, "Selected Relative Date Option", "[Option Key] = [Parameters].[Relative option]", "boolean")
    editor.add_calculated_field("Option Label", """IF [Parameters].[Relative unit] = 'day' AND [Option Key] <= 3 THEN
    CASE [Option Key] WHEN 1 THEN 'Yesterday' WHEN 2 THEN 'Today' WHEN 3 THEN 'Tomorrow' END
ELSEIF [Option Type] = 'n periods' THEN
    [Option Text] + ' ' + STR([Parameters].[Period count]) + ' ' + [Parameters].[Relative unit] + 's'
ELSEIF [Option Key] = 6 THEN
    UPPER(LEFT([Parameters].[Relative unit], 1)) + MID([Parameters].[Relative unit], 2) + ' ' + [Option Text]
ELSE [Option Text] + ' ' + [Parameters].[Relative unit] END""", datatype="string", role="dimension", field_type="nominal")
    measure(editor, "Radio Position", "MIN(0.0)")
    selector_constants(editor)
    sheet = "Relative Date Selector"
    editor.add_worksheet(sheet)
    editor.configure_layered_chart(sheet, columns=["Option Column", "AGG(Radio Position)"], rows=["Option Row"], axis_shelf="columns",
        panes=[{"mark_type": "Shape", "shape": "Selected Relative Date Option", "label": "Option Label",
                "detail_extra": ["Option Key", "Click True", "Click False"],
                "mark_style": {"size": "0.43", "mark-labels-show": "true"}}])
    radio_shapes(editor, directory)
    hide_discrete_headers(editor, sheet, ["Option Column", "Option Row"])
    editor.configure_worksheet_style(sheet, axis_style=selector_axis("AGG(Radio Position)", "cols", -0.1, 1))
    editor.configure_custom_label(sheet, [{"text": " "}, {"field": "Option Label"}])
    editor.add_worksheet("Relative Date Input Display")
    editor.configure_chart("Relative Date Input Display", mark_type="Text", label="Option Label",
                           filters=[{"column": "Selected Relative Date Option", "values": [True]}])
    editor.configure_worksheet_style("Relative Date Input Display", disable_tooltip=True,
                                     pane_cell_style={"text-align": "left", "vertical-align": "center"})


def sheet(name, height=None, fit="entire", style=None):
    definition = {"type": "worksheet", "name": name, "show_title": False, "fit": fit, "style": style or {"margin": 4}}
    if height:
        definition["fixed_size"] = height
    return definition


def parameter(name, caption, mode, margin=5):
    return {"type": "paramctrl", "parameter": name, "caption": caption, "mode": mode,
            "style": {"margin": margin}}


def text(content, height, alignment="0", size="9", hyperlink=None):
    run = {"text": content, "font_alignment": alignment, "font_size": size, "font_color": "#333333"}
    if hyperlink:
        run["hyperlink"] = hyperlink
    return {"type": "text", "runs": [run], "fixed_size": height, "style": {"margin": 4}}


def add_dashboard(editor, sales_source, part_source, options_source):
    precision = parameter("Display precision", "Select Date Precision", "compact")
    precision["fixed_size"] = 197
    summary = {"type": "container", "fixed_size": 204, "children": [
        {"type": "empty", "fixed_size": 20},
        sheet("Relative Date Input Display", style={"margin": 1, "border-color": "#c0c0c0", "border-style": "solid", "border-width": 1}),
    ]}
    challenge = "https://www.workout-wednesday.com/2022w26tab/"
    base = {"type": "container", "absolute": {"x": 800, "y": 0, "w": 98400, "h": 99000}, "children": [
        text("Let's make a dynamic relative date filter!", 64, size="15"),
        {"type": "container", "direction": "horizontal", "fixed_size": 52, "children": [precision, summary, {"type": "empty"}]},
        sheet("Chart"),
        {"type": "container", "direction": "horizontal", "fixed_size": 32, "children": [
            text("CHALLENGE BY : SEAN MILLER", 328), text("#WOW2022  |  WEEK 26", 328, "1"),
            text("AUTHOR REFERENCE : DONNA COLES", 328, "2"),
        ]},
        text(challenge, 32, "1", hyperlink=f'tabdoc:load-url url="{challenge}"'),
    ]}
    separator = {"type": "empty", "fixed_size": 1, "style": {"background-color": "#c0c0c0", "margin-left": 10, "margin-right": 10}}
    panel = {"type": "container", "absolute": {"x": 24000, "y": 15000, "w": 65100, "h": 42125},
        "style": {"background-color": "#ffffff", "border-color": "#555555", "border-style": "solid", "border-width": 1},
        "children": [sheet("Date Part Selector", 68), separator, sheet("Relative Date Selector", 151),
            {"type": "container", "direction": "horizontal", "fixed_size": 64, "children": [
                parameter("Anchor date", "Anchor Date", "datetime", 18),
                parameter("Period count", "Select n Periods", "type_in", 18),
            ]}, separator, sheet("Date Range")]}
    editor.add_dashboard(DASHBOARD, width=1000, height=800, worksheet_names=SHEETS,
                         layout={"type": "container", "direction": "floating", "children": [base, panel]})
    editor.add_dashboard_toggle_button(DASHBOARD, ["Date Part Selector", "Relative Date Selector", "Date Range"],
        target_parameters=["Anchor date", "Period count"], initially_hidden=True,
        caption_shown="▲", caption_hidden="▼", position={"x": 410, "y": 83, "w": 46, "h": 25})
    for source, sheet_name, field, target in (
        (part_source, "Date Part Selector", "Datepart Lower", "Relative unit"),
        (options_source, "Relative Date Selector", "Option Key", "Relative option"),
    ):
        editor.select_datasource(source)
        editor.add_dashboard_action(DASHBOARD, "parameter", source_sheet=sheet_name, source_field=field,
                                    target_parameter=target, aggregation="attr", caption=f"Set {target}")
        action_caption = f"Deselect {sheet_name}"
        editor.add_dashboard_action(DASHBOARD, "filter", source_sheet=sheet_name, target_sheet=sheet_name,
                                    field_mappings={"Click True": "Click False"}, clear_behavior="show-all",
                                    caption=action_caption)
        # Click False 恒为假，初始 false 保留控件的所有标记。
        editor.initialize_dashboard_filter_action(DASHBOARD, action_caption, {"Click False": [False]})
    editor.select_datasource(sales_source)
    editor.set_active_dashboard(DASHBOARD)


def build():
    editor = TWBEditor("")
    editor.clear_worksheets()
    parameters(editor)
    add_sales_views(editor)
    sales_source = editor.field_registry.datasource_name
    add_date_parts(editor)
    part_source = editor.field_registry.datasource_name
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        add_relative_options(editor, Path(temporary))
        options_source = editor.field_registry.datasource_name
        add_dashboard(editor, sales_source, part_source, options_source)
        # 离线验证器负责保存后的 XSD 和结构门禁，禁止保存时探测 Cloud。
        editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == "__main__":
    print(build())
