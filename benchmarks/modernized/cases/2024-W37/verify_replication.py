"""Independently check the locked extract and the generated Tableau package."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import base64

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
DEFAULT = 'Great Britain'
DAILY_DEFAULT = (2, 2, 6, 2, 5, 3, 7, 6, 4, 5, 4, 3, 2, 6, 6, 2)
MEDAL_ORDER = {'Bronze': 0, 'Silver': 1, 'Gold': 2}


def locked_inputs():
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text('utf8'))
    records = lock['extracted_data'] + lock['derived_data']
    for item in records:
        data = (HERE / item['file']).read_bytes()
        assert (len(data), sha256(data).hexdigest()) == (item['bytes'], item['sha256']), item['file']
    return HERE / lock['extracted_data'][0]['file'], {
        Path(item['file']).name: item['sha256'] for item in lock['derived_data']
    }


def hyper_rows(process, file):
    with Connection(process.endpoint, file) as db:
        return db.execute_list_query('SELECT * FROM "Extract"."Extract"')


def expected(source_rows):
    groups = defaultdict(list)
    for row in source_rows:
        identifier, day, event, _, medal, country, _, _ = row
        assert identifier and country and day in range(1, 17) and event and medal in MEDAL_ORDER, row
        groups[country, int(day)].append(tuple(row))
    assert len({key[0] for key in groups}) == 92 and len(source_rows) == 1044
    assert len({(row[5], row[0]) for row in source_rows}) == 1044
    assert tuple(len(groups[DEFAULT, day]) for day in range(1, 17)) == DAILY_DEFAULT
    assert {day: len(rows) for (country, day), rows in groups.items() if country == 'Albania'} == {15: 1, 16: 1}
    maximum = max(map(len, groups.values()))
    assert len(groups['USA', 8]) == maximum == 18
    output = []
    for rows in groups.values():
        ordered = sorted(rows, key=lambda row: (MEDAL_ORDER[row[4]], row[2].casefold(), row[0]))
        for rank, row in enumerate(ordered, 1):
            output.append((*row, len(rows), rank, len(rows) if rank == len(rows) else None, maximum + 1))
    return output


def check_structure(package, icons):
    root = load_workbook_root(package)
    validation = validate_against_schema(root)
    assert validation.schema_available and not validation.errors, validation.errors
    sheet, = root.xpath('/workbook/worksheets/worksheet[@name="Medal Unit Chart"]')
    db, = root.xpath('/workbook/dashboards/dashboard[@name="Paris Olympics 2024"]')
    size = db.find('size')
    assert tuple(size.get(a) for a in ('minwidth', 'maxwidth', 'minheight', 'maxheight')) == ('1000', '1000', '800', '800')
    assert root.xpath('/workbook/windows/window[@name="Paris Olympics 2024"][@maximized="true"]')
    assert db.xpath('.//zone[@type-v2="filter"][@mode="dropdown"][@show-all="false"][contains(@param, "Country")]')
    assert sheet.xpath('.//filter[contains(@column, "Country")]/groupfilter[@function="member"][@member=\'"Great Britain"\']')
    assert [p.get('class') for p in sheet.xpath('./table/panes/pane/mark')] == ['Circle', 'Shape']
    assert sheet.xpath('.//pane[mark/@class="Circle"]/encodings/text[contains(@column,"Label : Medal per Day")]')
    assert sheet.xpath('.//pane[mark/@class="Shape"]/encodings/shape[contains(@column,"Event")]')
    assert sheet.xpath('.//encoding[@scope="cols"][@synchronized="true"][@major-spacing="1"][@min="0.5"][@max="16.5"]')
    assert sheet.xpath('.//encoding[@scope="rows"][@reverse="true"][@max="20"]')
    for pane in sheet.xpath('./table/panes/pane'):
        text = ''.join(pane.find('customized-tooltip').itertext())
        assert all(field in text for field in ('Country', 'Day', 'Event', 'Medal', 'Event Detail', 'Athlete', 'Notes'))
        assert '\n' in text.split('attr:Athlete:nk]')[1].split('attr:Notes:nk]')[0]
    shapes = {Path(p.get('name')).name: sha256(base64.b64decode(p.text, validate=True)).hexdigest()
              for p in root.xpath('/workbook/external/shapes/shape')}
    assert shapes == icons
    # The palette lives in the shape names. Check the actual per-event
    # assignments, since comparing only filename sets misses swapped icons.
    source, = root.xpath('/workbook/datasources/datasource[style/style-rule/encoding[@attr="shape"]]')
    palette, = source.xpath('style/style-rule[@element="mark"]/encoding[@attr="shape"]')
    bound, = sheet.xpath('./table/panes/pane[mark/@class="Shape"]/encodings/shape/@column')
    assert palette.get('type') == 'shape' and palette.get('field') == '[none:Event:nk]'
    assert bound == f'[{source.get("name")}].{palette.get("field")}'
    assert palette.get('palette', 'Olympic Sports') == 'Olympic Sports'
    labels = {'Modern Pentathlon': 'pentathlon', 'Rugby Sevens': 'rugby', 'Water Polo': 'waterpolo'}
    maps = {}
    for node in palette.findall('map'):
        event = json.loads(node.findtext('bucket'))
        basename = labels.get(event, event.lower().replace(' ', '_')) + '.png'
        assert event not in maps and node.get('to') == 'Olympic Sports/' + basename, event
        maps[event] = basename
    shape_names = root.xpath('/workbook/external/shapes/shape/@name')
    assert len(shape_names) == len(icons) and set(shape_names) == {'Olympic Sports/' + f for f in icons}
    assert len(maps) == 34 and set(maps.values()) == set(icons)
    assert root.xpath('.//datasource/column-instance[@name="[none:Event:nk]"]')
    colors = {json.loads(e.findtext('bucket')): e.get('to') for e in root.xpath('.//datasource/style/style-rule/encoding[@attr="color"]/map')}
    assert colors == {'Bronze': '#ce8451', 'Silver': '#b3b7b8', 'Gold': '#edc948'}, colors
    return set(maps)


def verify(package):
    source, icons = locked_inputs()
    events = check_structure(package, icons)
    with ZipFile(package) as archive, TemporaryDirectory(dir=package.resolve().parent) as tmp:
        twb, = [name for name in archive.namelist() if name.endswith('.twb')]
        hyper, = [name for name in archive.namelist() if name.endswith('.hyper')]
        assert len(archive.namelist()) == 2 and twb and hyper
        packed = Path(tmp) / 'packed.hyper'
        packed.write_bytes(archive.read(hyper))
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            reference = expected(hyper_rows(process, source))
            actual = hyper_rows(process, packed)
    assert Counter(map(tuple, actual)) == Counter(reference)
    assert events == {row[2] for row in reference}
    return {'sha256': sha256(package.read_bytes()).hexdigest(), 'input-medals': len(reference),
            'default-counts': list(DAILY_DEFAULT), 'default-medals': sum(DAILY_DEFAULT), 'sports-icons': len(icons),
            'frame-guide': 19, 'frame-axis-limit': 20, 'checks': {'input-grain': 'passed', 'native-structure': 'passed'},
            'interactive': 'pending'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', nargs='?', type=Path, default=HERE/'outputs/replicated-workbook.twbx')
    print(json.dumps(verify(parser.parse_args().package), ensure_ascii=False, indent=2))
