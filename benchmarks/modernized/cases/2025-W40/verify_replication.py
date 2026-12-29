"""Independently verify the packaged native views, default marks and selection model."""
from collections import Counter, defaultdict
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
PACKAGE = HERE / 'outputs/replicated-workbook.twbx'
TABLE = '"Extract"."Extract"'
DASH = '2025_10_01_WW40_Scatter_Zoom_Reset'
BOUNDS = ('X Min', 'X Max', 'Y Min', 'Y Max')
SHEETS = ('Scatter',)


def digest(data):
    return sha256(data).hexdigest()


def cohort(s, p):
    return ('Higher' if s >= 5000 else 'Lower') + ' sales / ' + ('profit' if p >= 0 else 'loss')


def validate_data(source, extract):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        with Connection(hp.endpoint, source) as db:
            rows = db.execute_list_query(f'SELECT "Customer Name", "Sales", "Profit" FROM {TABLE}')
        points = defaultdict(lambda: [D(0), D(0)])
        for name, sale, profit in rows:
            assert name and sale is not None and profit is not None
            for idx, value in enumerate((sale, profit)):
                amount = D(str(value)).quantize(D('0.0001'))
                assert abs(D(str(value)) - amount) <= D('1e-11')
                points[name][idx] += amount
        xs, ys = zip(*points.values())
        bounds = [min(xs) - 2000, max(xs) + 2000, min(ys) - 2000, max(ys) + 2000]
        with Connection(hp.endpoint, extract) as db:
            pkg = db.execute_list_query(f'SELECT "Customer", "Sales", "Profit" FROM {TABLE} WHERE "Axis Bound"=0')
            assert len(rows) == 10194 and len(pkg) == len(points) == 800
            assert {name: [s, p] for name, s, p in pkg} == points
            assert db.execute_list_query(f'SELECT "Customer", "Sales", "Profit", "Axis Bound" FROM {TABLE} WHERE "Axis Bound"<>0 ORDER BY 4') == [[None, None, None, -1], [None, None, None, 1]]
            assert db.execute_scalar_query(f'SELECT COUNT(*) FROM {TABLE}') == 802
            # Evaluate both pane grains independently over the actual packaged rows.
            serialized = ','.join(str(v) for v in bounds)
            sql = f'''WITH lim(xmin,xmax,ymin,ymax) AS (VALUES({serialized})), values_in_window AS (
                SELECT "Customer" AS customer, "Axis Bound" AS side, "Sales" AS sale, "Profit" AS profit,
                       CAST(CASE "Axis Bound" WHEN -1 THEN xmin WHEN 1 THEN xmax ELSE "Sales" END AS DOUBLE PRECISION) AS x,
                       CAST(CASE "Axis Bound" WHEN 0 THEN "Profit" END AS DOUBLE PRECISION) AS y,
                       CAST(CASE "Axis Bound" WHEN -1 THEN ymin WHEN 1 THEN ymax END AS DOUBLE PRECISION) AS y_bound
                FROM {TABLE}, lim WHERE "Axis Bound"<>0 OR ("Sales" BETWEEN xmin AND xmax AND "Profit" BETWEEN ymin AND ymax))'''
            marks = db.execute_list_query(sql + ' SELECT customer, SUM(sale), SUM(profit), AVG(x), AVG(y) FROM values_in_window GROUP BY customer')
            helpers = db.execute_list_query(sql + ' SELECT side, AVG(x), AVG(y_bound) FROM values_in_window GROUP BY side ORDER BY side')
    seen = set()
    for name, sale, profit, x, y in marks:
        assert name not in seen
        seen.add(name)
        if name is None:
            assert sale is profit is y is None and abs(D(str(x)) - (bounds[0] + bounds[1])/2) < D('1e-8')
        else:
            assert [sale, profit] == points[name] and abs(D(str(x))-sale) < D('1e-8') and abs(D(str(y))-profit) < D('1e-8')
    assert seen == {*points, None} and len(marks) == 801 and len(helpers) == 3
    for got, want in zip(helpers, [(-1, bounds[0], bounds[2]), (0, sum(xs)/800, None), (1, bounds[1], bounds[3])], strict=True):
        assert got[0] == want[0] and abs(D(str(got[1]))-want[1]) < D('1e-8')
        assert got[2] is None if want[2] is None else abs(D(str(got[2]))-want[2]) < D('1e-8')
    canonical = '\n'.join(f'{name}\t{s:.4f}\t{p:.4f}\t{cohort(s,p)}' for name, (s,p) in sorted(points.items()))
    return points, bounds, {'rows': len(rows), 'customers': len(points), 'sales_usd': sum(xs), 'profit_usd': sum(ys),
            'quadrants': dict(sorted(Counter(cohort(*v) for v in points.values()).items())), 'full_bounds_usd': bounds,
            'customer_keys_sha256': digest(canonical.encode('utf-8')), 'packaged_rows': len(pkg) + 2,
            'modeled_scatter_export_rows': len(marks) + len(helpers), 'customer_pane_rows': len(marks), 'boundary_pane_rows': len(helpers),
            'four_auxiliary_keys': ['null customer', 'Axis Bound=-1', 'Axis Bound=0', 'Axis Bound=1'], 'axis_zero_mean_sales_usd': sum(xs)/800,
            'null_customer_x_usd': (bounds[0]+bounds[1])/2}


