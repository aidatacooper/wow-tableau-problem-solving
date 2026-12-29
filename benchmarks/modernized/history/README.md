# Historical rebuilds on one SDK revision

[351 local results](rechecks.csv) · [Three supplemental checks](supplemental.json) ·
[Four comparisons](constants.json) · [Original 510-package ledger](../rebuilds.csv)

This check uses cwtwb [5fc8de7b](https://github.com/aidatacooper/cwtwb/commit/5fc8de7bb9ac62e64660c53d2a734f7cd79ca4f0).
The [catalogue snapshot](https://github.com/aidatacooper/wow-tableau-problem-solving/blob/270b7183ffe6a795a25f419c0efad3ccba50690f/challenges.csv)
contains 170 accepted and 122 verified articles. We also checked 10 historical
entries and 49 locally replicated cases absent from the published results.
Of those 49, 48 have pending local verification status and 2022-W09 has
a verified local record. No catalogue status changes here.

The source groups are disjoint. They include 181 historical iteration
records, 130 passes from the 133-case review, 39 full passes from the
40-case review and 2026-W50. We excluded 2021-W43, which skipped online
authoring. The 351-case scope counts one solution per challenge.
It does not treat backups or experiments as distinct challenges.

## How to read the ledger

- The 87 existing entries already used this SDK revision. We matched
  the builder, verifier and package digests to their previous receipts.
  We rebuilt the remaining 264 independently with the same SDK.
- All 351 retain the builder digest recorded in the original ledger.
  There are 348 standard local results and three supplemental checks.
  The check covers the package, XML schema and case-specific verifier.
  It cannot establish browser behavior for the entire set.
- A total of 27 cases appeared in the earlier 50-workbook browser sample.
  Four other cases were exercised in the browser for this comparison.
  The two ledgers identify the exact workbooks used in each sample.
- The last two source counts measure direct Python call sites for
  `add_reference_line` and its numeric or date constants. A loop has one
  call site even if the chart contains several lines. Of 65 scripts with
  direct calls, two already passed a constant. We only replaced fixed
  thresholds whose auxiliary fields had no other analytical purpose.
- The original and recheck ledgers include working copies with private
  local inputs. The hashes identify those files. Only the examples in
  the [cases directory](../cases/) ship with this replay tool.

### Supplemental checks

2019-W34 passed its original verifier with an independent build provenance
record. 2021-W46 used a clean source checkout, updated the two expected
commit assertions and rejected 15 invalid variants. The original equality
check for 2019-W51 still fails on three floating-point totals. The
supplemental comparison preserved the keys and rounded cents, with a
maximum absolute difference of 9.3133e-10 against a 1e-9 limit.

## Native constant lines

Each pair uses identical inputs for its control and alternate. Both
packages opened in Tableau Desktop 2026.3. Private Cloud produced the
same image on repeat export for all eight packages. Each alternate was
also rebuilt from a clean directory with its own source and data locks.
Generated package IDs and archive timestamps can vary between builds.

| Example | Calculations removed | Lines | Observations |
|---|---:|---:|---|
| [2017-W23](../cases/2017-W23/) | 8 | 8 | Four years and four ranks keep custom labels. Selecting Grand Canyon highlighted 98 rows. Clear restored the original selection. |
| [2019-W39](../cases/2019-W39/) | 3 | 4 | Orders and sales each split at 7% share, with 25% and 30% growth thresholds. Checked 17 subcategories across four windows, including missing growth for one year. |
| [2020-W01](../cases/2020-W01/) | 1 | 1 | The zero line stays on the profit-ratio pane. All 17 row positions matched the exported values for each of three sort orders. |
| [2025-W02](../cases/2025-W02/) | 2 | 2 | The hourly median and six ranges retain their values. Cloud shows 80.0 in place of 80.00. The difference spans 145 pixels in the lower label. |

Across 16 paired CSV exports, 13,149 rows matched on all retained columns.
This includes repeated data across states. The comparison preserved duplicate
rows, ignored file order and allowed only the removed reference fields.
The browser sort checks used the visible order separately. The first
three default images matched pixel for pixel. Total file size fell by
897 bytes. The practical benefit is fewer calculations and narrower data
exports. No runtime speedup is claimed.

From the repository root, install the [replay dependencies](../README.md#reproduce-the-examples)
and arrange the locked inputs under `data/CASE/inputs/`. Run the four
examples explicitly to preserve the default 50-case workflow.

```sh
python benchmarks/modernized/replay.py data line-results 2017-W23 2019-W39 2020-W01 2025-W02 --jobs 2
python -m unittest discover -s tests -p test_history_replays.py
```
