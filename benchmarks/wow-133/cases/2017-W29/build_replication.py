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


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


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


W,H,DASH = 1000,700,'Data School seats'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    groups=defaultdict(Counter)
    for cohort,person,seat in sql(db,'select "Sheet","Who","Seat" from @'):
        groups[cohort,person][seat]+=1
    data=[]
    for group in sorted({x[0] for x in groups}):
        ranked=[]
        for (g,p),counts in groups.items():
            if g!=group:continue
            best=max(counts.values())
            seats='/'.join(str(k) for k in sorted(counts) if counts[k]==best)
            ranked.append((-best/sum(counts.values()),p,best,sum(counts.values()),seats))
        for j,(neg,p,b,t,seats) in enumerate(sorted(ranked),1):
            for kind,n in [('Favorite',b),('Other',t-b)]:
                data.append((group,str(j),p,seats,b,t,kind,n,-neg,(f'{-neg:.0%} · '+p+' ('+seats+')') if kind=='Favorite' else ''))
    write_model(hp,target,'Cohort:t|Place:t|Student:t|Seats:t|Most:i|Visits:i|Slice:t|Weight:i|Fraction:n|Caption:t',data)

    return sorted([(g,int(j),p,s,t,b) for g,j,p,s,b,t,k,w,r,l in data if k=='Favorite'])

def render(e,info):
    zones=[text('Who sits where at the Data School?',18,6,950,44,21,'#2C5573',bold=True),text('DSers sorted within each cohort by the maximum times they sat in their favorite seat, which is indicated after their name.',19,51,955,30,11)]
    e.add_calculated_field('Center','0.0')
    e.set_field_format('Fraction','p0%')
    for g,j,p,seats,t,b in info:
        x=54+(j-1)*117;y=84+(int(g[-1])-2)*121
        if j==1:zones.append(text(g,8,y+31,45,34,12,'#48637A'))
        n=g+' seat rank '+str(j);e.add_worksheet(n)
        e.configure_layered_chart(n,rows=['MIN(Center)','MAX(Center)'],panes=[dict(axis='MIN(Center)',mark_type='Pie',wedge_size='SUM(Weight)',color='Slice',mark_style={'size':'1.79'},color_map={'Favorite':'#2C5573','Other':'#D3D3D3'},tooltip=['ATTR(Student)','ATTR(Seats)','MIN(Most)','MIN(Visits)']),dict(axis='MAX(Center)',mark_type='Circle',mark_style={'mark-color':'#FFFFFF','size':'1.22','mark-labels-show':'false','mark-labels-cull':'false'})],filters=[dict(column='Cohort',values=[g]),dict(column='Place',values=[str(j)])])
        clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,pane_datalabel_style={'font-size':'8','vertical-align':'center','text-align':'center'})
        e.configure_custom_tooltip(n,[dict(field='ATTR(Student)',bold=True),dict(text='    Seat '),dict(field='ATTR(Seats)'),dict(text='   /   '),dict(field='MIN(Most)'),dict(text=' of '),dict(field='MIN(Visits)'),dict(text=' days')])
        zones.extend([view(n,x+2,y,110,116),text(f'{b/t:.0%}',x+31,y+37,52,24,11,'#22465D',bold=True),text(f'{p} ({seats})',x+19,y+57,76,23,7,'#22465D')])
    assemble(e,zones)


if __name__ == '__main__':
    build()
