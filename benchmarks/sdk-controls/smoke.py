"""A two-table SDK smoke test with synthetic employee days and no network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb import TWBEditor
from cwtwb.validator import load_workbook_root, validate_against_schema
import tableauhyperapi as h


def build(folder):
    folder = Path(folder)
    data = folder / "staff.hyper"
    with h.HyperProcess(h.Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                        parameters={"log_config": ""}) as hp:
        with h.Connection(hp.endpoint, str(data), h.CreateMode.CREATE) as db:
            db.execute_command('CREATE SCHEMA "Extract"')
            db.execute_command('CREATE TABLE "Extract"."Staff" ("Person" TEXT, "Team" TEXT, "Start" DATE, "End" DATE)')
            db.execute_command('CREATE TABLE "Extract"."Days" ("Day" DATE)')
            db.execute_command("""INSERT INTO "Extract"."Staff" VALUES
                ('A', 'West', DATE '2025-12-29', DATE '2026-01-02'),
                ('B', 'East', DATE '2026-01-02', NULL)""")
            db.execute_command("""INSERT INTO "Extract"."Days" VALUES
                (DATE '2025-12-29'), (DATE '2026-01-02'), (DATE '2026-01-05')""")
            rows = db.execute_scalar_query("""SELECT COUNT(*) FROM "Extract"."Staff"
                JOIN "Extract"."Days" ON "Start" <= "Day" AND ("End" >= "Day" OR "End" IS NULL)""")
            assert rows == 4
    e = TWBEditor("")
    e.set_hyper_join_connection(str(data), left="Staff", right="Days", conditions=[
        {"left": "Start", "op": "<=", "right": "Day"},
        {"left": "End", "op": ">=", "right": "Day", "left_if_null": "today"},
    ])
    e.add_calculated_field("Last day", "{ FIXED : MAX([Day]) }", datatype="date",
                           role="dimension", field_type="ordinal")
    e.add_parameter("As of", datatype="date", default_value="#2026-01-05#",
                    domain_type="list", source_field="Day", default_value_field="Last day")
    e.add_calculated_field("Through date", "[Day] <= [Parameters].[As of]",
                           datatype="boolean", role="dimension", field_type="nominal")
    e.set_date_options(start_of_week="monday")
    e.add_worksheet("Roster")
    e.configure_chart("Roster", mark_type="Text", rows=["Team"], columns=["WEEKTRUNC(Day)"],
                      label="COUNTD(Person)", filters=[{"column": "Through date", "values": [True]}])
    e.set_manual_sort("Roster", "Team", ["West", "East"])
    e.configure_worksheet_style("Roster", show_row_totals=True, animation_duration=1)
    e.set_total_position("Roster", rows="top")
    e.add_dashboard("Team review", layout={"type": "container", "children": [
        {"type": "text", "text": "Staff by week"},
        {"type": "paramctrl", "parameter": "As of", "mode": "compact"},
        {"type": "worksheet", "name": "Roster"},
    ]})
    e.enable_automatic_phone_layout("Team review", text_replacements={"Staff by week": "Weekly"})
    output = folder / "control-check.twbx"
    e.save(output, validate=False)
    root = load_workbook_root(output)
    validation = validate_against_schema(root)
    assert validation.schema_available and not validation.errors, validation.errors
    with ZipFile(output) as archive:
        assert sum(name.endswith(".hyper") for name in archive.namelist()) == 1
    assert root.find(".//relation[@type='join']") is not None
    assert root.find(".//column[@source-field][@default-value-field]") is not None
    assert "twk:" in root.findtext(".//worksheet/table/cols")
    assert root.findtext(".//devicelayouts//zone[@type-v2='text']/formatted-text/run") == "Weekly"
    return output


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        build(temp)
        print("Verified the date range join, parameter references, weekly axis, phone text and package.")
