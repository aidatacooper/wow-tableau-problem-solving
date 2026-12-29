"""Reconcile the packaged Hyper table against the locked source and check the TWB."""
from collections import defaultdict
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from lxml import etree
from cwtwb import validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
TABLE = '"Extract"."Extract"'


def verify():
    source, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / source['file']
    assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    with TemporaryDirectory(dir=ROOT/'outputs') as tmp, ZipFile(ROOT/'outputs/replicated-workbook.twbx') as z:
        root = etree.fromstring(z.read('replicated-workbook.twb'))
        result = validate_against_schema(root)
        assert result.schema_available and not result.errors, result.errors
        print('XSD compatibility warnings:', result.compatibility_warnings)
        assert root.find('./dashboards/dashboard') is not None
        assert not root.xpath('//add-in|//mark[@class="VizExtension"]|//zone[@type-v2="bitmap"]')
        assert root.xpath('//connection[contains(@dbname,"model.hyper")]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                check(root, raw, built)
    print('XSD, native structure and data passed')


def check(root, raw, built):
    scores, looks = defaultdict(dict), defaultdict(dict)
    for gender, measure, nation, score in raw.execute_list_query(f'SELECT * FROM {TABLE}'):
        if measure.startswith('Ranked personality'):
            scores[nation][gender] = score
        elif measure.startswith('Ranked looks'):
            looks[nation][gender] = score
    assert len(scores) == len(looks) == 20
    assert [(n,g) for n in scores for g in scores[n] if looks[n][g] > scores[n][g]] == [('Vietnamese','Men')]
    ranked = sorted(scores,key=lambda n:(-scores[n]['Women'],n))
    assert [n for n in ranked if scores[n]['Men'] < 50] == ['Vietnamese']
    shapes = defaultdict(list)
    for country, men, women, part, ink, vertex, x, back, front, result in built.execute_list_query(f'SELECT * FROM {TABLE}'):
        assert scores[country] == {'Men':men,'Women':women}
        assert (back is None) != (front is None)
        assert (back is not None) == (ink in ('Axis','Grid'))
        if part.endswith(' Men'): assert result == f'Men: {men}%'
        if part.endswith((' Women',' Core')): assert result == f'Women: {women}%'
        shapes[country,part[len(country)+1:]].append((x,front if front is not None else back))
    for index,nation in enumerate(ranked):
        for gender in ['Men','Women','Core']:
            coords = shapes[nation,gender]
            x,y = zip(*coords)
            assert isclose((min(x)+max(x))/2,4.6*scores[nation]['Women' if gender=='Core' else gender])
            assert isclose((min(y)+max(y))/2,487.5-index*25)
            assert isclose(max(x)-min(x),12 if gender=='Core' else 18)
        assert all(len(shapes[nation,'cell '+str(j)])==4 for j in range(10))
    for role in ('gap','arrow'):
        assert {n for n,k in shapes if k==role} == {'Egyptian','Saudi Arabian','Vietnamese'}
    assert len(root.xpath('//worksheet//mark[@class="Polygon"]')) == 2
    assert len(root.xpath('//worksheet//encodings/path')) == 2
    assert len(root.xpath('//worksheet//customized-tooltip//run[contains(.,"attr:Nationality")]')) == 2
    assert len(root.xpath('//encoding[@attr="color"]/map')) >= 5
    labels = ''.join(root.find('./dashboards/dashboard').itertext())
    assert all(n in labels for n in ranked) and '28 points' in labels and '27 points' in labels
    print(len(shapes), 'polygons', [(n,scores[n]) for n in ranked if (n,'gap') in shapes])


if __name__ == '__main__':
    verify()


# The native-model check above also runs on a fresh isolated rebuild.
if __name__ == '__main__':
    import sys
    from pathlib import Path
    case_dir = Path(__file__).resolve().parent
    if (case_dir / 'evidence/batch-ready.json').exists():
        sys.path.insert(0, str(case_dir.parents[1]))
        from scripts.check_twenty_native import verify_receipt
        verify_receipt(case_dir)
        print('cloud-data passed')
