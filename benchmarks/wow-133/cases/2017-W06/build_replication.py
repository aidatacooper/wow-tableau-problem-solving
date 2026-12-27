"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color,bold=size>=18)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def select(e, name, options, default):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=options)


def gate(e, name, condition):
    e.add_calculated_field(name, f'IF {condition} THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column=name, values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


def heading(e, expr):
    e.add_calculated_field('Heading', expr, datatype='string', role='dimension')
    e.add_worksheet('Heading')
    e.configure_chart('Heading', mark_type='Text', label='Heading')
    e.configure_worksheet_style('Heading', disable_tooltip=True,
                                pane_cell_style={'font-size':'15','text-align':'left'})


def sync(first, second, shelf='rows'):
    return dict(encodings=[dict(field=first,scope=shelf,**{'class':'0','range-type':'fixed','min':-1,'max':1,'type':'space','attr':'space','field-type':'quantitative'}),dict(field=second, scope=shelf, synchronized='true',
                                fold='true', **{'class':'0'})],
                per_field=[dict(field=second, scope=shelf, attr='display', value='false')])


W, H, DASH = 1000, 800, 'Population projection'


def model(hp, db, target):
    counts = {(age,yr,g):cnt for age,yr,g,cnt in db.execute_list_query(f"""SELECT "AGE GROUP","Year","Gender",COUNT(*) FROM {TABLE} WHERE "Year">2014 AND "AGE GROUP"<>'All ages' AND "Local Authority Name"<>'England' GROUP BY 1,2,3""")}
    # Input values are thousands of people in tenths. Accumulate integer headcounts.
    delta, = db.execute_list_query(f'''SELECT max(abs("Population Estimate"*10-round("Population Estimate"*10))) FROM {TABLE}''')[0]
    if delta != 0: raise ValueError('Population source precision has changed')
    authorities = set()
    records = []
    sql = f'''WITH totals AS (
        SELECT "Local Authority Name" AS area,"AGE GROUP" AS age,"Year" AS yr,
               SUM(CASE WHEN "Gender"='Male' THEN CAST(ROUND("Population Estimate"*1000) AS BIGINT) ELSE 0 END) AS men,
               SUM(CASE WHEN "Gender"='Female' THEN CAST(ROUND("Population Estimate"*1000) AS BIGINT) ELSE 0 END) AS women
        FROM {TABLE} WHERE "Year">2014 AND "AGE GROUP"<>'All ages' AND "Local Authority Name"<>'England'
        GROUP BY 1,2,3)
    SELECT area,age,yr,men,women,SUM(men) OVER(PARTITION BY yr,age),SUM(women) OVER(PARTITION BY yr,age)
    FROM totals ORDER BY area,age,yr'''
    for area,age,year,men,women,nm,nw in db.execute_list_query(sql):
        men,women,nm,nw=map(int,(men,women,nm,nw))
        authorities.add(area)
        for sex,local,national,sign in [('Male',men,nm,-1),('Female',women,nw,1)]:
            pct = local/(men+women) if men+women else None
            benchmark = national/(nm+nw)
            records.append((area,('0'+age) if age in ['0-4','5-9'] else age,str(year),
                str((year-2015)//5+1),str((year-2015)%5+1),sex,sign*pct if pct is not None else None,
                sign*benchmark,pct,benchmark,str(year) if age=='0-4' and sex=='Male' else None,local/1000,national/1000,float(men),float(women),nm/counts[age,year,'Male'],nw/counts[age,year,'Female']))
    extract(hp,target,[('Authority','s'),('Age','s'),('Projection','s'),('Band','s'),('Panel','s'),
                       ('Gender','s'),('Local','n'),('Benchmark','n'),('Share','n'),('Average','n'),
                       ('Year label','s'),('Local estimate','n'),('National estimate','n'),('Men','n'),('Women','n'),('Male avg','n'),('Female avg','n')],records)
    return sorted(authorities)


def render(e,areas):
    name='Population butterfly'
    select(e,'Select Local Authority',areas,'Greater Manchester')
    f=gate(e,'Visible','[Authority]=[Parameters].[Select Local Authority]')
    e.add_calculated_field('Age label',"IF LEFT([Age],1)='0' THEN MID([Age],2) ELSE [Age] END",datatype='string',role='dimension')
    e.add_calculated_field('Period age','[Projection]+CHAR(10)+[Age label]',datatype='string',role='dimension')
    e.add_calculated_field('Age group',"IF LEFT([Age],1)='0' THEN ' '+MID([Age],2) ELSE [Age] END",datatype='string',role='dimension')
    for value in ('Men','Women','Male avg','Female avg'):
        e.set_field_format(value,'n#,##0')
    for first,second,key in [('Men','Women','Males'),('Women','Men','Females'),('Male avg','Female avg','National males'),('Female avg','Male avg','National females')]:
        e.add_calculated_field(key+' pct',f'IF [{first}]+[{second}]>0 THEN [{first}]/([{first}]+[{second}]) END',default_format='p0%' if key=='Females' else 'p0.0%')
    e.add_calculated_field('Local split',"IF [Gender]='Male' THEN -[Males pct] ELSE [Females pct] END",default_format='c0%;0%;0%')
    e.add_calculated_field('National split',"IF [Gender]='Male' THEN -[National males pct] ELSE [National females pct] END",default_format='c0%;0%;0%')
    e.add_calculated_field('Zero','0.0')
    a,b='AVG(Local split)','AVG(National split)'
    tools=['Projection','MIN(Zero)','ATTR(Period age)']+['MIN('+k+')' for k in ['Women','Females pct','Men','Males pct','Female avg','National females pct','Male avg','National males pct']]
    e.add_worksheet(name)
    e.set_datasource_color_palette('Gender',{'Male':'#BBAEAA','Female':'#BBAEAA'})
    e.configure_layered_chart(name,columns=['Panel',a,b],rows=['Band','Age group'],filters=f,axis_shelf='cols',panes=[
        dict(axis=a,mark_type='Bar',color='Gender',tooltip=tools+['ATTR(Age label)'],mark_style={'size':'1.49','mark-transparency':'247'}),
        dict(axis=b,mark_type='Line',detail='Gender',label='ATTR(Year label)',tooltip=tools+['ATTR(Age label)'],mark_style={'mark-color':'#141414','size':'0.71','mark-labels-show':'true','mark-labels-mode':'all','mark-labels-cull':'false'})])
    for j in [0,1]:
        tpl=[dict(field='ATTR(Period age)',bold=True)]
        for nm,k,z in [('Females','Women','Females'),('National avg females','Female avg','National females'),('Males','Men','Males'),('National avg males','Male avg','National males')]:
            tpl.extend([dict(text='\n'+nm+': '),dict(field='MIN('+k+')',bold=True),dict(text=' ('),dict(field='MIN('+z+' pct)',bold=True),dict(text=')')])
        e.configure_custom_tooltip(name,tpl,pane_index=j)
    r=e.add_reference_line(name,axis_field=a,value_field='MIN(Zero)',formula='min',scope='per-pane',label_type='none',tooltip='')
    e.configure_reference_line_style(name,r.split("'")[1],{'stroke-color':'#555555','line-pattern-only':'dashed','stroke-size':'1'})
    axes=sync(a,b,'cols')
    axes['encodings'].append({'field':a,'scope':'cols','type':'space','attr':'space','field-type':'quantitative','class':'0','major-origin':'0','major-spacing':'0.5'})
    axes['per_field'].append(dict(field=a,scope='cols',attr='title',value=''))
    f0=[dict(field=k,attr='display',value='false') for k in ('Panel','Band')]
    for fld,sz in [('Age group','5'),(a,'8')]:
        for key,value in [('font-family','Tableau Book'),('font-size',sz),('color','#333333')]:f0.append(dict(field=fld,attr=key,value=value))
    e.configure_worksheet_style(name,hide_sort_controls=True,hide_row_field_labels=True,hide_col_field_labels=True,hide_zeroline=True,hide_gridlines=True,axis_style=axes,label_formats=f0,header_formats=[dict(field='Age group',attr='width',value='40'),dict(field=a,attr='height',value='28')],
        table_dividers=[dict(scope='rows',line_pattern_only='dotted',line_visibility='on',stroke_color='#555555',div_level='1'),dict(scope='cols',line_pattern_only='dashed',line_visibility='on',stroke_color='#555555',div_level='1')],
        panes_style=[{},dict(datalabel_style={'color':'#111111','font-family':'Tableau Bold','font-weight':'bold','font-size':'9','text-align':'right','vertical-align':'center'})])
    children=[text(' ',0,0,W,H,1),zone('text',2,1,768,51,runs=[dict(text='How will the UK population change by 2039?',font_name='Tableau Bold',font_alignment='0',font_color='#343434',bold=True,font_size=17)]),
        zone('text',5,54,795,42,runs=[dict(font_size=15,bold=True,font_alignment='0',font_name='Tableau Bold',font_color=c,**kw) for kw,c in [(dict(text='Population projection for '),'#6A6A6A'),(dict(parameter='Select Local Authority'),'#EE8627'),(dict(text=' vs national average'),'#111111')]]),
        control('Select Local Authority',786,6,202),sheet(name,47,99,938,664)]
    for i in range(5):
        children.extend([text('Male %',88+179*i,761,90,30,9),text('Female %',178+179*i,761,90,30,9)])
    dashboard(e,children)


if __name__ == "__main__":
    build()
