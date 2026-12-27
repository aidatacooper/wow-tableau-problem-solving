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
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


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


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


def sync(first, second, shelf='rows'):
    return dict(encodings=[dict(field=second, scope=shelf, synchronized='true',
                                fold='true', **{'class':'0'})],
                per_field=[dict(field=second, scope=shelf, attr='display', value='false')])


W, H, DASH = 875, 2150, 'The state of US jobs'


def model(hp, db, target):
    facts = db.execute_list_query(f'''SELECT "State", "Year", "Row", "Column",
        "Unemployed"/CAST("Civilian Labor Force Population" AS DOUBLE PRECISION),
        SUM("Unemployed") OVER(PARTITION BY "Year") /
        CAST(SUM("Civilian Labor Force Population") OVER(PARTITION BY "Year") AS DOUBLE PRECISION)
        FROM {TABLE}''')
    latest = max(row[1] for row in facts)
    records = []
    for state, year, row, col, rate, us in facts:
        if row is None:
            continue
        diff = rate-us
        records.append((state, date(year,1,1), f'{row:02}',str(col), rate, us, diff,
                        diff if year==latest else None, 0.1, state.upper() if year==1995 else None))
    extract(hp, target, [('State','s'),('Year','d'),('Band','s'),('Panel','s'),('Rate','n'),
                         ('National','n'),('Gap','n'),('Latest','n'),('Top','n'),('Nameplate','s')], records)
    return sorted((int(row[2]),int(row[3]),row[0]) for row in records if row[-1])


def render(e,names):
    e.add_calculated_field('Calendar year','YEAR([Year])')
    e.add_calculated_field('Period','STR(YEAR([Year]))',datatype='string',role='dimension')
    e.add_calculated_field('Gap text',"(IF [Gap]>=0 THEN '+' ELSE '-' END)+STR(INT(ROUND(ABS([Gap])*1000)/10))+'.'+STR(INT(ROUND(ABS([Gap])*1000))%10)+'%'",datatype='string',role='dimension')
    e.add_calculated_field('Sign',"IF [Latest]>0 THEN 'Above' ELSE 'Below' END",datatype='string',role='dimension')
    e.set_datasource_color_palette('Sign',{'Above':'#E65758','Below':'#66BCB3'})
    e.set_field_format('Calendar year','n0')
    for k in ['Rate','National']:e.set_field_format(k,'p0.0%')
    for k in ['Gap','Latest']:e.set_field_format(k,'c+0.0%;-0.0%;+0.0%')
    def label(s,x,y,w,h,size=9,c='#666666',align='0'):
        return zone('text',x,y,w,h,runs=[dict(text=s,font_name='Source Sans Pro',font_alignment=align,font_color=c,font_size=size)])
    z=[text(' ',0,0,W,H,1),label('The State of U.S. Jobs: 1976-2015',4,4,860,42,18,'#333333'),
       label('Percentage points below or above the national unemployment rate, by state.  Negative values represent unemployment rates that were lower — or better, from a jobs perspective — than the national rate.',5,42,865,39,10,'#858585')]
    a='AVG(Gap)';b='AVG(Latest)';x='MIN(Calendar year)'
    def space(field,scope,lo,hi,unit):
        return {'field':field,'scope':scope,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':lo,'max':hi,'major-origin':'0','major-spacing':str(unit)}
    e.add_calculated_field('Base','-0.117')
    e.add_calculated_field('Parity','0.0')
    for row,col,state in names:
        e.add_worksheet(state)
        tip=['AVG(Rate)','AVG(National)','ATTR(Gap text)']
        e.configure_layered_chart(state,columns=[x],rows=[a,b],filters=[dict(column='State',values=[state])],
            panes=[dict(axis=a,mark_type='Line',path='Period',tooltip=tip+['ATTR(State)','MIN(Base)','MIN(Parity)'],mark_style={'mark-color':'#333333','size':'0.24','mark-labels-show':'false'}),
                   dict(axis=b,mark_type='Circle',detail='Period',color='Sign',label=b,tooltip=tip+['ATTR(State)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false','size':'0.66'})])
        for j in [0,1]:
            e.configure_custom_tooltip(state,[dict(field='ATTR(State)',bold=True),dict(text='   ·   '),dict(field=x),dict(text='\nUnemployment rate: '),dict(field=tip[0]),dict(text='\nNational rate: '),dict(field=tip[1]),dict(text='\nState vs. national: '),dict(field=tip[2],bold=True)],pane_index=j)
        e.add_reference_band(state,axis_field=a,lower_value=0,upper_value=0.1,fill_color='#F7E6E2')
        for attr in ['Base','Parity']:
            r=e.add_reference_line(state,axis_field=a,value_field='MIN('+attr+')',formula='min',label_type='none',tooltip='')
            e.configure_reference_line_style(state,r.split("'")[1],{'stroke-color':'#B4B4B4' if attr=='Parity' else '#AAAAAA','line-pattern-only':'solid','stroke-size':'1'})
        ax=sync(a,b)
        ax['per_field']+=[dict(field=x,scope='cols',attr='stroke-color',value='#AAAAAA'),dict(field=x,scope='cols',attr='line-pattern',value='solid')]
        ax['encodings']=[space(x,'cols',1973,2018,10),space(a,'rows',-.12,.12,.05),dict(space(b,'rows',-.12,.12,.05),synchronized='true',fold='true')]
        ax['per_field']+=[dict(field=f,scope=sc,attr='title',value='') for f,sc in [(x,'cols'),(a,'rows')]]
        if col!=1:ax['per_field'].append(dict(field=a,scope='rows',attr='display',value='false'))
        unclutter(e,state,header_formats=[dict(field=a,attr='width',value='57')],axis_style=ax,hide_zeroline=False,hide_gridlines=False,
            gridline_style={sc:dict(line_visibility='on',stroke_color='#F1F1F1',line_pattern='solid',stroke_size='1') for sc in ['cols','rows']},
            label_formats=[dict(field=f,attr=k,value=v) for f in [x,a] for k,v in [('font-size','7'),('font-family','Source Sans Pro'),('color','#666666')]],
            panes_style=[{},dict(datalabel_style={'color-mode':'user','color':'#666666','vertical-align':'top','font-size':'8','font-family':'Source Sans Pro'})])
        top=87+(row-1)*201;left=66+(col-1)*164
        z.append(label(state.upper(),left-10,top,162,26,10,'#141414','1'))
        z.append(sheet(state,3 if col==1 else left,top+26,207 if col==1 else 144,161))
    z.extend([label('Notes: Viz excludes the District of Columbia. National comparison includes DC.\nData: U.S. Bureau of Labor Statistics',5,2090,487,56,8,'#939393'),
              label('Credit: Andy Kriebel / VizWiz.com\nInspired by: Matt Stiles / TheDailyViz.com',519,2090,350,56,8,'#818181','2')])
    dashboard(e,z)


if __name__ == "__main__":
    build()
