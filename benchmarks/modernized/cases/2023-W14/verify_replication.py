"""Smallest runnable check that fails when the required behavior breaks.

The point of this case is comparing every year's game duration against the
2023 pace, so the verifier recomputes durations, the decade bucketing, and the
Duration > Latest classification straight from the packaged Hyper extract with
the Hyper API — independently of the workbook the builder produced.

acceptance: duration-metric
acceptance: decade-bucketing
acceptance: latest-duration-window
acceptance: pace-classification
acceptance: reference-line-structure
acceptance: boolean-palette
acceptance: percentage-band
"""

from __future__ import annotations

from pathlib import Path
import hashlib
import json

from cwtwb.validator import load_workbook_root, validate_against_schema
import re
import zipfile

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
HYPER = HERE / "inputs/2023_04_05_WW14_Baseball.hyper"
OUTPUT = HERE / "outputs" / "replicated-workbook.twbx"

# The author renders from 1960 onward.
MIN_YEAR = 1960


def _hyper_series() -> dict[int, int]:
    """Return {year: duration_minutes} straight from the extract."""
    from tableauhyperapi import Connection, HyperProcess, Telemetry

    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as hyper:
        with Connection(hyper.endpoint, str(HYPER)) as connection:
            rows = connection.execute_list_query(
                'SELECT "Year", "Time/9I" FROM "Extract"."Extract" '
                'WHERE "Time/9I" IS NOT NULL'
            )
    series: dict[int, int] = {}
    for year, duration in rows:
        minutes = duration.hour * 60 + duration.minute
        if year in series:
            raise AssertionError(f"Duplicate year row: {year}")
        series[year] = minutes
    return series


def verify_binding(root):
    ds, = root.xpath('./datasources/datasource[@name!="Parameters"]')
    names = {c.get("caption"): c.get("name") for c in ds.findall("column")}
    prefix = f"[{ds.get('name')}]."
    year_label = prefix + names["Year Label"]
    order = [prefix + names["Decade"], year_label]
    latest = prefix + names["Latest Duration"]
    assert ds.find('column[@caption="Year Label"]/calculation').get("formula") == "STR([Year])"
    assert ds.find('column[@caption="Duration > Latest"]/calculation').get("formula") == (
        f'SUM({names["Duration (mins)"]}) >= {names["Latest Duration"]}'
    )
    for sheet in ("Viz", "Data"):
        view = root.find(f'worksheets/worksheet[@name="{sheet}"]/table')
        assert not view.xpath('.//column-instance[@column="[Year]" and @derivation!="None"]')
        assert view.xpath('./view/filter[@class="quantitative" and contains(@column, "[none:Year:qk]")]/min/text()') == ["1960"]

        def instance(caption):
            node, = view.xpath('.//column-instance[@column=$name]', name=names[caption])
            return node

        index, = instance("Index").findall("table-calc")
        assert index.get("ordering-type") == "Field" and index.get("ordering-field") == year_label
        calculation, = instance("Latest Duration").findall("table-calc")
        nested, = instance("Duration > Latest").xpath('./table-calc[@field=$name]', name=latest)
        for node in (calculation, nested):
            assert node.get("ordering-type") == "Field"
            assert node.xpath('./order/@field') == order
        year = prefix + instance("Year Label").get("name")
        assert instance("Year Label").get("type") == "ordinal"
        if sheet == "Viz":
            assert year in view.xpath('.//encodings/text/@column')
            assert f"<{year}>" in view.xpath('.//customized-tooltip//run/text()')
            assert view.xpath('.//reference-line/@value-column') == [prefix + instance("Latest Duration").get("name")] * 2
        else:
            assert year in view.findtext("rows")
            assert prefix + instance("Index").get("name") in view.findtext("rows")


