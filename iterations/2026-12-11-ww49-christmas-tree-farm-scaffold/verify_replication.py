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
    assert len(root.findall("worksheets/worksheet")) == 5
    sales = next(
        t for t in raw.catalog.get_table_names("Extract") if "tree_sales" in str(t)
    )
    totals = raw.execute_list_query(
        'SELECT SUM("units_sold"), SUM("unit_price"*"units_sold") FROM ' + str(sales)
    )[0]
    assert totals == [3350, 209699]
    assert (
        built.execute_list_query(
            'SELECT SUM("Units"),SUM("Units"*"Price") FROM "Extract"."Sales records"'
        )[0]
        == totals
    )
    assert (
        built.execute_scalar_query(
            'SELECT COUNT(*) FROM (SELECT DISTINCT "Week","Weekday" FROM "Extract"."Sales records" JOIN "Extract"."Scaffold" ON "Sales key"="Scaffold key") d'
        )
        == 42
    )
    assert root.find(".//relationship") is not None


def reconcile():
    ref = {
        (r["Tree Type"], r["Height Class"]): number(r["Units Sold"])
        for r in rows("author")
    }
    units = {
        (r["Tree Type"], r["Height"]): number(r["Selected value"])
        for r in rows("replica-Tree-mix")
    }
    assert len(units) == 16 and units == ref
    days = rows("replica-Nov") + rows("replica-Dec")
    assert len(days) == 42 and all(
        (number(r["Daily revenue"]) == 0) == (r["Revenue band"] == "0") for r in days
    )
    assert {(r["Week"], r["Weekday"][0]) for r in days} == {
        (str(w), str(d)) for w in range(1, 7) for d in range(1, 8)
    }
    for prefix in ("replica", "replica-sales"):
        assert number(rows(prefix + "-Sales-KPI")[0]["Sales"]) == 209699
        assert number(rows(prefix + "-Units-KPI")[0]["Units"]) == 3350
    for period in ("Nov", "Dec"):
        assert sorted(rows("replica-" + period), key=lambda r: r["Day"]) == sorted(
            rows("replica-sales-" + period), key=lambda r: r["Day"]
        )
    assert sum(number(r["Daily quantity"]) for r in days) == sum(units.values()) == 3350
    assert (
        sum(number(r["Daily revenue"]) for r in days)
        == sum(number(r["Selected value"]) for r in rows("replica-sales-Tree-mix"))
        == 209699
    )


if __name__ == "__main__":
    verify()
