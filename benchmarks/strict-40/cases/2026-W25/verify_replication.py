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


W, H, N = 1000, 800, 2


def check(raw, built, root):
    original = defaultdict(float)
    for name, v in raw.execute_list_query(
        'SELECT "Sub-Category","Sales" FROM "Extract"."Extract"'
    ):
        original[name] += v
    rows = built.execute_list_query(
        'SELECT "Category","Sales" FROM "Extract"."Extract" ORDER BY "Position"'
    )
    assert rows[0] == ["No Comparison", 0]
    assert [r[0] for r in rows[1:]] == sorted(original, key=original.get, reverse=True)
    assert len(original) == 17
    calc = " ".join(f.get("formula", "") for f in root.iter("calculation"))
    for name, v in rows:
        assert abs(v - original[name]) < 1e-6
        assert f"WHEN '{name}' THEN {v:.6f}" in calc
        for comp, amt in rows:
            assert abs((v - amt) - (original[name] - original[comp])) < 1e-6
    assert len(root.findall("actions/edit-parameter-action")) == 2
    assert len(root.findall("actions/action/link")) == 2
    assert round(original["Chairs"] - original["Copiers"]) == 185023
    assert all(
        len(s.findall(".//encodings/lod")) == 3
        for s in root.findall("worksheets/worksheet")
    )


if __name__ == "__main__":
    verify()
