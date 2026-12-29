from collections import Counter, defaultdict
from hashlib import sha256
from math import isclose
from pathlib import Path
from runpy import run_path
from statistics import mean, median, stdev
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection

HERE = Path(__file__).resolve().parent
BUILD = run_path(str(HERE / 'build_replication.py'))
EXTRACT = '"Extract"."Extract"'


def query(path, sql):
    with BUILD['hyper']() as p, Connection(p.endpoint,path) as c:
        return c.execute_list_query(sql)


def read_model(bundle):
    member, = (name for name in bundle.namelist() if name.endswith('.hyper'))
    with TemporaryDirectory(dir=HERE/'outputs') as temp:
        path=Path(temp)/'verify.hyper'
        path.write_bytes(bundle.read(member))
        if 'model' not in BUILD:
            assert path.read_bytes() == BUILD['source']().read_bytes()
            return []
        return query(path,f'SELECT * FROM {EXTRACT}')


def verify():
    source=BUILD['source']()
    output=BUILD['OUTPUT']
    root=load_workbook_root(output)
    xsd=validate_against_schema(root)
    assert xsd.schema_available and not xsd.errors,xsd.errors
    assert root.find(f'./dashboards/dashboard[@name="{BUILD["DASHBOARD"]}"]') is not None
    assert all(root.find(f'./worksheets/worksheet[@name="{dest}"]') is not None for _,_,dest in BUILD['VIEWS'])
    with ZipFile(output) as bundle:
        model=read_model(bundle)
    animation = {sheet.get('name'): {item.get('attr'): item.get('value') for item in
                 sheet.xpath('./table/style/style-rule[@element="animation"]/format')}
                 for sheet in root.findall('worksheets/worksheet')}
    assert animation == {'Revenue Trend': {'animation-duration': '2'},
                         'Revenue Crosstab': {'animation-on': 'ao-off'}, 'Current Revenue': {'animation-on': 'ao-off'}}
    for flag in ('MarkAnimation', 'AnimationOnByDefault'):
        assert root.find(f'document-format-change-manifest/{flag}') is not None
    result=expected(source,model,root)
    result['animation_rules'] = animation
    return {'sha256':sha256(output.read_bytes()).hexdigest(),'tableau_xsd':'passed','expected':result,
            'acceptance':{'locked-values-and-structure':'passed'}}


def expected(source,model,root):
    raw=query(source,f'SELECT "Month_End","Year","Version","Region","Account","MTD_Value","YTD_Value" FROM {EXTRACT}')
    references={(end.month,year,version,region,account):(mtd,ytd) for end,year,version,region,account,mtd,ytd in raw}
    year=max(year for end,year,version,region,account,mtd,ytd in raw if version=='Actual' and mtd is not None)
    month=max(end.month for end,yr,version,region,account,mtd,ytd in raw if version=='Actual' and yr==year and mtd is not None)
    assert all((r[5],r[6])==references[tuple(r[:5])] for r in model)
    for r in model:
        assert tuple(r[7:9])==references.get((r[0],year,'Budget',r[3],r[4]),(None,None))
        assert tuple(r[9:11])==references.get((r[0],year-1,'Actual',r[3],r[4]),(None,None))
        assert r[11] == (r[0]==month and r[1]==year and r[2]=='Actual')
    default={}
    for period,index in [('MTD',0),('YTD',1)]:
        for scope in ('Actual','Budget','Prior'):
            row=references[month,year-(scope=='Prior'),'Budget' if scope=='Budget' else 'Actual','Superstore','Total Revenue']
            default[f'{period} {scope}']=row[index]
        actual=default[f'{period} Actual'];default[f'{period} vs Budget']=actual-default[f'{period} Budget'];default[f'{period} vs Prior']=actual-default[f'{period} Prior']
    trend=root.xpath('//worksheet[@name="Revenue Trend"]')[0]
    assert trend.xpath('.//format[@attr="mark-line-pattern"]/@value')==['dashed']
    assert len(trend.xpath('.//mark[@class="Line"]'))==2
    labels = trend.xpath('./table/panes/pane/encodings/text/@column')
    end_label, = trend.xpath('.//column[@caption="End Label"]')
    assert len(labels) == 2 and all(end_label.get('name')[1:-1] in ref for ref in labels)
    formula = end_label.find('calculation').get('formula')
    assert 'FIXED [Series],[Region],[Account]' in formula and '"Actual"' not in formula
    assert trend.xpath('.//column[@caption="Month Name"]/calculation[contains(@formula,"DATENAME")]')
    grid, = root.xpath('./worksheets/worksheet[@name="Revenue Crosstab"]')
    assert trend.findtext('table/cols') == grid.findtext('table/cols')
    assert grid.xpath('.//column[@caption="Revenue Millions"]/calculation[contains(@formula,"/ 1000000")]')
    trend_zone, grid_zone = (root.xpath('./dashboards//zone[@name=$name]', name=name)[0]
                             for name in ('Revenue Trend', 'Revenue Crosstab'))
    assert trend_zone.getparent() is grid_zone.getparent()
    assert [trend_zone.get(k) for k in ('x','w')] == [grid_zone.get(k) for k in ('x','w')]
    size, = root.xpath('./dashboards/dashboard/size')
    assert (size.get('maxwidth'), size.get('maxheight')) == ('1200', '800')
    based = {key for key in references if key[2] == 'Actual' or key[1:3] == (year, 'Budget')}
    assert len(model) == len(based) == len({tuple(r[:5]) for r in model})
    default_rows = [r for r in model if tuple(r[3:5]) == ('Superstore', 'Total Revenue')]
    assert len(default_rows)==48 and sum(r[5] is None for r in default_rows)==10
    end_months = {}
    for series in sorted({r[12] for r in default_rows}):
        ends = [max(r[0] for r in default_rows if r[12] == series and r[i] is not None) for i in (5,6)]
        assert ends[0] == ends[1] == (month if series == str(year) else 12)
        end_months[series] = ends[0]
    return {'series_keys':len(model),'default_series_months':len(default_rows),'default_null_months':10,
            'current_year':year,'current_month':month,'default':default,'series_end_months':end_months}


if __name__=='__main__':
    print(json.dumps(verify(),ensure_ascii=False,default=str))
