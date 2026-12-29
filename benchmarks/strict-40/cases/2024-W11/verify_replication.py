"""Independently verify W11 from the locked order extract and packaged artifact."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import date
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
PACKAGE = HERE / 'outputs/replicated-workbook.twbx'
DATA = 'State Quarters.hyper'

EXPECTED_QUERY = '''
WITH totals AS (
  SELECT "State/Province" AS state, CAST(DATE_TRUNC('quarter', "Order Date") AS DATE) AS quarter,
         SUM("Sales") AS total
  FROM "Extract"."Extract"
  WHERE "Country/Region" = 'United States'
  GROUP BY 1, 2
), modified AS (
  SELECT state, quarter, CASE WHEN total < 5000 THEN 10 * total ELSE total END AS sales FROM totals
), scored AS (
  SELECT *, 2 * AVG(sales) OVER (PARTITION BY state) AS threshold,
         MAX(quarter) OVER (PARTITION BY state) AS latest FROM modified
), flags AS (
  SELECT state, COUNT(*) FILTER (WHERE sales > threshold) AS above_count,
         MAX(CASE WHEN quarter = latest AND sales > threshold THEN 1 ELSE 0 END) AS urgent,
         MAX(latest) AS latest, MAX(threshold) AS threshold FROM scored GROUP BY 1
), ranked AS (
  SELECT *, ROW_NUMBER() OVER (ORDER BY urgent DESC, above_count DESC, state COLLATE "C") - 1 AS rank_all,
         ROW_NUMBER() OVER (PARTITION BY urgent ORDER BY above_count DESC, state COLLATE "C") - 1 AS rank_status FROM flags
), quarters AS (SELECT DISTINCT quarter FROM totals)
SELECT r.state, q.quarter, COALESCE(s.sales, 0), r.threshold,
       CASE WHEN s.sales > r.threshold THEN s.sales ELSE NULL END,
       CASE WHEN s.sales > r.threshold THEN 1 ELSE 0 END, r.above_count,
       CASE WHEN r.urgent = 1 THEN 'Urgent' ELSE 'Non-Urgent' END,
       r.rank_all, r.rank_status, CASE WHEN s.quarter IS NULL THEN 0 ELSE 1 END,
       CASE WHEN r.urgent = 1 THEN CAST(r.latest - INTERVAL '1 month' AS DATE) ELSE NULL END,
       CASE WHEN r.urgent = 1 THEN CAST(r.latest + INTERVAL '1 month' AS DATE) ELSE NULL END,
       CASE WHEN q.quarter = (SELECT quarter FROM quarters ORDER BY quarter OFFSET 8 LIMIT 1) THEN r.state ELSE NULL END
FROM ranked AS r CROSS JOIN quarters AS q LEFT JOIN scored AS s ON r.state=s.state AND q.quarter=s.quarter
ORDER BY r.rank_all, q.quarter
'''


def source_rows(process):
    entry, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    source = HERE / entry['file']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == entry['sha256'], 'Locked input changed'
    with Connection(process.endpoint, source) as connection:
        return connection.execute_list_query(EXPECTED_QUERY)


def verify_structure(doc):
    # native-structure, shipped-default
    viz, = doc.xpath('worksheets/worksheet[@name="State Sales Trellis"]')
    dashboard, = doc.xpath('dashboards/dashboard[@name="Sales by State - Advanced"]')
    size = dashboard.find('size')
    assert all(size.get(key) == '1000' for key in ('maxheight', 'maxwidth', 'minheight', 'minwidth'))
    assert dashboard.xpath('zones//zone[@name]/@name') == ['State Sales Trellis']
    assert dashboard.xpath('zones//zone[@type-v2="paramctrl"]/@param') == ['[Parameters].[Parameter 1]']
    param, = doc.xpath('datasources/datasource[@name="Parameters"]/column')
    assert param.get('value') == '"Urgent"'
    assert set(param.xpath('members/member/@value')) == {'"Urgent"', '"Non-Urgent"', '"All"'}
    assert doc.xpath('windows/window[@class="dashboard"]/@maximized') == ['true']
    formulas = {c.get('caption'): c.find('calculation').get('formula')
                for c in doc.xpath('datasources/datasource/column[calculation][@caption]')}
    assert formulas['Show State'] == '[Parameters].[Parameter 1] = "All" OR [Urgency] = [Parameters].[Parameter 1]'
    assert formulas['Panel Rank'] == 'IF [Parameters].[Parameter 1] = "All" THEN [Rank All] ELSE [Rank Within Status] END'
    rank, = doc.xpath('datasources/datasource/column[@caption="Panel Rank"]/@name')
    assert formulas['Panel Row'] == f'INT({rank} / 3)' and formulas['Panel Column'] == f'{rank} % 3'
    row, col = (doc.xpath(f'datasources/datasource/column[@caption="{caption}"]/@name')[0].strip('[]')
                for caption in ('Panel Row', 'Panel Column'))
    assert f'none:{row}:ok' in viz.findtext('table/rows') and f'none:{col}:ok' in viz.findtext('table/cols')
    assert 'tqr:Quarter:qk' in viz.findtext('table/cols')
    show_state, = doc.xpath('datasources/datasource/column[@caption="Show State"]/@name')
    filters = viz.xpath('table/view/filter')
    assert len(filters) == 1 and show_state.strip('[]') in filters[0].get('column')
    assert [value.casefold() for value in filters[0].xpath('.//groupfilter/@member')] == ['true']
    panes = viz.xpath('table/panes/pane')
    assert panes[0].xpath('style/style-rule[@element="mark"]/format[@attr="mark-labels-cull"]/@value')[-1] == 'false'
    assert panes[0].xpath('encodings/text[contains(@column,"Panel Caption")]')
    assert [p.find('mark').get('class') for p in panes] == ['Line', 'Circle']
    assert [p.xpath('style/style-rule[@element="mark"]/format[@attr="mark-color"]/@value')[-1].casefold()
            for p in panes] == ['#898989', '#c00000']
    assert viz.xpath('table/style//encoding[@synchronized="true"][@fold="true"]')
    line, start, end = panes[0].xpath('reference-line')
    assert all(node.get('scope') == 'per-pane' for node in (line, start, end))
    assert 'min:Threshold:qk' in line.get('value-column') and line.get('label-type') == 'value'
    assert 'min:Band Start:qk' in start.get('value-column') and 'max:Band End:qk' in end.get('value-column')
    assert start.get('paired-id') == end.get('id') and end.get('paired-id') == start.get('id')
    for pane in panes:
        tooltip = ''.join(pane.find('customized-tooltip').itertext())
        assert all(value in tooltip for value in ('none:State:nk', 'tqr:Quarter:qk', 'sum:Sales Modified:qk', 'min:Threshold:qk'))
    assert len(doc.xpath('worksheets/worksheet')) == 1
    conn, = doc.xpath('datasources/datasource/connection//connection[@class="hyper"]')
    assert conn.get('dbname') == DATA


def verify_data(process, source, packaged):
    # quarter-values, urgency-order, missing-quarters, thresholds-band
    with Connection(process.endpoint, packaged) as connection:
        candidate = connection.execute_list_query('''SELECT "State", "Quarter", "Sales Modified", "Threshold",
            "Above Threshold Sales", "Above Threshold", "Above Count", "Urgency", "Rank All", "Rank Within Status",
            "Observed", "Band Start", "Band End", "Panel Caption", "Quarter Key" FROM "Extract"."Extract"
            ORDER BY "Rank All", "Quarter"''')
    assert len(candidate) == len(source) == 49 * 16
    assert sum(row[10] for row in source) == 598
    for expected, actual in zip(source, candidate, strict=True):
        for index, (left, right) in enumerate(zip(expected, actual[:-1], strict=True)):
            if isinstance(left, float):
                assert right is not None and isclose(left, right, abs_tol=1e-8, rel_tol=1e-12), (expected[:2], index, left, right)
            else:
                assert left == right, (expected[:2], index, left, right)
        assert actual[-1] == f'{actual[1].year}-Q{(actual[1].month + 2) // 3}'
    latest = max(row[1] for row in source)
    state_rows = [row for row in source if row[1] == latest]
    counts = Counter(row[7] for row in state_rows)
    urgent = [row[0] for row in state_rows if row[7] == 'Urgent']
    assert urgent[:2] == ['Colorado', 'Minnesota']
    for status in ('Urgent', 'Non-Urgent'):
        assert [row[9] for row in state_rows if row[7] == status] == list(range(counts[status]))
    assert [row[8] for row in state_rows] == list(range(49))
    return {'quarters': 16, 'observed_rows': 598, 'padded_rows': 186, 'states': dict(counts), 'urgent_ranked': urgent}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-json', action='store_true', help='emit independent expected state-quarter values for Cloud reconciliation')
    args = parser.parse_args()
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        reference = source_rows(process)
        if args.expected_json:
            records = [dict(state=row[0], quarter=f'{row[1].year}-Q{(row[1].month + 2) // 3}', sales=row[2],
                            threshold=row[3], above=row[5], count=row[6], urgency=row[7], rank=row[8], observed=row[10])
                       for row in reference]
            print(json.dumps(records, ensure_ascii=False))
            return
        digest = hashlib.sha256(PACKAGE.read_bytes()).hexdigest()
        marker = HERE / 'evidence/batch-ready.json'
        if marker.exists():
            assert json.loads(marker.read_bytes())['sha256'] == digest
        with ZipFile(PACKAGE) as archive, TemporaryDirectory(dir=HERE / 'outputs') as temp:
            assert sorted(archive.namelist()) == [DATA, 'replicated-workbook.twb']
            doc = etree.fromstring(archive.read('replicated-workbook.twb'), etree.XMLParser(no_network=True, resolve_entities=False))
            verify_structure(doc)
            dataset = Path(temp) / DATA
            dataset.write_bytes(archive.read(DATA))
            summary = verify_data(process, reference, dataset)
    print(json.dumps({'sha256': digest, **summary}, ensure_ascii=False))


if __name__ == '__main__':
    main()
