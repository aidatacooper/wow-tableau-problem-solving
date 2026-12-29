"""Verify locked Olympic medal records and the packaged workbook independently."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
WORKBOOK = HERE / 'outputs/replicated-workbook.twbx'
MEASURES = ('Avg Age Per Sport', 'Avg Age Per Sport - Gold', 'Avg Age Per Sport - Silver',
            'Avg Age Per Sport - Bronze', 'Youngest Age Per Sport', 'Oldest Age Per Sport')
COLORS = {'Bronze': '#ba7e45', 'Silver': '#d3d3d3', 'Gold': '#f5c75f'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def locked_extract():
    lock = json.loads((HERE / 'inputs/source-lock.json').read_bytes())
    entry, = lock['extracted_data']
    path = HERE / entry['file']
    raw = path.read_bytes()
    assert len(raw) == entry['bytes'] and digest(raw) == entry['sha256']
    return path, entry['sha256']


def source_metrics():
    path, _ = locked_extract()
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, path) as conn:
            records = conn.execute_list_query('SELECT "Name", "Age", "Year", "Sport", "Event", "Medal" '
                                              'FROM "Extract"."Extract"')
    by_sport = defaultdict(list)
    histograms = Counter()
    for name, age, year, sport, event, medal in records:
        by_sport[sport].append((age, medal))
        if age is not None:
            histograms[sport, age, medal] += 1
    stats = {}
    for index, (sport, medals) in enumerate(sorted(by_sport.items())):
        ages = [age for age, _ in medals if age is not None]
        averages = [sum(ages) // len(ages)]
        for category in ('Gold', 'Silver', 'Bronze'):
            segment = [age for age, medal in medals if age is not None and medal == category]
            averages.append(sum(segment) // len(segment) if segment else None)
        stats.update({(sport, measure, index // 5): value for measure, value in
                      zip(MEASURES, (*averages, min(ages), max(ages)), strict=True)})
    thresholds = {age: len({name for name, value, *_ in records if name is not None and value is not None and value >= age})
                  for age in (10, 25, 41, 42, 43, 72, 73)}
    assert len(records) == 33583 and sum(histograms.values()) == 32899
    assert min(r[2] for r in records) == 1896 and max(r[2] for r in records) == 2016
    assert len(stats) == 210 and Counter(row for _, _, row in stats) == {row: 30 for row in range(7)}
    assert {m: stats['Archery', m, 0] for m in MEASURES} == dict(zip(MEASURES, (30, 30, 32, 29, 14, 68)))
    assert stats['Rugby', 'Avg Age Per Sport - Bronze', 4] is None
    assert stats['Shooting', 'Oldest Age Per Sport', 4] == 72
    assert thresholds == {10: 23489, 25: 13125, 41: 623, 42: 542, 43: 461, 72: 1, 73: 0}
    return stats, thresholds


def verify_workbook():
    _, expected_extract = locked_extract()
    with ZipFile(WORKBOOK) as archive:
        twb, = [name for name in archive.namelist() if name.endswith('.twb')]
        extract, = [name for name in archive.namelist() if name.endswith('.hyper')]
        assert len(archive.namelist()) == 2 and digest(archive.read(extract)) == expected_extract
        xml = ET.fromstring(archive.read(twb))
    assert xml.find('.//connection[@class="hyper"]').get('dbname') == extract
    dashboard, = xml.findall('./dashboards/dashboard')
    assert dashboard.get('name') == 'Olympic Medallist Ages'
    size = dashboard.find('size')
    assert [size.get(key) for key in ('minwidth', 'maxwidth', 'minheight', 'maxheight')] == ['1200', '1200', '2000', '2000']
    assert xml.find('./windows/window[@class="dashboard"]').get('maximized') == 'true'
    control, = dashboard.findall('.//zone[@type-v2="paramctrl"]')
    assert control.get('mode') == 'type_in' and control.get('param') == '[Parameters].[Parameter 1]'
    parameter, = xml.findall('./datasources/datasource[@name="Parameters"]/column')
    assert (parameter.get('datatype'), parameter.get('value'), parameter.get('param-domain-type')) == ('integer', '42', 'any')
    source = xml.find('./datasources/datasource[@caption]')
    fields = {field.get('caption', field.get('name')): field for field in source.findall('column')}
    assert 'COUNTD(IF [Age] >= [Parameters].[Parameter 1] THEN [Name] END)' in fields['Athletes at Age or Later'].find('calculation').get('formula')
    assert '[Parameters].[Parameter 1]' in fields['Age Threshold'].find('calculation').get('formula')
    for i, sheet in enumerate(dashboard.findall('.//zone[@name]')):
        name = sheet.get('name')
        assert name == f'Row{i + 1}'
        view = xml.find(f'./worksheets/worksheet[@name="{name}"]')
        assert view.find('.//mark').get('class') == 'Bar'
        assert 'Sport' in view.find('table/cols').text and 'cnt:Medal' in view.find('table/rows').text
        assert view.find('.//groupfilter').get('member') == f'"{i}"'
        assert 'none:Medal:nk' in view.find('.//encodings/color').get('column')
        assert len(view.findall('.//encodings/lod')) >= 6
        line, maximum = view.findall('.//reference-line')
        assert line.get('axis-column') == maximum.get('axis-column') and line.get('scope') == 'per-cell'
        assert fields['Age Threshold'].get('name').strip('[]') in line.get('value-column')
        assert view.find('.//style-rule[@element="refline"]/format[@attr="fill-above"]').get('value') == '#f5f5f5'
        tooltip = ''.join(view.find('.//customized-tooltip').itertext())
        assert all(text in tooltip for text in ('Name', 'Event', 'Sport', 'medal in', 'none:Medal:nk', fields['Olympic Year'].get('name').strip('[]')))
        assert (sheet.get('show-title') == 'false') == bool(i)
    assert len(dashboard.findall('.//zone[@name]')) == 7
    title = xml.find('./worksheets/worksheet[@name="Row1"]/layout-options/title')
    assert fields['Athletes at Age or Later'].get('name').strip('[]') in ''.join(title.itertext())
    palette = source.find('.//encoding[@attr="color"]')
    assert {mapping.findtext('bucket').strip('"'): mapping.get('to') for mapping in palette.findall('map')} == COLORS
    assert len(xml.findall('./worksheets/worksheet[@name="Data"]//filter//groupfilter[@function="member"]')) == 6
    assert xml.find('./worksheets/worksheet[@name="Threshold Audit"]') is not None
    schema = validate_against_schema(load_workbook_root(WORKBOOK))
    assert schema.schema_available and not schema.errors, schema.errors
    return {'available': schema.schema_available, 'version': schema.schema_version,
            'strict_errors': schema.errors, 'compatibility_warnings': schema.compatibility_warnings}


if __name__ == '__main__':
    statistics, counts = source_metrics()
    print(json.dumps({'sha256': digest(WORKBOOK.read_bytes()), 'schema': verify_workbook(),
                      'sport_statistics': len(statistics), 'threshold_counts': counts,
                      'acceptance': {'locked-medal-math': 'passed', 'native-workbook-contract': 'passed',
                                     'desktop-open': 'pending', 'cloud-default': 'pending',
                                     'age-control-and-reset': 'pending', 'medallist-tooltip': 'pending'}},
                     ensure_ascii=False, indent=2))
