import argparse
import csv
from collections import Counter
import json
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from math import fsum, sqrt

DASH = 'Weekly check-in'
SHEETS = {'Weekly answers':['Square'],'Usual KPIs':['Shape'],'Prior-year KPIs':['Shape'],'Weekly audit':['Text'],
          'Sales · preceding weeks':['Bar'],'Profit · preceding weeks':['Bar'],
          'Sales · this and last year':['Line','Line'],'Profit · this and last year':['Line','Line']}


def business(source, actual, capture=None):
    raw = defaultdict(list)
    for day, field, amount in source.execute_list_query('SELECT * FROM "Extract"."Extract"'):
        raw[field].append((date(day.year,day.month,day.day),amount))
    dates = {date(2026,6,21) + timedelta(weeks=step) for step in range(8)}
    seen, findings, weekly, default_bars = set(), {}, {}, {}
    for field, records in raw.items():
        for delta in range(-65,8):
            sunday = min(dates)+timedelta(weeks=delta)
            weekly[field,sunday] = fsum(value for day,value in records if 0 <= (day-sunday).days <= 6)
    for start, metric, period, slot, current, average, deviation, gap, bound, state, answer, present, prior, chart_week in actual:
        date_key = date.fromisoformat(start)
        key = date_key,metric,period,slot
        assert key not in seen and date_key in dates and metric in {'Sales','Profit'} and slot in range(14)
        seen.add(key)
        assert period in {'Usual','Last year'}
        assert chart_week == (date_key + timedelta(weeks=slot-13)).isoformat()
        end = date_key - timedelta(weeks=1 if period == 'Usual' else 52)
        baseline = [weekly[metric,end-timedelta(weeks=back)] for back in range(13)]
        target = weekly[metric,date_key]
        mu = fsum(baseline)/13
        sd = sqrt(fsum((value-mu)**2 for value in baseline)/12)
        expected = ('Above range','Yes ▲',target-mu-sd) if target>mu+sd else ('Below range','No ▼',target-mu+sd) if target<mu-sd else (
            'At or above average','Yes',0) if target>=mu else ('Below average','No',0)
        assert (state,answer) == expected[:2]
        numbers = (target,mu,sd,target-mu,expected[2],weekly[metric,date_key+timedelta(weeks=slot-13)],weekly[metric,date_key+timedelta(weeks=slot-65)])
        assert all(isclose(left,right,rel_tol=1e-10,abs_tol=1e-9) for left,right in zip((current,average,deviation,gap,bound,present,prior),numbers,strict=True))
        if slot == 13:
            findings[f'{start}/{metric}/{period}'] = dict(answer=answer,current=current,mean=average,sample_sd=deviation,gap=gap,beyond=bound)
        if date_key == max(dates) and metric == 'Profit' and period == 'Usual':
            default_bars[chart_week] = (present, slot == 13, state if slot == 13 else '')
    assert len(seen) == 448 and len(findings) == 32
    line_marks = {(day,metric,slot) for day,metric,period,slot in seen if period == 'Last year' and slot >= 1}
    assert len(line_marks) == 8*2*13 and len(default_bars) == 14
    result = dict(week_choices=sorted(day.isoformat() for day in dates),comparison_keys=len(findings),chart_keys=len(seen),
                  line_pair_keys=len(line_marks),comparisons=dict(sorted(findings.items())))
    if capture:
        result['author_default'] = compare_author(capture, default_bars)
    return result


def compare_author(capture, expected):
    from PIL import Image

    receipt = json.loads((capture / 'receipt.json').read_text(encoding='utf-8-sig'))
    assert receipt['sha256'] == '4f10fe4782af0e3d2576d059b485c89395cb19f5c0bbe4c074139aa342f963d8'
    table = receipt['tables']['dashboard-summary']
    path = capture / 'dashboard-summary.csv'
    assert digest(path) == table['sha256'] and path.stat().st_size == table['bytes']
    image = capture / 'default.png'
    assert digest(image) == receipt['image']['sha256'] and image.stat().st_size == receipt['image']['bytes']
    with Image.open(image, formats=['PNG']) as png:
        png.verify()
        assert png.size == tuple(receipt['image']['size']) == (840, 2000)
    columns = ['Is Selected Week','Order Date 周','Bar - Ref Line','Metric Value','Colour - Last 13 Weeks']
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        assert next(reader) == table['columns'] == columns
        rows = list(reader)
    seen = set()
    for selected, date_text, reference, value, color in rows:
        day = datetime.strptime(date_text, '%B %d, %Y').date().isoformat()
        assert day not in seen and day in expected
        seen.add(day)
        amount, current, state = expected[day]
        actual = Decimal(value.replace(',', ''))
        assert abs(actual - Decimal(str(amount))) <= Decimal('0.000050001')
        assert selected == str(current) and color == state
        assert (not reference if current else Decimal(reference.replace(',', '')) == actual)
    assert seen == expected.keys() and len(rows) == table['rows'] == 14
    return dict(csv_sha256=table['sha256'], image_sha256=receipt['image']['sha256'], image_dimensions=[840,2000],
                profit_bar_rows=len(rows), reference_history_rows=13, current_bar_reference_blank=True)


