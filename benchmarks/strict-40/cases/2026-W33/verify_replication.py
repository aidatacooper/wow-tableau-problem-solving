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
    totals = defaultdict(int)
    for day, p, v in raw.execute_list_query(
        'SELECT "date","product","daily_orders" FROM "Extract"."Extract"'
    ):
        d = day.to_date()
        totals[p, d - timedelta(days=(d.weekday() - 6) % 7)] += v
    rows = built.execute_list_query(
        'SELECT "Product","Sunday","Start date","Age","Orders","Period" FROM "Extract"."Extract"'
    )
    assert len(rows) == 520
    seen = set()
    for p, day, label, age, v, mode in rows:
        t = day.to_date()
        assert t.weekday() == 6 and label == str(t) and v == totals[p, t]
        weeks = sorted(w for k, w in totals if p == k)
        assert age == weeks.index(t)
        assert t in (weeks[:52] if mode == "Common starting point" else weeks[-53:-1])
        seen.add((p, t, mode))
    assert len(seen) == 520
    assert root.find('.//zone[@type-v2="paramctrl"]') is not None
    for ws in root.findall("worksheets/worksheet"):
        assert ws.find(".//mark").get("class") == "Line"
        assert "Start date" in "".join(ws.find(".//customized-tooltip").itertext())
        assert "Start date" in ws.find(".//encodings/path").get("column")


if __name__ == "__main__":
    verify()
