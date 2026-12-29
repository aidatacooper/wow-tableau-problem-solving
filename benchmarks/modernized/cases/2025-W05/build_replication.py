"""Build the spatial-parameter challenge from the locked district and school extracts."""
from hashlib import file_digest
import json
from pathlib import Path

from cwtwb import TWBEditor

CASE = Path(__file__).resolve().parent
DISTRICTS = CASE / "inputs/School_District_Characteristics_-_Current.hyper"
SCHOOLS = CASE / "inputs/School_Neighborhood_Poverty_Estimates%2C_2020-21.hyper"
DASHBOARD = "2025_01_29_WW05_Spatial_Parameters"
PARAMETER = "Selected District Geometry"
EMPTY = "POINT EMPTY"
GEOMETRY = "COLLECT(Geometry)"
ROAD_LAYERS = {f"{prefix}-{kind}{suffix}": True
               for prefix in ("road", "tunnel", "bridge")
               for kind in ("street", "secondary", "primary", "trunk", "motorway")
               for suffix in ("", "-case")}
SELECTION = f"NOT ISNULL([{PARAMETER}])"


def build_workbook(district_input, school_input, output):
    editor = TWBEditor("")
    editor.set_hyper_connection(str(district_input))
    districts = editor.select_datasource("Sample _ Superstore (Simple)")
    editor.add_parameter(PARAMETER, datatype="spatial", default_value=EMPTY, domain_type="any")
    editor.add_calculated_field(
        "District Selected", SELECTION, datatype="boolean",
    )
    editor.add_worksheet("State")
    editor.configure_chart(
        "State", mark_type="Map", geographic_field=GEOMETRY,
        map_layer_mode="native", map_layers=[{
            "name": "School districts", "geometry": GEOMETRY, "geometry_as_detail": True,
            "mark_type": "Multipolygon", "detail": ["LEA_NAME"],
            "mark_color": "#4e79a7", "has_stroke": True, "stroke_color": "#17212b",
        }],
        filters=[{"column": "STATENAME", "values": ["WASHINGTON"],
                  "ui_domain": "database"}],
    )
    editor.configure_worksheet_style("State", map_style={"map_style": "dark", "washout": 0})
    editor.set_worksheet_selection_relaxation("State", enabled=True)
    editor.configure_custom_tooltip("State", [{"field": "LEA_NAME", "bold": True}], layer_name="School districts")

    editor.add_hyper_datasource("School Locations", str(school_input))
    editor.add_calculated_field(
        "School Intersects District",
        f"INTERSECTS([{PARAMETER}], [Geometry])",
        datatype="boolean",
    )
    editor.add_worksheet("District")
    editor.configure_chart(
        "District", mark_type="Map", geographic_field=GEOMETRY,
        map_layer_mode="native", map_layers=[{
            "name": "Schools", "geometry": GEOMETRY, "geometry_as_detail": True,
            "mark_type": "Circle", "detail": ["NAME"],
        }],
        filters=[{"column": "School Intersects District", "values": [True], "ui_domain": "database"}],
    )
    editor.configure_worksheet_style(
        "District", map_style={"map_style": "dark", "washout": 0, "layers": ROAD_LAYERS},
    )
    editor.set_worksheet_selection_relaxation("District", enabled=True)
    editor.configure_custom_tooltip("District", [{"text": "School: "}, {"field": "NAME"}], layer_name="Schools")

    editor.select_datasource(districts)
    editor.add_dashboard(DASHBOARD, width=1000, height=800, layout={
        "type": "container", "direction": "vertical", "style": {"background-color": "#242424"},
        "children": [
            {"type": "container", "direction": "horizontal", "fixed_size": 72, "children": [
                {"type": "text", "text": "CAN YOU USE SPATIAL PARAMETERS?",
                 "font_size": "22", "font_color": "#ffffff", "bold": True},
                {"type": "filter", "worksheet": "State", "field": "STATENAME",
                 "caption": "State", "mode": "dropdown", "values": "database", "show_all": False,
                 "fixed_size": 166},
            ]},
            {"type": "container", "direction": "horizontal", "children": [
                {"type": "worksheet", "name": "State", "show_title": False, "fit": "entire"},
                {"type": "worksheet", "name": "District", "show_title": False, "fit": "entire",
                 "visibility": {"field": "District Selected", "initially_visible": False}},
            ]},
            {"type": "text", "text": "Challenge by Kyle Yetter  ·  #WOW2025 | WEEK 5",
             "fixed_size": 40, "font_size": "12", "font_color": "#ffffff", "bold": True},
            {"type": "text", "text": "Data: School District Characteristics and School Neighborhood Poverty Estimates",
             "fixed_size": 35, "font_size": "10", "font_color": "#ffffff"},
        ],
    })
    editor.add_dashboard_action(
        DASHBOARD, "parameter", source_sheet="State", source_field=GEOMETRY,
        target_parameter=PARAMETER, caption="Select school district", aggregation="collect",
        event_type="on-select", clear_behavior="set-value", clear_value="g:GEOGRAPHY()",
    )
    editor.set_active_dashboard(DASHBOARD)
    for sheet in ("State", "District"):
        editor.set_window_state(sheet, hidden=True)
    editor.save(output, validate=False)


def build():
    lock = json.loads((CASE / "inputs/source-lock.json").read_bytes())
    assert lock["source_workbook_used_by_builder"] is False
    district, school = lock["extracted_data"]
    for record, path in ((district, DISTRICTS), (school, SCHOOLS)):
        assert record["file"] == path.relative_to(CASE).as_posix() and record["bytes"] == path.stat().st_size
        with path.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == record["sha256"]
    output = CASE / "outputs/replicated-workbook.twbx"
    output.parent.mkdir(exist_ok=True)
    build_workbook(DISTRICTS, SCHOOLS, output)
    return output


if __name__ == "__main__":
    print(build())
