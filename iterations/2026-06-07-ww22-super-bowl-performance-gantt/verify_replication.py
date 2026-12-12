"""Check native workbook structure, packaged data and frozen REST captures separately."""

import csv
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUT = CASE / "outputs"
PACKAGE = OUT / "replicated-workbook.twbx"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def rows(name):
    with (OUT / ("cloud-" + name + ".csv")).open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        return list(csv.DictReader(stream))


def number(text):
    return float(text.replace(",", "").replace("$", "").replace("£", ""))


def verify():
    lock = json.loads((CASE / "inputs/source-lock.json").read_bytes())
    (source,) = lock["extracted_data"]
    path = CASE / source["file"]
    assert digest(path) == source["sha256"]
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read("replicated-workbook.twb"))
        assert not root.findall(".//add-in") and not root.findall(
            './/mark[@class="VizExtension"]'
        )
        model = z.extract("model.hyper", tmp)
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as hp:
            with (
                Connection(hp.endpoint, str(path)) as raw,
                Connection(hp.endpoint, model) as built,
            ):
                business(root, raw, built)
    print("native-model passed")
    # The isolation harness deliberately removes the reviewed batch marker for a fresh build.
    marker = CASE / "evidence/batch-ready.json"
    if marker.exists():
        receipt = json.loads((CASE / "evidence/rest.json").read_bytes())
        assert (
            receipt["sha256"]
            == digest(PACKAGE)
            == json.loads(marker.read_bytes())["sha256"]
        )
        assert receipt["author_sha256"] == lock["source_workbook"]["sha256"]
        assert receipt["browser_interaction_executed"] is False
        assert {r["role"] for r in receipt["exports"]} == {"author", "replica"}
        images = set()
        for state in receipt["exports"]:
            for item in [state["png"], state["csv"], *state.get("sheets", {}).values()]:
                assert digest(OUT / item["file"]) == item["sha256"]
            if state["role"] == "replica":
                assert state["png"]["sha256"] not in images
                images.add(state["png"]["sha256"])
        reconcile()
        print("cloud-data passed")


def business(root, raw, built):
    assert root.find('.//mark[@class="GanttBar"]') is not None
    actual = built.execute_list_query(
        'SELECT "Season","Points","Opening","Difference" FROM "Extract"."Extract" ORDER BY 1'
    )
    assert len(actual) == 60 and actual[0][0] == "1967" and actual[0][2] is None
    scores = {
        game[-5:-1]: (sum(map(int, final.split()[-1].split("-"))), line)
        for game, final, line in raw.execute_list_query(
            'SELECT "Super Bowl","Final","O/U Line" FROM "Extract"."Extract"'
        )
    }
    for year, points, line, difference in actual[1:]:
        assert (points, line) == scores[year] and difference == points - line
    assert sum(diff > 0 for *_, diff in actual[1:]) == 29


def reconcile():
    ref = {
        (r["Season"], number(r["O/U Difference"]), r["SB #"])
        for r in rows("author")
        if r["O/U Difference"]
    }
    bars = {
        (r["Season"], number(r["Difference"]), r["Bowl"])
        for r in rows("replica")
        if r["Difference"]
    }
    assert len(bars) == 59 and bars == ref


if __name__ == "__main__":
    verify()
