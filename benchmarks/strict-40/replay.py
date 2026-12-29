"""Replay a reviewed builder from a directory of separately supplied data."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def replay(row, source, output):
    folder = ROOT / "cases" / row["key"]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "outputs").mkdir()
        (work / "evidence").mkdir()
        (work / "inputs").mkdir()
        for name, digest in row["source_sha256"].items():
            path = folder / name
            data = path.read_bytes().replace(b"\r\n", b"\n")
            if sha256(data).hexdigest() != digest:
                raise ValueError(f"Source changed: {name}")
            (work / name).write_bytes(data)
        for name, digest in read(folder / "input-hashes.json").items():
            rel = Path(name).relative_to("inputs")
            if ".." in rel.parts or rel.suffix.lower() not in {".csv", ".png", ".hyper"}:
                raise ValueError(f"Unexpected data path: {name}")
            path = source / rel
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Provide the locked input at {path}")
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            copy2(path, work / name)
        for task in ("build_replication.py", "verify_replication.py"):
            subprocess.run([sys.executable, "-X", "utf8", task], check=True, cwd=work)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write((work / "outputs/replicated-workbook.twbx").read_bytes())


if __name__ == "__main__":
    cases = {row["key"]: row for row in read(ROOT / "index.json") if row["batch"] == "rebuild"}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=sorted(cases))
    parser.add_argument("inputs", type=Path, help="Directory containing the locked data files")
    parser.add_argument("output", type=Path, help="New TWBX file")
    args = parser.parse_args()
    replay(cases[args.case], args.inputs, args.output)
