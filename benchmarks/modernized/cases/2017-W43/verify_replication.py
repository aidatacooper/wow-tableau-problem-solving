"""Verify the dashboard wiring and all product/window values using independent oracles."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import HyperProcess, Connection, Telemetry

ROOT = Path(__file__).resolve().parent
BOOK = ROOT / 'outputs/replicated-workbook.twbx'
WINDOWS = range(8, 53)
FOCUS = 'Binders and Binder Accessories'
# SHA-256 of sorted rows [Line, Weeks, Items, N8, ..., N52] in the prior accepted extract.
PRIOR_ROWS = '2f440dd4dddaae6403589a90f31f77f955108859a0fc209a6f00374c9bb84541'


def oracle(db):
    """Count non-null names by Monday. No date truncation or SQL windows here."""
    items = defaultdict(Counter)
    for d, line, name in db.execute_list_query(
            'SELECT "Order Date", "Product Sub-Category", "Product Name" FROM "Extract"."Extract"'):
        day = date(d.year, d.month, d.day)
        items[line][day.toordinal() - day.weekday()] += int(name is not None)
    result = {}
    gaps = 0
    for line, counts in items.items():
        mondays = sorted(counts)
        gaps += sum(b - a > 7 for a, b in zip(mondays, mondays[1:]))
        visible = []
        for monday in mondays:
            visible.append(counts[monday])
            key = line, (monday - mondays[0]) // 7
            result[key] = [counts[monday], *[sum(visible[-size:]) for size in WINDOWS]]
    assert len(items) == 17 and len(result) == 2849 and gaps == 441
    assert sum(v[0] for v in result.values()) == 8399
    return result


def compare(db, expected):
    tables = db.catalog.get_table_names('Extract')
    assert len(tables) == 1 and str(tables[0]) == '"Extract"."Extract"'
    fields = db.catalog.get_table_definition(tables[0]).columns
    assert [col.name.unescaped for col in fields] == ['Line', 'Weeks', 'Items']
    # Evaluate all 45 frames against the three packaged columns. This SQL is for
    # verification only. No rolling counts are stored in the new workbook.
    expressions = ', '.join(
        f'SUM("Items") OVER (PARTITION BY "Line" ORDER BY "Weeks" '
        f'ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW)::bigint' for n in WINDOWS)
    rows = db.execute_list_query(
        f'SELECT "Line", "Weeks", "Items", {expressions} FROM "Extract"."Extract"')
    assert len(rows) == len(expected)
    actual = {(line, week): counts for line, week, *counts in rows}
    assert expected.keys() == actual.keys()
    for key, values in actual.items():
        assert values == expected[key], (key, values, expected[key])
    canonical = json.dumps(sorted(rows), ensure_ascii=False, separators=(',', ':'))
    assert hashlib.sha256(canonical.encode()).hexdigest() == PRIOR_ROWS
    checks = []
    for line, week, span, sold, total in (
            (FOCUS, 208, 13, 4, 65), (FOCUS, 31, 13, 4, 70), ('Paper', 61, 13, 13, 110),
            ('Appliances', 208, 8, 2, 15), (FOCUS, 208, 52, 4, 252)):
        row = actual[line, week]
        assert (row[0], row[1 + span - WINDOWS.start]) == (sold, total)
        checks.append(dict(line=line, week=week, span=span, sold=sold, total=total))
    return checks


def wiring(root, lines):
    dashboard, = root.findall('dashboards/dashboard')
    assert dashboard.get('name') == 'Rolling count of items'
    size = dashboard.find('size')
    assert [size.get(k) for k in ('minwidth', 'maxwidth', 'minheight', 'maxheight')] == [
        '1020', '1020', '720', '720']
    params = {c.get('caption'): c for c in root.findall('datasources/datasource[@name="Parameters"]/column')}
    assert set(params) == {'Product', 'Window'}
    for name, domain, default in (
            ('Product', lines, FOCUS), ('Window', {f'{n}-Week Rolling Count of Items Sold' for n in WINDOWS},
                                        '13-Week Rolling Count of Items Sold')):
        node = params[name]
        values = [json.loads(v.get('value')) for v in node.findall('members/member')]
        assert len(values) == len(domain) and set(values) == domain
        assert json.loads(node.get('value')) == default
    window, product = ('[Parameters].' + params[key].get('name') for key in ('Window', 'Product'))
    assert {z.get('param') for z in dashboard.findall('.//zone[@type-v2="paramctrl"]')} == {window, product}
    fields = {c.get('caption'): c for c in root.findall('datasources/datasource/column')
              if c.get('caption') and c.find('calculation') is not None}
    formulas = {k: c.find('calculation').get('formula') for k, c in fields.items()}
    count = fields['Count in window'].get('name')
    assert formulas['Weeks since first sale'] == '[Weeks]'
    assert formulas['Heading'] == f"{window}+' for '+{product}"
    assert formulas['Span'] == f"SPLIT({window},'-',1)"
    assert formulas['Count in window'] == f"WINDOW_SUM(SUM([Items]), 1 - INT(SPLIT({window}, '-', 1)), 0)"
    assert formulas['Highlighted'] == f'IF ATTR([Line]) = {product} THEN {count} END'
    sheets = {ws.get('name'): ws for ws in root.findall('worksheets/worksheet')}
    assert set(sheets) == {'Headline', 'Order lines'}
    title = sheets['Headline'].find('table/panes/pane/encodings/text').get('column')
    assert fields['Heading'].get('name')[1:-1] in title
    ws = sheets['Order lines']
    assert fields['Weeks since first sale'].get('name')[1:-1] in ws.findtext('table/cols')
    panes = ws.findall('table/panes/pane')
    assert len(panes) == 2 and not ws.findall('table/view/filter')
    for pane, name, color, width in zip(panes, ['Count in window', 'Highlighted'],
                                       ['#D3D3D3', '#4E79A7'], ['0.22', '1.1']):
        field = fields[name]
        assert field.find('calculation/table-calc').get('ordering-type') == 'Rows'
        instance, = [ci for ci in ws.findall('table/view/datasource-dependencies/column-instance')
                     if ci.get('column') == field.get('name')]
        assert instance.get('derivation') == 'User'
        entries = instance.findall('table-calc')
        assert len(entries) == (2 if name == 'Highlighted' else 1)
        assert all(c.get('ordering-type') == 'Rows' for c in entries)
        if name == 'Highlighted':
            assert any(c.get('field', '').endswith('.' + count) for c in entries)
        axis = pane.get('y-axis-name')
        assert axis.endswith(instance.get('name')) and axis in ws.findtext('table/rows')
        assert pane.find('mark').get('class') == 'Line'
        assert pane.find('encodings/lod').get('column').endswith('[none:Line:nk]')
        style = {x.get('attr'): x.get('value') for x in pane.findall('style/style-rule/format')}
        assert style['mark-color'] == color and style['size'] == width
        tooltip = ''.join(r.text or '' for r in pane.findall('customized-tooltip/formatted-text/run'))
        assert all(k in tooltip for k in [axis, '[none:Line:nk]', '[sum:Items:qk]',
                                          fields['Span'].get('name')[1:-1], 'week rolling count of '])
    sync = ws.find('table/style/style-rule/encoding[@synchronized="true"]')
    assert sync.get('field') == panes[1].get('y-axis-name')
    graph = root.find('datagraph/graph')
    axis, = graph.findall('nodes/axis-title-node')
    param, = graph.findall('nodes/single-value-field-node')
    assert axis.get('fieldname') == panes[0].get('y-axis-name')
    assert axis.get('sheet-identifier') == ws.find('simple-id').get('uuid')
    assert axis.get('orientation') == 'vertical' and param.get('fieldname') == window
    assert any({param.get('value-output-guid'), axis.get('title-input-guid')} <= set(node.attrib.values())
               for node in graph.iter())


def verify():
    if not __debug__:
        raise RuntimeError('Assertions are required')
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    assert hashlib.sha256(path.read_bytes()).hexdigest() == lock['sha256']
    root = load_workbook_root(BOOK)
    validation = validate_against_schema(root)
    assert validation.schema_available and not validation.errors, validation.errors
    with TemporaryDirectory(dir=BOOK.parent) as tmp, ZipFile(BOOK) as archive, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        assert archive.testzip() is None
        data, = [n for n in archive.namelist() if n.endswith('.hyper')]
        model = Path(tmp) / 'model.hyper'
        model.write_bytes(archive.read(data))
        with Connection(hp.endpoint, path) as source, Connection(hp.endpoint, model) as replica:
            expected = oracle(source)
            checks = compare(replica, expected)
    lines = {line for line, _ in expected}
    wiring(root, lines)
    result = dict(sha256=hashlib.sha256(BOOK.read_bytes()).hexdigest(), xsd_hard_errors=0,
                  business=dict(lines=len(lines), frames=len(WINDOWS), marks=len(expected),
                                checked=len(expected) * len(WINDOWS), prior_rows_sha256=PRIOR_ROWS,
                                checks=checks))
    (BOOK.parent / 'check.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    print(json.dumps(result))


if __name__ == '__main__':
    verify()
