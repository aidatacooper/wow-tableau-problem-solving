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
    from calendar import monthrange
    marks(root,'Bar')
    assert len(root.xpath('//computed-sort'))==1
    assert len(root.findall('worksheets/worksheet'))==1
    assert not root.xpath('//dashboard//zone[@is-floating="true"]')
    size=root.find('dashboards/dashboard/size')
    assert size.get('maxwidth')=='700' and size.get('maxheight')=='600'
    params={v.get('caption'):v.xpath('members/member/@value')for v in root.xpath('//datasource[@name="Parameters"]/column')}
    assert params['Select End Date']==['#'+str(date(2017,1,1)+timedelta(days=i))+'#' for i in range(365)]
    assert list(map(int,params['Select Number of Periods']))==list(range(1,13))
    assert [s.strip('"')for s in params['Select Period Type']]==['Day','Week','Month']
    controls(root,'Select End Date','Select Period Type','Select Number of Periods')
    data=query(raw,'SELECT "Sub-Category","Order Date","Sales" FROM @table')
    records=query(built,'SELECT * FROM @table')
    assert len(records)==(365+53+13)*12*17
    # Validate cross-year, month-end, complete-week and one-day cutoffs against the detail rows.
    for ref,unit,count,start,end in [
          (date(2017,6,28),'Month',6,date(2016,12,1),date(2017,5,31)),
          (date(2017,5,12),'Month',1,date(2017,4,1),date(2017,4,30)),
          (date(2017,12,31),'Month',12,date(2017,1,1),date(2017,12,31)),
          (date(2017,6,28),'Week',1,date(2017,6,18),date(2017,6,24)),
          (date(2017,1,1),'Day',1,date(2017,1,1),date(2017,1,1))]:
        expected=defaultdict(float)
        for sub,dt,sale in data:
            d=date(dt.year,dt.month,dt.day)
            for offset in (0,1):
                if start.replace(year=start.year-offset)<=d<=end.replace(year=end.year-offset):
                    expected[sub,offset]+=sale
        key=(ref.year,ref.month,ref.day)
        hits=0
        for lo,hi,u,n,span,sub,sales,prior,gap,up,down,pos in records:
            if (u,n)!=(unit,count) or not ((lo.year,lo.month,lo.day)<=key<=(hi.year,hi.month,hi.day)):
                continue
            hits+=1
            assert isclose(sales,expected[sub,0],abs_tol=.00001)
            assert isclose(prior,expected[sub,1],abs_tol=.00001)
            assert isclose(gap,abs(sales-prior)) and bool(up)==(sales>prior) and bool(down)==(sales<prior)
            if sub=='Phones':
                print(span,sales,prior,gap)
                if count==6:
                    assert round(sales)==41077 and round(gap)==4277
        assert hits==17


if __name__ == '__main__':
    verify()