def verify() -> None:
    if not OUTPUT.exists():
        raise AssertionError(f"Missing output: {OUTPUT}")

    # acceptance: reference-line-structure — the artifact round-trips and
    # carries the bar pane with its field-backed reference line.
    editor = TWBEditor.open_existing(OUTPUT)
    if "Viz" not in set(editor.list_worksheets()):
        raise AssertionError("Missing worksheet: Viz")

    root = load_workbook_root(str(OUTPUT))
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    print("XSD", schema.schema_version, "passed")
    item, = json.loads((HERE / "inputs/source-lock.json").read_bytes())["extracted_data"]
    assert hashlib.sha256(HYPER.read_bytes()).hexdigest() == item["sha256"]
    with zipfile.ZipFile(OUTPUT) as archive:
        assert archive.testzip() is None
        assert hashlib.sha256(archive.read(HYPER.name)).hexdigest() == item["sha256"]
        source = archive.read("replicated-workbook.twb").decode("utf-8")
    verify_binding(root)
    for fragment, label in (
        ("DATEPART('hour', [Time/9I])", "Duration (mins) calculation"),
        ("STR(FLOOR([Year] / 10) * 10)", "Decade calculation"),
        ("WINDOW_MAX(IF LAST() = 0 THEN SUM", "Latest Duration window calc"),
        ("&gt;= [Calculation_", "Duration > Latest calc"),
        ("<reference-line", "reference line"),
    ):
        if fragment not in source:
            raise AssertionError(f"Workbook is missing the {label}")

    custom_label = re.search(r'label="([^"]*)"', source)
    if not custom_label or "2023" not in custom_label.group(1):
        raise AssertionError("Reference line lacks the 2023 custom label")

    # acceptance: percentage-band — the author's 150% distribution band shapes
    # each pane's axis range (it is transparent, so only the range is visible).
    # It must be a native percentage band and must NOT carry tooltip-type,
    # which Tableau Desktop rejects with load error d2e8da72.
    percentage_band = re.search(
        r'<reference-line[^>]*percentage-bands="true"[^>]*>\s*'
        r'<reference-line-value percentage="150"\s*/>',
        source,
    )
    if percentage_band is None:
        raise AssertionError("Workbook is missing the 150% percentage band")
    if 'tooltip-type' in percentage_band.group(0):
        raise AssertionError(
            "Percentage band must not carry tooltip-type; Desktop rejects it"
        )

    # acceptance: boolean-palette — the author's teal/orange boolean palette is
    # present on the datasource mark style and carries the same table-calc
    # addressing as the worksheet colour instance. Cloud ignores a palette
    # whose instance lacks that context when the colour field is a table calc.
    palette = re.search(
        r'<style-rule element="mark"><encoding attr="color"[^>]*type="palette">'
        r'(?P<body>.*?)</encoding>',
        source,
        re.S,
    )
    if palette is None:
        raise AssertionError("Workbook is missing the boolean colour palette")
    for bucket, colour in (("false", "#52b7d8"), ("true", "#e16032")):
        if f'<map to="{colour}"><bucket>{bucket}</bucket></map>' not in palette.group("body"):
            raise AssertionError(f"Palette is missing {bucket} -> {colour}")
    palette_field = re.search(r'encoding attr="color" field="([^"]*)" type="palette"', palette.group(0))
    bound = re.search(
        r'<column-instance column="([^"]*)" derivation="User" '
        r'name="' + re.escape(palette_field.group(1)) + r'"[^>]*>(?P<children>.*?)</column-instance>',
        source,
        re.S,
    )
    if bound is None or "<table-calc" not in bound.group("children"):
        raise AssertionError(
            "The palette instance must carry the colour field's table-calc context"
        )

    # acceptance: duration-metric + decade-bucketing + latest-duration-window
    #            + pace-classification — recomputed from the extract.
    series = _hyper_series()
    latest = series[2023]
    if latest != 158:
        raise AssertionError(f"Expected 2023 = 2:38 (158 mins), found {latest}")
    observed = series
    for year, minutes in observed.items():
        decade = f"{year // 10 * 10}s"
        if not re.fullmatch(r"(18|19|20)\d0s", decade):
            raise AssertionError(f"Bad decade bucket for {year}: {decade}")
    # The author's actual bars use orange for >= 158, including 2023.
    # Keep the original <= 158 business count as a separate statistic.
    bars = [
        {"year": y, "index": y % 10 + 1, "decade": f"{y // 10 * 10}s", "minutes": observed[y],
         "latest": latest, "color": "#e16032" if observed[y] >= latest else "#52b7d8"}
        for y in range(MIN_YEAR, 2024)
    ]
    assert len(bars) == len([y for y in observed if y >= MIN_YEAR]) == 64
    assert [b["year"] for b in bars if b["color"] == "#52b7d8"] == list(range(1960, 1985))
    assert [b["year"] for b in bars if b["minutes"] == latest] == [2023]
    assert [b["year"] for b in bars if b["color"] == "#e16032"] == list(range(1985, 2024))
    (HERE / "outputs/expected-bars.json").write_text(json.dumps(bars, indent=2), encoding="utf8")
    print("64 bars: 25 teal and 39 orange. All 7 decades compare against 158 minutes.")
    faster_years = [y for y, m in observed.items() if y >= MIN_YEAR and m <= latest]
    slower_years = [y for y, m in observed.items() if y >= MIN_YEAR and m > latest]
    if not faster_years or not slower_years:
        raise AssertionError("Classification collapsed to a single colour class")
    if len(faster_years) != 26:
        raise AssertionError(
            f"Expected 26 rendered years at-or-below the 2023 pace, found {len(faster_years)}"
        )
    print(
        f"years={len([y for y in observed if y >= MIN_YEAR])} latest={latest}mins "
        f"at_or_below={len(faster_years)} slower={len(slower_years)}"
    )


if __name__ == "__main__":
    verify()
    print("PASS")
