"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH = 940,780,'City radius'
INPUT=0
REQUIRED_PARAMS=["Center","Miles"]

def prepare(hp,db,target):
    from math import radians,sin,cos,acos,pi
    a=sql(db,'select "City","State","Latitude","Longitude","Sales" from @ where "City" is not null')
    cities={c+' / '+s:(float(x),float(y),int(v)) for c,s,y,x,v in a};info=sorted(cities)
    rows=[(k,x,y,s,None) for k,(x,y,s) in cities.items()]+[('arc '+str(j),None,None,None,float(j)) for j in range(0,360,2)]
    write_model(hp,target,'Location:t|East:n|North:n|Sales:i|Bearing:n',rows)
    return info

def render(e,info):
    choose(e,'Center',info,'Fayetteville / Arkansas');e.add_parameter('Miles',datatype='integer',domain_type='range',min_value='1',max_value='3000',granularity='1',default_value='250')
    e.add_calculated_field('Center X','{ FIXED : MIN(IF [Location]=[Parameters].[Center] THEN [East] END) }')
    e.add_calculated_field('Center Y','{ FIXED : MIN(IF [Location]=[Parameters].[Center] THEN [North] END) }')
    e.add_calculated_field('Place','MAKEPOINT([North],[East])','spatial','measure','nominal')
    e.add_calculated_field('Origin','MAKEPOINT([Center Y],[Center X])','spatial','measure','nominal')
    e.add_calculated_field('Arc','[Parameters].[Miles]/3958.8')
    for i,offset in [(0,0),(1,1.1)]:
        k=str(i)
        e.add_calculated_field('Angle'+k,'RADIANS([Bearing]+'+str(offset)+')')
        e.add_calculated_field('Phi'+k,'ASIN(SIN(RADIANS([Center Y]))*COS([Arc])+COS(RADIANS([Center Y]))*SIN([Arc])*COS([Angle'+k+']))')
        e.add_calculated_field('Lambda'+k,'RADIANS([Center X])+ATAN2(SIN([Angle'+k+'])*SIN([Arc])*COS(RADIANS([Center Y])),COS([Arc])-SIN(RADIANS([Center Y]))*SIN([Phi'+k+']))')
        e.add_calculated_field('Vertex'+k,'MAKEPOINT(DEGREES([Phi'+k+']),DEGREES([Lambda'+k+']))','spatial','measure','nominal')
    e.add_calculated_field('Circle','MAKELINE([Vertex0],[Vertex1])','spatial','measure','nominal')
    e.add_calculated_field('Miles away','DISTANCE([Place],[Origin],"mi")')
    dimension(e,'Kind',"IF [Location]=[Parameters].[Center] THEN 'Center' ELSE 'City' END")
    dimension(e,'Selected city',"IF [Kind]='Center' THEN 'Selected location' ELSE '' END")
    f=keep(e,'Range','NOT ISNULL([Bearing]) OR [Miles away]<=[Parameters].[Miles]')
    money(e,'Sales');n='Distance from center'
    chart(e,n,'Map',geographic_field='Circle',filters=f,map_layers=[dict(geometry='Circle',mark_type='Automatic',detail='Location',mark_color='#777777',mark_size_value='0.6'),dict(geometry='Place',mark_type='Circle',detail='Location',size='SUM(Sales)',color='Kind',label='Selected city',mark_size_value='1.8',tooltip=['Location','MIN(Miles away)','SUM(Sales)'])])
    e.set_datasource_color_palette('Kind',{'Center':'#275D8E','City':'#6C9AC1'})
    assemble(e,[text('Radial Mapping',12,3,400,40,17,'#606060'),control('Center',12,44,450,58),text('●  Center      •  Nearby cities      Size = sales',430,6,480,32,10,'#275D8E'),control('Miles',744,44,180,58,'typein'),view(n,10,111,920,662)])


if __name__ == '__main__':
    build()