def structure(xml):
    parameter = xml.find('./datasources/datasource[@name="Parameters"]/column[@caption="Selected week"]')
    assert '2026-08-09' in parameter.get('value')
    assert len(parameter.findall('./members/member')) == 8
    assert '[Week start] = [Parameters].[Parameter 1]' in formulas(xml)
    lower = xml.find('./datasources/datasource/column[@caption="Range lower"]').get('name')
    assert f'IF [Slot]<13 THEN {lower} END' in formulas(xml)
    assert xml.find('.//zone[@type-v2="paramctrl"]') is not None
    window = xml.find('./datasources/datasource/column[@caption="In line window"]')
    assert (window.get('datatype'), window.find('calculation').get('formula')) == ('boolean','[Slot] >= 1')
    assert xml.find('./datasources/datasource/column[@caption="Week order"]') is None
    fields = {col.get('caption'): col for col in xml.findall('./datasources/datasource/column')}
    assert fields['Metric order'].find('calculation').get('formula') == 'IF [Metric] = "Sales" THEN 1 ELSE 0 END'
    note = fields['Range note'].find('calculation').get('formula')
    assert 'Below range by $' in note and 'Above range by $' in note and 'ABS([Beyond range])' in note
    for name, raw in [('Average amount', 'Average'), ('Change amount', 'Gap'), ('Week amount', 'This week')]:
        assert fields[name].find('calculation').get('formula') == f'[{raw}]'
        assert '#,##0' in fields[name].get('default-format')
    for sheet in ('Weekly answers', 'Usual KPIs', 'Prior-year KPIs'):
        table = xml.find(f'./worksheets/worksheet[@name="{sheet}"]/table')
        sort, = table.findall('view/computed-sort')
        assert sort.get('column').endswith('[none:Metric:nk]') and sort.get('direction') == 'DESC'
        assert fields['Metric order'].get('name').strip('[]') in sort.get('using')
        pane = table.find('panes/pane')
        labels = pane.findall('customized-label/formatted-text/run')
        refs = [run.text[1:-1] for run in labels if run.text.startswith('<')]
        assert set(refs) == {item.get('column') for item in pane.findall('encodings/text')}
        if sheet == 'Weekly answers':
            assert len(refs) == 2 and fields['Week amount'].get('name').strip('[]') in refs[1]
        else:
            order = ['Average amount', 'Change amount'] if sheet == 'Usual KPIs' else ['Change amount', 'Average amount']
            for ref, name in zip(refs, [*order, 'Range note'], strict=True):
                assert fields[name].get('name').strip('[]') in ref
            assert pane.find('style/style-rule/format[@attr="mark-transparency"]').get('value') == '0'
    dashboard_text = {run.text for run in xml.findall('./dashboards/dashboard//zone/formatted-text/run')}
    assert {'This year (blue)     Last year (red)', 'Gray line = last year’s average     Band = ±1 SD',
            'Line = usual average     Band = ±1 SD'} <= dashboard_text
    for metric in ('Profit', 'Sales'):
        for view in (metric + ' · this and last year', metric + ' · preceding weeks'):
            sheet = xml.find(f'./worksheets/worksheet[@name="{view}"]/table')
            week_axis = sheet.findtext('cols')
            assert 'none:Chart week:nk' in week_axis
            assert sheet.find(f'./style/style-rule[@element="label"]/format[@field="{week_axis}"][@attr="display"][@value="false"]') is not None
            assert sheet.find('./style/style-rule[@element="axis"]/format[@attr="display"][@value="false"]') is not None
            if view.endswith('last year'):
                assert sheet.find('./style/style-rule[@element="axis"]/encoding[@fold="true"][@synchronized="true"]') is not None
            filters = [item for item in sheet.findall('./view/filter') if window.get('name').strip('[]') in item.get('column')]
            if view.endswith('last year'):
                series = [pane.find('./encodings/color') for pane in sheet.findall('.//pane') if pane.find('./mark[@class="Line"]') is not None]
                assert len(series)==2 and None not in series and len({item.get('column') for item in series})==2
                for color, hue in zip(series,('#2063b0','#a83634'),strict=True):
                    field = color.get('column').split('].',1)[1]
                    palette = xml.find(f'./datasources/datasource/style/style-rule/encoding[@field="{field}"]')
                    assert palette is not None and palette.find(f'./map[@to="{hue}"]') is not None
                item, = filters
                group, = item.findall('groupfilter')
                assert (group.get('function'),group.get('member')) == ('member','true')
                assert group.get('level') == item.get('column').split('].', 1)[1]
            else:
                assert not filters
                mean, = sheet.findall('.//reference-line[@formula="average"]')
                assert mean.get('scope') == 'per-cell' and mean.get('label-type') == 'none'
            average, = sheet.findall('.//reference-line[@formula="average"]')
            assert average.get('label-type') == 'none'
            ref = sheet.findall('.//reference-line')
            assert len(ref) == len({line.get('id') for line in ref}) == 3
            bound_refs = {line.get('id'):line.get('paired-id') for line in ref if line.get('paired-id')}
            assert len(bound_refs) == 2 and all(bound_refs[partner] == name for name,partner in bound_refs.items())


