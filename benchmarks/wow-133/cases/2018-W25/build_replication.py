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


W,H,DASH = 700,800,'Segmentation drift'
INPUT=0
REQUIRED_PARAMS=[]

def cluster(base):
    scales=[max(x)-min(x) for x in zip(*base.values())]
    def dist(a,b):return sum(((i-j)/k)**2 for i,j,k in zip(a,b,scales))
    def classify(cs):return {k:min(range(3),key=lambda j:dist(x,cs[j])) for k,x in base.items()}
    def solve(seeds):
        cs=seeds
        for repeat in range(99):
            groups=classify(cs)
            if len(set(groups.values()))<3:return None
            new=[tuple(sum(col)/len(col) for col in zip(*(v for k,v in base.items() if groups[k]==j))) for j in range(3)]
            if cs==new:
                centers=sorted(cs)
                hist=classify(centers)
                return sum(dist(v,centers[hist[k]]) for k,v in base.items()),centers,hist
            cs=new
        raise AssertionError('Lloyd did not converge')
    # Deterministic restarts; compare within-cluster normalized distance.
    import random
    rng=random.Random(25)
    values=sorted(base.values())
    fits=[solve(rng.sample(values,3)) for _ in range(120)]
    return min((t for t in fits if t),key=lambda x:x[0])

def prepare(hp,db,target):
    q=sql(db,"""select extract(year from "Order Date"),"Region","Sub-Category",sum("Discount"),sum("Sales"),sum("Profit"),count(*) from @ where "Table Name"='Orders' group by 1,2,3 order by 1,2,3""")
    base={(g,k):(ds/n,pr/s) for y,g,k,ds,s,pr,n in q if y==2015}
    ss,centers,tags=cluster(base)
    assert len(tags)==68
    rows=[(str(int(y)),g,k,g+' / '+k,ds/n,pr/s,s,pr,ds,n,'Cluster '+str(1+tags[g,k]),step)
        for y,g,k,ds,s,pr,n in q for step in ['Center','Member']]
    write_model(hp,target,'Vintage:t|Region:t|Product:t|Unit:t|Discount:n|Ratio:n|Revenue:n|Profit:n|Discount sum:n|Transactions:i|Membership:t|Step:t',rows)

    return {'Cluster '+str(j+1):sorted(g+' / '+k for (g,k),cl in tags.items() if j==cl) for j in range(3)}

