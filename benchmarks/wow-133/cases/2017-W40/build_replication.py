"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


def params(e, choices):
    for name, options in choices.items():
        e.add_parameter(name, datatype='string', default_value=options[0],
                        domain_type='list', allowed_values=options)


def dim(e, name, expr):
    e.add_calculated_field(name, expr, datatype='string', role='dimension')


def ctrl(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def sql(db, query):
    return db.execute_list_query(query.replace('@', '"Extract"."Extract"'))


def table(hp, target, fields, records):
    extract(hp, target, [v.rsplit(':', 1) for v in fields.split('|')], records)


def present(e, name, heading, caption, controls=(), top=92):
    dashboard(e, [text(heading, 18, 8, W-32, 42, 19),
                  text(caption, 20, 53, W-36, 32, 11, '#4a6378'),
                  *controls, sheet(name, 12, top, W-24, H-top-12)])

W,H,DASH=600,900,'Margins and trends'
MODES=['Same Day','Standard Class','Second Class','First Class']
PALETTE={'Deep loss':'#BA4B26','Loss':'#ED9846','Near zero':'#F2E5C8','Low':'#C3DCEE','Medium':'#83B9D9','High':'#548CB9','Top':'#285D8D'}

def model(hp,db,target):
    data=sql(db,'''select "Sub-Category","Ship Mode",sum("Profit"),sum("Sales") from @ group by 1,2''')
    margins={(sub,mode):p/s for sub,mode,p,s in data}
    subs=sorted({s for s,m in margins})
    ratios={m:sum(p for s,r,p,v in data if r==m)/sum(v for s,r,p,v in data if r==m) for m in MODES}
    rows=[]
    for first in MODES:
        modes=sorted(MODES,key=lambda m:(m!=first,-ratios[m]))
        for direction in ['Ascending','Descending']:
            order=sorted(subs,key=lambda s:margins[s,first],reverse=direction=='Descending')
            for j,sub in enumerate(order):
                for c,mode in enumerate(modes):
                    r=margins[sub,mode]
                    band=list(PALETTE)[sum(r>=v for v in [-.1,-.03,.03,.10,.16,.22])]
                    rows.append([first,direction,sub,mode,f'{j+1:02d}  {sub}',str(c+1)+'  '+mode,r,band,order[0],None,None,margins[sub,first]])
    for s,m,d,p,v in sql(db,'''select "Sub-Category","Ship Mode",date_trunc('month',"Order Date")::date,sum("Profit"),sum("Sales") from @ group by 1,2,3'''):
        if not v:continue
        for mode in MODES:
            for direction in ['Ascending','Descending']:
                top=sorted(subs,key=lambda x:margins[x,mode],reverse=direction=='Descending')[0]
                rows.append([None,direction,s,m,None,mode,None,None,top,date(d.year,d.month,1),p/v,None])
    table(hp,target,'Choice:s|Direction:s|Product:s|Ship mode:s|Product row:s|Column name:s|Ratio:n|Band:s|Leading:s|Period:d|Rate:n|Criterion:n',rows)

def render(e):
    sel='Select Ship Mode to display in first column'
    which='Sort rows...'
    e.add_parameter(sel,datatype='string',default_value='Same Day',domain_type='list',allowed_values=sorted(MODES))
    e.add_parameter(which,datatype='string',default_value='Ascending by profit ratio',domain_type='list',allowed_values=['Ascending by profit ratio','Descending by profit ratio'])
    e.add_parameter('Focus',datatype='string',default_value='First row',domain_type='any')
    dim(e,'Direction selected',f"SPLIT([Parameters].[{which}],' ',1)")
    dim(e,'Grid',f"IF [Choice]=[Parameters].[{sel}] AND [Direction]=[Direction selected] THEN 'In' ELSE 'Out' END")
    n='Margins'
    e.set_field_format('Ratio','p0.0%')
    e.add_worksheet(n)
    e.add_calculated_field('Row order','-INT(LEFT([Product row],2))')
    e.add_calculated_field('Profit Ratio','AVG([Ratio])',default_format='p0.0%')
    e.add_calculated_field('Sort Sub Categories','[Criterion]',default_format='p0.0%')
    e.add_calculated_field('Fill','1.0')
    c='Profit Ratio'
    e.configure_chart(n,mark_type='Bar',columns=['Column name','Ship mode','AVG(Fill)'],rows=['Product'],label=c,sort_descending='MIN(Row order)',sort_field='Product',
                      color=c,tooltip=['AVG(Sort Sub Categories)'],filters=[dict(column='Grid',values=['In'])])
    e.configure_worksheet_style(n,hide_row_field_labels=True,hide_col_field_labels=True,hide_table_dividers=True,hide_sort_controls=True,
        axis_style={'encodings':[{'field':'AVG(Fill)','scope':'cols','field-type':'quantitative','type':'space','attr':'space','class':'0','min':0.0,'max':1.0,'range-type':'fixed'}]},hide_axes=True,hide_gridlines=True,hide_zeroline=True,pane_mark_style={'size':'2.2','mark-labels-show':'true','has-stroke':'false'},pane_datalabel_style={'text-align':'right','font-size':'10'},
        header_formats=[dict(field='Product',attr='width',value='100'),dict(field='Ship mode',attr='height',value='40')],
        label_formats=[dict(field='Column name',attr='display',value='false'),dict(field='Product',attr='text-align',value='left')])
    def describe(names):
        runs=[]
        for label,field in names:
            runs+=[dict(text=('' if not runs else '\n')+label+':\t',fontcolor='#777777'),dict(field=field,bold=True)]
        return runs
    e.configure_custom_tooltip(n,describe([('Ship Mode','Ship mode'),('Sub-Category','Product'),('Profit Ratio',c),('Sort Sub Categories','AVG(Sort Sub Categories)')]))
    dim(e,'Show trend',f"""IF [Column name]=[Parameters].[{sel}] AND [Direction]=[Direction selected] AND
        [Product]=(IF [Parameters].[Focus]='First row' THEN [Leading] ELSE [Parameters].[Focus] END)
        THEN 'In' ELSE 'Out' END""")
    dim(e,'Highlight',f"IF [Ship mode]=[Parameters].[{sel}] THEN 'Selected' ELSE 'Other' END")
    dim(e,'When',"""DATENAME('month',[Period])+' '+STR(YEAR([Period]))""")
    e.set_field_format('Rate','p0.0%')
    e.add_worksheet('History')
    x,y='EXACTDATE(Period)','AVG(Rate)'
    keep=[dict(column='Show trend',values=['In'])]
    e.configure_chart('History',mark_type='Line',rows=[y],columns=[x],color='Highlight',
        color_map={'Selected':'#E15759','Other':'#BAB0AC'},detail='Ship mode',tooltip=['ATTR(Product)','ATTR(When)'],filters=keep)
    e.configure_worksheet_style('History',hide_table_dividers=True,hide_sort_controls=True,pane_mark_style={'size':'1.02','mark-markers-mode':'none'},
        axis_style={'per_field':[dict(field=x,scope='cols',attr='title',value='Order Date'),dict(field=y,scope='rows',attr='title',value='Profit Ratio')]})
    e.configure_custom_tooltip('History',[dict(text='In '),dict(field='ATTR(When)',bold=True),dict(text=', '),dict(field='ATTR(Product)',bold=True),dict(text=' profit ratio for '),dict(field='Ship mode',bold=True),dict(text=' was '),dict(field=y,bold=True)])
    e.add_worksheet('Selected group')
    e.configure_chart('Selected group',mark_type='Text',label='Product',filters=keep)
    e.configure_custom_label('Selected group',[dict(field='Product',fontsize='15',fontname='Tableau Light'),dict(text=' profit ratio over time',fontsize='15',fontname='Tableau Light')])
    e.configure_worksheet_style('Selected group',hide_table_dividers=True,pane_datalabel_style={'text-align':'left','font-size':'15'})
    e.configure_custom_tooltip('Selected group',[dict(field='Product'),dict(text=' profit ratio over time')])
    def title(t,x,y,w,h,size=9):
        return zone('text',x,y,w,h,runs=[dict(text=t,font_alignment='0',font_color='#333333',font_name='Tableau Light' if size>12 else 'Tableau Book',font_size=size)])
    zones=[text(' ',0,0,W,H,1),title('All Sorts',4,3,575,43,18),
        zone('paramctrl',7,49,581,47,parameter=sel,mode='compact'),
        title('Sort rows...',4,102,80,39),zone('paramctrl',80,107,508,37,parameter=which,mode='compact',show_title=False),
        title('Ship Mode',314,148,200,36),
        sheet(n,8,177,580,452),title('Sub-Category',9,178,100,39),zone('color',8,632,580,37,field=c,worksheet=n,show_title=True),
        sheet('Selected group',14,674,574,39),sheet('History',12,717,576,171)]
    dashboard(e,zones)
    e.add_dashboard_action(DASH,'parameter',source_sheet=n,source_field='Product',target_parameter='Focus',caption='View monthly trend',clear_behavior='set-value',clear_value='s:LROOT:First row')


if __name__ == '__main__':
    build()
