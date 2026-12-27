"""Check native workbook structure, packaged data and frozen REST captures separately."""
import csv
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from lxml import etree as ET
from cwtwb.validator import validate_against_schema
from math import isclose
from collections import defaultdict
from datetime import date,timedelta
from zipfile import ZipFile
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUT = CASE / 'outputs'
PACKAGE = OUT / 'replicated-workbook.twbx'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, = lock['extracted_data']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        schema = validate_against_schema(root)
        assert not schema.errors, schema.errors[:3]
        assert root.find('dashboards/dashboard') is not None
        assert root.find('worksheets/worksheet') is not None
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

def query(db, expression):
    return db.execute_list_query(expression.replace('@table', '"Extract"."Extract"'))


def marks(root, *kinds):
    present = set(root.xpath('//worksheets/worksheet//mark/@class'))
    assert set(kinds) <= present, present


def controls(root, *fields):
    assert len(root.xpath('//dashboard//zone[@type-v2="paramctrl"]')) >= len(fields)
    for field in fields:
        assert root.xpath('//datasource[@name="Parameters"]/column[@caption=$p or @name=$n]', p=field, n='['+field+']'), field


def business(root,raw,built):
    marks(root,'Circle','Text','Line')
    assert 'on-hover' in ET.tostring(root,encoding='unicode')
    controls(root,'Set Max Order Date')
    panes=root.xpath('//worksheets/worksheet[@name="Months"]/table/panes/pane')
    chooser=root.xpath('//datasource[@name="Parameters"]/column[@caption="Set Max Order Date"]')[0]
    assert chooser.get('param-domain-type')=='list'
    members=chooser.xpath('members/member/@value')
    assert members==['#'+(date(2014,1,3)+timedelta(days=i)).isoformat()+'#' for i in range(1458)]
    assert len(panes)==2
    for pane,kind in zip(panes,['Line','Circle']):
        assert pane.find('mark').get('class')==kind
        assert len(pane.findall('encodings/text'))==1
        assert pane.xpath('style/style-rule[@element="cell"]/format[@attr="text-align"]/@value')==['right' if kind=='Line' else 'left']
    assert panes[0].find('encodings/path') is not None
    orders=query(raw,'SELECT "Order Date","Sub-Category","Sales" FROM @table')
    counts=defaultdict(int)
    for date0,sub,period,value,change,rank,pr,cur,key,caption in query(built,'SELECT * FROM @table'):
        if period=='Most Recent Month':
            counts['left' if change<0 else 'right']+=1
        else:
            counts['hidden']+=1
    assert min(counts[x] for x in ['left','right','hidden'])>0
    print(dict(counts))
    for y,m,limit in [(2017,3,13),(2017,6,15),(2016,3,31),(2017,12,30)]:
        months=defaultdict(lambda:[0.,0.])
        for d,s,v in orders:
            if d.year==y and d.month in (m-1,m) and d.day<=limit:
                months[s][int(d.month==m)]+=v
        rec=query(built,f"""SELECT * FROM @table WHERE "Cutoff"=DATE '{y}-{m:02}-{limit:02}'""")
        assert len(rec)==sum(bool(v) for pair in months.values() for v in pair)
        for _,sub,month,value,change,rank,a,b,key,caption in rec:
            assert key==sub+' / '+month
            assert caption==f'${value:,.0f}'
            p,q=months[sub]
            assert isclose(q if month.startswith('Most') else p,value)
            assert isclose(q/p-1 if p and q else 0.,change)
            assert rank.is_integer() and -17<=rank<=-1
        print(a,b,len(rec))
        if limit==13:
            p,q=months['Fasteners']
            assert round((q/p-1)*100,1)==-63.2
            p,q=months['Supplies']
            assert round((q/p-1)*100,1)==5253.6


if __name__ == '__main__':
    verify()