def selection_model(points, full):
    def window(bounds):
        lo, hi, bottom, top = bounds
        return {n for n, (s,p) in points.items() if lo <= s <= hi and bottom <= p <= top}
    all_keys = window(full)
    assert len(all_keys) == 800
    picks = [('first rectangle', ['Thais Sissman', 'Cindy Stewart', 'Tamara Chand']),
             ('second rectangle', ['Cindy Stewart', 'Luke Foster']), ('one point', ['Cindy Stewart'])]
    states, visible = {}, all_keys
    for title, names in picks:
        assert set(names) <= visible
        xs, ys = zip(*(points[n] for n in names))
        limits = [min(xs), max(xs), min(ys), max(ys)]
        after = window(limits)
        assert set(names) <= after < visible
        states[title] = {'selected': names, 'bounds_usd': limits, 'visible_customers': len(after),
                         'sales_line': limits[0] <= 5000 <= limits[1], 'profit_line': limits[2] <= 0 <= limits[3]}
        visible = after
    assert visible == {'Cindy Stewart'} and not states['one point']['sales_line'] and not states['one point']['profit_line']
    assert window(full) == all_keys
    return {**states, 'clear_selection_behavior': 'keep-current', 'reset': {'bounds_usd': full, 'customers': len(all_keys)}}


