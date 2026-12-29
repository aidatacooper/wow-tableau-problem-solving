"""Recompute the scores and validate the packaged Tableau structure offline."""

from collections import Counter, defaultdict
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import cwtwb
import tableauhyperapi
from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '20230719_WW29_Blind_Wine_Tasting'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_data(source):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, source) as connection:
            rows = connection.execute_list_query('''
                SELECT "Taster", "Wine Type", "Wine", "Score Type", "Score"
                FROM "Extract"."Extract" ORDER BY 1, 2, 3, 4
            ''')
            sql_totals = connection.execute_list_query('''
                SELECT "Taster", "Wine Type", SUM("Score") FROM "Extract"."Extract" GROUP BY 1, 2
            ''')
    # acceptance: tasting-grid
    scores = {}
    for taster, kind, wine, criterion, points in rows:
        key = (taster, kind, wine, criterion)
        assert key not in scores, key
        assert kind in {'Red', 'White'} and criterion in {'Country', 'Grape'} and points in {0, .5, 1}, key
        scores[key] = points
    tasters = {key[0] for key in scores}
    wines = {(key[1], key[2]) for key in scores}
    assert len(tasters) == 14 and Counter(kind for kind, _ in wines) == {'Red': 6, 'White': 6}
    assert scores.keys() == {(t, kind, wine, criterion) for t in tasters for kind, wine in wines
                            for criterion in ('Country', 'Grape')}
    names = {0: 'Incorrect', .5: 'Partially Correct', 1: 'Correct'}
    counts = Counter((kind, points) for (_, kind, _, _), points in scores.items())
    assert {points for _, points in counts} == set(names)
    typed_totals = defaultdict(float)
    details = []
    for (taster, kind, wine, criterion), points in scores.items():
        typed_totals[taster, kind] += points
        details.append({'Display Taster': f'Taster {taster}', 'Wine Type': kind, 'Wine': wine,
                        'Score Type': criterion, 'Score': points, 'Result': names[points]})
    # acceptance: taster-totals
    assert dict(typed_totals) == {(t, kind): score for t, kind, score in sql_totals}
    totals = []
    for taster in sorted(tasters):
        red, white = typed_totals[taster, 'Red'], typed_totals[taster, 'White']
        totals.append({'Display Taster': f'Taster {taster}', 'Red Score': red,
                       'White Score': white, 'Overall Score': red + white})
    assert sum(row['Overall Score'] for row in totals) == sum(scores.values())
    orders = {name: [row['Display Taster'] for row in sorted(
        totals, key=lambda row: (-row[name], row['Display Taster']))]
              for name in ('Overall Score', 'Red Score', 'White Score')}
    assert len({tuple(order) for order in orders.values()}) == 3
    return {'source_rows': len(rows), 'business_keys': len(scores), 'taster_count': len(tasters),
            'wine_count': len(wines), 'subtotal_keys': len(typed_totals), 'overall_keys': len(totals),
            'point_totals': {name: sum(row[name] for row in totals) for name in orders},
            'result_counts': {kind: {names[points]: counts[kind, points] for points in names}
                              for kind in ('Red', 'White')},
            'tasting_details': details, 'taster_scores': totals, 'sort_orders': orders}


