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
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


def params(e, choices):
    for name, options in choices.items():
        e.add_parameter(name, datatype='string', default_value=options[0],
                        domain_type='list', allowed_values=options)


def dim(e, name, expr):
    e.add_calculated_field(name, expr, datatype='string', role='dimension')


def ctrl(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def sql(db, query):
    return db.execute_list_query(query.replace('@', '"Extract"."Extract"'))


def table(hp, target, fields, records):
    extract(hp, target, [v.rsplit(':', 1) for v in fields.split('|')], records)


def present(e, name, heading, caption, controls=(), top=92):
    dashboard(e, [text(heading, 18, 8, W-32, 42, 19),
                  text(caption, 20, 53, W-36, 32, 11, '#4a6378'),
                  *controls, sheet(name, 12, top, W-24, H-top-12)])

W,H,DASH=375,667,'Stock portfolio'

def model(hp,db,target):
    values=defaultdict(list)
    for d,f,v,s in sql(db,'select * from @'):
        values[s].append((date(d.year,d.month,d.day),f,v))
    rows=[]
    for s,obs in values.items():
        last=max(d for d,f,v in obs)
        start=last-timedelta(days=51*7+(last.weekday()+1)%7)
        lo=min(v for d,f,v in obs if d>=start and f=='Low')
        hi=max(v for d,f,v in obs if d>=start and f=='High')
        close=next(v for d,f,v in obs if d==last and f=='Close')
        rows.append((s,lo,hi,close,(close-lo)/(hi-lo),1.,f'${close:,.2f}',f'${lo:,.2f}',f'${hi:,.2f}'))
    global stocks
    stocks=sorted(rows)
    table(hp,target,'Symbol:s|Low:n|High:n|Close price:n|Position:n|Span:n|Price:s|Floor:s|Ceiling:s',rows)

def render(e):
    cream='#FEFAF1';blue='#4E79A7';grey='#898989';charcoal='#252525'
    n='52-week trading range'
    a='MIN(Span)';b='MIN(Position)'
    e.add_worksheet(n)
    tip=['ATTR(Floor)','ATTR(Ceiling)','MIN(Low)','MIN(High)','MIN(Close price)']
    for f in ('Low','High','Close price'):e.set_field_format(f,'c"$"#,##0.00')
    e.configure_layered_chart(n,columns=[a,b],rows=['Symbol','Price'],axis_shelf='cols',panes=[
        dict(axis=a,mark_type='Bar',tooltip=tip,mark_style={'mark-color':'#E6E6E6','has-stroke':'false','size':'0.633'}),
        dict(axis=b,mark_type='Circle',tooltip=tip,mark_style={'mark-color':blue,'size':'1.89','has-stroke':'false'})])
    for pane in range(2):
        e.configure_custom_tooltip(n,[dict(field='Symbol',bold=True,fontsize=11)]+[r for key,f in [('Price','Price'),('52-Week Low','ATTR(Floor)'),('52-Week High','ATTR(Ceiling)')] for r in (dict(text='\n'+key+':\t',fontcolor='#676767'),dict(field=f,bold=True))],pane_index=pane)
    axes=[{'attr':'space','class':'0','field':s,'field-type':'quantitative','min':'0.0','max':'1.0','type':'space','range-type':'fixed','scope':'cols'} for s in (a,b)]
    axes[-1].update(fold='true',synchronized='true')
    e.configure_worksheet_style(n,hide_row_field_labels=True,hide_col_field_labels=True,hide_sort_controls=True,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=True,background_color=cream,
        axis_style={'encodings':axes,'per_field':[dict(scope='cols',field=f,attr='display',value='false') for f in (a,b)]},
        header_formats=[dict(field=f,attr='width',value=str(w)) for f,w in [('Symbol',56),('Price',84)]],
        label_formats=[dict(field=f,attr=k,value=v) for f in ['Symbol','Price'] for k,v in [('text-align','center'),('font-size','9'),('color',blue if f=='Price' else '#727272'),('font-weight','normal')]])
    zero={'padding-left':'0','padding-right':'0','padding-top':'0','padding-bottom':'0'}
    def bar(x,y,w,h,color):
        return zone('empty',x,y,w,h,style={**zero,'background-color':color})
    def caption(s,x,y,w,h,pt=9,fg=grey,align='1',font='Tableau Book',bold=False):
        return zone('text',x,y,w,h,runs=[dict(text=s,font_size=pt,font_name=font,font_color=fg,font_alignment=align,bold=bold)],style=zero)
    zones=[bar(0,0,W,H,cream),caption('STOCK PORTFOLIO',3,7,369,66,28,grey,font='Tableau Light'),
       caption('52-Week',77,74,64,31,10),bar(149,84,2,13,charcoal),caption('Low',154,74,42,31,10,charcoal),
       caption('● Current Price',201,74,101,31,10,blue),caption('High',305,74,45,31,10,charcoal),bar(354,84,2,13,charcoal),
       caption('Symbol',14,107,56,22,9,charcoal),caption('Price',70,107,84,22,9,charcoal),zone('worksheet',14,128,346,474,name=n,show_title=False,fit='entire',style={**zero,'background-color':cream})]
    for j,(symbol,lo,hi,price,pos,span,close,floor,ceil) in enumerate(stocks):
        y=round(157.5+59.25*j)
        zones.extend([bar(154,y-10,3,19,charcoal),bar(357,y-10,3,19,charcoal),
             caption(floor,154,y+10,94,19,8,grey,'0'),caption(ceil,258,y+10,101,19,8,grey,'2')])
    zones.extend(bar(14,round(128+j*59.25),346,1,'#CCC9C6') for j in range(9))
    for title,source,x,w,align in [('DATA SOURCE:','Yahoo Finance',14,107,'0'),('INSPIRED BY:','@HighVizAbility',126,120,'1'),('DESIGNED BY:','@VizWizBI',249,111,'2')]:
        zones.extend([caption(title,x,611,w,21,8,'#646464',align,bold=True),caption(source,x,629,w,22,8,'#707070',align)])
    dashboard(e,zones)
    e.copy_default_device_layout(DASH,'Phone')

if __name__=='__main__':build()
