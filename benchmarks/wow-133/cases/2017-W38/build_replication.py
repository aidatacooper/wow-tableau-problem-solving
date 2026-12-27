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

W,H,DASH=450,700,'Sorted margins'
MODES=['Second Class','Standard Class','Same Day','First Class']
PALETTE={'Deep loss':'#BA4B26','Loss':'#ED9846','Near zero':'#F2E5C8','Low':'#C3DCEE','Medium':'#83B9D9','High':'#548CB9','Top':'#285D8D'}

def model(hp,db,target):
    data=sql(db,'''select "Sub-Category","Ship Mode",sum("Profit"),sum("Sales") from @ group by 1,2''')
    margins={(sub,mode):p/s for sub,mode,p,s in data}
    subs=sorted({s for s,m in margins})
    ratios={m:sum(p for s,r,p,v in data if r==m)/sum(v for s,r,p,v in data if r==m) for m in MODES}
    rows=[]
    for first in MODES:
        modes=sorted(MODES,key=lambda m:(m!=first,-ratios[m]))
        for direction in ['Ascending','Descending']:
            order=sorted(subs,key=lambda s:margins[s,first],reverse=direction=='Descending')
            for j,sub in enumerate(order):
                for c,mode in enumerate(modes):
                    r=margins[sub,mode]
                    band=list(PALETTE)[sum(r>=v for v in [-.1,-.03,.03,.10,.16,.22])]
                    rows.append([first,direction,sub,mode,f'{j+1:02d}  {sub}',str(c+1)+'  '+mode,r,band,order[0],None,None])

    table(hp,target,'Choice:s|Direction:s|Product:s|Ship mode:s|Product row:s|Column name:s|Ratio:n|Band:s|Leading:s|Period:d|Rate:n',rows)

def render(e):
    params(e,{'Select ship mode':MODES,'Sort rows':['Ascending','Descending']})
    dim(e,'Grid',"""IF [Choice]=[Parameters].[Select ship mode] AND [Direction]=[Parameters].[Sort rows] THEN 'In' ELSE 'Out' END""")
    n='Margins'
    e.set_field_format('Ratio','p0.0%')
    e.add_worksheet(n)
    e.configure_chart(n,mark_type='Square',columns=['Column name'],rows=['Product row'],label='AVG(Ratio)',detail='Product',
                      color='Band',color_map=PALETTE,filters=[dict(column='Grid',values=['In'])])
    e.configure_worksheet_style(n,hide_row_field_labels=True,hide_col_field_labels=True,hide_table_dividers=True,
        pane_mark_style={'size':'2.8'},header_formats=[dict(field='Product row',attr='width',value='111')])
    zones=[text('Profit ratio by shipping method',12,4,426,42,16),ctrl('Select ship mode',10,50,210),ctrl('Sort rows',230,50,210),
           sheet(n,4,118,442,529),text('Losses in orange     /     Higher margins in darker blue',10,651,430,39,10)]
    dashboard(e,zones)


if __name__ == '__main__':
    build()
