"""Check the packaged native workbook and recompute its data from locked inputs."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from lxml import etree
from cwtwb.validator import validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
TABLE = '"Extract"."Extract"'


def verify():
    source, = json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT/source['file']
    assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    with TemporaryDirectory(dir=ROOT/'outputs') as tmp, ZipFile(ROOT/'outputs/replicated-workbook.twbx') as z:
        root = etree.fromstring(z.read('replicated-workbook.twb'))
        result = validate_against_schema(root)
        assert result.schema_available and not result.errors, result.to_text()
        if result.compatibility_warnings:
            print(result.to_text())
        assert len(root.findall('./dashboards/dashboard')) == 1
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built.execute_list_query('SELECT * FROM '+TABLE))
    print('XSD, workbook and data passed')

def business(root,raw,rows):
    for mark in ['Area','Line','Text']:
        assert root.find(f'.//mark[@class="{mark}"]') is not None
    assert root.find('.//zone[@type-v2="paramctrl"]') is not None
    members = root.findall('./datasources/datasource/column/members/member')
    assert [json.loads(x.get('value')) for x in members]==['TOP CATEGORY PER REGION','BOTTOM CATEGORY PER REGION',
             'TOP & BOTTOM PER REGION','TOP OVERALL','BOTTOM OVERALL','TOP & BOTTOM OVERALL']
    assert root.find('.//customized-label') is not None
    assert len(root.findall('.//customized-tooltip'))==2
    formulas = ' '.join(x.get('formula','') for x in root.findall('./datasources/datasource/column/calculation'))
    assert all('WHEN '+str(i)+' THEN' in formulas for i in range(1,7)) and '[Overall rank]' in formulas
    monthly, totals = Counter(),Counter()
    for r,c,d,v in raw.execute_list_query('SELECT "Region","Category","Order Date","Sales" FROM '+TABLE):
        if d.year in (2017,2018):
            monthly[r,c,d.year,d.month]+=v
            totals[r,c]+=v
    assert len(rows)==len(monthly)==288
    ranks = {}
    for r,c,d,s,t,local,overall,ceiling,note,last in rows:
        assert abs(monthly.pop((r,c,d.year,d.month))-s)<1e-6 and abs(totals[r,c]-t)<1e-6 and s<ceiling
        assert note==(t if (d.year,d.month)==(2018,1) else None)
        assert last==(s if (d.year,d.month)==(2018,12) else None)
        for group,rank in [(sorted(v for (area,_),v in totals.items() if area==r),local),(sorted(totals.values()),overall)]:
            assert rank==('Top' if group[-1]==totals[r,c] else 'Bottom' if group[0]==totals[r,c] else 'Other')
        ranks[r,c]=(local,overall)
    assert [sum(pair[i] in chosen for pair in ranks.values()) for i in (0,1) for chosen in [('Top',),('Bottom',),('Top','Bottom')]]==[4,4,8,1,1,2]
    shown = sorted(node.text for node in root.findall('.//zone/formatted-text/run') if node.text and node.text.startswith('$'))
    assert shown==sorted(f'${x[-1]:,.0f}' for x in rows if x[-1] is not None), shown
    print([(r,c,round(t),last) for r,c,d,s,t,l,g,h,n,last in rows if last and g!='Other'])


if __name__ == "__main__":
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
