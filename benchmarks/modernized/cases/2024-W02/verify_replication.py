"""Independently validate the three source populations and the native Tableau contract."""

import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
TABLE = '"Extract"."Extract"'
DASH = '2024_01_10_WW02_Time_Focused_Gantt'


def digest(content):
    return hashlib.sha256(content).hexdigest()


def load_sources(case_dir):
    lock = json.loads((case_dir / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    signatures = {'Campaign': 'campaigns', 'experiment_id': 'experiments', 'Email Type': 'emails'}
    source = {}
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        for record in lock['extracted_data']:
            path = case_dir / record['file']
            data = path.read_bytes()
            assert len(data) == record['bytes'] and digest(data) == record['sha256']
            with Connection(hp.endpoint, path) as connection:
                rows = connection.execute_list_query(f'SELECT * FROM {TABLE}')
                table = connection.catalog.get_table_names('Extract')[0]
                columns = [c.name.unescaped for c in connection.catalog.get_table_definition(table).columns]
            kind, = [name for key, name in signatures.items() if key in columns]
            assert kind not in source
            source[kind] = [dict(zip(columns, (value.to_date() if hasattr(value, 'to_date') else value
                                                for value in row))) for row in rows]
    return source


def population(source, focus, days, as_of):
    lo, hi = focus - timedelta(days=days), focus + timedelta(days=days)
    campaign, experiment, email = {}, {}, Counter()
    for item in sorted(source['campaigns'], key=lambda row: (row['Start Date'], row['Campaign'])):
        start, end = item['Start Date'], item['End Date']
        if end <= lo or start >= hi:
            continue
        campaign[item['Campaign']] = (item['Category'], start, end, (end - start).days)
    for item in sorted(source['experiments'], key=lambda row: (row['start_time'] or date.max, row['experiment_id'])):
        start, end = item['start_time'], item['end_time']
        effective = end or as_of
        if start is not None and effective > lo and start < hi:
            experiment[item['experiment_id']] = (item['status'], start, end, (effective - start).days)
    for item in source['emails']:
        sent_on = item['Date']
        if lo < sent_on < hi:
            email[sent_on, item['Email Type']] += item['Sent']
    return campaign, experiment, email


def verify_business(source):
    # acceptance: locked-data-and-window
    assert {kind: len(rows) for kind, rows in source.items()} == {'campaigns': 35, 'experiments': 661, 'emails': 121}
    assert len({r['Campaign'] for r in source['campaigns']}) == 35
    assert len({r['experiment_id'] for r in source['experiments']}) == 661
    assert sum(r['start_time'] is None for r in source['experiments']) == 218
    as_of = date.today()  # Mirror TODAY() for active experiments.
    focus = date(2023, 12, 1)
    campaigns, experiments, emails = population(source, focus, 120, as_of)
    assert list(campaigns) == [15, 17, 20, 19, 21, 24, 26, 23, 22, 25, 27]
    assert sum(data[-1] for data in campaigns.values()) == 153
    assert campaigns[15] == ('C', date(2023, 7, 30), date(2023, 8, 14), 15)
    statuses = Counter(row[0] for row in experiments.values())
    assert statuses == {'decision_made': 174, 'active': 26, 'abandoned': 4, 'archived': 1}
    assert list(experiments)[:6] == [287, 88, 653, 474, 191, 203]
    assert experiments[287] == ('decision_made', date(2022, 2, 3), date(2023, 8, 5), 548)
    assert sum(row[2] is None for row in experiments.values()) == 26
    next_day = population(source, focus, 120, as_of + timedelta(days=1))[1]
    assert {key: next_day[key][-1] - row[-1] for key, row in experiments.items() if row[2] is None} == {
        key: 1 for key, row in experiments.items() if row[2] is None}
    assert len(emails) == 49 and sum(emails.values()) == 36454356
    assert emails[focus, 'Campaign'] == 141850
    assert (date(2023, 8, 3), 'Campaign') not in emails
    narrow = population(source, focus, 10, as_of)
    assert tuple(map(len, narrow)) == (2, 67, 7)
    assert list(narrow[0]) == [26, 25] and narrow[1].get(299) is None
    assert sum(narrow[2].values()) == 5340057
    boundary = population(source, date(2023, 8, 3), 1, as_of)
    assert tuple(map(len, boundary)) == (1, 69, 1)
    assert boundary[2] == {(date(2023, 8, 3), 'Campaign'): 1310470}
    # Use real rows to exercise both strict interval boundaries.
    assert 15 not in population(source, date(2023, 8, 15), 1, as_of)[0]
    assert 15 not in population(source, date(2023, 7, 29), 1, as_of)[0]
    return {'default': {'campaigns': len(campaigns), 'campaign_days': 153,
                        'experiments': len(experiments), 'experiment_status': dict(statuses),
                        'open_ended_experiments': 26, 'email_marks': len(emails), 'emails_sent': sum(emails.values())},
            'days_10': {'campaigns': len(narrow[0]), 'experiments': len(narrow[1]),
                        'email_marks': len(narrow[2]), 'emails_sent': sum(narrow[2].values())},
            'august_3_days_1': {'campaigns': 1, 'experiments': 69, 'email_marks': 1, 'emails_sent': 1310470},
            'experiment_as_of': as_of.isoformat()}


def verify_structure(lock):
    # acceptance: native-chart-contract
    with ZipFile(OUTPUT) as z:
        assert z.testzip() is None
        generated = {Path(name).name: digest(z.read(name)) for name in z.namelist() if name.endswith('.hyper')}
        assert generated == {Path(x['file']).name: x['sha256'] for x in lock['extracted_data']}
        assert all(name.endswith(('.twb', '.hyper')) for name in z.namelist())
    root = load_workbook_root(OUTPUT)
    parameters = root.find('datasources/datasource[@name="Parameters"]')
    assert [(c.get('caption'), c.get('datatype'), c.get('value')) for c in parameters.findall('column')] == [
        ('Highlight Date', 'date', '#2023-12-01#'), ('Days', 'integer', '120')]
    dash = root.find(f'dashboards/dashboard[@name="{DASH}"]')
    assert dash.find('size').get('maxwidth') == '1200' and dash.find('size').get('maxheight') == '1170'
    assert [zone.get('name') for zone in dash.findall('zones//zone') if zone.get('name')] == ['Campaigns', 'Experiments', 'Emails']
    assert {(z.get('mode'), z.get('param')) for z in dash.findall('zones//zone[@type-v2="paramctrl"]')} == {
        ('datetime', '[Parameters].[Highlight Date]'), ('type_in', '[Parameters].[Days]')}
    assert root.find(f'windows/window[@name="{DASH}"]').get('maximized') == 'true'
    expected = {'Campaigns': ('GanttBar', 'Start Date', 'Campaign ID', 'Category'),
                'Experiments': ('GanttBar', 'start_time', 'Experiment ID', 'Experiment Status'),
                'Emails': ('Bar', 'Date', None, 'Email Type')}
    assert {s.get('name') for s in root.findall('worksheets/worksheet')} == set(expected)
    for sheet, (mark, start, identifier, color) in expected.items():
        worksheet = root.find(f'worksheets/worksheet[@name="{sheet}"]')
        title = worksheet.find('layout-options/title/formatted-text')
        assert title[0].text.endswith('\N{NO-BREAK SPACE}' * 5)
        table = worksheet.find('table')
        pane, = table.findall('panes/pane')
        chart_filter, = table.findall('view/filter')
        assert chart_filter.get('column').endswith('[none:In Window:nk]')
        assert [f.get('member') for f in chart_filter.findall('.//groupfilter[@function="member"]')] == ['true']
        ds_name, = [dep.get('datasource') for dep in table.findall('view/datasource-dependencies')
                    if dep.get('datasource') != 'Parameters']
        ds = root.find(f'datasources/datasource[@name="{ds_name}"]')
        formula = {c.get('name'): c.find('calculation').get('formula') for c in ds.findall('column') if c.find('calculation') is not None}
        assert formula['[Focus Date]'] == 'DATE([Parameters].[Highlight Date])'
        for endpoint, direction in [('Start', '-'), ('End', '')]:
            assert formula[f'[Window {endpoint}]'] == f"DATE(DATEADD('day', {direction}[Parameters].[Days], [Parameters].[Highlight Date]))"
        axis = table.findtext('cols')
        assert axis == f'[{ds_name}].[none:{start}:qk]'
        assert pane.find('mark').get('class') == mark
        assert pane.find('encodings/color').get('column').endswith(f'[none:{color}:nk]')
        line, = pane.findall('reference-line')
        assert line.get('axis-column') == axis and line.get('scope') == 'per-table' and line.get('formula') == 'min'
        assert line.get('value-column').endswith('[none:Focus Date:qk]')
        assert pane.find('encodings/lod').get('column') == line.get('value-column')
        assert table.find('style/style-rule[@element="refline"]/format[@attr="line-pattern-only"]').get('value') == 'dotted'
        tooltip_runs = {run.text for run in pane.findall('customized-tooltip/formatted-text/run')}
        assert tooltip_runs
        if sheet == 'Experiments':
            effective_end = f'[{ds_name}].[attr:Effective End:ok]'
            assert f'<{effective_end}>' in tooltip_runs
            assert effective_end in {item.get('column') for item in pane.findall('encodings/tooltip')}
        if identifier:
            assert table.findtext('rows') == f'([{ds_name}].[none:Chronological Order:ok] / [{ds_name}].[none:{identifier}:ok])'
            assert formula['[Chronological Order]'] == f'[{start}]'
            assert formula['[Effective End]'] == ('IFNULL([end_time], TODAY())' if sheet == 'Experiments' else '[End Date]')
            assert formula['[In Window]'] == f'NOT ISNULL([{start}]) AND [Effective End] > [Window Start] AND [{start}] < [Window End]'
            assert formula['[Duration]'] == f"DATEDIFF('day', [{start}], [Effective End])"
            assert pane.find('encodings/size').get('column').endswith('[sum:Duration:qk]')
        else:
            sent = f'[{ds_name}].[sum:Sent:qk]'
            assert table.findtext('rows') == sent
            assert {f'<[{ds_name}].[min:Date:qk]>', f'<{sent}>'} <= tooltip_runs
            for style, expected_format in [('label', 'n#,##0,K;-#,##0,K;0K'), ('cell', 'n#,##0;-#,##0')]:
                formats = table.findall(f'style/style-rule[@element="{style}"]/format')
                assert any(f.get('field') == sent and f.get('attr') == 'text-format'
                           and f.get('value') == expected_format for f in formats)
            axis_formats = table.findall('style/style-rule[@element="axis"]/format')
            assert {(f.get('scope'), f.get('attr'), f.get('value')) for f in axis_formats} >= {
                (scope, attr, value) for scope in ('rows', 'cols') for attr, value in (
                    ('tick-color', '#00000000'), ('stroke-size', '0'), ('line-visibility', 'off'),
                )
            }
            assert formula['[In Window]'] == '[Date] > [Window Start] AND [Date] < [Window End]'
            assert pane.find('mark-sizing').get('mark-alignment') == 'mark-alignment-left'
    validation = validate_against_schema(root)
    assert validation.schema_available and not validation.errors, validation
    return {'raw_valid': validation.valid, 'errors': validation.errors,
            'compatibility_warnings': validation.compatibility_warnings, 'version': validation.schema_version}


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Emails']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Date"
    # The primary data source can share the field caption with a blended source.
    refs = []
    for source in data:
        for col in source.findall("column"):
            if (col.get("caption") or col.get("name").strip("[]")) != field:
                continue
            key = col.get("name")[1:-1]
            prefix = f"[{source.get('name')}]."
            exact = f"{prefix}[none:{key}:qk]"
            if table.findtext("cols") == exact:
                assert col.get("datatype") in ("date", "datetime")
                refs.append((source.get("name"), key, exact))
    assert len(refs) == 1, refs
    source, key, exact = refs[0]
    instances = table.findall(f"view/datasource-dependencies[@datasource='{source}']/column-instance")
    bindings = {
        f"[{source}].{i.get('name')}": i.get("derivation")
        for i in instances if i.get("column") == f"[{key}]" and i.get("type") == "quantitative"
    }
    assert bindings[exact] == "None"
    ref = f"[{source}].[min:{key}:qk]"
    assert bindings[ref] == "Min"
    for pane in panes:
        assert ref in [e.get("column") for e in pane.findall("encodings/tooltip")]
        runs = pane.findall("customized-tooltip/formatted-text/run")
        dates = [r.text for r in runs if r.text and r.text.startswith("<[") and f":{key}:" in r.text]
        assert dates == [f"<{ref}>"], dates


def verify():
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    metrics = verify_business(load_sources(HERE))
    schema = verify_structure(lock)
    return {'sha256': digest(OUTPUT.read_bytes()), 'sdk_version': cwtwb.__version__, 'sdk_path': cwtwb.__file__,
            'business': metrics, 'xsd': schema}


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
