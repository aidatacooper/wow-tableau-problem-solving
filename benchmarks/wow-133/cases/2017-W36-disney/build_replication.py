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
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH = 500,620,'Disney domination'
INPUT=1
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    raw=sql(db,'select "Distributor","Gross" from @ where "Year"=2016 order by 1,2')
    values=sql(db,'select "Distributor",sum("Gross") from @ where "Year"=2016 group by 1 order by 2 desc')
    top=[n for n,_ in values[:4]]
    with Connection(hp.endpoint,str(ROOT/json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data'][0]['file'])) as grid:
        a=sql(grid,'select "Column","Percentage","Row" from @')
    # The primary source contains only the 100 cells and the matching year key.
    write_model(hp,target,'Column:i|Cut:n|Row:i|Link:t|Cell:t',[(int(x),float(c),int(y),'2016',str(int(x))+'-'+str(int(y))) for x,c,y in a])
    # Keep sales at the individual ticket-sales record level in an independent source.
    box=target.with_name('tickets.hyper')
    write_model(hp,box,'Link:t|Distributor:t|Gross:i|A:i|B:i|C:i|D:i',[('2016',k,int(v),*[int(v) if k==name else 0 for name in top]) for k,v in raw])
    return top,box
def render(e,info):
    top,boxoffice=info
    primary=e.field_registry.datasource_name
    e.add_hyper_datasource('Ticket sales',str(boxoffice))
    e.select_datasource(primary)
    e.import_blended_field('Market','Ticket sales','SUM(Gross)')
    e.add_calculated_field('Centre','FLOAT([Row])+.40')
    colors=['#B07AA1','#8FB202','#EDC948','#1170AA']
    def note(x,y,w,h,parts):
        return box('text',x,y,w,h,runs=parts)
    def fmt(t,n=9,color='#777777',align='0',**kw):
        return dict(text=t,font_size=n,font_color=color,font_alignment=align,**kw)
    z=[text(' ',0,0,W,H,1),note(5,3,488,45,[fmt('Disney’s Domination of the Box Office',18,'#333333',font_name='Tableau Light')]),
       note(5,46,492,31,[fmt(s,color=c) for s,c in [('In 2016 ','#777777'),('Disney (Buena Vista)','#C458A2'),(' dominated ','#777777'),('almost 30% of US box office ticket sales.','#C458A2')]])]
    for j,k in enumerate(top):
        n=['Buena Vista (Disney)','Warner Bros','20th Century Fox','Universal'][j]
        x=8+(j%2)*246;y=126+(j//2)*250
        z.append(note(x,y-46,234,42,[fmt(n,14,'#333333','1',bold=True)]))
        col='ABCD'[j]
        rev='Revenue '+col;ratio='Share '+col;fill='Fill '+col
        e.import_blended_field(rev,'Ticket sales',f'SUM({col})')
        e.add_calculated_field(ratio,f'FLOAT([{rev}])/[Market]',default_format='p0.0%')
        dimension(e,fill,f"IF MIN([Cut])<=[{ratio}] THEN 'Studio' ELSE 'Remainder' END")
        e.add_worksheet(n)
        a,b,c='AVG(Column)','AVG(Row)','AVG(Centre)'
        e.configure_layered_chart(n,columns=[a],rows=[b,c],panes=[
            dict(axis=b,mark_type='Square',color=fill,color_map={'Studio':colors[j],'Remainder':'#D4D4D4'},detail='Cell',detail_extra=['Link'],tooltip=[ratio,'MIN(Cut)',rev,'Market'],mark_style={'size':'2.30','has-stroke':'true','stroke-color':'#FFFFFF'}),
            dict(axis=c,mark_type='Text',label=ratio,detail='Link',mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
        e.configure_datasource_blend(n,'Ticket sales',{'Link':'Link'},['SUM(Gross)',f'SUM({col})'])
        axes=[dict(field=f,scope=s,type='space',attr='space',**{'class':'0','field-type':'quantitative','range-type':'fixed','min':0.5,'max':10.5}) for f,s in [(a,'cols'),(b,'rows'),(c,'rows')]]
        axes[-1].update(fold='true',synchronized='true')
        clean(e,n,hide_gridlines=True,hide_zeroline=True,disable_tooltip=True,hide_axes=True,axis_style={'encodings':axes},panes_style=[{},dict(datalabel_style={'text-align':'center','vertical-align':'center','font-size':'23'})])
        e.configure_custom_label(n,[dict(field=ratio,fontsize=23,fontname='Tableau Book',bold=True,fontcolor='#333333')],pane_index=1)
        z.append(view(n,x,y,232,200,style={'padding-top':'0','padding-bottom':'0','padding-right':'0','padding-left':'0'}))
    z.extend([note(4,579,313,39,[fmt('Data from @RodyZakovich Iron Viz entry')]),note(315,579,181,39,[fmt('Created by @EmmaWhyte',align='2')])])
    assemble(e,z)


if __name__ == '__main__':
    build()
