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
    assert root.find('.//mark[@class="Line"]') is not None
    assert root.find('.//mark[@class="Bar"]') is not None
    actual = built.execute_list_query(
        'SELECT "Month","Category","Sales","Average","Reporting month" FROM "Extract"."Extract" ORDER BY 1'
    )
    expected = raw.execute_list_query(
        'SELECT EXTRACT(YEAR FROM "Order Date"), EXTRACT(MONTH FROM "Order Date"),"Category",SUM("Sales") FROM "Extract"."Extract" GROUP BY 1,2,3 ORDER BY 1,2,3'
    )
    assert len(actual) == len(expected) == 144
    for index, (day, category, value, mean, label) in enumerate(actual):
        year, month, cat, sales = expected[index]
        from datetime import date
        assert label == date(year, month, 1).strftime("%b %y")
        assert category == cat and abs(value - sales) < 1e-5
        if index % 3 == 1:
            assert (day.year, day.month, day.day) == (year, month, 1)
            assert (
                abs(mean - sum(r[3] for r in expected[index - 1 : index + 2]) / 3)
                < 1e-5
            )
        else:
            assert mean is None


def reconcile():
    reference = rows("author")
    actual = rows("replica")
    means = {r["Month"]: number(r["Average"]) for r in actual if r["Average"]}
    assert len(means) == 12 and means == {
        r["Date to Plot Jitter"]: number(r["Avg Sales"])
        for r in reference
        if r["Avg Sales"]
    }
    for cat in ["Furniture", "Office Supplies", "Technology"]:
        a = {r["Month"]: number(r["Sales"]) for r in actual if r["Category"] == cat}
        b = {
            r["Date to Plot Jitter"]: number(r["Sales"])
            for r in reference
            if r["Category"] == cat
        }
        assert (
            len(a) == 12
            and a.keys() == b.keys()
            and all(abs(a[key] - b[key]) < 0.002 for key in a)
        )
    assert len([r for r in rows("replica-2025") if r["Average"]]) == 12


if __name__ == "__main__":
    verify()
