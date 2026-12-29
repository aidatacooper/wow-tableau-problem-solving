# Replaying old solutions with current cwtwb

[Review all 511 challenges](coverage.csv) · [47 case directories](cases/) ·
[Measured results](results.json) · [Replay script](replay.py)

The audit identified 510 Python builders. Each produced a package that passed
the XML schema check, including the migrated candidates. The table covers
the 2026-12-29 source snapshot. It preserves the original catalogue statuses
and the older workbook fingerprints.

| Result in coverage.csv | Count | What was checked |
|---|---:|---|
| modernized | 47 | New SDK implementations or integrations and stronger checks. Clean rebuild, case verifier, schema, Desktop load, and Cloud PNG/CSV capture. |
| verified | 453 | The previous implementation passed the local verifier and schema. |
| xsd | 10 | The package passed the schema. Its case verifier still reports a problem. See the row for the exact gap. |
| none | 1 | 2024-W42 is an extension exercise with no independent local builder. |

The source inventory includes private historical working copies. Only their
hashes and challenge URLs appear in the inventory. Of the 453 retained
implementations, 295 passed the first isolated run. The other 158 needed
dependency files, a different test environment or a version guard adjustment
in a separate copy. These runs used the SDK revisions under evaluation
during the migration. The 47 published cases were all replayed again from
this tree with the final commit pinned in the root requirements file.

## Where the change helps

| Example | Change | Result |
|---|---|---|
| [2017-W43](cases/2017-W43/) | A native rolling window replaces 45 precomputed columns | 166,140 to 10,689 bytes. All 128,205 local values matched. Cloud exports matched 8,547 distinct points across three windows. |
| [2024-W10](cases/2024-W10/) | Join visits to time offsets at query time | 20,047 stored rows fall to 9,221, with all 20,047 results preserved. |
| [2019-W04](cases/2019-W04/) | Join 50 employee records to 387 calendar dates | 5,947 employee-days match. The new file is smaller, but the build took longer. |
| [2024-W16](cases/2024-W16/) | Derive fiscal years and the opening year from source fields | No separate query to generate the menu. Two fiscal periods were exported. |
| [2025-W05](cases/2025-W05/) | Keep the geometry and business identifiers on Detail and declare the spatial action dependency | Washington district boundaries render again. Six known spatial schema compatibility warnings remain. |
| [2025-W44](cases/2025-W44/) | Keep the path on the spiral map layer | The verifier checks order, all five layers and 2,539 valid points. |

35 of 47 packages are smaller. The combined size rose from 92,751,251 to
96,686,081 bytes. The Washington school map accounts for 4,376,133 extra
bytes. Use the per-case results when choosing between versions.

For the 19 cases with paired timings, the old and new scripts each ran
three times in alternating order with the same interpreter and local SDK
within each pair. Times include Python startup and writing the workbook,
excluding input staging and verification. The sum of case medians went
from 26.721 s to 25.115 s. Thirteen improved. Results reflect a shared
Windows machine under load. They do not measure Tableau rendering or
query latency. Blank timings indicate no matched pair.

## Reproduce the 47 cases

Use Python 3.12. Start at the repository root.

```sh
python -m pip install -r requirements.txt -r benchmarks/modernized/requirements.txt
python benchmarks/modernized/replay.py data results 2017-W43 2024-W16 --jobs 2
python benchmarks/modernized/replay.py data all-results --jobs 4
```

For each case, place your legally obtained local files under
`data/CASE/` using the relative paths in `cases/CASE/replay.json`.
The `files` section lists the exact data, icons and reference exports
required for that case. For example, the first case expects
`data/2017-W43/inputs/Workout Wednesday Superstore Sal.hyper`.
The `sources` section lists the files provided here. Source locks preserve
the provenance of the original extracts. Derived extracts and verification
references may need to come from the archived case. A current public
download can have different bytes.

The runner checks SHA-256 before running each script in a fresh directory.
It also runs any included negative checks. It validates the single-workbook
archive and XML schema before writing a new output. Existing outputs are
protected. Omit the case list for a full batch. The JSON lines on stdout
record timings and hashes. Any failed case makes the command exit nonzero.
No Tableau credentials are needed for these local steps.

## Evidence and limits

The measured packages were opened serially in Tableau Desktop 2026.3.
The 49 dashboard captures in private Tableau Cloud include a PNG, a CSV,
and a repeat image with an identical digest. Some dashboards return only
a title or an empty crosstab. Additional sheet-level checks are identified
in `results.json`. The stored workbook hash identifies the package
actually tested in Desktop and Cloud. Fresh archives may differ because
of generated identifiers, timestamps and compression.

The local verifier checks business logic and workbook structure. API
exports cover selected parameter changes. Browser clicks, hovering,
external URL image loading and actual downloads were not re-certified
in this pass. The 2021-W43 online authoring exercise remains excluded.
No archived solution has been promoted on the basis of a successful build.