def validate_workbook(root, bounds):
    columns = {n.get('caption') or n.get('name').strip('[]'): n for n in root.xpath('./datasources/datasource/column')}
    captions = {n.get('name').strip('[]'): key for key, n in columns.items()}
    defs = {k: v.find('calculation').get('formula') for k,v in columns.items() if v.find('calculation') is not None}
    def caption(reference):
        token = reference.rsplit('.[', 1)[-1].strip('[]')
        value = token.split(':')[1] if ':' in token else token
        return captions.get(value, value)
    param = {k: '[Parameters].'+columns[k].get('name') for k in BOUNDS}
    assert set(root.xpath('./datasources/datasource[@name="Parameters"]/column/@caption')) == set(BOUNDS)
    assert [D(columns[k].get('value')) for k in BOUNDS] == [D(defs['Reset '+k]) for k in BOUNDS] == bounds
    assert defs['Sales USD'] == f'IF [Axis Bound]=-1 THEN {param["X Min"]} ELSEIF [Axis Bound]=1 THEN {param["X Max"]} ELSE [Sales] END'
    assert defs['Profit USD'] == 'IF [Axis Bound]=0 THEN [Profit] END'
    assert defs['Profit Bounds'] == f'IF [Axis Bound]=-1 THEN {param["Y Min"]} ELSEIF [Axis Bound]=1 THEN {param["Y Max"]} END'
    assert defs['Sales Reference'] == f'IF {param["X Min"]}<=5000 AND {param["X Max"]}>=5000 THEN 5000 END'
    assert defs['Profit Reference'] == f'IF {param["Y Min"]}<=0 AND {param["Y Max"]}>=0 THEN 0 END'
    checks = [f'ROUND([{metric}]*10000,0){op}ROUND({param[key]}*10000,0)' for key, metric, op in zip(BOUNDS, ('Sales','Sales','Profit','Profit'), ('>=','<=','>=','<='), strict=True)]
    assert defs['In Window'] == '[Axis Bound]<>0 OR ('+' AND '.join(checks)+')'
    assert defs['Quadrant'] == "IF [Sales]>=5000 AND [Profit]>=0 THEN 'Higher sales / profit' ELSEIF [Sales]>=5000 THEN 'Higher sales / loss' ELSEIF [Profit]>=0 THEN 'Lower sales / profit' ELSE 'Lower sales / loss' END"
    assert defs['Reset Label'] == "'Reset Axis'" and set(root.xpath('./worksheets/worksheet/@name')) == {*SHEETS, 'Reset'}
    assert root.find('document-format-change-manifest/DynamicAxisRange') is not None
    assert not root.xpath('.//encoding[@min-parameter or @max-parameter]')
    assert columns['Axis Bound'].get('datatype') == 'integer'
    assert columns['Axis Bound'].get('role') == 'dimension'
    assert columns['Axis Bound'].get('type') == 'nominal'
    assert not root.xpath('.//dashboard-zone-visibility-node')
    tables = {s.get('name'): s.find('table') for s in root.xpath('./worksheets/worksheet')}
    for name in SHEETS:
        table = tables[name]
        axis = {caption(e.get('field')): e for e in table.xpath('./style/style-rule[@element="axis"]/encoding')}
        assert set(axis) == {'Sales USD','Profit USD','Profit Bounds'}
        for field, e in axis.items():
            assert e.get('domain-expand') == 'false' and e.get('scope') == ('cols' if field == 'Sales USD' else 'rows')
            if field == 'Profit Bounds':
                assert e.get('range-type') is None
            else:
                assert e.get('range-type') == 'fixed'
                assert [D(e.get('min')), D(e.get('max'))] == (bounds[:2] if field == 'Sales USD' else bounds[2:])
        assert axis['Profit Bounds'].get('synchronized') == axis['Profit Bounds'].get('fold') == 'true'
        assert table.findtext('cols') == axis['Sales USD'].get('field') and all(axis[n].get('field') in table.findtext('rows') for n in ('Profit USD','Profit Bounds'))
        assert {caption(e.get('field')):e.get('value') for e in table.xpath('./style/style-rule[@element="axis"]/format[@attr="title"]')} == {'Sales USD':'Sales (USD)','Profit USD':'Profit (USD)'}
        assert {caption(n.get('axis-column')):caption(n.get('value-column')) for n in table.xpath('.//reference-line')} == {'Sales USD':'Sales Reference','Profit USD':'Profit Reference'}
        primary, helper = table.xpath('./panes/pane')
        assert primary.find('mark').get('class') == helper.find('mark').get('class') == 'Circle'
        assert caption(primary.find('encodings/lod').get('column'))=='Customer' and caption(primary.find('encodings/color').get('column'))=='Quadrant'
        lod, = helper.xpath('./encodings/lod/@column')
        assert lod.endswith('[none:Axis Bound:nk]'), lod
        bound, = table.xpath('./view/datasource-dependencies/column-instance[@column="[Axis Bound]"]')
        assert bound.get('derivation') == 'None' and bound.get('type') == 'nominal'
        assert caption(helper.find('encodings/lod').get('column'))=='Axis Bound' and helper.xpath('./style/style-rule/format[@attr="mark-transparency"]/@value')==['0']
        assert [caption(e.get('column')) for e in table.xpath('./view/filter[groupfilter[@member="true"]]')] == ['In Window']
    dash, = root.xpath('./dashboards/dashboard')
    assert dash.get('name')==DASH and dash.find('size').get('maxwidth')=='1000' and dash.find('size').get('maxheight')=='800'
    zones = {z.get('name'):z for z in dash.xpath('./zones//zone[@name]')}
    box = lambda z: tuple(int(z.get(k)) for k in ('x','y','w','h'))
    assert set(zones) == {'Scatter', 'Reset'} and zones['Scatter'].get('hidden-by-user') is None
    reset_box = box(zones['Reset']); assert reset_box==(81400,1800,17400,6500) and reset_box[1]+reset_box[3] < box(zones['Scatter'])[1]
    assert zones['Reset'].xpath('./zone-style/format[@attr="background-color"]/@value')==['#161616']
    assert tables['Reset'].xpath('./panes/pane/customized-label/formatted-text/run[@fontcolor="#ffffff"][@fontsize="16"][@bold="true"]')
    graph = root.find('datagraph/graph')
    sources = {n.get('value-output-guid'): n.get('fieldname') for n in graph.findall('nodes/single-value-field-node')}
    links = {n.get('to'): n.get('from') for n in graph.findall('edges/edge')}
    sheet, = root.xpath('./worksheets/worksheet[@name="Scatter"]')
    extents = graph.findall('nodes/axis-extent-node')
    assert len(extents) == len(links) == 4
    actual = {}
    for node in extents:
        assert node.get('sheet-identifier') == sheet.find('simple-id').get('uuid')
        assert node.get('duplicate-index') == '0'
        key = (caption(node.get('fieldname')), node.get('orientation'), node.get('axis-extent'))
        assert key not in actual
        actual[key] = sources[links[node.get('extent-input-guid')]]
    assert actual == {
        ('Sales USD', 'horizontal', 'start'): param['X Min'],
        ('Sales USD', 'horizontal', 'end'): param['X Max'],
        ('Profit USD', 'vertical', 'start'): param['Y Min'],
        ('Profit USD', 'vertical', 'end'): param['Y Max'],
    }
    checked = set()
    for a in root.xpath('./actions/edit-parameter-action'):
        s = a.find('source').get('worksheet'); p = a.xpath('./params/param[@name="target-parameter"]/@value')[0]; key = caption(p)
        ref = a.xpath('./params/param[@name="source-field"]/@value')[0]; agg = a.find('agg-type').get('type')
        assert a.find('activation').get('type')=='on-select' and a.find('source').get('dashboard')==DASH and key in BOUNDS
        assert a.find('clear-option') is None or a.find('clear-option').get('type')=='do-nothing'
        if s=='Reset':
            assert agg=='attr' and caption(ref)=='Reset '+key
        else:
            metric = 'Sales' if key.startswith('X') else 'Profit'
            assert s in SHEETS and caption(ref)==metric and f'[sum:{metric}:qk]' in ref and agg==key.split()[1].lower()
        assert tables[s].xpath('./panes/pane[1]/encodings/tooltip[@column=$r]',r=ref) and (s,key) not in checked
        checked.add((s,key))
    assert checked == {(s,k) for s in tables for k in BOUNDS}
    return {'dashboard':DASH,'overview_fixed_usd':bounds,'zoom_native_axes':'four parameter-driven currency endpoints',
            'reset_button_size_px':[174,52],'axis_bindings':4,'selection_actions':4,'reset_actions':4,'reference_usd':[5000,0]}


