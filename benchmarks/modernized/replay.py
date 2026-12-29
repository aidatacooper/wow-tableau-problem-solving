"""Build one or more modernized WOW cases without changing the archived solutions."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def checked_path(base, name):
    item = (base / name).resolve()
    if not item.is_relative_to(base.resolve()) or item.suffix.lower() in {".twb", ".twbx"}:
        raise ValueError(f"Invalid input path: {name}")
    return item


def copy_verified(base, work, files):
    for name, expected in files.items():
        src = checked_path(base, name)
        dst = checked_path(work, name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if sha(dst) != expected:
            raise ValueError(f"File does not match the recorded input: {name}")


def validate(package):
    from cwtwb.validator import load_workbook_root, validate_against_schema

    with zipfile.ZipFile(package) as archive:
        if archive.testzip() or sum(n.lower().endswith(".twb") for n in archive.namelist()) != 1:
            raise ValueError("Invalid workbook archive")
    schema = validate_against_schema(load_workbook_root(str(package)))
    if not schema.schema_available or schema.errors:
        raise ValueError(f"Workbook schema validation failed: {schema.errors}")


def replay(case, data, destination):
    """Stage only listed sources and inputs. Publish the package after its verifier passes."""
    directory = ROOT / "cases" / case
    lock = json.loads((directory / "replay.json").read_bytes())
    output = destination / f"{case}.twbx"
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage / "outputs").mkdir()
        (stage / "evidence").mkdir()
        copy_verified(directory, stage, lock["sources"])
        copy_verified(data / case, stage, lock["files"])
        elapsed = {}
        steps = {"build": "build_replication.py", "verify": "verify_replication.py"}
        for negative in ("test_controls.py", "verify_negative.py"):
            if negative in lock["sources"]:
                steps["negative"] = negative
        for step, script in steps.items():
            start = time.monotonic()
            args = [sys.executable, "-B", "-X", "utf8", script]
            result = subprocess.run(args, cwd=stage, capture_output=True)
            if result.returncode:
                reason = (result.stdout + result.stderr).decode("utf-8", "replace")[-1200:]
                raise RuntimeError(f"{case} {step} failed\n{reason}")
            elapsed[step] = round(time.monotonic() - start, 3)
        package = stage / "outputs/replicated-workbook.twbx"
        validate(package)
        digest = sha(package)
        destination.mkdir(parents=True, exist_ok=True)
        with package.open("rb") as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return {"case": case, "seconds": elapsed, "sha256": digest, "bytes": output.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Root containing CASE/inputs and any listed reference files")
    parser.add_argument("destination", type=Path, help="Folder for new packages")
    parser.add_argument("cases", nargs="*", help="Case codes, or omit for the original 50 cases")
    parser.add_argument("--jobs", type=int, default=1, choices=range(1, 9))
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O so case assertions execute")
    catalogue = {p.parent.name for p in (ROOT / "cases").glob("*/replay.json")}
    # Keep the original no-argument data requirements stable.
    original = json.loads((ROOT / "results.json").read_bytes())["cases"]
    cases = args.cases or sorted(original)
    if not cases or not set(cases) <= catalogue or len(set(cases)) != len(cases):
        parser.error("Select distinct case codes from the catalogue")
    failed = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = {k: pool.submit(replay, k, args.data, args.destination) for k in cases}
        for case, task in jobs.items():
            try:
                print(json.dumps(task.result()), flush=True)
            except Exception as exc:
                failed.append(case)
                print(f"{case}: {exc}", file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
