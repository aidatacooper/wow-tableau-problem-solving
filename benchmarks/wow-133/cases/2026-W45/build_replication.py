"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
from datetime import date, timedelta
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


W,H,DASH = 1000,700,'Subscription trends'
INPUT=0
REQUIRED_PARAMS=["From","Through"]

def prepare(hp,db,target):
    a=Counter()
    for s,d,v in sql(db,'select * from @'):a[s,d.year,d.month,d.day]+=v
    states=sorted(set(k[0] for k in a));dates=[date(2026,1,1)+timedelta(days=i) for i in range(311)]
    info=states,list(map(str,dates));rows=[]
    rows=[(s,d,str(d),(d-dates[0]).days,str(y),a[s,y,d.month,d.day]) for s in states for d in dates for y in [2025,2026]]
    write_model(hp,target,'State:t|Day:d|Calendar:t|Day number:i|Period:t|Daily:i',rows)
    return info

def render(e,info):
    states,dates=info;choose(e,'From',dates);choose(e,'Through',dates,dates[-1])
    e.set_field_geographic_role('State','state');e.set_geocoding_context(country='United States')
    e.add_calculated_field('Begin idx','{ FIXED : MIN(IF [Calendar]=[Parameters].[From] THEN [Day number] END) }')
    e.add_calculated_field('End idx','{ FIXED : MAX(IF [Calendar]=[Parameters].[Through] THEN [Day number] END) }')
    e.add_calculated_field('Span','ABS([End idx]-[Begin idx])+1')
    e.add_calculated_field('Offset','[Day number]-MIN([Begin idx],[End idx])')
    dimension(e,'Grain',"IF [Span]<30 THEN 'Daily' ELSE 'Complete weeks' END")
    e.add_calculated_field('Bucket',"IF [Span]<30 THEN [Day] ELSE DATEADD('day',-INT([Offset])%7,[Day]) END",'date','dimension')
    e.add_calculated_field('Current',"IF [Period]='2026' THEN [Daily] ELSE 0 END")
    e.add_calculated_field('Prior',"IF [Period]='2025' THEN [Daily] ELSE 0 END")
    e.add_calculated_field('Delta','ROUND(SUM([Current])/SUM([Prior])-1,3)')
    e.set_field_format('Delta','p0.0%')
    f=keep(e,'Date range','([Calendar]>=[Parameters].[From] AND [Calendar]<=[Parameters].[Through]) OR ([Calendar]<=[Parameters].[From] AND [Calendar]>=[Parameters].[Through])')
    g=keep(e,'Complete','[Offset]>=0 AND [Offset]<[Span] AND ([Span]<30 OR [Offset]<INT([Span]/7)*7)')
    e.add_calculated_field('Share', "SUM([Current])/MIN({ FIXED : SUM(IF [Offset]>=0 AND [Offset]<[Span] THEN [Current] END) })")
    e.set_field_format('Share','p0.0%')
    dimension(e,'Last label',"IF [Offset]=(IF [Span]<30 THEN [Span]-1 ELSE INT([Span]/7)*7-1 END) THEN [Period] ELSE '' END")
    chart(e,'Trend','Line',['EXACTDATE(Bucket)'],['SUM(Daily)'],color='Period',label='ATTR(Period)',color_map={'2026':'#156A96','2025':'#E38C31'},filters=g)
    clean(e,'Trend',hide_gridlines=True,pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'true','mark-labels-mode':'line-ends'})
    n=chart(e,'Subscriptions','Map',geographic_field='State',filters=f,map_layers=[dict(name='Change',mark_type='Multipolygon',color='AGG(Delta)',tooltip=['ATTR(Grain)','SUM(Prior)','SUM(Current)','AGG(Delta)']),dict(name='Volume',mark_type='Circle',size='SUM(Current)',mark_color='#161616',mark_size_value='1.2',tooltip=['ATTR(Grain)','SUM(Current)','AGG(Share)'])])
    for pane in (1,2):
        e.configure_custom_tooltip(n,[dict(field='State',bold=True),dict(text='\nCY: '),dict(field='SUM(Current)')]+([dict(text=' | PY: '),dict(field='SUM(Prior)')] if pane==1 else [])+[dict(text='  |  YoY change: ' if pane==1 else '  |  % of Total: '),dict(field='AGG(Delta)' if pane==1 else 'AGG(Share)',bold=True),dict(text='  /  '),dict(field='ATTR(Grain)'),dict(text='   ·   2026 vs 2025'),dict(sheet=dict(name='Trend',filter_fields=['State'],maxwidth=510,maxheight=250))],pane_index=pane)
    clean(e,n,map_style={'map_style':'dark','washout':0})
    assemble(e,[text('#WOW2026 WEEK 45: WHAT IS THE YEAR-OVER-YEAR TREND?',0,0,549,78,13,'#FFFFFF',bold=True,style={'background-color':'#333333','padding-top':'16'}),
        box('color',549,3,175,71,worksheet=n,field='AGG(Delta)',pane_index=1,show_title=True,caption='% Change YoY'),
        control('From',726,8,130),control('Through',859,8,137),view(n,0,78,1000,587),
        text('Circle size shows current subscriptions. Hover for the change by state and the two-year trend.',0,665,1000,35,10,'#F4F4F4',style={'background-color':'#333333'})])
if __name__=='__main__':build()
