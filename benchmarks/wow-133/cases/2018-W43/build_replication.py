"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def inputs():
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    for row in rows:
        path = ROOT / row['file']
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Locked input differs: ' + path.name)
    return [ROOT / r['file'] for r in rows]


def sql(db, query):
    table = next(t for t in db.catalog.get_table_names('Extract')
                 if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(query.replace('@', str(table)))


def write_model(hp, dest, spec, rows):
    types = {'t': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    cols = [TableDefinition.Column(k, types[t]) for k, t in
            (c.rsplit(':', 1) for c in spec.split('|'))]
    table = TableDefinition(TableName('Extract', 'Extract'), cols)
    with Connection(hp.endpoint, str(dest), CreateMode.CREATE_AND_REPLACE) as output:
        output.catalog.create_schema('Extract')
        output.catalog.create_table(table)
        with Inserter(output, table) as data:
            data.add_rows(rows)
            data.execute()


def choose(e, name, values, default=None):
    values = list(values)
    e.add_parameter(name, datatype='string', domain_type='list',
                    default_value=default if default is not None else values[0], allowed_values=values)


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


def keep(e, name, expression):
    dimension(e, name, "IF " + expression + " THEN 'Keep' ELSE 'Skip' END")
    return [dict(column=name, values=['Keep'])]


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


def control(name, x, y, w, h=60, mode='compact'):
    return box('paramctrl', x, y, w, h, parameter=name, mode=mode)


def assemble(e, children):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=children))
    e.set_active_dashboard(DASH)


def clean(e, name, **kw):
    options = dict(hide_col_field_labels=True, hide_row_field_labels=True,
                   hide_table_dividers=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **dict(options, **kw))


def build():
    paths = inputs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        model_path = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(paths[INPUT])) as db:
                info = prepare(hp, db, model_path)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n

def state_map(e,n,color,**kw):
    e.set_field_geographic_role('State','state')
    e.set_geocoding_context(country='United States')
    return chart(e,n,'Map',geographic_field='State',color=color,**kw)


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH = 925,700,'Sales focus'
INPUT=0
REQUIRED_PARAMS=["Segment"]

def prepare(hp,db,target):
    data=sql(db,'select "Segment","State","City","Sales" from @')
    groups=defaultdict(Counter)
    for g,s,c,v in data:
        for key in [g,'All']:groups[key,s][c]+=float(v)
    info=sorted({g for g,s in groups});rows=[]
    for g in info:
        states={s:(sum(a.values()),a.most_common(1)[0]) for (k,s),a in groups.items() if k==g}
        for s,(v,(c,u)) in states.items():
            for peer,(sales,_) in states.items():rows.append((g,s,c,v,u,peer,sales))
    write_model(hp,target,'Market:t|State:t|City:t|Sales:n|City sales:n|Peer:t|Peer sales:n',rows)
    return info

def render(e,info):
    choose(e,'Segment',info,'All')
    f=keep(e,'Selected','[Market]=[Parameters].[Segment]')
    money(e,'Sales','City sales')
    e.add_calculated_field('Rank',"{ FIXED [Market],[State] : SUM(IF [Peer sales]>[Sales] THEN 1 ELSE 0 END) } + 1")
    e.add_calculated_field('States',"{ FIXED [Market] : COUNTD([State]) }")
    dimension(e,'Tier',"IF [Rank]=1 THEN 'First' ELSEIF [Rank]=[States] THEN 'Last' ELSEIF [Rank]<=5 THEN 'Top' ELSEIF [Rank]>[States]-5 THEN 'Bottom' ELSE 'Middle' END")
    dimension(e,'Sign',"IF [Rank]<=5 THEN '★' ELSEIF [Rank]>[States]-5 THEN '×' ELSE '•' END")
    dimension(e,'Marker',"IF [Tier]<>'Middle' THEN [State] ELSE '' END")
    e.add_calculated_field('Scale',"IF [Rank]<=5 THEN 3 ELSEIF [Sign]='×' THEN 2 ELSE 1 END")
    e.set_field_geographic_role('City','city')
    n=state_map(e,'State ranking','Tier',filters=f,map_layers=[dict(mark_type='Multipolygon',color='Tier',label='Marker',tooltip=['MIN(Sales)','MIN(Rank)','ATTR(City)']),dict(mark_type='Text',detail='City',label='Sign',size='MIN(Scale)',mark_size_value='5.2',mark_color='#FFFFFF',tooltip=['MIN(City sales)','MIN(Sales)','MIN(Rank)'])])
    e.set_datasource_color_palette('Tier',{'First':'#365B77','Top':'#83A8BF','Middle':'#EBE5E1','Bottom':'#F9AA73','Last':'#C75B30'})
    e.configure_custom_tooltip(n,[dict(field='State',bold=True),dict(text='    State sales  '),dict(field='MIN(Sales)'),dict(text='  •  Rank  '),dict(field='MIN(Rank)'),dict(text='  •  Leading city  '),dict(field='ATTR(City)')],pane_index=1)
    e.configure_custom_tooltip(n,[dict(field='City',bold=True),dict(text='  ·  '),dict(field='State'),dict(text='    City sales  '),dict(field='MIN(City sales)'),dict(text='    State sales  '),dict(field='MIN(Sales)')],pane_index=2)
    e.configure_custom_label(n,[dict(field='Sign',fontcolor='#FFFFFF',fontsize=19,bold=True)],pane_index=2)
    assemble(e,[text('WHERE SHOULD WE FOCUS OUR SALES EFFORTS?',6,12,715,63,17,'#5B5854',style={'background-color':'#E6E6E6'}),control('Segment',736,18,175),view(n,8,83,909,568),text('★   Top five                 •   Other states                 ×   Bottom five                      #WORKOUTWEDNESDAY    WEEK 43',10,653,900,42,10,'#69655F')])


if __name__ == '__main__':
    build()
