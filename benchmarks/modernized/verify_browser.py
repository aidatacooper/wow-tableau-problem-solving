"""Check a private web replay archive against the public hash ledger, without extraction."""

import argparse
import csv
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read_checked(archive, name, expected):
    data = archive.read(name)
    require(sha256(data).hexdigest() == expected, f"Digest mismatch for {name}")
    return data


def check_browser(archive, row):
    case = row["case"]
    prefix = f"Browser/{case}/"
    manifest = json.loads(read_checked(archive, prefix + "manifest.json", row["manifest_sha256"]))
    require(manifest["case"] == case, f"Wrong manifest for {case}")
    require(manifest["workbook_sha256"] == row["workbook_sha256"], f"Wrong package for {case}")
    frames = manifest["frames"]
    names = {f["id"] for f in frames}
    require(len(names) == len(frames) == int(row["frames"]), f"Frame count for {case}")
    require(manifest["featured"] in names, f"Missing featured frame for {case}")
    active = [f for f in frames if f["action"][0] not in ("base", "move", "snap")]
    require(len(active) == int(row["actions"]), f"Action count for {case}")
    require(len({f["view"] for f in active}) == int(row["views"]), f"View count for {case}")
    for frame in frames:
        read_checked(archive, prefix + frame["id"] + ".png", frame["png"])
    downloads = manifest["downloads"]
    require(len(downloads) == int(row["downloads"]), f"Download count for {case}")
    for item in downloads:
        read_checked(archive, "Downloads/tested." + item["format"], item["sha256"])


def verify(path):
    results = json.loads((ROOT / "results.json").read_bytes())["cases"]
    with (ROOT / "browser.csv").open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == len(results) and {r["case"] for r in rows} == set(results), "Case coverage")
    with ZipFile(path) as archive:
        require(len(archive.namelist()) == len(set(archive.namelist())), "Duplicate archive members")
        for row in rows:
            case = row["case"]
            record = results[case]
            digest = record["workbook_sha256"]
            require(row["workbook_sha256"] == digest, f"Stale workbook for {case}")
            read_checked(archive, f"Workbooks/{case}.twbx", digest)
            for i, view in enumerate(record["cloud"], start=1):
                require(view["png"] == view["repeat"], f"PNG changed for {case}")
                for ext in ("png", "csv"):
                    read_checked(archive, f"Cloud/{case}-{i}.{ext}", view[ext])
            check_browser(archive, row)
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(f"Matched the archived evidence for {verify(args.archive)} workbooks.")
