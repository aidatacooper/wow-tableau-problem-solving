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


W,H,DASH=540,800,'discount matrix'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    a=sql(db,'select "Category","Sub-Category","Region","Discount" from @')
    prepare.order=[k for k, in sql(db,'select "Sub-Category" from @ group by "Category","Sub-Category" order by "Category",avg("Discount") desc,"Sub-Category"')]
    rows=[]
    tones={(k,r):format(min(.5,float(v)),'.10f') for k,r,v in sql(db,'select "Sub-Category","Region",avg("Discount") from @ group by 1,2')}
    def tone(col):return {key:format(min(.5,float(v)),'.10f') for key,v in sql(db,f'select "{col}",avg("Discount") from @ group by 1')}
    reg=tone('Region');sub=tone('Sub-Category')
    for c,k,r,v in a:rows.append((c,k,r,float(v),1,tones[k,r],reg[r],sub[k]))
    prepare.keys={t for row in rows for t in row[-3:]}
    write_model(hp,target,'Category:t|Product:t|Region:t|Discount:n|Rows:i|Tone:t|Region shade:t|Product shade:t',rows)

def render(e,info):
    e.set_field_format('Discount','p0%')
    e.add_calculated_field('Tile','0.985')
    dimension(e,'Label',"CASE [Product] "+' '.join("WHEN '"+x+"' THEN '"+str(j).zfill(2)+"'" for j,x in enumerate(prepare.order))+" END")
    for k,x,y in [('Matrix',['Region','MIN(Tile)'],['Category','Product']),('Regional',['Region'],['AVG(Discount)']),('Products',['AVG(Discount)'],['Category','Label'])]:
        matrix=k=='Matrix'; byreg=k=='Regional'
        f='MIN(Tile)' if matrix else 'AVG(Discount)'
        e.add_worksheet(k)
        e.configure_chart(k,mark_type='Bar',columns=x,rows=y,tooltip=['ATTR(Product)'] if k=='Products' else [],label='AVG(Discount)',color='AVG(Discount)',axis_fixed_range=dict(field=f,scope='rows' if byreg else 'cols',min=0,max=1 if matrix else .414 if byreg else .67),**(dict(sort_descending='AVG(Discount)',sort_field='Product') if matrix else {}))
        if byreg:e.configure_custom_tooltip(k,[dict(field='Region'),dict(text='   Average discount: '),dict(field='AVG(Discount)')])
        if k=='Products':e.configure_custom_tooltip(k,[dict(field='ATTR(Product)'),dict(text='   Average discount: '),dict(field='AVG(Discount)')])
        if matrix:e.configure_custom_tooltip(k,[dict(field='Product',bold=True),dict(text=' / '),dict(field='Region'),dict(text='   Average discount: '),dict(field='AVG(Discount)')])
        lf=[dict(field=fld,attr='display',value='false') for fld in (['Category','Label'] if k=='Products' else ['Region'])]
        if matrix:
            lf.extend(dict(field=fld,attr=attr,value=v) for fld in ('Product','Category') for attr,v in [('font-family','Tableau Medium' if fld=='Category' else 'Tableau Light'),('font-size','9' if fld=='Category' else '8'),('color','#898989' if fld=='Category' else '#555555'),('text-align','center' if fld=='Category' else 'right'),('vertical-align','center')])
            lf.append(dict(field='Category',attr='text-orientation',value='-90'))
        clean(e,k,hide_gridlines=True,hide_borders=True,hide_zeroline=True,hide_axes=True,
            label_formats=lf,header_formats=[dict(field='Category',attr='width',value='50'),dict(field='Product',attr='width',value='79')] if matrix else [],
            hide_table_dividers=byreg,table_dividers=[dict(scope='rows',line_visibility='on',line_pattern='solid',stroke_color='#D4D4D4',div_level='1'),dict(scope='cols',line_visibility='off')] if not byreg else [],
            color_style=dict(field='AVG(Discount)',colors=['#E4E6EE','#BCBFD0','#9FA2B9','#8589A1','#666A84','#4A4E68'],min=0,max=.5),
            pane_datalabel_style={'text-align':'center' if matrix or byreg else 'right','vertical-align':'top' if byreg else 'center','font-size':'7' if matrix else '9',**({} if matrix else {'color':'#555555'}),'font-family':'Tableau Light'},pane_mark_style={'size':'1.959' if matrix else '0.57' if byreg else '0.842','mark-labels-cull':'false','mark-labels-show':'true','mark-transparency':'255'})
    assemble(e,[text(' ',0,0,540,800,1),text('WEEK 5: WHERE ARE THE BIGGEST DISCOUNTS?',12,14,516,48,15,'#009D9D'),view('Matrix',80,138,327,563),view('Regional',209,70,196,66),view('Products',406,138,84,563),*[text(r,209+49*j,705,49,28,8,'#555555',font_family='Tableau Light') for j,r in enumerate(('Central','East','South','West'))],text('#WORKOUTWEDNESDAY 2019    /    WEEK 5    /    CHALLENGE BY LUKE STANKE',15,751,510,36,8)])


if __name__ == '__main__':
    build()
