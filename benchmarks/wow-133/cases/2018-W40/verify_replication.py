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
    table = root.find('./worksheets/worksheet[@name="Sales comparison"]/table')
    pane, = table.findall('panes/pane')
    assert pane.find('mark[@class="Shape"]') is not None
    size = pane.find('style/style-rule[@element="mark"]/format[@attr="size"]')
    assert float(size.get('value')) >= 1, 'Shape hover target too small'
    ds = table.find('view/datasources/datasource').get('name')
    deps = table.find(f'view/datasource-dependencies[@datasource="{ds}"]')
    expected = []
    for field, channel, derivation in [('Product','lod','None'),('Category','rows','None'),('Year','cols','None'),('Display','text','None')]:
        instance, = deps.findall(f'column-instance[@column="[{field}]"][@derivation="{derivation}"]')
        ref = f"[{ds}].{instance.get('name')}"
        if channel in ('rows','cols'):assert ref in table.findtext(channel),ref
        else:assert ref in pane.xpath(f'encodings/{channel}/@column'), ref
        expected.append(f'<{ref}>')
    runs = pane.xpath('customized-tooltip/formatted-text/run/text()')
    assert [run for run in runs if run.startswith('<[')] == expected, runs
    viz,=[run for run in runs if run.startswith('<Sheet')]
    assert 'Annual sales' in viz and 'none:Product:nk' in viz and root.find(".//worksheet[@name='Annual sales']") is not None
    assert len([run for run in runs if run.startswith('<')])==len(expected)+1
    assert root.find('.//format[@attr="band-color"]') is not None
    assert root.find('.//zone[@type-v2="paramctrl"]') is not None
    sums = Counter()
    for r,c,s,d,v in raw.execute_list_query('SELECT "Region","Category","Sub-Category","Order Date","Sales" FROM '+TABLE):
        sums[r,c,s,d.year] += round(v*10000)
        sums['All',c,s,d.year] += round(v*10000)
    assert len(rows)==len(sums)==340
    checked = set()
    for r,c,s,y,v,left,label,right,history in rows:
        t = int(y.strip() or 2015)
        key = r,c,s,t
        assert key not in checked and abs(sums[key]/10000-v)<1e-6
        checked.add(key)
        assert label==(s if t==2015 else f'${sums[key]/10000:,.0f}')
        assert ('▼' in left)==(t==2015 and sums[r,c,s,2018]<sums[r,c,s,2015])
        assert ('▼' in right)==(t>2015 and sums[key]<sums[r,c,s,t-1])
        amounts = [sums[r,c,s,year] for year in range(2015,2019)]
        lines = []
        for i, amount in enumerate(amounts):
            arrow = ' ▼' if i and amount < amounts[i-1] else ''
            lines.append(f'{2015+i}  ${amount/10000:,.0f}{arrow}')
        lines.append('2018 vs 2015  ' + ('▼ Down' if amounts[-1] < amounts[0] else 'No decline'))
        assert history.splitlines() == lines, (key,history,lines)
    print([r for r in rows if r[0]=='Central' and (r[5] or r[2]=='Bookcases' and r[3]=='2018')])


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
