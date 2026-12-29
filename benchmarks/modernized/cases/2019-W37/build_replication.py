"""Build WW37's region-selected rounded-bar comparison from locked Hyper."""

from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent

HYPER = next((HERE / "inputs").glob("*.hyper"))
OUTPUTS = HERE / "outputs"


def configure_rounded_measure_values(editor: TWBEditor) -> None:
    """Use the same measure order on the synchronized bar and cap axes."""
    measures = ["Region % of Sales", "MIN(Rounded Bar Start)", "MIN(Full Bar)"]
    active, track = "#ed7370", "#d3d3d3"

    def pane(mark: str, **settings) -> dict:
        return {
            "mark_type": mark,
            "breakdown": "off",
            "selection_relaxation": "disallow",
            "mark_sizing_off": True,
            "color": "Measure Names",
            "mark_style": {
                "size": "0.53773480653762817",
                "mark-labels-show": "true" if mark == "Bar" else "false",
                "mark-labels-cull": "true",
            },
            **settings,
        }

    editor.configure_layered_chart(
        "Viz",
        rows=["Sub-Category"],
        columns=["Multiple Values", "Multiple Values"],
        axis_shelf="cols",
        synchronized=True,
        hide_axes=True,
        measure_names_order=measures,
        panes=[
            pane("Automatic", measure_values=measures,
                 color_map=dict(zip(measures, (active, active, track)))),
            pane("Bar", axis="Multiple Values", label="LABEL: % Sales"),
            pane("Circle", axis="Multiple Values"),
        ],
    )


def build(path: Path) -> Path:
    editor = TWBEditor("")
    editor.set_hyper_connection(str(HYPER), table_name="Extract")
    editor.add_parameter(
        "Region Param",
        datatype="string",
        default_value="East",
        domain_type="list",
        allowed_values=["Central", "East", "South", "West"],
    )
    editor.add_calculated_field(
        "Region Sales",
        "IF [Region] = [Parameters].[Region Param] THEN [Sales] END",
        datatype="real",
    )
    editor.add_calculated_field(
        "Region % of Sales", "SUM([Region Sales]) / SUM([Sales])", datatype="real"
    )
    editor.add_calculated_field(
        "LABEL: % Sales",
        "STR(ROUND([Region % of Sales] * 100, 0)) + '%'",
        datatype="string",
        role="measure",
        field_type="nominal",
    )
    editor.add_calculated_field("Rounded Bar Start", "0", datatype="real")
    editor.add_calculated_field("Full Bar", "1", datatype="real")
    editor.add_calculated_field(
        "Dynamic Title",
        "'WEEK 37: WHAT PERCENT OF SALES IS FROM THE ' + UPPER([Parameters].[Region Param]) + ' REGION?'",
        datatype="string",
        role="measure",
        field_type="nominal",
    )
    editor.add_worksheet("Title")
    editor.configure_chart("Title", mark_type="Text", label="Dynamic Title")
    editor.configure_worksheet_style(
        "Title",
        hide_axes=True,
        hide_gridlines=True,
        hide_zeroline=True,
        hide_table_dividers=True,
        pane_datalabel_style={
            "font-size": "14",
            "font-family": "Tableau Medium",
            "font-weight": "bold",
            "text-align": "left",
            "vertical-align": "center",
        },
    )
    editor.add_worksheet("Viz")
    configure_rounded_measure_values(editor)
    editor.configure_worksheet_style(
        "Viz",
        hide_axes=True,
        hide_gridlines=True,
        hide_zeroline=True,
        hide_table_dividers=False,
        hide_row_field_labels=True,
        axis_style={"encodings": [{
            "attr": "space", "class": "0", "scope": "cols",
            "field": "Multiple Values", "field-type": "quantitative",
            "min": "-0.01", "range-type": "fixedmin", "type": "space",
        }]},
        panes_style=[
            {},
            {"cell_style": {"text-align": "right", "vertical-align": "center"},
             "datalabel_style": {"font-size": "8"}},
        ],
    )
    editor.add_worksheet("Data")
    editor.configure_chart(
        "Data",
        mark_type="Text",
        columns=["Sub-Category"],
        rows=["SUM(Sales)", "SUM(Region Sales)"],
    )
    editor.add_dashboard(
        "WW37 Rounded Bar Chart",
        width=600,
        height=800,
        layout={
            "type": "container",
            "direction": "vertical",
            "children": [
                {
                    "type": "container",
                    "direction": "horizontal",
                    "fixed_size": 80,
                    "children": [
                        {
                            "type": "worksheet",
                            "name": "Title",
                            "show_title": False,
                            "fit": "entire",
                            "weight": 1,
                        },
                        {
                            "type": "paramctrl",
                            "parameter": "Region Param",
                            "show_title": False,
                            "mode": "compact",
                            "fixed_size": 120,
                        },
                    ],
                },
                {
                    "type": "worksheet",
                    "name": "Viz",
                    "fit": "entire",
                    "show_title": False,
                    "weight": 1,
                },
                {
                    "type": "text",
                    "text": "#WORKOUTWEDNESDAY  |  2019  |  WEEK 37\nDESIGNED BY: LUKE STANKE                       RECREATED BY: DONNA COLES",
                    "font_size": "8",
                    "color": "#ed7370",
                    "fixed_size": 52,
                },
            ],
        },
        worksheet_names=["Title", "Viz"],
    )
    OUTPUTS.mkdir(exist_ok=True)
    editor.save(path, validate=False)
    return path


if __name__ == "__main__":
    print(build(HERE / "outputs" / "replicated-workbook.twbx"))
