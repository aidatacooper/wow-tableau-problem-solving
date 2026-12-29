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


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Daily Sales']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 2
    data = root.findall("datasources/datasource")
    field = "Order Date"
    # The primary data source can share the field caption with a blended source.
    refs = []
    for source in data:
        for col in source.findall("column"):
            if (col.get("caption") or col.get("name").strip("[]")) != field:
                continue
            key = col.get("name")[1:-1]
            prefix = f"[{source.get('name')}]."
            exact = f"{prefix}[none:{key}:qk]"
            if table.findtext("cols") == exact:
                assert col.get("datatype") in ("date", "datetime")
                refs.append((source.get("name"), key, exact))
    assert len(refs) == 1, refs
    source, key, exact = refs[0]
    instances = table.findall(f"view/datasource-dependencies[@datasource='{source}']/column-instance")
    bindings = {
        f"[{source}].{i.get('name')}": i.get("derivation")
        for i in instances if i.get("column") == f"[{key}]" and i.get("type") == "quantitative"
    }
    assert bindings[exact] == "None"
    ref = f"[{source}].[min:{key}:qk]"
    assert bindings[ref] == "Min"
    for pane in panes:
        assert ref in [e.get("column") for e in pane.findall("encodings/tooltip")]
        runs = pane.findall("customized-tooltip/formatted-text/run")
        dates = [r.text for r in runs if r.text and r.text.startswith("<[") and f":{key}:" in r.text]
        assert dates == [f"<{ref}>"], dates


def verify():
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
    source=BUILD['source']()
    output=BUILD['OUTPUT']
    root=load_workbook_root(output)
    xsd=validate_against_schema(root)
    assert xsd.schema_available and not xsd.errors,xsd.errors
    assert root.find(f'./dashboards/dashboard[@name="{BUILD["DASHBOARD"]}"]') is not None
    assert all(root.find(f'./worksheets/worksheet[@name="{dest}"]') is not None for _,_,dest in BUILD['VIEWS'])
    with ZipFile(output) as bundle:
        assert bundle.testzip() is None
        model=read_model(bundle)
    result=expected(source,model,root)
    return {'sha256':sha256(output.read_bytes()).hexdigest(),'tableau_xsd':'passed','expected':result,'acceptance':{'locked-values-and-structure':'passed'}}


from calendar import monthrange
from datetime import date, timedelta
from math import fsum