def compare_parent(package, diagnostics):
    parent_hash = digest(package)
    assert parent_hash == '40f20eccb40e06bd76fba59e2b6ba73a3d94407b96167e2cdf30291d850bb2a1'
    diagnostic = json.loads(diagnostics.read_text(encoding='utf-8-sig'))
    assert (diagnostic['sha256'],diagnostic['pid'],diagnostic['desktop_result'],diagnostic['cloud_replica_error_code']) == (parent_hash,20288,'FAIL','400011')
    with ZipFile(package) as archive:
        root = ElementTree.fromstring(archive.read('replicated-workbook.twb'))
    field = root.find('./datasources/datasource/column[@caption="Week order"]')
    assert field.get('datatype') == 'integer' and field.get('type') == 'ordinal'
    ordinal_filter = {}
    for metric in ('Profit','Sales'):
        name = metric + ' · this and last year'
        sheet = root.find(f'./worksheets/worksheet[@name="{name}"]/table')
        col, = [item for item in sheet.findall('./view/filter') if field.get('name').strip('[]') in item.get('column')]
        group, = list(col)
        assert group.get('function') == 'union' and ':ok]' in col.get('column')
        assert [entry.get('member') for entry in group] == [json.dumps(str(index)) for index in range(1,14)]
        ordinal_filter[name] = dict(column=col.get('column'), quoted_members=len(group))
    return dict(parent_sha256=parent_hash, diagnostics_sha256=digest(diagnostics), pid=20288, cloud_error='400011', ordinal_filters=ordinal_filter)


def digest(path):
    with path.open('rb') as handle:
        from hashlib import file_digest
        return file_digest(handle, 'sha256').hexdigest()


def formulas(xml):
    return {column.get('formula') for column in xml.findall('./datasources/datasource/column/calculation')}


