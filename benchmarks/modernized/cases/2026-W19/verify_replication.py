"""Read the finished package; no builder imports and no historical workbook inputs."""
import hashlib
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean, stdev
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb.validator import validate_against_schema
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
PACKAGE = HERE / 'outputs/replicated-workbook.twbx'
LOCK_SHA = 'ab50b32e218bfd042df99d92d541c14ed9daefcc2dabcb74d76c1fe3d9f39012'
INPUT_SHA = '040e179e4f95ed5beeae627247a2b0eda90088885d60b77f36b44ea8e516e0e3'
DASH = '2026_05_13_WW19_Customer_Spend_Insights'
TITLE = 'Customer Spend Insights'
# Independent contracts: rendered category, colour name, definition and control.
GROUPS = {
    'Typical': ('#497d86', 'Teal', 'Neither purchase exceeds its cutoff.', 'Typical'),
    'Outlier': ('#805abe', 'Purple', 'Both exceed their cutoffs.', 'Outlier'),
    'First Purchase Outlier': ('#df8e33', 'Orange', 'Only the first exceeds its cutoff.', 'First Purchase Outliers'),
    'Second Purchase Outlier': ('#377ca8', 'Blue', 'Only the second exceeds its cutoff.', 'Second Purchase Outliers'),
    'High Purchase Outlier': ('#d54f54', 'Red', 'Either purchase is $10,000 or more.', 'High Purchase Outliers'),
}
SHAPES = {'▶': (':filled/right-triangle', 'First purchase higher (includes ties)'),
          '▲': (':filled/triangle', 'Second purchase higher')}
TABLE = '"Extract"."Extract"'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def id_digest(ids):
    return hashlib.sha256(('\n'.join(sorted(ids)) + '\n').encode()).hexdigest()


def close(x, y):
    assert math.isclose(x, y, rel_tol=1e-11, abs_tol=1e-11), (x, y)


def category(x, y, thresholds):
    if x >= 10000 or (y is not None and y >= 10000):
        return 'High Purchase Outlier'
    flags = (x > thresholds[0], y is not None and y > thresholds[1])
    return {(True, True): 'Outlier', (True, False): 'First Purchase Outlier',
            (False, True): 'Second Purchase Outlier', (False, False): 'Typical'}[flags]


