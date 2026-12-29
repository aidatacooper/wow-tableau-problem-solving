# Four reproducible SDK regressions

These exercises check the build, data and native workbook structure of four historical solutions. The regression set does not change the challenge catalogue or the functional status of a solution.

## Quick check with generated data

Use Python 3.11 or newer. From the repository root run the commands below in a virtual environment.

~~~sh
python -m pip install -r requirements.txt
python benchmarks/sdk-controls/smoke.py
~~~

The smoke test creates two tiny tables in a temporary Hyper file, checks four employee-day matches and packages a view with a date range join, an opening parameter, continuous weeks, a manual sort, totals, animation and phone text. The test does not require Tableau or a network connection after installation. Run it before changing the SDK pin. The regular unittest suite also checks the public API calls.

## Replay a case

| Case and source | What the local verifier checks |
| --- | --- |
| [2022 W12](https://www.workout-wednesday.com/2022w12tab/) | 1,243 player identities, 30 teams, per-cell box plot, one player detail field and stable jitter |
| [2025 W32](https://www.workout-wednesday.com/2025w32tab/) | 13,239 districts, 100,682 schools, native geometry and the viewport graph |
| [2026 W10](https://www.workout-wednesday.com/2026w10tab/) | 720 series keys, 48 default series-month pairs and local animation overrides |
| [2026 W40](https://www.workout-wednesday.com/2026w40tab/) | 448 chart keys, 32 comparison keys and a 17-object phone layout |

Each case includes a source lock with the original URL, archive member paths, filenames, sizes and checksums. Obtain a permitted copy of the matching workbook and extract only the listed data files into a flat folder. The four workbooks and their source extracts are not redistributed in this directory. Keep extracted files and new outputs outside the repository.

~~~sh
python benchmarks/sdk-controls/replay.py 2025-W32 /path/to/extracts /path/to/fresh-output
~~~

The runner checks the locked files, stages only those inputs and the scripts, and builds in a separate temporary directory. W12 also regenerates the player CSV from the locked Hyper. The builder never opens the source workbook. The runner saves the verified package and a JSON report. Use a new output folder for each run. Tableau and Hyper generate identifiers, so separate runs can have different file hashes.

## Reading the results

[Recorded checks](results.json) link the source versions and tested package hashes. All four packages passed the original local verifiers and loaded in Tableau Desktop 2026.3. For W32 the raw 2026.1 XSD reports compatibility warnings about feature-prefixed XML. The verifier checks the normalized schema and the graph separately. A successful Desktop load provides an additional check. W12 computes the source statistics independently. The rendered native hinges still require a visual comparison.

No browser, mobile-device or hosted extension checks are implied by this replay. In particular, a saved viewport action or animation declaration does not measure how a browser plays it. Keep earlier acceptance records and these SDK regression checks separate.
