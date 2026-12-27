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

def state_map(e,n,color,**kw):
    e.set_field_geographic_role('State','state')
    e.set_geocoding_context(country='United States')
    return chart(e,n,'Map',geographic_field='State',color=color,**kw)


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=800,800,'dynamic legend'
INPUT=0
REQUIRED_PARAMS=["Breakdown","Metric"]

def prepare(hp,db,target):
    a=sql(db,'select "State",sum("Sales"),sum("Profit") from @ group by 1')
    b=sql(db,'select "Sub-Category",sum("Sales"),sum("Profit") from @ group by 1')
    rows=[]
    for k,data in [('State',a),('Subcategory',b)]:
        for j,m in [(1,'Sales'),(2,'Profit')]:
            lo=min(r[j] for r in data);hi=max(r[j] for r in data)
            for r in data:
                rows.append((k,m,r[0],float(r[j]),str(round(100*(r[j]-lo)/(hi-lo))).zfill(3),0))
            if k=='State':
                for z in range(101):rows.append(('Legend',m,'Color',0.,str(z).zfill(3),1))
    write_model(hp,target,'Level:t|Measure:t|State:t|Amount:n|Band:t|Unit:i',rows)

def render(e,info):
    choose(e,'Breakdown',['State','Subcategory']);choose(e,'Metric',['Profit','Sales'])
    money(e,'Amount')
    pal=dict(enumerate(['#E98928','#F4AE57','#FBD299','#F4E5CA','#DCE7EB','#B2D2E4','#7FB2D6','#4A88BF','#25598F']))
    def interp(n):
        t=n*.08;j=min(int(t),7);frac=t-j
        return '#'+''.join(f'{round((1-frac)*int(pal[j][a:a+2],16)+frac*int(pal[j+1][a:a+2],16)):02X}' for a in (1,3,5))
    pal={str(i).zfill(3):interp(i) for i in range(101)}
    e.set_datasource_color_palette('Band',pal)
    dimension(e,'Headline',"[Parameters].[Metric]+' Dashboard by '+[Parameters].[Breakdown]")
    heading(e,'Title','Headline',[],18)
    for k in ['State','Subcategory']:e.add_calculated_field('Show '+k,"[Parameters].[Breakdown]='"+k+"'",datatype='boolean',role='dimension')
    def select(k):return keep(e,k+' rows',"[Measure]=[Parameters].[Metric] AND [Level]='"+k+"'")
    f=select('State')
    state_map(e,'States','Band',filters=f,color_map=pal,tooltip=['SUM(Amount)'])
    chart(e,'Items','Bar',['State'],['SUM(Amount)'],label='SUM(Amount)',filters=select('Subcategory'))
    for n in ['States','Items']:
        e.configure_custom_tooltip(n,[dict(field='State',bold=True),dict(text='\nAmount: $'),dict(field='SUM(Amount)')])
    dimension(e,'Legend key','RIGHT("000"+STR(100-INT([Band])),3)')
    rev={str(100-int(k)).zfill(3):v for k,v in pal.items()}
    e.set_datasource_color_palette('Legend key',rev)
    chart(e,'Scale','Bar',['SUM(Unit)'],color='Legend key',color_map=rev,filters=select('Legend'))
    clean(e,'Scale',hide_axes=True,disable_tooltip=True)
    for k in ['MIN','MAX']:heading(e,k,k+'(Amount)',f,11)
    def vis(n,x,y,w,h,b=True):return view(n,x,y,w,h,visibility=dict(field='Show '+('State' if b else 'Subcategory'),initially_visible=b))
    assemble(e,[view('Title',252,5,540,54),control('Breakdown',25,55,190),control('Metric',469,55,197),vis('MIN',421,116,115,45),vis('Scale',536,116,135,45),vis('MAX',671,116,122,45),vis('States',18,167,764,605),vis('Items',18,167,764,605,False)])


if __name__ == '__main__':
    build()
