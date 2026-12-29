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


W, H, N = 1500, 900, 1


def check(raw, built, root):
    q = 'SELECT "Viz Title","Tag","Viz Link" FROM "Extract"."Extract" ORDER BY 1'
    rows = raw.execute_list_query(q)
    assert rows == built.execute_list_query(q)
    assert len({r[0] for r in rows}) == len({r[2] for r in rows}) == len(rows) == 11
    assert {r[1] for r in rows} == {"Maps", "Bars", "Others"}
    target = root.find('.//zone[@type-v2="web"]')
    assert target.get("param").startswith("https://public.tableau.com/")
    links = root.findall("./actions/action/link")
    action = next(t for t in links if "<[Viz Link]>" in t.get("expression", ""))
    assert target.get("name") is None
    assert root.find('.//zone[@param="horz"]/zone[@type-v2="web"]') is not None
    assert int(target.get("w")) > 70000 and int(target.get("h")) > 80000
    assert all(
        s in action.get("expression")
        for s in ("<[Viz Link]>", ":embed=yes", ":showVizHome=no")
    )
    assert len(links) == 2
    assert any("tsl:" in l.get("expression", "") for l in links)
    assert root.find(".//encodings/color") is not None
    for title, label in built.execute_list_query(
        'SELECT "Viz Title","Menu" FROM "Extract"."Extract"'
    ):
        assert title == label.replace("\n", " ") and len(label.splitlines()) <= 4
    assert root.find(".//encodings/text").get("column").endswith("Menu:nk]")
    assert len(root.findall(".//encodings/lod")) == 3


if __name__ == "__main__":
    verify()
