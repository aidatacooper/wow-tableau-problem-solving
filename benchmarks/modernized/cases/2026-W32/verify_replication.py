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


W, H, N = 1000, 800, 1


def check(raw, built, root):
    q = 'SELECT "Country/Region","State/Province","City","Sales" FROM "Extract"."Extract" ORDER BY 1,2,3,4'
    rows = raw.execute_list_query(q)
    assert rows == built.execute_list_query(q) and len(rows) == 10194
    states, cities, places = defaultdict(float), defaultdict(float), defaultdict(set)
    for country, state, city, value in rows:
        states[state] += value
        cities[city] += value
        places[state].add(city)
    assert (
        len(states) == 59
        and len(cities) == 542
        and sum(map(len, places.values())) == 616
    )
    s = sorted(states, key=states.get, reverse=True)
    c = sorted(cities, key=cities.get, reverse=True)
    assert s[:5] == ["California", "New York", "Texas", "Washington", "Pennsylvania"]
    assert s[-5:] == [
        "North Dakota",
        "Newfoundland and Labrador",
        "Nova Scotia",
        "New Brunswick",
        "Saskatchewan",
    ]
    assert c[:5] == [
        "New York City",
        "Los Angeles",
        "Seattle",
        "San Francisco",
        "Philadelphia",
    ]
    assert c[-5:] == ["Ormond Beach", "Pensacola", "Jupiter", "Elyria", "Abilene"]
    assert round(states[s[0]], 2) == 457687.63 and round(states[s[-1]], 2) == 132.40
    counts = {
        k: (
            len(v & set(c[:5])),
            len(v & set(c[-5:])),
            len(v - set(c[:5]) - set(c[-5:])),
        )
        for k, v in places.items()
    }
    assert counts["California"][0] == 2 and counts["Florida"][1] == 3
    assert tuple(map(sum, zip(*counts.values()))) == (5, 5, 606)
    groups = root.findall("datasources/datasource/group/groupfilter")
    assert sorted((g.get("end"), g.get("count")) for g in groups) == sorted(
        (k, n) for k in ("top", "bottom") for n in ("1", "5", "5")
    )
    layers = root.findall("worksheets/worksheet/table/panes/pane")
    assert [k.find("mark").get("class") for k in layers[1:]] == [
        "Multipolygon",
        "Shape",
    ]
    assert (
        layers[2].find("encodings/shape") is not None
        and layers[2].find("encodings/size") is not None
    )
    assert len(layers[1].findall("encodings/tooltip")) == 4
    targets = {p.get("generated-title"): p for p in layers[1:]}
    assert set(targets) == {"State sales", "City sales"}
    for name, count in (("State sales", 4), ("City sales", 1)):
        pane = targets[name]
        tooltip = pane.find("customized-tooltip")
        assert tooltip is not None and tooltip.get("show-buttons") == "false"
        shelf = [k.get("column") for k in pane.findall("encodings/tooltip")]
        assert len(set(shelf)) == count
        detail = [k.get("column") for k in pane.findall("encodings/lod")]
        refs = [r.text for r in tooltip.findall("formatted-text/run") if (r.text or "").startswith("<")]
        assert refs == [f"<{ref}>" for ref in detail + shelf]
        assert any(":City:" in ref for ref in detail) == (name == "City sales")
        assert sum("Cities in State" in (r.text or "") for r in tooltip.findall("formatted-text/run")) == count - 1
    assert {m.get("to") for m in root.findall(".//encoding[@attr='shape']/map")} == {
        ":filled/asterisk",
        ":filled/circle",
        ":filled/times",
    }
    print("Counts", counts["California"], counts["Florida"])


if __name__ == "__main__":
    verify()
