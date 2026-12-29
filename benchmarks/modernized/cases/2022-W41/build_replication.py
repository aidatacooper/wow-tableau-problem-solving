"""从锁定的 Superstore 订单表独立构建 WW41。"""

from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "inputs" / "Sample _ Superstore.hyper"
ORDERS = "Orders_ECFCA1FB690A41FE803BC071773BA862"
OUTPUT = HERE / "outputs" / "replicated-workbook.twbx"
DASHBOARD = "Sales YoY by"
YEARS = {"2022": "#d67c26", "2021": "#438ec3", "2020": "#4ab18d", "2019": "#d398bd"}
PURPLE = "#746bb5"
LINK = "https://www.workout-wednesday.com/wow2022-week-41-can-you-do-yoy-comparisons/"
IN_RANGE = {"column": "Dates to Include", "values": [True]}


def add_calculations(editor):
    for name, value in (
        ("pToday", "#2022-10-10#"),
        ("pStartDate", "#2022-01-01#"),
        ("pEndDate", "#2022-10-10#"),
    ):
        editor.add_parameter(name, datatype="date", default_value=value, domain_type="any")
    editor.add_parameter(
        "pDatePart", datatype="string", default_value='"month"', domain_type="list",
        allowed_values=["day", "week", "month"], alias="Month",
        allowed_aliases={"day": "Day", "week": "Week", "month": "Month"},
    )
    editor.add_parameter("pDateHovered", datatype="string", default_value='""', domain_type="any")

    dimensions = [
        ("Order Date Year", "YEAR([Order Date])", "integer", "ordinal"),
        ("Weekday", "DATENAME('weekday', [Order Date])", "string", "nominal"),
        ("First Day Current Year", "DATE(DATETRUNC('year', [Parameters].[pToday]))", "date", "ordinal"),
        ("Weekday of 1st Day Current Year", "DATENAME('weekday', [First Day Current Year])", "string", "nominal"),
        ("Date of 1st weekday Per Year", "{ FIXED [Order Date Year] : MIN(IF [Weekday] = [Weekday of 1st Day Current Year] THEN [Order Date] END) }", "date", "ordinal"),
        ("Days from Date", "DATEDIFF('day', [Date of 1st weekday Per Year], [Order Date])", "integer", "ordinal"),
        ("Baseline Date", "DATE(DATEADD('day', [Days from Date], [First Day Current Year]))", "date", "ordinal"),
        ("Date to Plot", "DATE(CASE [Parameters].[pDatePart] WHEN 'week' THEN DATETRUNC('week', [Baseline Date], 'monday') WHEN 'month' THEN DATETRUNC('month', [Baseline Date]) ELSE [Baseline Date] END)", "date", "ordinal"),
        ("Dates to Include", "[Baseline Date] >= [Parameters].[pStartDate] AND [Baseline Date] <= [Parameters].[pEndDate]", "boolean", "nominal"),
        ("Date to Plot String", "STR([Date to Plot])", "string", "nominal"),
        ("Filter On Hover", "[Parameters].[pDateHovered] = '' OR [Date to Plot] = DATE([Parameters].[pDateHovered])", "boolean", "nominal"),
    ]
    for name, formula, datatype, field_type in dimensions:
        editor.add_calculated_field(name, formula, datatype=datatype, role="dimension", field_type=field_type)
    editor.add_calculated_field("Year Label Position", "MIN(0)", role="measure", field_type="quantitative")
    editor.add_calculated_field(
        "YoY Sales Change", "(SUM([Sales]) - LOOKUP(SUM([Sales]), 1)) / ABS(LOOKUP(SUM([Sales]), 1))",
        role="measure", field_type="quantitative", table_calc="Rows", default_format='*"(↑ "0.0%")";"(↓ "0.0%")"',
    )
    editor.add_calculated_field(
        "Daily Aligned Sales Change", "(SUM([Sales]) - LOOKUP(SUM([Sales]), -1)) / ABS(LOOKUP(SUM([Sales]), -1))",
        role="measure", field_type="quantitative", table_calc="Rows", default_format="*↑ 0.0%; ↓ 0.0%",
    )
    editor.set_field_format("Sales", 'n"$"#,##0,.0K;-"$"#,##0,.0K')