def business(raw, built, defaults):
    transactions = raw.execute_list_query(f'SELECT "Customer ID","Customer Name","Order Date","Sales" FROM {TABLE}')
    days, names = defaultdict(lambda: defaultdict(Decimal)), {}
    for key, name, day, amount in transactions:
        days[key][day] += Decimal(str(amount))
        assert names.setdefault(key, name) == name
    pairs = {key: [v for _, v in sorted(values.items())[:2]] for key, values in days.items()}
    series = [[float(v[i]) for v in pairs.values() if len(v) > i] for i in (0, 1)]
    means = list(map(mean, series))
    thresholds = [m + 3 * stdev(col) for m, col in zip(means, series)]
    rows = built.execute_list_query(f'SELECT * FROM {TABLE} ORDER BY "Customer ID", "Guide point"')
    customers = {r[0]: r for r in rows if r[0] is not None}
    guides = [r for r in rows if r[0] is None]
    assert len(transactions) == 10194 and len(rows) == 806 and len(customers) == 804 and customers.keys() == pairs.keys()
    counts, directions, exact_ties, high_ids = Counter(), Counter(), [], []
    paired = {}
    for key, row in customers.items():
        _, name, x, y, mx, my, xt, yt, gap, label, direction, *helpers = row
        assert name == names[key] and helpers == [None, None, None]
        values = pairs[key]
        ex, ey = float(values[0]), float(values[1]) if len(values) == 2 else None
        for value, want in zip((x, mx, my, xt, yt), (ex, *means, *thresholds), strict=True):
            close(value, want)
        assert label == category(ex, ey, thresholds)
        if ey is None:
            assert y is None and gap is None and direction == '▲'
            continue
        close(y, ey)
        close(gap, abs(ex - ey))
        assert gap == abs(x - y) and direction == ('▶' if ex >= ey else '▲') == ('▶' if x >= y else '▲'), key
        paired[key] = row
        counts[label] += 1
        if x == y:
            exact_ties.append(key)
            assert direction == '▶'
        if label == 'High Purchase Outlier':
            high_ids.append(key)
        else:
            directions[direction] += 1
    visible = {k: r for k, r in paired.items() if defaults[GROUPS[r[9]][3]] == 'Show'}
    assert (len(paired), len(customers)-len(paired), len(visible)) == (792, 12, 790)
    assert counts == {'Typical': 765, 'Outlier': 1, 'First Purchase Outlier': 6, 'Second Purchase Outlier': 18, 'High Purchase Outlier': 2}
    assert directions == {'▶': 392, '▲': 398} and sorted(high_ids) == ['BM-11140', 'SM-20320']
    tie = customers['JW-15220']
    assert pairs['JW-15220'][0] == pairs['JW-15220'][1] and 0 < tie[8] < 1e-12 and tie[10] == '▶'
    assert [r[11] for r in guides] == [0, 1] and all(all(v is None for v in r[:11]) for r in guides)
    upper = max(max(r[2:4]) for r in paired.values())
    default_upper = max(max(r[2:4]) for r in visible.values())
    for row in guides:
        close(row[12], upper); close(row[13], default_upper)
    masks = {}
    for mask in range(32):
        enabled = {label for bit, label in enumerate(GROUPS) if mask & (1 << bit)}
        actual = {k for k, row in paired.items() if row[9] in enabled}
        expected = {k for k, v in pairs.items() if len(v) == 2 and category(*map(float, v), thresholds) in enabled}
        assert actual == expected
        masks[str(mask)] = len(actual)
    assert (masks['0'], masks['15'], masks['16'], masks['31']) == (0, 790, 2, 792)
    return dict(source_rows=len(transactions), physical_rows=len(rows), customers=len(customers), paired=len(paired),
                single_purchase=12, default_visible=len(visible), default_customer_ids_sha256=id_digest(visible),
                categories=dict(counts), default_directions=dict(directions), high_removed=sorted(high_ids),
                mean_plus_three_sample_sd=thresholds, equal_binary_pairs=len(exact_ties),
                JW_15220=dict(first=tie[2], second=tie[3], raw_gap=tie[8], shape=tie[10]),
                physical_guide_rows=len(guides), default_line=[0, default_upper], high_shown_line=[0, upper],
                default_pane_helpers={'line_null_group_x': mean(r[2] for r in visible.values()),
                                      'line_endpoints': [0, default_upper], 'shape_null_group_x': default_upper/2},
                mask_bit_order=list(GROUPS), customers_by_mask=masks)


def rect(z):
    return tuple(int(z.get(n)) for n in ('x', 'y', 'w', 'h'))


def layout(dash):
    size = dash.find('size')
    assert size.get('sizing-mode') == 'fixed' and [size.get(a) for a in ('minwidth','maxwidth','minheight','maxheight')] == ['1200','1200','800','800']
    root, = dash.findall('zones/zone')
    assert rect(root) == (0, 0, 100000, 100000)
    for p in root.iter('zone'):
        assert p.get('hidden-by-user') != 'true'
        children = p.findall('zone')
        if not children:
            continue
        assert p.get('type-v2') == 'layout-flow'
        px, py, pw, ph = rect(p)
        end = -1
        for z in children:
            x, y, w, h = rect(z)
            assert w > 0 and h > 0 and px <= x + 1 and py <= y + 1 and x+w <= px+pw+1 and y+h <= py+ph+1
            start, length = (x, w) if p.get('param') == 'horz' else (y, h)
            assert start >= end - 1, 'overlapping sibling zones'
            end = start + length
    plot, = root.xpath('.//zone[@type-v2="NONE"]')
    assert plot.get('name') == 'Viz' and plot.get('show-title') == 'false'
    assert plot.find('layout-cache').attrib == {'type-h':'scalable','type-w':'scalable'}
    boxes = root.xpath('.//zone[@type-v2="text"]')
    runs = [z.findall('formatted-text/run') for z in boxes]
    full = [''.join(r.text or '' for r in rr) for rr in runs]
    assert full.count(TITLE) == 1 and 'Viz' not in full
    assert 'The diagonal marks equal spending.\nLarger triangles show a larger dollar gap.' in full
    assert 'Each cutoff is the purchase mean plus\nthree sample standard deviations.' in full
    for name, (color, word, rule, _) in GROUPS.items():
        rr, = [rr for rr in runs if len(rr) == 3 and rr[1].text.strip() == name]
        assert rr[0].text == '■' and rr[0].get('fontcolor') == color and rr[1].get('fontcolor') != color
        assert rr[2].text.strip() == f'{word} · {rule}'
    for symbol, (_, explanation) in SHAPES.items():
        rr, = [rr for rr in runs if rr[0].text == symbol]
        assert len(rr) == 2 and rr[0].get('fontname') == 'Segoe UI Symbol' and rr[1].text.strip() == explanation
    sidebar, = {z.getparent() for z in boxes}
    assert sidebar.getparent() is plot.getparent() and rect(sidebar)[0] < rect(plot)[0]
    assert int(sidebar.get('fixed-size')) >= 390 and rect(plot)[2]*1200/100000 >= 800
    assert all(int(z.get('fixed-size')) >= 36 for z in boxes)
    control_boxes = root.xpath('.//zone[@type-v2="paramctrl"]')
    assert len(control_boxes) == 5 and all(z.get('mode') == 'compact' and rect(z)[2]*1200/100000 >= min_width
            and rect(z)[3]*800/100000 >= 60 for z,min_width in zip(control_boxes,(180,180,260,260,260),strict=True))
    return dict(title=TITLE, dashboard_pixels=[1200,800], guide_width_px=int(sidebar.get('fixed-size')),
                plot_px=[round(rect(plot)[2]*.012),round(rect(plot)[3]*.008)], native_text_zones=len(boxes),
                direction_labels={k:v[1] for k,v in SHAPES.items()},
                colour_labels={k:v[1] for k,v in GROUPS.items()}, zone_bounds='in bounds; tiled without overlap')


