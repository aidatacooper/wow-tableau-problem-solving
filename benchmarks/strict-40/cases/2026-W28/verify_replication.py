"""Recompute totals from the source and validate the packaged workbook."""

from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from collections import defaultdict
from datetime import date, timedelta
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import HyperProcess, Telemetry, Connection

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs/replicated-workbook.twbx"
HYPER = next((ROOT / "inputs").glob("*.hyper"))


def verify():
    assert sha256(HYPER.read_bytes()).hexdigest() in (
        ROOT / "inputs/source-lock.json"
    ).read_text("utf8")
    result = validate_against_schema(load_workbook_root(OUT))
    assert result.schema_available and not result.errors, result.errors
    with ZipFile(OUT) as archive, TemporaryDirectory() as tmp:
        assert archive.testzip() is None
        root = ET.fromstring(archive.read("replicated-workbook.twb"))
        ds = root.find("./dashboards/dashboard/size")
        assert [int(ds.get(k)) for k in ["maxwidth", "maxheight"]] == [W, H]
        assert len(root.findall("worksheets/worksheet")) == N
        files = [n for n in archive.namelist() if n.endswith(".hyper")]
        assert len(files) == 1
        model = archive.extract(files[0], tmp)
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as db:
            with (
                Connection(db.endpoint, str(HYPER)) as raw,
                Connection(db.endpoint, model) as built,
            ):
                check(raw, built, root)
    print("PASS", sha256(OUT.read_bytes()).hexdigest())


W, H, N = 1300, 850, 1


def check(raw, built, root):
    values = defaultdict(float)
    for k, v in raw.execute_list_query(
        'SELECT "Customer ID","Sales" FROM "Extract"."Extract"'
    ):
        values[k] += v
    points = built.execute_list_query(
        'SELECT "Customers","Sales" FROM "Extract"."Extract" ORDER BY "Order key"'
    )
    assert len(values) == 804 and len(points) == 805 and points[0] == [0, 0]
    cumul = 0
    for i, v in enumerate(sorted(values.values(), reverse=True), 1):
        cumul += v
        assert abs(i / 804 - points[i][0]) < 1e-11
        assert abs(cumul / sum(values.values()) - points[i][1]) < 1e-9
    assert root.find(".//mark").get("class") == "Area"
    xml = ET.tostring(root, encoding="unicode").lower()
    for s in (
        "#ffcf9e",
        "#ffdea6",
        "#e6e6e6",
        "#e2fac3",
        "#bbe7be",
        "#3e3e5a",
        "48.5%",
        "49.3%",
    ):
        assert s in xml, s
    assert len(root.findall(".//reference-line")) >= 9
    assert root.find('.//mark[@class="Line"]') is not None


if __name__ == "__main__":
    verify()
