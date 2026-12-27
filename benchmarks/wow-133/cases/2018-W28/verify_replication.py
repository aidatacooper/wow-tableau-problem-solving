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
    columns = {c.get('caption'):c for c in root.findall('./datasources/datasource/column[calculation]')}
    param = columns['Round to']
    assert param.get('value') == '100'
    assert columns['Active'].find('calculation').get('formula') == (
        f'IF [Width]=[Parameters].{param.get("name")} THEN "Yes" ELSE "No" END')
    active = columns['Active'].get('name')[1:-1]
    width = columns['Bar Width'].get('name')[1:-1]
    assert columns['Bar Width'].find('calculation').get('formula') == '[Width] * 1.0'
    notes = {'Accessories note':('Gain','\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Accessories are\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007mostly profitable'), 'Machines note':('Spread','\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Machines have high\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007profit variability')}
    sheets = {s.get('name'):s for s in root.findall('./worksheets/worksheet')}
    assert set(sheets) == {'Accessories','Copiers','Machines','Phones'}
    assert root.find('./dashboards/dashboard/size').get('maxwidth')=='500'
    assert len(root.findall('.//zone[@type-v2="layout-flow"]'))>=4
    for name, ws in sheets.items():
        filters = {f.get('column').split(':')[1]:f.find('groupfilter').get('member') for f in ws.findall('.//filter')}
        assert filters[active] == '"Yes"'
        zone = root.find(f'./dashboards/dashboard//zone[@name="{name}"]')
        if name+' note' in notes:
            field,message=notes[name+' note']
            assert any(t.get('column','').endswith(':'+field+':nk]') for t in ws.findall('.//encodings/text'))
        panes = ws.findall('.//panes/pane')
        assert len(panes) == 2
        for pane in panes:
            assert pane.find('mark').get('class') == 'Bar'
            sizing = pane.find('mark-sizing')
            assert sizing.get('mark-sizing-setting') == 'marks-scaling-on'
            assert sizing.get('mark-alignment') == 'mark-alignment-center'
            assert sizing.get('use-custom-mark-size') == 'false'
            assert pane.find('encodings/size').get('column').endswith(f'[sum:{width}:qk]')
    assert len(root.findall('.//encoding[@scale="log"]'))>=4
    assert len(root.findall('.//zone[@type-v2="paramctrl"]'))==1
    steps = [25,50,100,250,500,1000]
    assert [int(x.get('value')) for x in root.findall('./datasources/datasource/column/members/member')]==steps
    orders = Counter()
    for cat,key,profit in raw.execute_list_query('SELECT "Sub-Category","Order ID","Profit" FROM '+TABLE+''' WHERE "Category"='Technology' '''):
        orders[cat,key] += round(profit*10000)
    expected = Counter()
    for (cat,key),p in orders.items():
        for step in steps:
            x = ((abs(p)+5000*step)//(10000*step))*step*(-1 if p<0 else 1)
            if abs(p)<=15000000 and abs(x)<=1500:
                expected[step,x,cat]+=1
    actual = {}
    for step,x,bin_key,peak,leader,*values in rows:
        assert str(x)==bin_key and peak==expected[step,x,leader]
        assert values[4] == ('\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Accessories are\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007mostly profitable' if (step,x)==(100,100) else '')
        assert values[5] == ('\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Machines have high\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007profit variability' if (step,x)==(100,0) else '')
        assert peak==max(v or 0 for v in values[:4])
        assert leader==min(c for (w,b,c),count in expected.items() if w==step and b==x and count==peak)
        for cat,n in zip(['Accessories','Copiers','Machines','Phones'],values):
            if n:
                actual[step,x,cat]=n
    assert expected==actual
    assert len(rows) == len({(s,x) for s,x,cat in expected})
    assert [sum(bool(v) for r in rows if r[0]==s for v in r[-2:]) for s in steps] == [0,0,2,0,0,0]
    print(len(rows),[r for r in rows if r[0]==100 and r[1] in (0,100)])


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