def workbook(tree):
    sheet, = tree.findall('worksheets/worksheet')
    dash, = tree.findall('dashboards/dashboard')
    assert sheet.get('name') == 'Viz' and dash.get('name') == DASH
    assert sheet.xpath('layout-options/title/formatted-text/run/text()') == [TITLE]
    win, = tree.xpath('/workbook/windows/window[@class="dashboard"]')
    assert win.get('name') == DASH and win.get('maximized') == 'true' and win.find('active') is not None
    db, = tree.xpath('/workbook/datasources/datasource[@name!="Parameters"]')
    assert [c.get('dbname') for c in db.xpath('.//connection[@class="hyper"]')] == ['case-data.hyper']
    params = tree.xpath('/workbook/datasources/datasource[@name="Parameters"]/column')
    refs = {c.get('caption'): '[Parameters].' + c.get('name') for c in params}
    defaults = {c.get('caption'): json.loads(c.get('value')) for c in params}
    assert len(params) == 5 and defaults == {v[3]: ('Hide' if k == 'High Purchase Outlier' else 'Show') for k,v in GROUPS.items()}
    assert all([json.loads(v) for v in c.xpath('members/member/@value')] == ['Show','Hide'] and c.find('calculation').get('formula') == c.get('value') for c in params)
    controls = dash.xpath('.//zone[@type-v2="paramctrl"]/@param')
    assert controls == [refs[v[3]] for v in GROUPS.values()]
    data = {c.get('caption'): c for c in db.xpath('column[calculation]')}
    def formula(caption):
        return data[caption].find('calculation').get('formula')
    cases = ' '.join(f'WHEN "{name}" THEN {refs[v[3]]}="Show"' for name,v in GROUPS.items())
    assert formula('Include mark') == f'NOT ISNULL([Guide point]) OR (NOT ISNULL([Second Purchase]) AND (CASE [Outlier Type] {cases} ELSE FALSE END))'
    high = refs['High Purchase Outliers']
    assert formula('Equal spend') == f'IF [Guide point]=0 THEN 0 ELSEIF [Guide point]=1 THEN IIF({high}="Show",[Guide maximum],[Guide default maximum]) END'
    assert formula('First purchase USD') == f'IFNULL({data["Equal spend"].get("name")},[First Purchase])'
    assert formula('Second purchase USD') == '[Second Purchase]'
    def ref(caption, agg='avg', kind='qk'):
        local = data[caption].get('name')[1:-1] if caption in data else caption
        return f'[{db.get("name")}].[{agg}:{local}:{kind}]'
    filt, = sheet.findall('table/view/filter')
    group, = filt.findall('groupfilter')
    assert filt.get('column') == ref('Include mark','none','nk') and (group.get('function'),group.get('member')) == ('member','true')
    line, marks = sheet.findall('table/panes/pane')
    assert [p.find('mark').get('class') for p in (line, marks)] == ['Line','Shape']
    # Numeric path dimensions are ordinal in this SDK. Resolve the specific
    # bound instance and require an unaggregated integer at both guide ends.
    guide, = db.xpath('column[@name="[Guide point]"]')
    assert (guide.get('datatype'), guide.get('role'), guide.get('type')) == ('integer', 'dimension', 'ordinal')
    instance, = sheet.xpath('table/view/datasource-dependencies[@datasource=$source]/column-instance[@column=$field]',
                            source=db.get('name'), field=guide.get('name'))
    assert (instance.get('name'), instance.get('derivation'), instance.get('type')) == (
        '[none:Guide point:ok]', 'None', 'ordinal')
    path, = line.find('encodings')
    assert path.tag == 'path' and path.get('column') == ref('Guide point','none','ok')
    assert path.get('column') == f'[{db.get("name")}].{instance.get("name")}'
    assert line.xpath('style/style-rule/format[@attr="mark-color"]/@value') == ['#637986']
    assert line.get('y-axis-name') == ref('Equal spend') and marks.get('y-axis-name') == ref('Second purchase USD')
    assert sheet.findtext('table/cols') == ref('First purchase USD') and sheet.findtext('table/rows') == f'({ref("Equal spend")} + {ref("Second purchase USD")})'
    axes = sheet.xpath('table/style/style-rule[@element="axis"]')[0]
    assert axes.xpath('encoding[@synchronized="true" and @scope="rows"]/@field') == [ref('Second purchase USD')]
    assert {f.get('field'):f.get('value') for f in axes.xpath('format[@attr="title"]')} == {
        ref('First purchase USD'):'First purchase (USD)', ref('Equal spend'):'Second purchase (USD)'}
    assert axes.xpath('format[@attr="display" and @value="false"]/@field') == [ref('Second purchase USD')]
    channels = {e.tag:e.get('column') for e in marks.find('encodings') if e.tag != 'tooltip'}
    assert channels == {'color':ref('Outlier Type','none','nk'), 'shape':ref('Purchase Direction','none','nk'),
                        'size':ref('Purchase Difference','sum'), 'lod':ref('Customer ID','none','nk')}
    assert set(marks.xpath('encodings/tooltip/@column')) == {ref('Customer','attr','nk'),ref('First Purchase','sum'),
        ref('Second Purchase','sum'),ref('First Threshold','min'),ref('Second Threshold','min')}
    palettes = {}
    for channel, expected in [('color',{k:v[0] for k,v in GROUPS.items()}), ('shape',{k:v[0] for k,v in SHAPES.items()})]:
        enc, = tree.xpath(f'//encoding[@attr="{channel}" and @field=$field]', field=channels[channel].split('].',1)[1])
        mapping = {json.loads(m.findtext('bucket')):m.get('to') for m in enc.findall('map')}
        assert len(enc.findall('map')) == len(expected) and mapping == expected
        palettes[channel] = mapping
    return defaults, {'marks': palettes, 'parameter_defaults':defaults, 'layout':layout(dash)}