def verify_structure(root):
    # acceptance: native-wiring
    sheets = {sheet.get('name'): sheet for sheet in root.xpath('./worksheets/worksheet')}
    assert set(sheets) == {'Viz', 'Legend - Correct', 'Legend - Not Correct', 'Tasting Details', 'Taster Scores'}
    dash, = root.xpath('./dashboards/dashboard')
    assert dash.get('name') == DASHBOARD
    assert dash.xpath('./size/@maxwidth') == ['1600'] and dash.xpath('./size/@maxheight') == ['800']
    assert set(dash.xpath('./zones//zone[@name]/@name')) == {'Viz', 'Legend - Correct', 'Legend - Not Correct'}
    assert dash.xpath('./zones//zone[@type-v2="paramctrl"]/@param') == ['[Parameters].[Parameter 1]']
    parameter, = root.xpath('./datasources/datasource[@name="Parameters"]/column')
    assert parameter.get('value') == '"Overall"'
    assert parameter.xpath('./members/member/@alias') == ['Overall Score', 'Red Score', 'White Score']
    assert parameter.xpath('./members/member/@value') == ['"Overall"', '"Red"', '"White"']
    viz = sheets['Viz']
    ds, = root.xpath('./datasources/datasource[@name!="Parameters"]')
    icon, = ds.xpath('./column[@name="[Icon]"]')
    icon_dep, = viz.xpath('.//datasource-dependencies/column[@name="[Icon]"]')
    for field in (icon, icon_dep):
        assert field.get('semantic-role') == '[URL]' and field.get('datatype') == 'string'
        assert field.get('role') == 'dimension' and field.get('type') == 'nominal'
        assert field.find('calculation').get('formula') == (
            'IF [Score Type] = "Grape" THEN '
            '"https://workout-wednesday.com/wp-content/uploads/2023/07/Grapes.png" '
            'ELSE "https://workout-wednesday.com/wp-content/uploads/2023/07/Globe.png" END'
        )
    assert viz.findtext('table/cols').endswith('[none:Icon:nk]))')
    assert '[none:Score Type:nk]' in sheets['Tasting Details'].findtext('table/rows')
    assert '[Score Type]' in ds.find('column[@name="[Hover Details]"]/calculation').get('formula')
    assert viz.xpath('./table/cols/@total') == ['true'] and not viz.xpath('./table/rows/@total')
    assert len(viz.xpath('./table/subtotals/column')) == 1
    assert viz.xpath('./table/subtotals/column/text()')[0].endswith('[none:Wine Type:nk]')
    assert set(viz.xpath('.//format[@attr="total-label"]/@value')) == {'Score', 'Overall Score'}
    assert viz.xpath('.//mark/@class') == ['Square']
    color, = viz.xpath('.//encodings/color/@column')
    assert color.endswith('[usr:Cell Color:nk]')
    assert viz.xpath('.//encodings/text/@column')[0].endswith('[usr:Score on Total:qk]')
    palette_nodes = root.xpath('.//encoding[@attr="color" and @field="[usr:Cell Color:nk]"]/map')
    assert {node.findtext('bucket').strip('"'): node.get('to') for node in palette_nodes} == {
        'Red': '#e15759', 'White': '#8fb202', 'Partially Correct': '#f7d4b1',
        'Incorrect': '#d5d5d5', 'Total': '#ffffff'}
    assert viz.xpath('.//shelf-sort-v2/@direction') == ['DESC']
    assert viz.xpath('.//shelf-sort-v2/@measure-to-sort-by')[0].endswith('[min:Sort Score:qk]')
    assert viz.xpath('.//shelf-sort-v2/@dimension-to-sort')[0].endswith('[none:Display Taster:nk]')
    assert len(viz.xpath('.//customized-tooltip//run')) >= 4
    for field, required in {'Sort Score': ('[Parameters].[Parameter 1]', '[White Score]', '[Red Score]', '[Overall Score]'),
                            'Score on Total': ('COUNT([Score]) > 1', 'SUM([Score])'),
                            'Red Score': ('FIXED [Taster]', '[Wine Type] = "Red"', 'SUM('),
                            'White Score': ('FIXED [Taster]', '[Wine Type] = "White"', 'SUM('),
                            'Overall Score': ('[Red Score] + [White Score]',)}.items():
        formulas = viz.xpath('.//column[@caption=$field]/calculation/@formula', field=field)
        assert formulas and all(token in formulas[0] for token in required), (field, formulas)
    assert sheets['Tasting Details'].xpath('.//encodings/text/@column')[0].endswith('[min:Score:qk]')
    for field in ('Red Score', 'White Score', 'Overall Score'):
        assert sheets['Taster Scores'].xpath('.//column-instance[@column=$field]', field=f'[{field}]')


def verify():
    lock_path = HERE / 'inputs/source-lock.json'
    lock = json.loads(lock_path.read_text(encoding='utf-8'))
    record, = lock['extracted_data']
    assert lock['source_workbook_used_by_builder'] is False
    source = HERE / record['file']
    source_bytes = source.read_bytes()
    assert len(source_bytes) == record['bytes'] and digest(source_bytes) == record['sha256']
    with ZipFile(OUTPUT) as archive:
        assert archive.testzip() is None
        extract, = [name for name in archive.namelist() if name.endswith('.hyper')]
        extract_hash = digest(archive.read(extract))
        assert extract_hash == record['sha256']
    root = load_workbook_root(str(OUTPUT))
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    verify_structure(root)
    package = Path(cwtwb.__file__).parent
    return {'sdk': {'version': cwtwb.__version__, 'source': 'source-checkout', 'import_path': cwtwb.__file__,
                    'module_sha256': digest((package / '__init__.py').read_bytes()),
                    'python': sys.executable, 'python_version': sys.version.split()[0],
                    'tableauhyperapi_version': metadata.version('tableauhyperapi'),
                    'tableauhyperapi_import_path': tableauhyperapi.__file__},
            'package': {'path': OUTPUT.relative_to(HERE).as_posix(), 'sha256': digest(OUTPUT.read_bytes()),
                        'bytes': OUTPUT.stat().st_size, 'zip_crc_pass': True, 'packed_extract_sha256': extract_hash},
            'inputs': {'source_lock_sha256': digest(lock_path.read_bytes()), 'hyper': record,
                       'author': lock['source_workbook']},
            'schema': {'schema_available': schema.schema_available, 'valid': schema.valid, 'errors': schema.errors,
                       'compatibility_warnings': schema.compatibility_warnings, 'schema_version': schema.schema_version},
            'results': verify_data(source), 'acceptance': {'tasting-grid': 'pass', 'taster-totals': 'pass',
                                                          'native-wiring': 'pass'}}


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