def main():
    lock = json.loads((HERE/'inputs/source-lock.json').read_bytes()); item, = lock['extracted_data']; src = HERE/item['file']
    assert src.stat().st_size == item['bytes'] and digest(src.read_bytes()) == item['sha256'] == '0b4581a2c05a17bfd306cc6d6253a4d2e1be5779c116e07c747cb4db6b1f3e14'
    with ZipFile(PACKAGE) as z:
        assert z.testzip() is None and sum(n.endswith('.twb') for n in z.namelist())==1
        member, = [n for n in z.namelist() if n.endswith('.hyper')]
        with TemporaryDirectory(dir=PACKAGE.parent) as folder:
            copy = Path(folder)/'display.hyper'; copy.write_bytes(z.read(member)); points, bounds, facts = validate_data(src, copy)
    root=load_workbook_root(PACKAGE); xsd=validate_against_schema(root); assert xsd.schema_available and not xsd.errors, xsd.errors
    package_layout=validate_workbook(root,bounds); selected=selection_model(points,bounds)
    assert facts['sales_usd']==D('2326534.3543') and facts['profit_usd']==D('292296.8146') and facts['modeled_scatter_export_rows']==804
    return {'sha256':digest(PACKAGE.read_bytes()),'package_integrity':'passed','tableau_xsd':'passed',
            'acceptance':dict.fromkeys(('locked-data','native-views','grain-and-counts'),'passed'),
            'expected':{'input_sha256':item['sha256'],'default':facts,'package':package_layout,'selection_model':selected},
            'runtime':{'desktop':'pending','cloud_default_and_804_rows':'pending','browser':'pending'}}


if __name__ == '__main__':
    print(json.dumps(main(),ensure_ascii=False,default=str))