def render(e,info):
    e.add_group('Cohort','Unit',info,default_value='Not clustered')
    palette={'Cluster 1':'#d55672','Cluster 2':'#a6d49f','Cluster 3':'#fda36f'}
    def pooled(name):
        return '{ FIXED [Cohort],[Vintage] : SUM(IF [Step]=\'Member\' THEN ['+name+'] END) }'
    for ax,num,den,metric in [('X','Discount sum','Transactions','Discount'),('Y','Profit','Revenue','Ratio')]:
        e.add_calculated_field('Center '+ax,pooled(num)+'/'+pooled(den))
        e.add_calculated_field('Plot '+ax,"IF [Step]='Center' THEN [Center "+ax+"] ELSE ["+metric+"] END",default_format='p0%')
        e.add_calculated_field('Exact '+ax,'[Plot '+ax+']',default_format='n0.00000000')
    e.add_calculated_field('Point size',"IF [Step]='Center' THEN 20 ELSE 1 END")
    e.add_calculated_field('Zero','0')
    dimension(e,'Caption',"IF [Vintage]='2015' AND [Step]='Center' THEN [Cohort] ELSE '' END")
    dimension(e,'Header',"IF [Step]='Center' THEN [Cohort] ELSE [Product]+' | '+[Region]+' | '+[Cohort] END")
    def line(s,sz,h,align='1'):
        return dict(type='text',fixed_size=h,runs=[dict(text=s,font_size=sz,font_color='#383838',font_alignment=align)])
    kids=[line(' ',2,18),line('S  E  G  M  E  N  T  A  T  I  O  N     D  R  I  F  T     B  Y     Y  E  A  R',14,31)]
    notes='- Clusters created using 2015 data.\n- Visualization examines the consistency of clusters from year-to-year.\n- Large dots are for cluster.\n- Small dots are for sub-category/region combination.'
    kids.append(dict(type='container',direction='horizontal',fixed_size=79,children=[dict(type='text',text=' ',fixed_size=133),line(notes,10,567,'0')]))
    x,y,y2='MIN(Plot X)','MIN(Plot Y)','AVG(Plot Y)'
    for j,pair in enumerate([['2015','2016'],['2017','2018']]):
        n=' and '.join(pair)
        e.add_worksheet(n)
        e.configure_layered_chart(n,columns=['Vintage',x],rows=[y,y2],panes=[
            dict(axis=y,mark_type='Line',detail='Unit',path='Step',mark_style={'mark-color':'#555555','size':'0.054','mark-transparency':'57'}),
            dict(axis=y2,mark_type='Circle',detail='Header',color='Cohort',color_map=palette,size='MIN(Point size)',label='ATTR(Caption)',tooltip=['MIN(Exact X)','MIN(Exact Y)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false','has-stroke':'true','stroke-color':'#555555','size':'1'})],filters=[dict(column='Vintage',values=pair)])
        e.configure_custom_tooltip(n,[dict(text='')],pane_index=0)
        e.configure_custom_tooltip(n,[dict(field='Header',bold=True),dict(text='\n'),dict(text='Profit Ratio: '),dict(field=y2),dict(text='\n'),dict(text='Avg. Discount: '),dict(field=x)],pane_index=1)
        e.configure_custom_label(n,[dict(field='ATTR(Caption)',fontsize=9,bold=True,fontcolor='#474747')],pane_index=1)
        ref=e.add_reference_line(n,axis_field=y,value_field='MIN(Zero)',scope='per-pane',formula='average',label_type='none')
        e.configure_reference_line_style(n,ref.split("'")[1],{'fill-above':'#efebe8','fill-below':'#00000000','line-visibility':'on','stroke-color':'#777777','stroke-size':'1','line-pattern-only':'solid'})
        vertical=e.add_reference_line(n,axis_field=x,value_field='MIN(Zero)',scope='per-pane',formula='average',label_type='none')
        e.configure_reference_line_style(n,vertical.split("'")[1],{'line-visibility':'on','stroke-color':'#777777','stroke-size':'1','line-pattern-only':'solid','fill-above':'#00000000','fill-below':'#00000000'})
        enc=[{'scope':ax,'class':'0','min':lo,'max':hi,'range-type':'fixed','field':f} for ax,f,lo,hi in [('cols',x,-.01,.59),('rows',y,-.5 if not j else -.445,.535),('rows',y2,-.5 if not j else -.445,.535)]]
        enc[-1].update(fold='true',synchronized='true')
        pf=[dict(field=y2,scope='rows',attr='display',value='false'),dict(field=x,scope='cols',attr='title',value='Discount (Avg.)'),dict(field=y,scope='rows',attr='title',value='Profit Ratio')]
        if not j:pf.append(dict(field=x,scope='cols',attr='display',value='false'))
        clean(e,n,hide_gridlines=False,hide_zeroline=True,hide_borders=True,
           axis_style=dict(encodings=enc,per_field=pf),header_formats=[dict(field='Vintage',height='25')],
           label_formats=[dict(field='Vintage',text_align='center',font_size='10')],
           panes_style=[{},dict(datalabel_style={'text-align':'center','vertical-align':'top','font-size':'9'})])
        if j:kids.append(line(' ',1,8))
        kids.append(dict(type='container',direction='horizontal',fixed_size=296 if j==0 else 328,children=[line(' ',1,14),dict(type='worksheet',name=n,show_title=False,fit='entire'),line(' ',1,14)]))
    kids.append(dict(type='text',fixed_size=40,runs=[dict(text=s,font_size=9,font_color=c,font_alignment='1',bold=True) for s,c in [
        ('# W o r k o u t  W e d n e s d a y     ',palette['Cluster 1']),(' ||      ','#555555'),('W e e k  2 5      ',palette['Cluster 2']),(' ||     ','#555555'),('D e s i g n e d  b y:  L u k e  S t a n k e',palette['Cluster 3'])]]))
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',children=kids));e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
