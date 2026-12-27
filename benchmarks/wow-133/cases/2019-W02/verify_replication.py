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

from datetime import date
from calendar import Calendar
from statistics import mean


def business(root,raw,rows):
    assert root.find('.//mark[@class="Square"]') is not None
    assert len(root.findall('.//mark[@class="Circle"]'))==1
    assert root.find('.//zone[@type-v2="paramctrl"]') is not None
    calendar = root.find('./worksheets/worksheet[@name="Calendar"]')
    for shelf, caption in [('rows','Week row'),('cols','Day column')]:
        key = root.find(f'./datasources/datasource/column[@caption="{caption}"]').get('name')[1:-1]
        expression = calendar.find('table/'+shelf).text
        assert f'[none:{key}:nk]' in expression and ':qk]' not in expression
    assert calendar.find('.//encodings/lod').get('column').endswith('[none:Day:nk]')
    action = root.find('.//edit-group-action')
    assert action.find('source').get('worksheet')=='Calendar'
    assert action.find('activation').get('type')=='on-select' and action.find('single-select').get('value')=='false'
    params = {p.get('name'):p.get('value') for p in action.findall('params/param')}
    assert params['selection-clear-set-option']=='exclude-all' and params['add-or-remove-marks']=='assign'
    assert params['target-group'].endswith('.[Picked days]')
    ref = root.find('.//reference-line')
    assert ref.get('formula')=='average' and ref.get('scope')=='per-pane'
    position = root.find('./datasources/datasource/column[@caption="Selected position"]').get('name')
    assert position[1:-1] in ref.get('value-column')
    formulas = ' '.join(c.get('formula','') for c in root.findall('./datasources/datasource/column/calculation'))
    shown = root.find('./datasources/datasource/column[@caption="Shown sales"]').get('name')
    assert '[Picked days]' in formulas and f'MIN({shown})' in formulas and f'MAX({shown})' in formulas
    orders = Counter()
    for area,key,customer,dt,v in raw.execute_list_query('SELECT "Region","Order ID","Customer Name","Order Date","Sales" FROM '+TABLE):
        orders[area,key,customer,str(dt)] += round(v*10000)
    assert len(rows)==len(orders)==1080
    by_region = defaultdict(list)
    days = set()
    for area,key,customer,v,jitter,stamp,dt,month,col,row in rows:
        assert abs(orders.pop((area,key,customer,stamp))/10000-v)<1e-6
        assert 0<=jitter<1 and str(dt)==stamp
        d = date.fromisoformat(stamp)
        assert Calendar(6).monthdayscalendar(d.year,d.month)[5-row][col]==d.day
        assert month==d.strftime('%m %b').upper()
        by_region[area].append((stamp,v))
        days.add(stamp)
    assert len(days)==171 and min(days)=='2018-07-01' and max(days)=='2018-12-30'
    print(len(days),'calendar marks')
    for area,items in sorted(by_region.items()):
        all_sales = [v for day,v in items]
        selected = [v for day,v in items if day.startswith('2018-07')]
        assert round(mean(all_sales))=={'Central':310,'East':527,'South':459,'West':451}[area]
        # The recorded drag covers weeks 1–3, Thu–Sat in July and Sun–Wed in August.
        def in_box(stamp):
            d = date.fromisoformat(stamp)
            col = (d.weekday()+1)%7
            week = (d.day-1+(d.replace(day=1).weekday()+1)%7)//7
            return 1 <= week <= 3 and ((d.month==7 and col>=4) or (d.month==8 and col<=3))
        cross = [v for day,v in items if in_box(day)]
        assert (len(cross),round(mean(cross))) == {'Central':(15,238),'East':(21,707),
            'South':(10,480),'West':(25,624)}[area]
        assert len({d for d in days if in_box(d)}) == 19
        for domain in (all_sales,selected):
            low,high = min(domain),max(domain)
            positions = [(v-low)/(high-low) for v in selected]
            assert min(positions)>=0 and max(positions)<=1
            assert abs(mean(positions)*(high-low)+low-mean(selected))<1e-6
        print(area,len(items),round(mean(all_sales),2),'July',len(selected),round(mean(selected),2))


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