def expected(source,model,root):
    records=query(source,f'SELECT "Order Date","Segment","Sales" FROM {EXTRACT}')
    assert len(records)==10194 and all(all(value is not None for value in row) for row in records)
    params={col.get('caption'):col.get('value') for col in root.xpath('./datasources/datasource[@name="Parameters"]/column')}
    assert params=={'Base Date':'#2025-09-21#','Weeks for the Expected Range':'8'},params
    columns={col.get('caption'):col for col in root.xpath('./datasources/datasource/column[calculation]')}
    calculations={name:col.find('calculation').get('formula') for name,col in columns.items()}
    gp="SUM([Sales]),ATTR([Order Date]),ATTR(STR(DATEPART('weekday',[Order Date])))"
    for name,level in [('P25','0.25'),('P75','0.75')]:
        assert calculations[name]==f'MODEL_QUANTILE("model=gp",{level},{gp})'
    assert 'LOOKUP' in calculations['Visible Days'] and 'ISNULL' in calculations['Range Status']
    assert [w.get('name') for w in root.xpath('./worksheets/worksheet')]==['Sales KPI','Daily Sales','Segment Change']
    assert set(root.xpath('./dashboards/dashboard/zones//zone[@name]/@name'))=={'Sales KPI','Daily Sales','Segment Change'}
    line=root.xpath('./worksheets/worksheet[@name="Daily Sales"]')[0]
    assert line.xpath('.//mark/@class')==['Line','Area']
    area=line.xpath('.//pane[mark/@class="Area"]')[0]
    assert area.xpath('./view/breakdown/@value')==['off']
    assert area.xpath('./style/style-rule/format[@attr="mark-transparency"]/@value')==['255']
    quantiles=[columns[name].get('name').strip('[]') for name in ('P25','P75')]
    members=line.xpath('.//manual-sort[contains(@column,"Measure Names")]/dictionary/bucket/text()')
    assert [ref.split(':')[1] for ref in members]==quantiles
    palette=root.xpath('./datasources/datasource/style/style-rule/encoding[@field="[:Measure Names]"]/map')
    colors={node.findtext('bucket'):node.get('to') for node in palette}
    assert [colors[ref] for ref in members]==['#ffffff','#c7e4e0']
    kpi=root.find('./worksheets/worksheet[@name="Sales KPI"]')
    zone, = root.xpath('./dashboards/dashboard/zones//zone[@name="Sales KPI"]')
    assert (zone.get('fixed-size'), zone.get('is-fixed'), zone.get('show-title', 'true')) == ('139', 'true', 'true')
    assert zone.find('layout-cache').attrib == {'type-h': 'scalable', 'type-w': 'scalable'}
    assert kpi.xpath('./layout-options/title/formatted-text/run/text()') == ['Month to Date\n', 'Superstore Sales']
    pane, = kpi.xpath('./table/panes/pane')
    assert pane.find('mark').get('class') == 'Shape'
    mark = {f.get('attr'): f.get('value') for f in pane.xpath('style/style-rule[@element="mark"]/format')}
    assert mark['mark-transparency'] == '0' and mark['mark-labels-show'] == 'true'
    runs = pane.xpath('./customized-label/formatted-text/run')
    assert len(runs) == 6 and [runs[i].text for i in (1, 3, 5)] == ['Æ\n', ' (', ') vs. prior period']
    assert (runs[0].get('fontsize'), runs[0].get('bold')) == ('18', 'true')
    field_refs = [runs[i].text.removeprefix('<').removesuffix('>') for i in (0, 2, 4)]
    assert set(pane.xpath('encodings/text/@column')) == set(field_refs)
    names = ['Current MTD', 'MTD Change Percent', 'MTD Change']
    formats = ['n"$"#,##0;-"$"#,##0', '*+0.0%;-0.0%;0%', '*+"$"#,##0;-"$"#,##0']
    for name, ref, fmt in zip(names, field_refs, formats, strict=True):
        ci, = kpi.xpath('./table/view/datasource-dependencies/column-instance[@name=$name]', name=ref.rsplit('].', 1)[1])
        assert ci.get('column') == columns[name].get('name') and columns[name].get('default-format') == fmt
    bars=root.find('./worksheets/worksheet[@name="Segment Change"]')
    sort,=bars.xpath('./table/view/shelf-sorts/shelf-sort-v2')
    assert sort.get('direction')=='DESC' and sort.get('dimension-to-sort').endswith('[none:Segment:nk]')
    assert sort.get('measure-to-sort-by').split(':')[1]==columns['MTD Change'].get('name').strip('[]')
    assert len(line.xpath('.//reference-line[not(@paired-id)]'))==3
    assert len(line.xpath('./table/view/filter/groupfilter[@member="true"]'))==2
    for worksheet in root.xpath('./worksheets/worksheet'):
        instances = {f"[{dep.get('datasource')}].{ci.get('name')}" for dep in worksheet.xpath('./table/view/datasource-dependencies')
                     for ci in dep.findall('column-instance')}
        for mark in worksheet.xpath('./table/panes/pane/encodings/*[@column]'):
            ref = mark.get('column')
            assert ref in instances or ref.rsplit('].', 1)[-1] in ('[:Measure Names]', '[Multiple Values]'), (worksheet.get('name'), ref)
        if worksheet.get('name') == 'Daily Sales':
            for pane in worksheet.xpath('./table/panes/pane'):
                runs = pane.xpath('./customized-tooltip/formatted-text/run/text()')
                assert len(runs) == 4 and 'Actual Sales' in runs[2]
                date_ref, sales_ref = (runs[index].removeprefix('<').removesuffix('>') for index in (0, 3))
                assert date_ref in instances and date_ref.endswith(':Order Date:qk]')
                assert sales_ref in instances and sales_ref.endswith('[sum:Sales:qk]')
    vals=defaultdict(list)
    for day,segment,sales in records:
        vals[date.fromisoformat(str(day)),segment].append(sales)
    daily={d:fsum(x for (day,_),rows in vals.items() if day==d for x in rows) for d in {dt for dt,_ in vals}}
    segments=sorted({segment for _,segment in vals})
    def scenario(base,weeks):
        start=base.replace(day=1)
        prev_last=start-timedelta(days=1)
        prev_start=prev_last.replace(day=1)
        prev_end=prev_last.replace(day=min(prev_last.day,base.day))
        model_start=base-timedelta(weeks=weeks)
        training={str(d):daily[d] for d in sorted(daily) if model_start<=d<=base}
        visible={str(d):daily[d] for d in sorted(daily) if start<=d<=base}
        def sales(segment,low,high):
            rows=[x for (d,s),values in vals.items() if s==segment and low<=d<=high for x in values]
            return fsum(rows) if rows else None
        by_segment={}
        for segment in segments:
            current=sales(segment,start,base); prior=sales(segment,prev_start,prev_end)
            diff=(current or 0)-(prior or 0)
            by_segment[segment]=dict(current=current,prior=prior,difference=diff,change_fraction=diff/prior if prior else None)
        current=fsum(v['current'] or 0 for v in by_segment.values()); prior=fsum(v['prior'] or 0 for v in by_segment.values())
        return dict(base=str(base),weeks=weeks,month_start=str(start),month_end=str(base.replace(day=monthrange(base.year,base.month)[1])),
                    previous_end=str(prev_end),current=current,prior=prior,change_fraction=(current-prior)/prior if prior else None,
                    change_usd=current-prior,base_day_sales=daily.get(base),by_segment=by_segment,
                    segment_order=sorted(by_segment,key=lambda segment: (-by_segment[segment]['difference'],segment)),daily=visible,training=training)
    default=scenario(date(2025,9,21),8)
    assert len(default['daily'])==20 and len(default['training'])==53
    assert default['segment_order']==['Home Office','Consumer','Corporate']
    return {'source_rows':len(records),'source_daily_keys':len(daily),'units':'USD; MoM fraction; calendar days','missing_day':'no mark',
            'default':default,'edge_cases':[scenario(date(2025,3,31),5),scenario(date(2025,9,1),15),scenario(date(2025,12,31),8)],
            'gp_results':'Tableau runtime pending'}


if __name__=='__main__':
    print(json.dumps(verify(),ensure_ascii=False,default=str))
