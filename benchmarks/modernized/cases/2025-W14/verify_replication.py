"""Check W14 package structure and recompute the order-level data in isolation."""

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema

HERE = Path(__file__).resolve().parent
DASH = '2025_04_02_WW14_Profit_Ratio_Bubble_Chart'
USER = '{http://www.tableausoftware.com/xml/user}'
DEFAULT_EAST = {
    'Cubify CubeX 3D Printer Double Head Print': -22 / 15,
    'Cisco 9971 IP Video Phone Charcoal': -0.8,
    'Cisco 8961 IP Phone Charcoal': -11 / 15,
    '3D Systems Cube Printer, 2nd Generation, Magenta': 0.26,
    'Ativa V4110MDD Micro-Cut Shredder': 0.49,
}


def verify(output):
    # locked-extract
    source, = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))['extracted_data']
    extract = HERE / source['file']
    with ZipFile(output) as package:
        assert sorted(package.namelist()) == sorted([output.with_suffix('.twb').name, extract.name])
        assert hashlib.sha256(package.read(extract.name)).hexdigest() == source['sha256']
    root = load_workbook_root(output)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    assert root.xpath('//connection[@class="hyper"]/@dbname') == [extract.name]
    assert root.xpath('//relation[@table="[Extract].[Extract]"]')

    # packed-structure and detail-structure
    ds = root.xpath('/workbook/datasources/datasource[connection]')[0]
    prefix = f'[{ds.get("name")}].'
    formulas = {column.get('caption'): column.find('calculation').get('formula')
                for column in ds.findall('column') if column.find('calculation') is not None}
    assert formulas['Profit Ratio'] == 'SUM([Profit]) / SUM([Sales])'
    assert formulas['Bubble Sort'] == '-[Profit Ratio]'
    assert '[Expanded Category]' in formulas['Category Header']
    assert '[Expanded Category]' in formulas['Visible Subcategory'] and '[Sub-Category]' in formulas['Visible Subcategory']
    assert formulas['Regional Product Ratio'] == '{ FIXED [Product Name], [Region] : SUM([Profit]) / SUM([Sales]) }'
    assert '[Parameters].[Selected Region] THEN -[Regional Product Ratio]' in formulas['Selected Region Sort']
    assert 'AVG(' in formulas['Selected Region Sort']
    bubble, detail = root.xpath('/workbook/worksheets/worksheet/table')
    for table, sort in [(bubble, '[usr:Bubble Sort:qk]'), (detail, '[avg:Selected Region Sort:qk]')]:
        sort_node, = table.findall('view/computed-sort')
        assert sort_node.attrib == {'column': prefix + '[none:Product Name:nk]',
                                    'direction': 'DESC', 'using': prefix + sort}
        pane, = table.findall('panes/pane')
        assert pane.find('mark').get('class') == 'Circle'
        assert pane.find('encodings/color').get('column') == prefix + '[usr:Profit Ratio:qk]'
        assert pane.find('encodings/size').get('column') == prefix + '[sum:Sales:qk]'
        tooltip = ''.join(pane.find('customized-tooltip').itertext())
        assert all(text in tooltip for text in ('Sales:', 'Profit Ratio:', '[usr:Profit Ratio:qk]'))
        texts = pane.xpath('customized-tooltip/formatted-text/run/text()')
        assert all(separator in texts for separator in ('Æ\n', 'Sales:\t', 'Profit Ratio:\t'))
    assert bubble.xpath('panes/pane/encodings/lod/@column') == [prefix + '[none:Product Name:nk]', prefix + '[none:Selection Group:nk]']
    assert all(name in bubble.findtext('cols') for name in ('[none:Category:nk]', '[none:Category Header:nk]', '[none:Visible Subcategory:nk]'))
    assert all(name in bubble.findtext('rows') for name in ('[none:Region:nk]', '[none:Region * Sortkey:nk]'))
    assert bubble.xpath('style/style-rule[@element="table-div"]/format[@attr="div-level"]/@value') == ['0']
    assert detail.findtext('cols') == prefix + '[yr:Order Date:ok]'
    assert detail.find('cols').attrib == {'total': 'true', 'onLeft': 'true'}
    assert all(name in detail.findtext('rows') for name in ('[none:Product Name:nk]', '[none:Product Name (Cat, SubCat):nk]', '[none:Region * Sortkey:nk]'))
    assert detail.xpath('style/style-rule[@element="label"]/format[@attr="color"]/@value') == ['#000000']
    assert detail.find('panes/pane/encodings/text').get('column') == prefix + '[usr:Profit Ratio:qk]'

    # saved-controls
    dash, = root.xpath('/workbook/dashboards/dashboard')
    assert dash.get('name') == DASH
    assert dash.find('size').attrib == {'sizing-mode': 'fixed', 'minwidth': '1400', 'maxwidth': '1400', 'minheight': '800', 'maxheight': '800'}
    assert set(dash.xpath('.//zone[@type-v2="NONE"]/@name')) == {'Bubble', 'Table'}
    assert dash.xpath('.//zone[@type-v2="color"]/@param') == [prefix + '[usr:Profit Ratio:qk]']
    bubble_zone, detail_zone = [dash.xpath('.//zone[@type-v2="NONE"][@name=$name]', name=name)[0]
                                for name in ('Bubble', 'Table')]
    assert bubble_zone.get('fixed-size') == '318' and detail_zone.get('fixed-size') == '354'
    assert int(bubble_zone.get('y')) + int(bubble_zone.get('h')) == int(detail_zone.get('y'))
    assert detail_zone.xpath('zone-style/format[@attr="padding"]/@value') == ['5']
    assert detail.xpath('style/style-rule[@element="cell"]/format[@attr="height"]/@value') == ['18']
    assert dash.xpath('.//run[text()="Which products have low profit ratio?"]/@fontalignment') == ['0']
    assert dash.xpath('.//run[@hyperlink]/@hyperlink') == [
        'tabdoc:load-url url=&quot;https://www.workout-wednesday.com/2025%ef%bd%9714tab/&quot;']
    parameters = root.xpath('/workbook/datasources/datasource[@name="Parameters"]/column')
    assert {p.get('caption'): p.get('value') for p in parameters} == {'Expanded Category': '"Technology"', 'Selected Region': '"East"'}
    actions = {action.get('caption'): action for action in root.findall('actions/*')}
    for caption, source, target in [('Expand Category', 'Category', 'Expanded Category'), ('Select Region', 'Region', 'Selected Region')]:
        action = actions[caption]
        assert action.find('source').get('worksheet') == 'Bubble'
        assert action.find('activation').get('type') == 'on-select'
        assert action.xpath('params/param[@name="source-field"]/@value') == [prefix + f'[none:{source}:nk]']
        assert action.xpath('params/param[@name="target-parameter"]/@value') == [f'[Parameters].[{target}]']
    assert actions['Expand Category'].find('clear-option').attrib == {'type': 'assign-fixed-value', 'value': 's:LROOT:'}
    filter_action = actions['Filter Products']
    assert filter_action.find('command').get('command') == 'tsc:tsl-filter'
    assert filter_action.find('link').get('multi-select') == 'true'
    assert filter_action.xpath('command/param[@name="exclude"]/@value') == ['Bubble']
    filter_node, = detail.findall('view/filter/groupfilter')
    assert filter_node.get(USER + 'ui-action-filter') == filter_action.get('name')
    assert set(json.loads(node.get('member')) for node in filter_node) == set(DEFAULT_EAST)
    assert actions['Keep all bubbles visible'].xpath('command/param[@name="field-captions"]/@value') == ['Selection Group']
    viewpoint, = root.xpath('/workbook/windows/window[@class="dashboard"]/viewpoints/viewpoint[@name="Bubble"]')
    records = viewpoint.findall('selection-collection/tuple-selection/tuple-reference')
    assert len(records) == 5
    x_fields = ['Category', 'Category Header', 'Visible Subcategory']
    y_fields = ['Region', 'Region * Sortkey']
    column_fields = ['Category Header', 'Visible Subcategory', 'Region * Sortkey', 'Selection Group',
                     'Category', 'Product Name', 'Region']
    selected_marks = {}
    for record in records:
        descriptor = record.find('tuple-descriptor')
        assert descriptor.xpath('pane-descriptor/x-fields/field/text()') == [prefix + f'[none:{name}:nk]' for name in x_fields]
        assert descriptor.xpath('pane-descriptor/y-fields/field/text()') == [prefix + f'[none:{name}:nk]' for name in y_fields]
        assert descriptor.xpath('columns/field/text()') == [prefix + f'[none:{name}:nk]' for name in column_fields] + [
            prefix + '[sum:Sales:qk]', prefix + '[usr:Profit Ratio:qk]']
        values = [json.loads(value) for value in record.xpath('tuple/value/text()')]
        assert values[:5] == ['Technology ▲', 'Machines', 'East*', 'All products', 'Technology'] and values[6] == 'East'
        assert values[5] not in selected_marks
        selected_marks[values[5]] = values[7:]
    assert selected_marks.keys() == DEFAULT_EAST.keys()

    # independent-recalculation
    with TemporaryDirectory() as directory:
        recalculated = Path(directory) / 'recalculated.csv'
        result = subprocess.check_output([sys.executable, '-I', '-B', '-X', 'utf8',
                                          str(HERE / 'recalculate.py'), '--output', str(recalculated)], encoding='utf-8')
        assert recalculated.read_bytes() == (HERE / 'evidence/recalculated-by-key.csv').read_bytes()
        summary = json.loads(result)
        with recalculated.open(encoding='utf-8', newline='') as handle:
            rows = list(csv.DictReader(handle))
    assert (summary['orders'], summary['products'], summary['bubble_keys'], summary['detail_year_keys'], summary['detail_total_keys']) == (10194, 1849, 5258, 8363, 5258)
    east = [row for row in rows if row['view'] == 'detail' and row['year'] == 'Total' and row['region'] == 'East' and row['product_name'] in DEFAULT_EAST]
    east.sort(key=lambda row: int(row['product_rank_within_region']))
    assert [row['product_name'] for row in east] == list(DEFAULT_EAST)
    for row in east:
        assert math.isclose(float(row['profit_ratio']), DEFAULT_EAST[row['product_name']], abs_tol=1e-12)
        sales, ratio = selected_marks[row['product_name']]
        assert math.isclose(sales, float(row['sales']), abs_tol=1e-9)
        assert math.isclose(ratio, float(row['profit_ratio']), abs_tol=1e-12)
    print(json.dumps({'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                      'xsd': 'strict_pass' if schema.valid else 'known_compatibility_warning',
                      'recalculation': summary, 'opening_east_order': list(DEFAULT_EAST),
                      'left_grand_total': True, 'saved_mark_tuples': len(selected_marks),
                      'detail_fixed_px': 354}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'outputs/replicated-workbook.twbx')
    verify(parser.parse_args().output)
