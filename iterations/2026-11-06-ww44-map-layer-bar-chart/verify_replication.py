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
    assert len(root.findall('.//pane[@inert="true"]')) == 2
    orders = next(
        t for t in raw.catalog.get_table_names("Extract") if "Orders" in str(t)
    )
    source = raw.execute_list_query(
        'SELECT "Region",ROUND(SUM("Sales")) FROM '
        + str(orders)
        + " GROUP BY 1 ORDER BY 1"
    )
    assert root.find(".//relationship") is not None
    assert (
        built.execute_list_query(
            'SELECT "Region",ROUND(SUM("Sales")) FROM "Extract"."Orders" GROUP BY 1 ORDER BY 1'
        )
        == source
    )
    shapes = built.execute_list_query(
        'SELECT "Area",COUNT("Face"),COUNT("Anchor") FROM "Extract"."Points" GROUP BY 1 ORDER BY 1'
    )
    assert shapes == [[region, 3, 1] for region, _ in source]


def reconcile():
    labels = {r["Caption"] for r in rows("replica") if r["Caption"]}
    assert len(labels) == 4 and labels == {
        r["Region"] + ": " + r["Sales"] for r in rows("author") if r["Sales"]
    }
    assert sum(r["Face"] == "Polygon" for r in rows("replica")) == 12


if __name__ == "__main__":
    verify()
