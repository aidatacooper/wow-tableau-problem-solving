"""Verify the case from locked source visits and the finished TWBX."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from xml.etree import ElementTree as XML

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
FIELDS = ['Arrival Quarter', 'Interval', 'Referral', 'Patient ID', 'Wait Start', 'Wait End', 'Slot Start Hour', 'Wait Minutes']


def source_expected(con):
    table, = [table for table in con.catalog.get_table_names('Extract')
              if 'patient_id' in {col.name.unescaped for col in con.catalog.get_table_definition(table).columns}]
    expected = Counter()
    for patient, referral, start_text, end_text, minutes in con.execute_list_query(f'''
        SELECT patient_id, department_referral, CAST(date_start AS text), CAST(date_end AS text), patient_waittime
        FROM {table}'''):
        start, end = map(datetime.fromisoformat, (start_text, end_text))
        assert start <= end
        period = start.replace(minute=start.minute // 30 * 30, second=0, microsecond=0)
        arrival_quarter = f'{start.year}-Q{(start.month - 1) // 3 + 1}'
        while period <= end:
            following = period + timedelta(minutes=30)
            interval = period.strftime('%H:%M') + '–' + following.strftime('%H:%M')
            hour = period.hour + period.minute / 60
            expected[(arrival_quarter, interval, referral, patient, start_text, end_text, hour, minutes)] += 1
            period = following
    return expected


def check_workbook(root, quarters):
    validation = validate_against_schema(load_workbook_root(OUTPUT))
    assert validation.schema_available and not validation.errors, validation
    relation, = root.findall('./datasources/datasource/connection/relation[@type="join"]')
    assert relation.get('join') == 'inner'
    expression, = relation.findall('./clause/expression')
    assert [node.get('op') for node in expression.iter('expression')] == [
        '>=', '[Visits].[Elapsed Minutes]', '[Offsets].[Range End]']
    # default-wiring
    dash, = root.findall('./dashboards/dashboard')
    assert dash.get('name') == 'Emergency Room Waits'
    size = dash.find('size')
    assert (size.get('minwidth'), size.get('maxwidth'), size.get('minheight'), size.get('maxheight')) == ('1000', '1000', '800', '800')
    assert {zone.get('name') for zone in dash.findall('.//zone[@name]')} == {'Waiting Patients', 'Patient Detail'}
    assert root.find('./windows/window[@maximized="true"]').get('name') == dash.get('name')
    params = {p.get('caption'): p for p in root.findall('./datasources/datasource[@name="Parameters"]/column')}
    quarter, slot = params['Select Quarter'], params['Selected Interval']
    assert json.loads(quarter.get('value')) == '2019-Q2'
    assert {json.loads(m.get('value')) for m in quarter.findall('./members/member')} == quarters
    assert json.loads(slot.get('value')) == '14:00–14:30'
    qref, tref = (f'[Parameters].{item.get("name")}' for item in (quarter, slot))
    control, = dash.findall('.//zone[@type-v2="paramctrl"]')
    assert (control.get('param'), control.get('mode')) == (qref, 'compact')
    action, = root.findall('./actions/edit-parameter-action')
    assert action.find('activation').get('type') == 'on-select'
    assert action.find('source').get('worksheet') == 'Waiting Patients'
    assert action.find('./params/param[@name="target-parameter"]').get('value') == tref
    assert action.find('./params/param[@name="source-field"]').get('value').endswith('.[none:Interval:nk]')
    fields = {c.get('caption'): c.find('calculation').get('formula')
              for c in root.findall('./datasources/datasource/column') if c.find('calculation') is not None}
    assert fields['Slot Index'] == '([First Half Hour] + [Slot Offset]) % 48'
    assert fields['Slot Start Hour'] == '[Slot Index] / 2.0'
    assert fields['Interval'] == (
        'RIGHT("0" + STR(INT([Slot Index] / 2)), 2) + ":" + IIF([Slot Index] % 2 = 0, "00", "30")'
        ' + "–" + RIGHT("0" + STR(INT((([Slot Index] + 1) % 48) / 2)), 2) + ":" + '
        'IIF((([Slot Index] + 1) % 48) % 2 = 0, "00", "30")'
    )
    assert fields['Quarter Applies'] == f'[Arrival Quarter] = {qref}'
    assert fields['Selected Bar'] == f'[Interval] = {tref}'
    assert fields['Interval Patients'] == '{ FIXED [Arrival Quarter], [Interval] : COUNT([Patient ID]) }'
    for sheet in root.findall('./worksheets/worksheet'):
        name = sheet.get('name')
        filters = {f.get('column').rsplit('.', 1)[-1] for f in sheet.findall('./table/view/filter')
                   if f.find('groupfilter').get('member') == 'true'}
        assert filters == ({'[none:Quarter Applies:nk]', '[none:Selected Bar:nk]'} if name == 'Patient Detail'
                           else {'[none:Quarter Applies:nk]'})
        pane = sheet.find('./table/panes/pane')
        if name == 'Waiting Patients':
            assert pane.find('mark').get('class') == 'Bar'
            assert pane.find('encodings/text').get('column').endswith('.[cnt:Patient ID:qk]')
            sizing = pane.find('mark-sizing')
            assert sizing.get('mark-alignment') == 'mark-alignment-left'
            assert sizing.get('use-custom-mark-size') == 'true'
            assert float(sizing.get('custom-mark-size-in-axis-units')) == .5
            assert pane.find('encodings/color').get('column').endswith('.[none:Selected Bar:nk]')
            assert sorted(float(line.get('value')) for line in pane.findall('reference-line')) == list(range(0, 24, 2))
        elif name == 'Patient Detail':
            assert pane.find('mark').get('class') == 'Bar'
            assert pane.find('encodings/color').get('column').endswith('.[sum:Wait Minutes:qk]')
            assert all(f in sheet.findtext('table/rows') for f in FIELDS[2:6])
            title = ''.join(node.text or '' for node in sheet.findall('layout-options/title/formatted-text/run'))
            assert f'<{tref}>' in title and '.[min:Interval Patients:qk]>' in title


def verify(expected_csv):
    if not __debug__:
        raise RuntimeError('Assertions are required')
    source_lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    record, = source_lock['extracted_data']
    source = HERE / record['file']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == record['sha256']
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary, ZipFile(OUTPUT) as archive, \
            HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        assert archive.testzip() is None
        twb, = [name for name in archive.namelist() if name.endswith('.twb')]
        data, = [name for name in archive.namelist() if name.endswith('.hyper')]
        package_data = Path(temporary) / 'verify.hyper'
        package_data.write_bytes(archive.read(data))
        with Connection(process.endpoint, source) as con:
            expected = source_expected(con)
        with Connection(process.endpoint, package_data) as con:
            sizes = {
                str(t): con.execute_scalar_query(f'SELECT COUNT(*) FROM {t}')
                for t in con.catalog.get_table_names('Extract')
            }
            assert sizes == {'"Extract"."Visits"': 9216, '"Extract"."Offsets"': 5}, sizes
            offsets = con.execute_list_query(
                'SELECT "Slot Offset", "Range End" FROM "Extract"."Offsets" ORDER BY 1')
            assert [tuple(row) for row in offsets] == [(i, 29 + 30*i) for i in range(5)]
            rows = con.execute_list_query('''
                SELECT "Arrival Quarter", "Referral", "Patient ID", "Wait Start", "Wait End", "Wait Minutes",
                       MOD("First Half Hour" + "Slot Offset", 48)
                FROM "Extract"."Visits" v INNER JOIN "Extract"."Offsets" s
                ON v."Elapsed Minutes" >= s."Range End"''')
            def clock(i):
                return f'{i % 48 // 2:02d}:{30 * (i % 2):02d}'
            actual = Counter((q, clock(i) + '–' + clock(i + 1), ref, pid, start, end, i/2, mins)
                             for q, ref, pid, start, end, mins, i in rows)
            # Canonical multiset taken from the previous 8-column materialized Hyper.
            baseline = '6699937888e04d5f3c234575a094c3e764460ef513d09629e2c22a1c6039ef86'
            payload = json.dumps(sorted(actual.elements()), ensure_ascii=False, separators=(',', ':'))
            assert hashlib.sha256(payload.encode()).hexdigest() == baseline
        # locked-densification
        assert actual == expected, (sum((expected - actual).values()), sum((actual - expected).values()))
        root = XML.fromstring(archive.read(twb))
    groups = defaultdict(Counter)
    for (quarter, slot, _, _, _, _, _, _), count in expected.items():
        groups[quarter][slot] += count
    check_workbook(root, set(groups))
    # default-counts
    assert all(len(counts) == 48 for counts in groups.values())
    default = groups['2019-Q2']
    assert sum(default.values()) == 3184
    assert default['14:00–14:30'] == 75
    assert default['23:30–00:00'] == 72
    assert max(default.values()) == 78 and default['06:00–06:30'] == 78
    if expected_csv:
        with expected_csv.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            writer.writerows(row for row in expected.elements() if row[0] == '2019-Q2')
    summary = dict(sha256=hashlib.sha256(OUTPUT.read_bytes()).hexdigest(), xsd_hard_errors=0,
                   business=dict(input_rows=sizes, joined_rows=sum(actual.values()), prior_rows_sha256=baseline,
                                 quarters=len(groups), intervals=sum(map(len, groups.values())), default_count=75))
    (OUTPUT.parent / 'check.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    print(f'PASS locked-densification, default-wiring, default-counts | {sum(expected.values())} interval rows | {len(groups)} quarters')
    print(f'Package SHA-256 {hashlib.sha256(OUTPUT.read_bytes()).hexdigest()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-csv', type=Path)
    verify(parser.parse_args().expected_csv)
