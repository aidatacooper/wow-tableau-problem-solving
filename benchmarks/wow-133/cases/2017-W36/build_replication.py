"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'left'})
    if tip:
        e.configure_custom_tooltip(name, tip)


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


W,H,DASH=800,600,'Airport skyline'
INPUT=0
REQUIRED_PARAMS=['Select your area','Drive limit']

def prepare(hp,db,target):
    # One terminal per polygon. Each width is its mean of all sampled drive times.
    stats=sql(db,'''SELECT "LAD16NM","AirportName",AVG("Avg_RepTime"),
                    SUM("Avg_AggregatedWeeklyDirectDestinations2013")
                    FROM @ GROUP BY 1,2
                    HAVING SUM("Avg_AggregatedWeeklyDirectDestinations2013")>=100
                    ORDER BY 1,3,2''')
    groups=defaultdict(list)
    for area,airport,time,n in stats:
        groups[area].append((airport,float(time),int(n)))
    marks=[]
    for area,trips in groups.items():
        closest=trips[0][0]
        headline=f'If travelling from {area}, your shortest journey would be to {closest} airport.'
        x=0.0
        gap=sum(t for _,t,_ in trips)/735
        for airport,minutes,destinations in trips:
            for v,(xx,yy) in enumerate([(x,0),(x,destinations),(x+minutes,destinations),(x+minutes,0)]):
                marks.append((area,airport,str(v),minutes,destinations,xx,yy,headline,closest))
            x+=minutes+gap
    write_model(hp,target,'Area:t|Airport:t|Vertex:t|Minutes:n|Direct destinations:i|'
                'Travel width:n|Weekly destinations:i|Headline:t|Closest:t',marks)
    return sorted(groups)


def render(e,areas):
    choose(e,'Select your area',areas,'North Hertfordshire')
    e.add_parameter('Drive limit',datatype='integer',default_value='60',
                    domain_type='range',min_value='0',max_value='720',granularity='1')
    active=keep(e,'Local routes','[Area]=[Parameters].[Select your area]')
    dimension(e,'In range',"IF [Minutes] <= [Parameters].[Drive limit] THEN 'In range' ELSE 'Out of range' END")
    heading(e,'Shortest journey','Headline',active,12)
    n='Direct destinations by travel time'
    e.set_field_format('Minutes','n0.0')
    e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Travel width)'],rows=['MIN(Weekly destinations)'],
       panes=[dict(axis='MIN(Weekly destinations)',mark_type='Polygon',detail='Airport',path='Vertex',
                color='In range',color_map={'In range':'#9ECBD3','Out of range':'#C4BDBA'},
                tooltip=['MIN(Minutes)','MIN(Direct destinations)'],mark_style={'has-stroke':'false'})],
       filters=active)
    e.configure_custom_tooltip(n,[dict(text='If you drove to '),dict(field='Airport',bold=True),dict(text=' airport it would take you '),dict(field='MIN(Minutes)',bold=True),dict(text=' minutes. You could fly to '),dict(field='MIN(Direct destinations)',bold=True),dict(text=' destinations.')])
    clean(e,n,hide_gridlines=True,hide_zeroline=True,
          axis_style={'per_field':[dict(field='MIN(Weekly destinations)',attr='title',scope='rows',value='Weekly # of Destinations'),dict(field='MIN(Travel width)',attr='display',value='false')]})
    assemble(e,[text('Which airport should you fly from?',9,4,774,40,20),
                control('Select your area',8,45,241,59),control('Drive limit',238,45,119,59),
                text('minutes available to drive',357,55,210,38,10,'#48787F'),
                text('■  In range',613,38,155,31,11,'#9ECBD3'),
                text('■  Out of range',613,69,155,31,11,'#C4BDBA'),
                view('Shortest journey',8,105,784,38),view(n,8,145,782,407),
                text('Width shows drive time. Height shows weekly direct destinations.',11,557,581,32,10,'#647481'),
                text('Data.gov.uk  /  2013',624,557,162,32,10,'#647481')])


if __name__ == '__main__':
    build()