def check():
    lock = HERE / 'inputs/source-lock.json'
    assert digest(lock) == LOCK_SHA
    item, = json.loads(lock.read_bytes())['extracted_data']
    source = HERE / item['file']
    assert digest(source) == item['sha256'] == INPUT_SHA and source.stat().st_size == item['bytes'] == 393216
    with ZipFile(PACKAGE) as z:
        names = z.namelist()
        assert sorted(names) == ['case-data.hyper','replicated-workbook.twb'] and z.testzip() is None
        tree = etree.fromstring(z.read('replicated-workbook.twb'), etree.XMLParser(resolve_entities=False, no_network=True))
        schema = validate_against_schema(tree)
        assert schema.schema_available and not schema.errors, schema.errors
        defaults, visual = workbook(tree)
        with TemporaryDirectory(dir=PACKAGE.parent) as folder:
            extract = Path(folder) / 'case-data.hyper'
            extract.write_bytes(z.read('case-data.hyper'))
            with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp:
                with Connection(hp.endpoint, source) as raw, Connection(hp.endpoint, extract) as built:
                    facts = business(raw, built, defaults)
    return {'sha256':digest(PACKAGE), 'tableau_xsd':'passed',
            'acceptance':dict.fromkeys(('locked-data','grain-and-counts','native-views'),'passed'),
            'expected':{'lock_sha256':LOCK_SHA,'input_sha256':INPUT_SHA,'zip_members':names,'zip_crc':'passed',
                        'business':facts, **visual}}


if __name__ == '__main__':
    print(json.dumps(check(), ensure_ascii=False, sort_keys=True))
