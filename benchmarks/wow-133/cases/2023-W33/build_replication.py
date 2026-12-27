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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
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


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH = 1000,800,'County explorer'
INPUT=0
REQUIRED_PARAMS=["Explore"]

def prepare(hp,db,target):
    a=sql(db,'select "State","county_name","City",avg("lng"),avg("lat"),count(distinct "Order ID") from @ where "City" is not null and "lat" is not null and "lng" is not null group by 1,2,3')
    info=sorted({s for s,*_ in a});rows=[]
    for s,k,c,x,y,n in a:
        rows.append((s,k,c,float(x),float(y),n,c+' / '+k+', '+s))
    locked=json.loads((ROOT/'inputs/source-lock.json').read_bytes())['derived_data'][0]
    raw=(ROOT/locked['file']).read_bytes()
    assert sha256(raw).hexdigest()==locked['sha256']
    atlas=json.loads(raw);sx,sy=atlas['transform']['scale'];ox,oy=atlas['transform']['translate']
    arcs=[]
    for points in atlas['arcs']:
        x=y=0;line=[]
        for dx,dy in points:
            x+=dx;y+=dy;line.append((x*sx+ox,y*sy+oy))
        arcs.append(line)
    def ring(indices):
        line=[]
        for ix in indices:
            part=arcs[ix] if ix>=0 else arcs[~ix][::-1]
            line.extend(part[1:] if line else part)
        if line[0]!=line[-1]:line.append(line[0])
        while len(line)<4:line.append(line[0])
        return '('+','.join(f'{x:.6f} {y:.6f}' for x,y in line)+')'
    states={g['id']:g['properties']['name'] for g in atlas['objects']['states']['geometries']}
    data=[(*r,'City',None) for r in rows]
    for kind in ('states','counties'):
        for g in atlas['objects'][kind]['geometries']:
            state=states[g['id'][:2]]
            if state not in info:continue
            polygons=g['arcs'] if g['type']=='MultiPolygon' else [g['arcs']]
            wkt='MULTIPOLYGON('+','.join('('+','.join(map(ring,poly))+')' for poly in polygons)+')'
            data.append((state,g['properties']['name'] if kind=='counties' else None,None,None,None,None,g['id'],kind,wkt))
    write_model(hp,target,'State:t|County:t|City:t|East:n|North:n|Orders:i|Mark:t|Level:t|WKT:t',data)
    with Connection(hp.endpoint,str(target)) as out:
        out.execute_command('alter table "Extract"."Extract" add column "Boundary" geography')
        out.execute_command('update "Extract"."Extract" set "Boundary"=cast("WKT" as geography) where "WKT" is not null')
        out.execute_command('alter table "Extract"."Extract" drop column "WKT"')
    return info

def render(e,info):
    choose(e,'Explore',['Mainland']+info)
    dimension(e,'Scope','[Parameters].[Explore]')
    dimension(e,'Navigate',"IF [Scope]='Mainland' THEN [State] ELSE 'Mainland' END")
    f=keep(e,'View area',"([Scope]='Mainland' AND [Level]<>'counties') OR ([State]=[Scope] AND [Level]<>'states')")
    dimension(e,'Group key',"IF [Scope]='Mainland' THEN [State] ELSE [County] END")
    dimension(e,'Local label',"IF [Level]='counties' THEN [County] ELSE '' END")
    e.add_calculated_field('Place','MAKEPOINT([North],[East])','spatial','measure','nominal')
    e.set_field_geographic_role('State','state');e.set_field_geographic_role('County','county');e.set_geocoding_context(country='United States')
    dimension(e,'District',"IF [Scope]='Mainland' THEN NULL ELSE [County] END")
    e.set_field_geographic_role('District','county')
    e.set_datasource_color_palette('Navigate',{k:'#D810BB' for k in ['Mainland']+info})
    n=chart(e,'Cities','Map',geographic_field='Boundary',map_layers=[dict(geometry='Boundary',mark_type='Automatic',mark_color='#26262B',detail='Navigate',label='Local label',tooltip=['Mark','State','County'],has_stroke=True,stroke_color='#A3A3AA'),dict(geometry='Place',mark_type='Circle',color='Navigate',mark_size_value='1.0',has_stroke=True,stroke_color='#FFFFFF',detail='Mark',tooltip=['Mark','City','County','State','SUM(Orders)'])],filters=f)
    e.configure_custom_tooltip(n,[dict(field='State',bold=True),dict(text='  •  '),dict(field='County'),dict(text='    Click to change level')],pane_index=1)
    e.configure_custom_tooltip(n,[dict(field='City',bold=True),dict(text='   /   '),dict(field='County'),dict(text=' County   ·   '),dict(field='State'),dict(text='    Orders  '),dict(field='SUM(Orders)')],pane_index=2)
    clean(e,n,map_style={'map_style':'dark','washout':0.1,'layers':{'County Borders':True}})
    assemble(e,[text('#WOW2023 W33   |   Map Drill-down Challenge',0,0,700,44,17,'#FFFFFF',style={'background-color':'#242529'}),text('Select a state to explore counties. Select again to return to all states.',0,44,700,40,11,'#FFFFFF',style={'background-color':'#242529'})]+[control('Explore',710,9,268),view(n,10,92,980,695)])
    route(e,n,'Navigate','Explore')


if __name__ == '__main__':
    build()
