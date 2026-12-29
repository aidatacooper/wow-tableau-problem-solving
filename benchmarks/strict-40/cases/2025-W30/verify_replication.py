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
            with Connection(hp.endpoint,model) as db:
                from collections import defaultdict
                expected=defaultdict(float)
                with path.open(encoding="utf-8-sig",newline="") as stream:
                    rows=list(csv.DictReader(stream))
                    assert len(rows)==9994
                    for r in rows:
                        expected[r["Sub-Category"]]+=float(r["Sales"])
                assert [round(expected[k]) for k in ("Phones","Bookcases","Paper")]==[330007,114880,78479]
                assert len(root.findall("actions/edit-parameter-action"))==3
                actual=dict(db.execute_list_query('SELECT "Sub-Category","Sales" FROM "Extract"."Extract"'))
                assert len(actual)==len(expected)==17
                assert all(abs(actual[k]-amount)<0.00001 for k,amount in expected.items())
                print("9994 rows; 17 categories; 3 actions")

if __name__=="__main__": verify()