def phone_layout(xml):
    dashboard, = xml.findall('./dashboards/dashboard')
    default = dashboard.find('size')
    assert (default.get('maxwidth'), default.get('maxheight'), default.get('sizing-mode')) == ('420', '1000', 'fixed')
    phone, = dashboard.findall('./devicelayouts/devicelayout')
    assert phone.attrib == {'name': 'Phone', 'auto-generated': 'true'}
    size, = phone.findall('size')
    assert size.get('sizing-mode') == 'vscroll' and size.get('minheight') == size.get('maxheight')
    flow, = phone.findall('./zones/zone/zone')
    assert flow.get('type-v2') == 'layout-flow' and flow.get('param') == 'vert'
    default_zones = sorted((zone for zone in dashboard.findall('./zones//zone') if zone.find('zone') is None),
                           key=lambda zone: (int(zone.get('y')), int(zone.get('x'))))
    leaves = flow.findall('zone')
    assert len(default_zones) == len(leaves) == 17
    geometry = {'x', 'y', 'w', 'h', 'fixed-size', 'is-fixed'}
    titles = {'Sales · preceding weeks', 'Profit · preceding weeks',
              'Sales · this and last year', 'Profit · this and last year'}
    replacements = {
        'Weekly Check-in Dashboard': 'Weekly Check-in',
        'Was it better than the same time last year?': 'Better than last year?',
        'Gray line = last year’s average     Band = ±1 SD': 'Line = prior average     Band = ±1 SD',
    }
    seen_titles, seen_text = set(), set()
    offset, total = 8, int(size.get('maxheight'))
    for original, clone in zip(default_zones, leaves, strict=True):
        expected = ElementTree.fromstring(ElementTree.tostring(original))
        if expected.get('name') in titles:
            assert expected.attrib.pop('show-title') == 'false'
            seen_titles.add(expected.get('name'))
        run = expected.find('formatted-text/run')
        if expected.get('type-v2') == 'text' and run is not None and run.text in replacements:
            seen_text.add(run.text)
            run.text = replacements[run.text]
        assert {k: v for k, v in expected.attrib.items() if k not in geometry} == {
            k: v for k, v in clone.attrib.items() if k not in geometry}
        assert [ElementTree.tostring(c) for c in expected] == [ElementTree.tostring(c) for c in clone]
        height = int(clone.get('fixed-size'))
        assert clone.get('is-fixed') == 'true' and height > 0
        assert (int(clone.get('x')), int(clone.get('w')), int(clone.get('y')), int(clone.get('h'))) == (
            0, 100000, round(offset / total * 100000), round(height / total * 100000))
        offset += height
    assert offset + 8 == total
    assert seen_titles == titles and seen_text == replacements.keys()
    control, = [zone for zone in leaves if zone.get('type-v2') == 'paramctrl']
    parameter, = [column for column in xml.findall('./datasources/datasource/column') if column.get('caption') == 'Selected week']
    assert control.get('param') == '[Parameters].' + parameter.get('name')
    sheets = [zone.get('name') for zone in leaves if zone.get('name')]
    assert sheets == ['Weekly answers', 'Usual KPIs', 'Sales · preceding weeks', 'Profit · preceding weeks',
                      'Prior-year KPIs', 'Sales · this and last year', 'Profit · this and last year']
    return {'default_dashboard_size': [420, 1000], 'phone_height': total, 'phone_objects': len(leaves), 'worksheet_order': sheets,
            'titled_worksheets': sorted(seen_titles), 'text_replacements': replacements}


def verify(capture=None, parent=None):
    lock = HERE / 'inputs/source-lock.json'
    item, = json.loads(lock.read_text(encoding='utf-8'))['extracted_data']
    source = HERE / item['file']
    assert source.stat().st_size == item['bytes'] and digest(source) == item['sha256']
    from cwtwb.validator import load_workbook_root, validate_against_schema

    schema = validate_against_schema(load_workbook_root(OUTPUT))
    assert schema.schema_available and not schema.errors, schema.errors
    with TemporaryDirectory() as folder:
        extract = Path(folder) / 'case-marks.hyper'
        with ZipFile(OUTPUT) as package:
            assert package.namelist() == ['replicated-workbook.twb', extract.name] and package.testzip() is None
            xml = ElementTree.fromstring(package.read('replicated-workbook.twb'))
            assert {item.get('name') for item in xml.findall('./dashboards/dashboard')} == {DASH}
            sheets = {sheet.get('name'): [pane.get('class') for pane in sheet.findall('./table/panes/pane/mark')]
                      for sheet in xml.findall('./worksheets/worksheet')}
            assert sheets == SHEETS, sheets
            structure(xml)
            layout = phone_layout(xml)
            extract.write_bytes(package.read(extract.name))
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            with Connection(process.endpoint, str(extract)) as result:
                actual = result.execute_list_query('SELECT * FROM "Extract"."Extract"')
            with Connection(process.endpoint, str(source)) as original:
                report = business(original, actual, capture)
    if parent:
        report['parent_failure'] = compare_parent(*parent)
    return dict(result='pass', acceptance=['locked-business-keys', 'tableau-structure', 'phone-layout'], sha256=digest(OUTPUT),
                tableau_xsd='passed', phone_layout=layout, locked_input_sha256=item['sha256'], source_lock_sha256=digest(lock),
                keyed_results=report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--author-capture', type=Path)
    parser.add_argument('--parent', type=Path, nargs=2, metavar=('PACKAGE','DIAGNOSTICS'))
    args = parser.parse_args()
    print(json.dumps(verify(args.author_capture, args.parent), ensure_ascii=False, sort_keys=True))