def add_trend(editor):
    editor.add_worksheet("Trend")
    editor.configure_chart(
        "Trend", mark_type="Line", columns=["EXACTDATE(Date to Plot)"], rows=["SUM(Sales)"],
        color="Order Date Year", detail="ATTR(Date to Plot String)", tooltip=["MIN(Order Date)", "MIN(Date to Plot)"],
        filters=[IN_RANGE], mark_sizing_off=True,
    )
    editor.set_datasource_color_palette("Order Date Year", YEARS)
    editor.configure_worksheet_style(
        "Trend", hide_gridlines=True, hide_zeroline=True, hide_borders=True,
        label_formats=[
            {"field": "SUM(Sales)", "text-format": "n#,##0,K;-#,##0,K"},
            {"field": "EXACTDATE(Date to Plot)", "text-format": "*mmm d"},
        ],
        cell_formats=[
            {"field": "MIN(Order Date)", "text-format": "*dd mmm yyyy"},
            {"field": "EXACTDATE(Date to Plot)", "text-format": "*dd mmm yyyy"},
        ],
        axis_style={"per_field": [
            {"field": "EXACTDATE(Date to Plot)", "attr": "title", "value": "", "class": 0, "scope": "cols"},
        ]},
        panes_style={"0": {"mark_style": {"size": "2.0", "mark-labels-show": "false"}}},
    )
    editor.configure_custom_tooltip("Trend", runs=[
        {"text": "Equalized Date: "}, {"field": "MIN(Date to Plot)", "bold": True},
        {"text": "\nActual Date: "}, {"field": "MIN(Order Date)", "bold": True},
        {"text": "\nSales: "}, {"field": "SUM(Sales)", "bold": True},
    ])


def add_bars(editor):
    editor.add_worksheet("Bar")
    editor.configure_layered_chart(
        "Bar", columns=["Multiple Values", "SUM(Sales)"], rows=["Order Date Year"],
        axis_shelf="columns", fold_axes=False,
        sort_field="Order Date Year", sort_descending="Order Date Year", sort_mode="shelf",
        filters=[IN_RANGE, {"column": "Filter On Hover", "values": [True]}],
        table_calc_overrides={"YoY Sales Change": [{
            "ordering_type": "Field", "ordering_field": "Order Date Year",
        }]},
        panes=[
            {"axis": "SUM(Sales)", "mark_type": "Bar", "color": "Order Date Year", "mark_sizing_off": True,
             "labels": ["SUM(Sales)", "YoY Sales Change"],
             "label_runs": [{"field": "SUM(Sales)"}, {"text": "\n"}, {"field": "YoY Sales Change"}],
             "mark_style": {"size": "1.36", "mark-labels-show": "true", "mark-transparency": "132",
                            "has-stroke": "true", "stroke-color": "#666666"}},
            {"axis": "Multiple Values", "mark_type": "GanttBar", "color": "Order Date Year", "mark_sizing_off": True,
             "measure_values": ["Year Label Position", "SUM(Sales)"], "label": "Order Date Year",
             "mark_style": {"size": "0.01", "mark-labels-show": "true", "mark-labels-cull": "false",
                            "mark-transparency": "0", "has-stroke": "false", "mark-labels-mode": "range",
                            "mark-labels-range-field": "Multiple Values", "mark-labels-range-min": "true",
                            "mark-labels-range-max": "false"}},
        ],
    )
    editor.configure_worksheet_style(
        "Bar", hide_row_label="Order Date Year", hide_gridlines=True, hide_zeroline=True,
        hide_borders=True, hide_table_dividers=True, hide_row_field_labels=True, disable_tooltip=True,
        axis_style={
            "render-fold-reversed": "true",
            "encodings": [{"field": "SUM(Sales)", "class": 0, "scope": "cols", "fold": True, "synchronized": True}],
            "per_field": [
                {"field": field, "class": 0, "scope": "cols", "attr": "display", "value": "false"}
                for field in ("SUM(Sales)", "Multiple Values")
            ],
        },
        panes_style={
            "1": {"cell_style": {"text-align": "right", "text-orientation": "0"},
                  "datalabel_style": {"color-mode": "auto", "font-size": "9"}},
            "2": {"cell_style": {"text-align": "right", "text-orientation": "90"},
                  "datalabel_style": {"color-mode": "match", "font-weight": "bold", "font-size": "12"}},
        },
    )


