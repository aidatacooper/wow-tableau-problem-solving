"""Replay a single benchmark with locally supplied, hash-checked inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=sorted(json.loads((ROOT / "index.json").read_bytes())))
    parser.add_argument("inputs", type=Path, help="Directory containing the locked input files")
    parser.add_argument("output", type=Path, help="New .twbx path (must not exist)")
    args = parser.parse_args()
    if not __debug__ or sys.flags.optimize:
        parser.error("Run Python without optimization to enable assertions")
    src = ROOT / "cases" / args.case
    lock = src / "inputs/source-lock.json"
    meta = json.loads(lock.read_bytes())
    base = args.inputs.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "outputs").mkdir()
        (work / "inputs").mkdir()
        shutil.copyfile(lock, work / "inputs/source-lock.json")
        for row in meta["extracted_data"] + meta.get("derived_data", []):
            rel = Path(row["file"]).relative_to("inputs")
            item = (base / rel).resolve()
            dest = (work / "inputs" / rel).resolve()
            if not item.is_relative_to(base) or not dest.is_relative_to(work / "inputs"):
                raise ValueError(rel)
            if item.suffix.lower() in {".twb", ".twbx"}:
                raise ValueError(rel)
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(item, dest)
            if hashlib.sha256(dest.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError(f"Input mismatch: {rel}")
        for script in ("build_replication.py", "verify_replication.py"):
            shutil.copyfile(src / script, work / script)
            subprocess.run([sys.executable, "-X", "utf8", script], cwd=work, check=True)
        with (work / "outputs/replicated-workbook.twbx").open("rb") as result:
            with args.output.open("xb") as target:
                shutil.copyfileobj(result, target)


if __name__ == "__main__":
    main()
