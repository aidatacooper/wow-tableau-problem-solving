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

W,H,DASH=1200,650,'Brand ranking'

def model(hp,db,target):
    t=sql(db,'select "Brand","Value" from @ order by 2 desc,1')
    records=[]
    for j,(brand,v) in enumerate(t):
        k=(j//20)*20
        records.append((str(j).zfill(2),str(j%20).zfill(2),str(k//20+1),brand,v/1e9,f'#{j+1}   {brand}',f'${v/1e6:,.0f}M',f'#{j+1}','         #'+str(k+1)+' - '+str(k+20)))
    table(hp,target,'Key:s|Row:s|Panel:s|Brand:s|Billions:n|Rank and brand:s|Value:s|Rank:s|Group:s',records)

def render(e):
    n='Global brands'
    e.add_worksheet(n)
    e.add_calculated_field('Rank point','-29.5')
    e.set_field_format('Billions','c"£"#,##0"B"')
    a,b='AVG(Billions)','MIN(Rank point)'
    e.add_calculated_field('Baseline','0.0')
    tools=['ATTR(Value)','ATTR(Brand)','MIN(Baseline)']
    e.configure_layered_chart(n,columns=['Group',a,b],rows=['Row'],axis_shelf='cols',panes=[
        dict(axis=a,mark_type='Bar',detail='Key',label='Brand',tooltip=tools,mark_style={'mark-color':'#E6E6E6','has-stroke':'false','size':'1.648','mark-labels-show':'true','mark-labels-cull':'false'}),
        dict(axis=b,mark_type='GanttBar',detail='Brand',label='Rank',tooltip=tools,mark_style={'size':'0.01','mark-transparency':'0','has-stroke':'false','mark-labels-show':'true','mark-labels-cull':'false'})])
    for j in range(2):
        e.configure_custom_tooltip(n,[dict(field='ATTR(Brand)',bold=True),dict(text='\n2017 Value: '),dict(field='ATTR(Value)',bold=True)],pane_index=j)
    scale={'encodings':[{'field':k,'scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-44.2,'max':261.5,'major-origin':'0','major-spacing':'100',**({'fold':'true','synchronized':'true'} if k==b else {})} for k in [a,b]],
        'per_field':[dict(field=a,scope='cols',attr='title',value=''),dict(field=b,scope='cols',attr='display',value='false'),dict(scope='cols',attr='line-visibility',value='on'),dict(scope='cols',attr='line-pattern-only',value='solid'),dict(scope='cols',attr='stroke-color',value='#555555')]}
    style=[dict(field='Group',attr=k,value=v) for k,v in [('text-align','left'),('font-weight','bold'),('vertical-align','center'),('font-family','Tableau Medium'),('font-size','14'),('color','#333333')]]
    e.configure_worksheet_style(n,hide_row_label='Row',hide_gridlines=True,hide_table_dividers=True,hide_zeroline=True,hide_sort_controls=True,hide_col_field_labels=True,hide_row_field_labels=True,
        axis_style=scale,header_formats=[dict(field='Group',attr='height',value='36')],label_formats=style+[dict(field=a,attr='text-format',value='c"£"#,##0"B"')],
        panes_style=[dict(datalabel_style={'text-align':align,'vertical-align':'center','font-size':size,'color-mode':'user','color':'#333333','font-family':'Tableau Book'}) for align,size in [('left','9'),('center','10')]])
    line=e.add_reference_line(n,axis_field=a,scope='per-pane',value_field='MIN(Baseline)',formula='min',label_type='none',tooltip='')
    e.configure_reference_line_style(n,line.split("'")[1],{'stroke-color':'#000000','stroke-size':'1','line-pattern-only':'solid'})
    e.set_worksheet_rich_title(n,[dict(text='Top 100 Global Brands, 2017\n',fontsize=24,fontname='Tableau Semibold',bold=True,fontalignment=0,fontcolor='#222222'),dict(text='The BrandZ ranking of the world’s 100 most valuable stocks. BrandZ calculates values by considering financial measures — revenues and profitability — combined with surveys of 3.1m consumers in 51 countries for their views about brands.',fontsize=9,fontname='Tableau Book',fontalignment=0,fontcolor='#333333')])
    credit=[]
    for j,(heading,name) in enumerate([('DESIGN','@VizWizBI'),('INSPRIRATION','@RodyZakovich'),('DATA','Financial Times')]):
        if j:credit.append(dict(text='    |    ',fontsize=12,fontcolor='#99AACC',fontalignment=1))
        for txt,bold in [(heading+': ',False),(name,True)]:
            credit.append(dict(text=txt,fontname='Tableau Book',fontsize=12,fontcolor='#333333',fontalignment=1,bold=bold))
    e.set_worksheet_caption(n,runs=credit)
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',children=[dict(type='worksheet',name=n,show_title=True,show_caption=True,fit='entire',style={'padding-top':'12','padding-left':'12','padding-right':'12','padding-bottom':'12'})]))
    e.set_active_dashboard(DASH)

if __name__=='__main__':build()
