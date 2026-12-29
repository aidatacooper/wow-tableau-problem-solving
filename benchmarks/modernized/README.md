# Replaying old solutions with current cwtwb

[Review all 511 challenges](coverage.csv) · [54 case directories](cases/) ·
[Measured results](results.json) · [Browser checks](browser.csv) · [Replay script](replay.py)

The audit identified 510 Python builders. Each produced a package that passed
the XML schema check, including the migrated candidates. The table covers
the 2026-12-29 source snapshot. It preserves the original catalogue statuses
and the older workbook fingerprints.

| Result in coverage.csv | Count | What was checked |
|---|---:|---|
| modernized | 50 | New SDK implementations or integrations and stronger checks. Clean rebuild, case verifier, schema, Desktop load, and Cloud PNG/CSV capture. |
| verified | 453 | The previous implementation passed the local verifier and schema. |
| supplemental | 7 | A follow-up check passed. The original failures and the scope of each retest are described below. |
| none | 1 | 2024-W42 is an extension exercise with no independent local builder. |

The source inventory includes private historical working copies. The
[rebuild ledger](rebuilds.csv) records each tested builder, verifier, SDK
and local archive hash. Cloud measurements in results.json refer to the
actual packages opened in Desktop. A new build may have a different hash.

Of the 453 retained implementations, 295 passed the first isolated run.
The remaining 158 needed additional files, a different test environment
or a version guard adjustment in a separate copy. All 453 were rebuilt
on cwtwb 76540a5. After adding shared reference lines in 5fc8de7,
we also reran all 92 retained scripts using that API. All 50 published
replays ran from clean directories on the source tree of 5fc8de7.
The recorded Desktop and Cloud examples were collected during development.

## Follow-up checks

