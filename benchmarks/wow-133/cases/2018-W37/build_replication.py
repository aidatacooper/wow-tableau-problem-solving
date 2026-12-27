"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
from hashlib import sha256
from math import log10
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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=900,620,'expense'
INPUT=0
REQUIRED_PARAMS=["Fall label"]
ACTION_ONLY=REQUIRED_PARAMS

def choose(e, name, values, default=None):
    values = list(values)
    e.add_parameter(name, datatype='string', domain_type='list',
                    default_value=default if default is not None else values[0], allowed_values=values)


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


def keep(e, name, expression):
    dimension(e, name, "IF " + expression + " THEN 'Keep' ELSE 'Skip' END")
    return [dict(column=name, values=['Keep'])]


def prepare(hp,db,target):
    data=sql(db,'select * from @')
    rows=[]
    for g,v,t,k in data:
        d=t.to_date() if t else None
        day=f'{d.month}/{d.day}/{d.year}' if d else ''
        rows.append((g,d,k,float(v),day,(d.isoformat() if d else 'Unknown')+' | '+k))
    write_model(hp,target,'Funding:t|Payment date:d|Source:t|Amount:n|Day:t|Payment:t',rows)
    return len(rows)

def render(e,info):
    bg='#F9F8F7'
    e.set_field_format('Amount','n"$"#,##0;-"$"#,##0')
    choose(e,'Fall label',['October','September'])
    e.add_calculated_field('Dated month',"IFNULL([Payment date],DATEADD('month',3,{MAX([Payment date])}))",datatype='date',role='dimension')
    e.add_calculated_field('Offset',"DATEDIFF('month',{MIN([Payment date])},[Dated month])",datatype='integer')
    dimension(e,'Month',"STR(YEAR([Dated month]))+'-'+RIGHT('0'+STR(MONTH([Dated month])),2)")
    e.add_calculated_field('Size','IF SUM([Amount]) < 1000 THEN 1 ELSEIF SUM([Amount]) < 10000 THEN 4 ELSEIF SUM([Amount]) < 100000 THEN 9 ELSEIF SUM([Amount]) < 1000000 THEN 16 ELSE 25 END')
    e.add_calculated_field('Stack','-RUNNING_SUM(SQRT([Size])+0.01)+0.01+SQRT([Size])/2.0')
    n='Spending';e.add_worksheet(n)
    p={'Donald J. Trump for President, Inc.':'#F7C480','Other':'#76B7B2','Taxpayers':'#555555'}
    x,y='MIN(Offset)','Stack'
    e.configure_layered_chart(n,columns=[x],rows=[y],panes=[dict(mark_type='Square',detail='Payment',detail_extra=['Month'],size='Size',color='Funding',color_map=p,tooltip=['SUM(Amount)','Day','Source'],mark_style={'mark-transparency':'255','size':'0.85','has-stroke':'false'})],table_calc_overrides={'Stack':[dict(ordering_type='Field',order=['Funding','Payment'])]})
    def axis(k,s,l,u):return {'field':k,'scope':s,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':l,'max':u}
    layout=dict(background_color=bg,hide_gridlines=True,hide_axes=True,hide_zeroline=True,hide_borders=True,hide_band_color=True)
    clean(e,n,axis_style={'encodings':[axis(x,'cols',-2,42),axis(y,'rows',-70,1)]},
        size_style=dict(field='Size',type='rangesize',min=0,max=25,min_size=0,max_size=.595),**layout)
    def tip(s=None,f=None,fs=10,c='#203044',b=False):
        return dict(**({'text':s} if s is not None else {'field':f}),fontcolor=c,fontsize=fs,bold=b,fontalignment='1')
    nl=tip('\n')
    e.configure_custom_tooltip(n,[tip(' '),nl,tip(f='ATTR(Day)',c='#858585'),nl,nl,tip(f='ATTR(Source)'),tip(' spent'),nl,nl,tip(f='SUM(Amount)',fs=14,b=True),nl,tip(' ')],show_buttons=False)
    dimension(e,'Period label',"""IF ISNULL([Payment date]) THEN 'Unknown'
        ELSEIF [Offset]=0 OR MONTH([Dated month])=1 THEN STR(YEAR([Dated month]))
        ELSEIF MONTH([Dated month])=4 THEN 'APR'
        ELSEIF MONTH([Dated month])=7 THEN 'JUL'
        ELSEIF MONTH([Dated month])=10 AND [Parameters].[Fall label]='October' THEN 'OCT'
        ELSEIF MONTH([Dated month])=9 AND [Parameters].[Fall label]='September' THEN 'SEP'
        ELSE '' END""")
    k='Calendar';e.add_worksheet(k)
    e.configure_chart(k,'Text',columns=[x],label='Period label',detail='Month')
    e.configure_custom_label(k,[dict(field='Period label',fontsize=9,bold=True,fontcolor='#353535')])
    clean(e,k,**layout,axis_style={'encodings':[axis(x,'cols',-2,42)]},
        pane_cell_style={'text-align':'center','vertical-align':'center'},pane_mark_style={'mark-labels-cull':'false','has-halo':'false'},disable_tooltip=True)
    def run(t,size,col='#243446',align='1',font='Verdana',**kw):
        return dict(text=t,font_size=size,font_color=col,font_name=font,font_alignment=align,**kw)
    def note(t,x,y,w,h,size=9,col='#243446',**args):
        return box('text',x,y,w,h,runs=[run(t,size,col,**args)],style={'background-color':bg})
    def line(x,y,w,h,c):
        return box('text',x,y,w,h,text=' ',font_size=1,style={'background-color':c})
    link='https://projects.propublica.org/paying-the-president/'
    z=[note(' ',0,0,W,H,1),note('Workout Wednesday #37: Rebuilding Paying the President',4,18,892,58,21,font='Georgia',bold=True),
        note('Originally by Derek Kravitz and Derek Willis, ProPublica, and Paul Cronan, Mark Schifferli and Charlie Smart, Fathom Information Design',13,81,874,32,8,italic=True),
        note('Remade in Tableau for Workout Wednesday.',130,125,640,33,8,italic=True),
        box('text',16,168,868,30,runs=[run('See the original: ',8,italic=True),run(link,8,'#0084bb',italic=True,hyperlink=link)]),
        view(k,14,268,867,20),view(n,14,287,867,322)]
    for t,x,y,w,h,y2 in [('Trump\nannounces\ncandidacy',92,222,77,44,263),('Trump gets\nnomination',305,230,75,36,259),('Election',438,238,54,22,255),('Inauguration',486,236,77,21,253)]:
        z.append(note(t,x,y,w,h,8,'#818181',align='0',font='Arial'))
        z.append(note('▼',x-1,y2,13,14,8,'#818181',font='Arial'))
    z.extend([line(809,285,2,42,'#232323'),line(538,530,1,11,'#777777'),line(800,530,1,11,'#777777'),line(538,540,263,1,'#777777'),
        note('Federal taxpayer data is incomplete\nbecause agencies are fighting disclosure.\nPropublica will add more as it comes in.',541,543,258,49,7,'#757575',font='Arial'),
        note('# W o r k o u t W e d n e s d a y       |       W e e k  3 7',212,609,476,11,8,font='Georgia')])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='floating',style={'background-color':bg},children=z))
    e.set_active_dashboard(DASH)

if __name__=='__main__':build()
