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

W,H,DASH=1020,720,'Rolling count of items'
FOCUS='Binders and Binder Accessories'

def model(hp,db,target):
    counts=defaultdict(lambda:defaultdict(int))
    for d,s,n in sql(db,'''select "Order Date","Product Sub-Category",count("Product Name") from @ group by 1,2'''):
        day=date(d.year,d.month,d.day)
        counts[s][(day.toordinal()-1)//7]+=n
    rows=[]
    for s,obs in counts.items():
        weeks=sorted(obs);prefix=[0]
        for w in weeks:
            prefix.append(prefix[-1]+obs[w])
            rows.append((s,w-weeks[0],obs[w],*[prefix[-1]-prefix[max(0,len(prefix)-1-n)] for n in range(8,53)]))
    table(hp,target,'Line:s|Weeks:i|Items:i|'+ '|'.join('N'+str(n)+':i' for n in range(8,53)),rows)
    global LINES
    LINES=[FOCUS]+sorted(set(counts)-{FOCUS})

def render(e):
    params(e,{'Product':LINES,'Window':[str(j)+'-Week Rolling Count of Items Sold' for j in [13]+[x for x in range(8,53) if x!=13]]})
    e.add_calculated_field('Count in window','CASE SPLIT([Parameters].[Window],"-",1) '+ ' '.join(f"WHEN \'{j}\' THEN [N{j}]" for j in range(8,53))+' END')
    e.add_calculated_field('Weeks since first sale','[Weeks]',datatype='integer',role='dimension',field_type='quantitative')
    dim(e,'Focus',"""IF [Line]=[Parameters].[Product] THEN 'Selected' ELSE 'Other' END""")
    dim(e,'Heading',"""[Parameters].[Window]+' for '+[Parameters].[Product]""")
    e.add_worksheet('Headline')
    e.configure_chart('Headline',mark_type='Text',label='Heading')
    e.configure_worksheet_style('Headline',pane_cell_style={'font-size':'16'},disable_tooltip=True)
    n='Order lines'
    e.add_worksheet(n)
    e.add_calculated_field('Highlighted',"IF [Line]=[Parameters].[Product] THEN [Count in window] END")
    dim(e,'Span',"SPLIT([Parameters].[Window],'-',1)")
    e.configure_layered_chart(n,columns=['Weeks since first sale'],rows=['SUM(Count in window)','SUM(Highlighted)'],axis_shelf='rows',
      panes=[dict(axis='SUM(Count in window)',mark_type='Line',detail='Line',tooltip=['Span','SUM(Items)'],mark_style={'size':'0.22','mark-color':'#D3D3D3'}),
             dict(axis='SUM(Highlighted)',mark_type='Line',detail='Line',tooltip=['Span','SUM(Items)'],mark_style={'size':'1.1','mark-color':'#4E79A7'})])
    for j,f in enumerate(['SUM(Count in window)','SUM(Highlighted)']):
        e.configure_custom_tooltip(n,[dict(text='In week '),dict(field='Weeks since first sale'),dict(text=', Superstore sold '),dict(field='SUM(Items)',bold=True),dict(text=' units of '),dict(field='Line'),dict(text='. This is a '),dict(field='ATTR(Span)'),dict(text='-week rolling count of '),dict(field=f,bold=True),dict(text=' items sold.')],pane_index=j)
    e.configure_worksheet_style(n,axis_style=dict(encodings=[dict(field='SUM(Highlighted)',scope='rows',synchronized='true',fold='true',**{'class':'0'})],per_field=[dict(field='SUM(Highlighted)',scope='rows',attr='display',value='false'),dict(field='SUM(Count in window)',scope='rows',attr='title',title_parameter='Window')]))
    dashboard(e,[sheet('Headline',14,5,980,50),ctrl('Product',248,61,350),ctrl('Window',620,61,350),sheet(n,12,134,994,565)])


if __name__ == '__main__':
    build()