The first [review](https://github.com/aidatacooper/wow-tableau-problem-solving/pull/74)
left ten verifier failures. Three were resolved in the builders below.
For the other seven, [supplemental evidence](supplemental.json) records
the original and retest verifier hashes. These checks used 76540a5.
Historical acceptance ratings and original files are preserved.

* **2019-W34** lacked build provenance. An empty working directory, an
  observed empty editor argument and a file-open audit supplied the
  missing evidence. The unchanged verifier then passed.
* **2021-W46** checked an older Git revision. A second copy pinned the
  clean candidate checkout to 76540a5 and ran the full verifier.
* **2022-W48, 2022-W52, 2023-W09, 2023-W13** checked an older wheel or
  installation directory. The retests used a local wheel built from
  76540a5. All 64 Python module files matched the Git tree, wheel and
  installed package. The original business assertions were retained.
* **2019-W51** failed exact floating-point equality in three totals.
  The supplemental verifier required identical keys, types, lengths and
  rounded cents, and an absolute difference of at most 1e-9. The largest
  observed difference was 9.3133e-10. Exact equality still fails.

## Where the change helps

| Example | Change | Result |
|---|---|---|
| [2017-W43](cases/2017-W43/) | A native rolling window replaces 45 precomputed columns | 166,140 to 10,689 bytes. All 128,205 local values matched. Cloud exports matched 8,547 distinct points across three windows. |
| [2024-W10](cases/2024-W10/) | Join visits to time offsets at query time | 20,047 stored rows fall to 9,221, with all 20,047 results preserved. |
| [2019-W04](cases/2019-W04/) | Join 50 employee records to 387 calendar dates | 5,947 employee-days match. The new file is smaller, but the build took longer. |
| [2024-W16](cases/2024-W16/) | Derive fiscal years and the opening year from source fields | No separate query to generate the menu. Two fiscal periods were exported. |
| [2025-W05](cases/2025-W05/) | Keep the geometry and business identifiers on Detail and declare the spatial action dependency | Washington district boundaries render again. Six known spatial schema compatibility warnings remain. |
| [2025-W44](cases/2025-W44/) | Keep the path on the spiral map layer | The verifier checks order, all five layers and 2,539 valid points. |
| [2021-W47](cases/2021-W47/) | Declare four numeric fields and bind the year explicitly | All 100 game results and 102 cumulative team-year values matched the Cloud export. |
| [2021-W48](cases/2021-W48/) | Remove duplicate tooltip bindings from the gradient layers | 2,000 segments and four annual counts matched. |
| [2025-W01](cases/2025-W01/) | Share four year boundaries across area and line layers | The four exported layers agreed. Both series matched independent calculations for 48 months within 1e-9. |

37 of 50 packages are smaller. The combined size rose from 92,880,285 to
96,814,104 bytes. The Washington school map accounts for 4,376,133 extra
bytes. Use the per-case results when choosing between versions.

For the 19 cases with paired timings, the old and new scripts each ran
three times in alternating order with the same interpreter and local SDK
within each pair. Times include Python startup and writing the workbook,
excluding input staging and verification. The sum of case medians went
from 27.667 s to 25.997 s. Twelve improved. Results reflect a shared
Windows machine under load. They do not measure Tableau rendering or
query latency. Blank timings indicate no matched pair.

## What worked in Tableau Cloud

The [browser ledger](browser.csv) records the paths exercised on all 50
packages. It covers the 52 dashboards and the standalone Map worksheet
in 2022-W49. Customer names, private Cloud links, data extracts and
screenshots stay out of the ledger. These are sampled interactions.
Historical case ratings are unchanged.

Eight packages changed after the first browser run. Each was rebuilt,
opened in Desktop and exported from Cloud again before browser retesting.

| Case | Why the browser check mattered | Observed after the fix |
|---|---|---|
| [2019-W35](cases/2019-W35/) | The drill action could sum a level across many records. | Collapsing to three categories and reopening the nine Office Supplies subcategories worked. |
| [2019-W41](cases/2019-W41/) | A selection narrowed the customer column on reset. | The name and headers stayed readable after clearing. Four exported measures agreed for 720 customers. |
| [2019-W42](cases/2019-W42/) | A highlighted month could leave the line chart unchanged. | Choosing December updated both the title and the three-month trend to October–December. |
| [2020-W48](cases/2020-W48/) | Both bars needed the tooltip fields, and source timestamps included a date in 1899. | Lunch displayed 11:45–12:15 and 292 attendees. Both layers agreed across 17 sessions. |
| [2021-W47](cases/2021-W47/) | Numeric year formatting added a thousands separator. | The two cumulative tooltips displayed 2020 with differentials of 7 and −3. |
| [2021-W52](cases/2021-W52/) | A subtotal tooltip rendered a percentage as $0. | January showed 33% for Furniture, $11,285 for Chairs and $94,925 in total. |
| [2022-W46](cases/2022-W46/) | The map, scatter plot and trend needed distinct mark details. | California showed $457,687.63 in sales and $76,381.39 in profit. December showed $85,175.03. |
| [2022-W49](cases/2022-W49/) | The standalone map had overlapping labels and an inaccessible outer ring. | The inner pie and outer ring both showed the same three rounded segment shares. The dashboard PNG was unchanged. |

The recorded sample includes 411 screenshots and 305 interactions.
The action count excludes page loads, cursor moves away and passive
captures. Three actual downloads in 2022-W19 are counted separately.
The image was 1100 × 850, the PDF had one page and the PowerPoint file
had two slides. On the 2025-W05 school map, zooming out from the two
nearby Odessa schools revealed roads on the dark basemap.

### Check a private evidence archive

If you have the matching archive, run this command from the repository root.

```sh
python benchmarks/modernized/verify_browser.py path/to/archive.zip
```

The check compares the packaged workbooks, Cloud PNG and CSV exports,
frame manifests, screenshots and downloads against the public digests.
It works offline. The per-case manifests record selected actions in order
and include additional starting frames for separate sessions. Observations
are in Chinese. File integrity checks cannot assess visual fidelity or
replay the actions on a live site.

## Reproduce the examples

The [351-case follow-up](history/) pins one SDK revision and adds four
native constant-line examples. Name those cases explicitly to run them.
Omitting case names still runs the original 50.

Use Python 3.12. Start at the repository root.

```sh
python -m pip install -r requirements.txt -r benchmarks/modernized/requirements.txt
python benchmarks/modernized/replay.py data results 2017-W43 2024-W16 --jobs 2
python benchmarks/modernized/replay.py data all-results --jobs 4
python benchmarks/modernized/replay.py data line-results 2017-W23 2019-W39 2020-W01 2025-W02 --jobs 2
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
The 52 dashboard captures in private Tableau Cloud include a PNG, a CSV,
and a repeat image with an identical digest. Some dashboards return only
a title or an empty crosstab. Additional sheet-level checks are identified
in `results.json`. The stored workbook hash identifies the package
actually tested in Desktop and Cloud. Fresh archives may differ because
of generated identifiers, timestamps and compression.

The local verifier checks business logic and workbook structure. API
exports cover selected parameter changes.
The 2021-W43 online authoring exercise remains excluded.
No archived solution has been promoted on the basis of a successful build.
