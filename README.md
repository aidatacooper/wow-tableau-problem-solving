# WoW Tableau Problem-Solving Lab

An open, AI-assisted laboratory for understanding and rebuilding Workout
Wednesday Tableau cases with `cwtwb`.

The project code is licensed under AGPL-3.0-or-later. Third-party articles,
Tableau workbooks, screenshots, and datasets retain their original ownership
and are not relicensed by this repository; see `THIRD_PARTY_ASSETS.md`.

Functional correctness is the primary goal. Interaction correctness and a
repeatable build come next; pixel-level visual parity is optional unless a
visual difference changes the answer or makes the workbook unusable.

“Training” in this repository means improving the case workflow, skills, and
tools through evidence from real cases. It does not mean model fine-tuning.

## Replaying historical solutions

[351 historical builds on one SDK revision](benchmarks/modernized/history/)
covers 292 accepted or verified catalogue entries plus 59 historical or
local records. [Four new examples](benchmarks/modernized/history/#native-constant-lines)
replace 14 calculation fields with native reference lines. Their local
checks, Cloud exports and browser observations are recorded separately.

[Review 511 challenges and run 50 modernized cases](benchmarks/modernized/).
The review covers 510 Python builders and one extension exercise. Of the
510 packages, 503 passed the main local checks. Seven passed supplemental
checks with the changes documented in the review. Compare file sizes and
build times before replacing a working solution.
[Browser checks on all 50 modernized workbooks](benchmarks/modernized/browser.csv)
covered 52 dashboards and one additional worksheet. Eight workbooks were
[revised and retested](benchmarks/modernized/#what-worked-in-tableau-cloud).
The historical catalogue retains its original acceptance ratings.

## Workbook SDK regression checks

[Four data-locked rebuilds and a small generated example](benchmarks/sdk-controls/)
cover native box plots, map viewport actions, animation, and phone layouts.
Run `python benchmarks/sdk-controls/smoke.py` after installing the pinned
requirements. The example generates its own two-table dataset.

## Rechecking 40 challenges

[Review, Python builds and verification steps](benchmarks/strict-40/) ·
[Per-case results](benchmarks/strict-40/index.json)

The review covers 15 earlier passes and 25 rebuilt workbooks. 39 met the
original requirements. The 2021 W43 workbook passed the functional checks
with the Tableau Public web-authoring requirement waived. Its original
challenge status stays partial. The catalogue joins the results by official
article ID whenever it refreshes.

## Tableau challenge catalogue

[Latest catalogue](https://github.com/aidatacooper/wow-tableau-problem-solving/tree/challenge-catalogue) · [Backlog](https://github.com/aidatacooper/wow-tableau-problem-solving/blob/challenge-catalogue/backlog.csv) · [Refresh history](https://github.com/aidatacooper/wow-tableau-problem-solving/actions/workflows/refresh-challenges.yml) · [双数据源说明](challenges)

The official Workout Wednesday Tableau feed defines the challenge list.
Donna Coles’ posts add walkthroughs and Tableau Public links. A weekly job
reconciles both feeds with existing cases and reviews, including multiple
challenges in the same week. Run `python scripts/refresh_challenges.py`
to generate the reports locally under `scratch/challenges/`.

## [2026 Week 50 · Customer profile](benchmarks/2026-W50)

Select a customer to compare six KPIs, ranks and medians, inspect order dates,
and explore sales and profit by subcategory. The [builder](benchmarks/2026-W50/build_replication.py)
starts with an empty workbook. Its [independent verifier](benchmarks/2026-W50/verify_replication.py)
checks all 800 customer names. This new case is separate from the frozen benchmark.

## [133-case reproduction benchmark](benchmarks/wow-133)

All 133 workbooks rebuilt locally and passed their Python checks. A separate
Desktop and Cloud review accepted 130 cases and excluded three with specific
platform requirements. The benchmark has its own [manifest](benchmarks/wow-133/index.json)
and leaves the contributed case catalogue unchanged.

| Explore a technique | Build | Verify |
| --- | --- | --- |
| Inspect products bought together | [2018-W14](benchmarks/wow-133/cases/2018-W14/build_replication.py) | [Checks](benchmarks/wow-133/cases/2018-W14/verify_replication.py) |
| Connect a calendar to regional sales | [2019-W02](benchmarks/wow-133/cases/2019-W02/build_replication.py) | [Checks](benchmarks/wow-133/cases/2019-W02/verify_replication.py) |
| Navigate between trend and radar views | [2019-W07](benchmarks/wow-133/cases/2019-W07/build_replication.py) | [Checks](benchmarks/wow-133/cases/2019-W07/verify_replication.py) |
| Plot pitch density over a background image | [2026-W48](benchmarks/wow-133/cases/2026-W48/build_replication.py) | [Checks](benchmarks/wow-133/cases/2026-W48/verify_replication.py) |

For a first run with generated data, try the [two-row CSV example](https://github.com/aidatacooper/cwtwb/blob/main/docs/guide.md#python-api).
To [replay a challenge](benchmarks/wow-133#replay-one-case), supply the files listed in its
`inputs/source-lock.json`. The public snapshot excludes third-party datasets and private evidence.

## Contribution loop

The case repository supplies real challenges and acceptance evidence; the
[cwtwb SDK](https://github.com/aidatacooper/cwtwb) supplies reusable workbook
building APIs. Confirmed SDK gaps feed back into the next case build.

```mermaid
flowchart TD
    source["Claim and analyze a challenge<br/>Extract inputs/ + lock source hashes"]
    build["Build an empty workbook<br/>Public cwtwb APIs only"]
    checks["Verify data, XSD and tests<br/>Desktop LOADED + corpus regression"]
    cloud["Freeze the final workbook<br/>Cloud images, data + visual review"]
    record["Record case.yaml + evidence<br/>Refresh usage/; case PR + CI"]
    source --> build --> checks --> cloud --> record

    gap["cwtwb: reproduce a reusable gap<br/>Synthetic fixture; enhance public APIs"]
    release["SDK regression tests + docs<br/>SDK PR + CI, then merge"]
    build -. "Confirmed SDK gap" .-> gap
    checks -. "Confirmed SDK defect" .-> gap
    gap --> release
    release --> pin["Pin the tested SDK commit<br/>in case dependencies and metadata"]
    pin --> build
```

Each build starts with `TWBEditor("")`. The author workbook is an analysis and
comparison reference, never a build template. Case API usage errors return to
the builder; only confirmed SDK defects or reusable gaps enter the SDK loop.
Partial or blocked cases can also
be submitted with explicit remaining work. A rebuild changes the artifact hash,
so capture Cloud evidence after the final build. Desktop checks run locally;
GitHub CI does not replace Desktop or Cloud acceptance.

For the operational steps, see [Start a case](docs/start-a-case.md) and the
[cross-repository workflow](docs/iterating-cwtwb-and-wow.md).

Start with [CONTRIBUTING.md](CONTRIBUTING.md). Agents also read [AGENTS.md](AGENTS.md).
The complete protocol is in
[`docs/protocols/community-case-contribution-v1.md`](docs/protocols/community-case-contribution-v1.md).
The contribution guide also defines when case evidence is strong enough to
become a separate upstream cwtwb issue or pull request.

## Prepare and validate a case

```bash
python -m pip install -r requirements.txt
python scripts/prepare_case.py \
  --source path/to/author.twbx \
  --iteration-id YYYY-MM-DD-wwNN-short-slug \
  --challenge-year YYYY \
  --case-id wow-YYYY-wwNN-short-slug \
  --post posts/YYYY-MM-DD-article.html

python scripts/validate_iteration.py iterations/<iteration-id>
python -m unittest discover -s tests -v
```

For a single remote case, the preparation command can download the workbook
temporarily and remove it after extracting data:

```bash
python scripts/prepare_case.py \
  --workbook-url "https://public.tableau.com/views/WORKBOOK/VIEW" \
  --iteration-id YYYY-MM-DD-wwNN-short-slug \
  --challenge-year YYYY \
  --case-id wow-YYYY-wwNN-short-slug \
  --post-url "https://example.com/article"
```

The preparation command extracts supported packaged data files into `inputs/`
and writes `inputs/source-lock.json`. It never copies the author's workbook.
After analysis, the builder may read extracted inputs, the written analysis,
blank templates, and cwtwb, but it must not reopen the author TWB/TWBX.

## Refresh the source archive incrementally

Use one command to discover new blog posts, rebuild the Tableau Public link
map, and download only missing workbooks or views:

```bash
python download_all.py --refresh
```

The incremental behavior uses stable identities:

- Posts are identified by canonical article URL, not by title or filename.
- A changed title reuses the existing local file instead of creating a copy.
- Limited crawls preserve older entries that were not revisited.
- Tableau workbooks and PNG views are skipped when their existing files are
  non-empty.
- A newly discovered view is downloaded even when its workbook already exists.

For rate-limited runs:

```bash
python download_all.py --refresh --max-items 25 --workers 1 --delay 1.2
```

`crawler.py` can also be run alone. `gen_links_map.py` then regenerates the
JSON, CSV, and Markdown link-map outputs from all local posts.

## Repository layout

```text
.github/                 Issue, PR, and CI configuration
docs/protocols/          Case contribution protocols
iterations/_template/    Starting point for a new case
iterations/<case>/       Analysis, builder, verifier, inputs, and outputs
scripts/prepare_case.py  Extract source data and create a case project
scripts/validate_iteration.py
                         Enforce provenance and run case validation
posts/                   Downloaded article HTML (generated, ignored)
dashboards/              Downloaded TWBX/PNG assets (generated, ignored)
usage/                   Generated active catalogue and consumption view
archive/                 Archived pilots excluded from active case counts
```

The main source tools are:

- `crawler.py`: incrementally archive WordPress posts.
- `gen_links_map.py`: extract and normalize Tableau Public links.
- `download_all.py`: primary resumable HTTP downloader.
- `build_dataset.py`: build the normalized, hash-verified dataset.
- `download_dashboards.py`: browser-based screenshot fallback.

## Publishing this lab as a standalone repository

This directory contains the repository-level README, dependencies, agent rules,
contribution guide, templates, and CI needed for a standalone project. To retain
its history from the parent `backup` repository:

```bash
git subtree split \
  --prefix=labs/wow-tableau-problem-solving \
  -b cwtwb-wow-lab
```

Review redistribution rights for posts, author workbooks, and extracted data.
When redistribution is not permitted, commit URLs, hashes, and acquisition
scripts instead of the original assets.

## Scope and known limits

- The source site is WordPress.com; the crawler reads public archive HTML with
  `urllib` and stops at the pagination boundary.
- Tableau Public links occur in both modern `/app/profile/.../viz/WB/VIEW` and
  legacy `#!/vizhome/WB/VIEW` forms; the link generator supports both.
- Tableau preview PNG endpoints may return a generic placeholder. Such images
  are evidence of acquisition only, not a visual acceptance baseline.
- `case.yaml` is the editable source of truth for case identity and status.
  `usage/case-index.json` and `usage/consumed-cases.json` are generated views.
  Research, replication and verification statuses remain distinct.
- Author links are classified conservatively. Uncertain ownership remains
  marked for manual review.

Historical protocol drafts and iteration notes remain useful evidence, but the
community protocol above is the current contribution contract.

## Case identities and indexes

Follow [the identity and naming rules](docs/protocols/case-identity-and-naming.md). Formal folders retain the
article publication date; canonical IDs include the explicit challenge year.
Maintain `case.yaml` as the editable status source and regenerate both indexes
with `python scripts/case_catalogue.py --write`. Include generated index changes
with the case change; archived pilots and legacy aliases do not add active cases.

Additional independent cases: [five-case Cloud review](docs/five-case-cloud-review.md) (2019 WW46/47/48 and 2026 WW07/09).
