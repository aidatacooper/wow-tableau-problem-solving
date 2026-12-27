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


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]


W,H,DASH=650,700,'district prices'
INPUT=0
REQUIRED_PARAMS=["Select year","Select county","Change hex size"]

def prepare(hp,db,target):
    # County LOD is computed *before* the ordinary year, exclusion and geocoding filters.
    rows=sql(db,'''select "County", "District", year("Date of Transfer"), "Latitude", "Longitude", "Price",
        avg("Price") over (partition by "County"),
        case when ("Postcode District"='SK13' and "Postcode Sector"='SK13 6') or
                  ("Postcode District"='SY3' and "Postcode Sector"='SY3 6') then 0 else 1 end
        from @''')
    values=[(c,k,str(y),a,b,v,av,'Hexagon',1) for c,k,y,a,b,v,av,valid in rows if valid and a is not None and b is not None]
    write_model(hp,target,'County:t|District:t|Year:t|Lat:n|Lon:n|Price:n|County mean:n|Tile:t|Sales:i',values)
    return sorted({r[0] for r in values})
def render(e,info):
    import zlib,struct
    def hexagon():
        def chunk(k,d):
            return struct.pack('>I',len(d))+k+d+struct.pack('>I',zlib.crc32(k+d))
        side=120
        def pixel(i,j):
            xx=abs(i-59.5);yy=abs(j-59.5)
            return bytes((63,63,63,255 if yy<=51.9 and xx+yy/3**.5<=59.8 else 0))
        raw=b''.join(b'\0'+b''.join(pixel(i,j) for i in range(side)) for j in range(side))
        return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',side,side,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
    for name,values,default in [('Select year',['2015','2016'],'2015'),('Select county',info,'GREATER MANCHESTER')]:
        e.add_parameter(name,datatype='string',domain_type='list',default_value=default,allowed_values=values)
    e.add_parameter('Change hex size',datatype='real',domain_type='any',default_value='90')
    def dim(n,x):e.add_calculated_field(n,x,datatype='string',role='dimension')
    dim('Scope',"IF [Year]=[Parameters].[Select year] AND [County]=[Parameters].[Select county] THEN 'Show' ELSE 'Hide' END")
    dim('Title county',"CASE [County] "+' '.join("WHEN '"+k+"' THEN '"+k.title()+"'" for k in info)+' END')
    for comp in 'XY':
        e.add_calculated_field('Bin '+comp,'HEXBIN'+comp+'([Lon]*[Parameters].[Change hex size],[Lat]*[Parameters].[Change hex size])',role='dimension',field_type='quantitative')
    dim('Year and number',"ATTR([Year])+' '+STR(INT(SUM([Sales])))")
    e.set_field_format('Price','c"£"#,##0')
    e.set_field_format('County mean','c"£"#,##0')
    e.set_field_format('Sales','n#,##0')
    n='Hexmap';e.add_worksheet(n)
    unit='Avg. Price'
    e.add_calculated_field(unit,'AVG([Price])',default_format='c"£"#,##0')
    e.configure_layered_chart(n,columns=['Bin X'],rows=['Bin Y'],panes=[
        dict(axis='Bin Y',mark_type='Shape',detail='District',color=unit,tooltip=['Year and number','SUM(Sales)','ATTR(Year)','ATTR(Title county)','AVG(County mean)'],
            mark_style={'shape':'UK hexagons/Hexagon.png','size':'1.42','has-stroke':'false'})],
        filters=[dict(column='Scope',values=['Show'])])
    with TemporaryDirectory() as temp:
        f=Path(temp)/'Hexagon.png';f.write_bytes(hexagon())
        e.set_shape_palette('Tile',{'Hexagon':str(f)},palette='UK hexagons')
    e.configure_custom_tooltip(n,[dict(text='In '),dict(field='Year and number',bold=True),dict(text=' properties were sold in '),dict(field='District',bold=True),dict(text='. The average house price was '),dict(field=unit,bold=True),dict(text='.')])
    clean(e,n,hide_axes=True,hide_table_dividers=True,hide_gridlines=True,hide_zeroline=True,background_color='#000000',
        color_style=dict(field=unit,palette='sunrise_sunset_diverging_10_0'))
    pink='#ED3798'
    e.set_worksheet_rich_title(n,[dict(text='The Average House Price for <ATTR(Title county)> is <AVG(County mean)>',fontname='Tableau Light',fontsize=15,fontcolor=pink,fontalignment='0')])
    def line(s,x,y,w,h,size,fg,align='0'):
        return box('text',x,y,w,h,runs=[dict(text=s,font_name='Tableau Light',font_color=fg,font_alignment=align,font_size=size)])
    z=[box('empty',0,0,W,H,style={'background-color':'#000000'}),line('Exploring UK House Sales',10,4,635,44,18,pink),
       box('worksheet',8,103,634,562,name=n,fit='entire',show_title=True,style={'background-color':'#000000'}),
       box('color',4,608,153,61,field=unit,worksheet=n,show_title=True,style={'background-color':'#000000'}),
       line('Data from http://landregistry.data.gov.uk/',9,667,309,30,9,'#919191'),
       line('Created by @EmmaWhyte for #WorkoutWednesday',317,667,325,30,9,'#919191','2')]
    for j,(t,k) in enumerate([('Select year','Select year'),('Select county','Select county'),('Change size of hex','Change hex size')]):
        xx=7+j*214
        z.extend([box('paramctrl',xx,48,210,52,parameter=k,mode='compact' if j<2 else 'typein',style={'background-color':'#000000'}),
          box('text',xx,46,209,22,runs=[dict(text=t,font_size=9,font_alignment='0',font_color='#BDBDBD' if j<2 else pink,bold=j<2)],style={'background-color':'#000000'})])
    for xx,yy,ww,hh in [(6,143,5,525),(156,663,490,3)]:
        z.append(box('empty',xx,yy,ww,hh,style={'background-color':'#000000','padding-top':'0','padding-bottom':'0','padding-left':'0','padding-right':'0'}))
    z.append(z.pop(3))
    assemble(e,z)


if __name__ == '__main__':
    build()