def add_data_check(editor):
    editor.add_worksheet("CHK:Data")
    editor.configure_layered_chart(
        "CHK:Data", columns=["Measure Names"], axis_shelf="columns",
        rows=["[Order Date]", "Order Date Year", "Weekday", "Weekday of 1st Day Current Year",
              "[Date of 1st weekday Per Year]", "Days from Date", "[Baseline Date]", "[Date to Plot]"],
        panes=[{
            "mark_type": "Automatic", "label": "Multiple Values",
            "measure_values": ["SUM(Sales)", "Daily Aligned Sales Change"],
            "mark_style": {"mark-labels-show": "true"},
        }],
        filters=[IN_RANGE],
        table_calc_overrides={"Daily Aligned Sales Change": [{
            "ordering_type": "Field",
            "order": [
                "Order Date", {"field": "Weekday", "reference": "instance"},
                "Weekday of 1st Day Current Year", "Date of 1st weekday Per Year", "Baseline Date", "Order Date Year",
            ],
        }]},
    )


def box(x, y, w, h):
    return {"x": x, "y": y, "w": w, "h": h}


def text(value, position, *, size="9", color="#222222", align="0", bold=False, link=None):
    run = {"text": value, "font_size": size, "font_color": color, "font_alignment": align, "bold": bold}
    if link:
        run["hyperlink"] = f"tabdoc:load-url url=&quot;{link}&quot;"
    return {"type": "text", "runs": [run], "absolute": position, "style": {"margin": "0"}}


def add_dashboard(editor):
    def worksheet(name, position):
        return {"type": "worksheet", "name": name, "show_title": False, "fit": "entire", "absolute": position}

    def control(parameter, mode, position):
        return {"type": "paramctrl", "parameter": parameter, "mode": mode, "show_title": False, "absolute": position}

    layout = {"type": "container", "direction": "floating", "children": [
        text("Sales YoY by", box(1250, 2500, 14600, 6900), size="19", bold=True),
        control("pDatePart", "compact", box(16000, 3500, 10400, 4200)),
        text("Current Year Dates in View", box(71650, 650, 26450, 4500), align="1", bold=True),
        control("pStartDate", "datetime", box(71650, 5500, 10400, 4900)),
        text("to", box(82300, 5500, 2300, 4200), align="1"),
        control("pEndDate", "datetime", box(85000, 5500, 11100, 4900)),
        {"type": "empty", "absolute": box(5000, 12500, 90000, 175), "style": {"background_color": "#b4b4b4", "margin": "0"}},
        text("Hover over a date to filter the chart to the right", box(1300, 14500, 68700, 3800), color=PURPLE),
        text("Hover over a year to highlight its trend", box(72300, 14500, 26300, 3800), color=PURPLE),
        worksheet("Trend", box(1150, 18500, 70600, 69000)),
        worksheet("Bar", box(71650, 18500, 27450, 69000)),
        text("CHALLENGE BY : Liam Huffman", box(1250, 89600, 33000, 3900), size="8", color=PURPLE),
        text("#WOW2022 | WEEK 41", box(34500, 89600, 33000, 3900), size="8", color=PURPLE, align="1"),
        text("RECREATED BY : Donna Coles", box(67500, 89600, 31250, 3900), size="8", color=PURPLE, align="2"),
        text(LINK, box(1250, 94700, 97500, 4100), size="8", color="#237ca4", align="1", link=LINK),
    ]}
    editor.add_dashboard(DASHBOARD, width=1150, height=600, layout=layout, worksheet_names=["Trend", "Bar"])
    editor.add_dashboard_action(
        DASHBOARD, "highlight", source_sheet="Bar", target_sheet="Trend",
        fields=["Order Date Year"], event_type="on-hover", caption="Highlight Trend",
    )
    editor.add_dashboard_action(
        DASHBOARD, "parameter", source_sheet="Trend", source_field="ATTR(Date to Plot String)",
        target_parameter="pDateHovered", aggregation="attr", event_type="on-hover",
        clear_behavior="set-value", clear_value="s:LROOT:", caption="Filter Bars",
    )
    editor.set_worksheet_hidden("Trend")
    editor.set_worksheet_hidden("Bar")
    editor.set_active_dashboard(DASHBOARD)


def build():
    editor = TWBEditor("")
    editor.set_hyper_connection(str(SOURCE), table_name=ORDERS)
    editor.set_date_options(start_of_week="monday")
    add_calculations(editor)
    add_trend(editor)
    add_bars(editor)
    add_data_check(editor)
    add_dashboard(editor)
    OUTPUT.parent.mkdir(exist_ok=True)
    editor.save(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    print(build())
