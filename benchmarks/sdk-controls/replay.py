"""Replay an SDK regression from extracted, checksum-locked data."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
CASES = ("2022-W12", "2025-W32", "2026-W10", "2026-W40")


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_source(folder, lock):
    for record in lock["extracted_data"]:
        target = folder / Path(record["file"]).name
        if target.stat().st_size != record["bytes"] or sha(target) != record["sha256"]:
            raise ValueError(f"Wrong source for {target.name}")
        yield target


def replay(case, inputs, output):
    source = ROOT / case
    lock = source / "source-lock.json"
    package = output / "replicated-workbook.twbx"
    report = output / "verification.json"
    if package.exists() or report.exists():
        raise FileExistsError("Use a fresh output directory to preserve earlier evidence.")
    with TemporaryDirectory() as name:
        work = Path(name)
        for folder in ("inputs", "outputs", "evidence"):
            (work / folder).mkdir()
        for path in check_source(inputs, json.loads(lock.read_bytes())):
            shutil.copyfile(path, work / "inputs" / path.name)
        shutil.copyfile(lock, work / "inputs" / lock.name)
        commands = ["build_replication.py", "verify_replication.py"]
        if (source / "prepare_players.py").exists():
            commands.insert(0, "prepare_players.py")
        for command in commands:
            shutil.copyfile(source / command, work / command)
            result = subprocess.run(
                [sys.executable, "-P", "-X", "utf8", command], check=True,
                cwd=work, stdout=subprocess.PIPE,
            )
        verified = json.loads(result.stdout)
        workbook = work / "outputs/replicated-workbook.twbx"
        with ZipFile(workbook) as archive:
            if archive.testzip() is not None:
                raise ValueError("Bad workbook archive")
        if verified["sha256"] != sha(workbook):
            raise ValueError("Verifier did not inspect the generated package")
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(workbook, package)
        report.write_text(json.dumps(verified, indent=2, ensure_ascii=False, default=str), "utf-8")
        return verified["sha256"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("inputs", type=Path, help="Directory containing the extracted data files")
    parser.add_argument("output", type=Path, help="Fresh destination for TWBX and verification JSON")
    args = parser.parse_args()
    print(args.case, replay(args.case, args.inputs, args.output))
