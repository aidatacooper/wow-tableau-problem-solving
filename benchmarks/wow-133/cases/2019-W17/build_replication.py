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

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



W, H, DASH = 1100, 400, 'Monthly report'


def month(m):
    return f'{m//12}-{m%12+1:02d}'


def model(hp, db, target):
    # End boundaries are always calendar months. The extract stops one day before
    # the end of December 2018, so the final available month is November.
    amount=defaultdict(float);cons=defaultdict(float);last=date.min
    for d,g,seg,s in query(db,'"Order Date","Category","Segment","Sales"'):
        last=max(last,date(d.year,d.month,d.day));m=d.year*12+d.month-1
        amount[m]+=s
        if seg=='Consumer':
            cons[g,m]+=s;cons['Overall',m]+=s
    next_day=last+timedelta(days=1)
    cutoff=next_day.year*12+next_day.month-1
    start=min(amount)
    records=[]
    groups=['Overall','Furniture','Office Supplies','Technology']
    names='January February March April May June July August September October November December'.split()
    def fmt(value,horizon):
        if value is None:return '—'
        return f'{value:.0%}' if horizon==0 else f'{value:,.0f}'.replace('-0','0')
    for end in range(start,cutoff):
        for g in groups:
            # Historical publication uses a category's cumulative consumer sales
            # as the denominator for the two changes. Keep this available as a
            # separate option from differences in the displayed percentage.
            cumulative=sum(cons[g,m] for m in range(start,end+1))
            for m in range(max(start,end-11),end+1):
                share=cons[g,m]/amount[m]
                for order,(horizon,tag) in enumerate([(0,'% Consumer'),(1,'├  MoM (bps)'),(12,'└  YoY (bps)')]):
                    k=m-horizon
                    a=b=None
                    if horizon==0:a=b=share
                    elif k>=start:
                        a=(share-cons[g,k]/amount[k])*10000
                        b=(cons[g,m]-cons[g,k])*10000/cumulative
                    name=names[m%12];year=str(m//12)
                    caption=year+(' ' if len(name)<=5 else '\n')+name
                    records.append((date(end//12,end%12+1,1),g,month(m),caption,tag,3-order,a,b,fmt(a,horizon),fmt(b,horizon)))
    packed(hp,target,'Closing:d|Group|Month|Month name|Measure|Priority:i|Change:n|Published:n|Calculated|Original',records)


def render(e):
    end='Through'
    e.add_parameter(end,datatype='date',domain_type='range',min_value='#2015-01-03#',max_value='#2018-12-30#',
                    default_value='#2018-07-03#',period_type='day',granularity='1')
    param(e,'Basis points','Monthly share',['Monthly share','Published chart'])
    dim(e,'Figure',"IF [Parameters].[Basis points]='Monthly share' THEN [Calculated] ELSE [Original] END")
    filters=kept(e,"[Closing]=DATEADD('month',-1,DATETRUNC('month',DATEADD('day',1,[Parameters].[Through])))")
    dark='#515151';teal='#009999';paper='#faf4e8'
    def layout(n,color,fields):
        style(e,n,background_color=color,hide_band_color=True,hide_axes=True,hide_zeroline=True,hide_table_dividers=True,
              hide_borders=True,label_formats=[dict(field=k,display='false')for k in fields],
              pane_cell_style={'text-align':'right','vertical-align':'bottom' if n=='Complete months' else 'center','font-size':'9','color':dark})
    def rect(x,y,w,h,c):
        return zone('empty',x,y,w,h,style={'background-color':c})
    def line(t,sz,color=dark,bold=False):
        return dict(text=t,font_alignment='1',font_color=color,font_name='Tableau Bold' if bold else 'Tableau Book',font_size=sz,bold=bold)
    def note(t,x,y,w,h):
        return zone('text',x,y,w,h,runs=[dict(line(t,9),font_alignment='0')])
    zones=[rect(0,0,W,H,'#ffffff'),zone('text',10,9,1080,42,runs=[
        line('WEEK 17: ',14,teal,True),line('CAN YOU BUILD AN AUTOMATED MONTHLY REPORT?',14,teal)]),
        zone('paramctrl',316,56,468,29,parameter=end,mode='slider',show_title=False),
        rect(12,99,1076,40,teal),rect(12,139,1076,55,paper)]
    head='Complete months'
    chart(e,head,'Text',columns=['Month'],label='Month name',filters=filters)
    layout(head,teal,['Month'])
    e.configure_custom_label(head,[dict(field='Month name',fontcolor='#ffffff',fontsize=9,bold=True,fontname='Tableau Bold')])
    e.configure_custom_tooltip(head,[dict(field='Month name')],show_buttons=False)
    zones.append(sheet(head,193,99,895,40))
    for j,n in enumerate(('Overall','Furniture','Office Supplies','Technology')):
        y=140+54*j
        subset=filters+[dict(column='Group',values=[n])]
        chart(e,n,'Text',columns=['Month'],rows=['Measure'],label='Figure',tooltip=['Month name','Group'],
              sort_field='Measure',sort_descending='MAX(Priority)',filters=subset)
        layout(n,paper if not j else '#ffffff',['Month','Measure'])
        e.configure_custom_label(n,[dict(field='Figure',fontcolor=dark,fontsize=9,bold=not j)])
        e.configure_custom_tooltip(n,[dict(field='Group',bold=True),dict(text=' • '),dict(field='Month'),
              dict(text='\n'),dict(field='Measure'),dict(text=':  '),dict(field='Figure',bold=True)],show_buttons=False)
        zones.append(sheet(n,193,y+int(j>0),895,54-int(j>0)))
        if n=='Office Supplies':
            zones.extend([note('Office',18,y,76,18),note('Supplies',18,y+18,78,18)])
        else:zones.append(note(n,18,y,80,18))
        for inner,s in enumerate(['% Consumer','├  MoM (bps)','└  YoY (bps)']):
            zones.append(note(s,98+9*int(bool(inner)),y+inner*18,94-10*int(bool(inner)),18))
    for y in (194,248,302,356):zones.append(rect(12,y,1076,1,'#b7b7b7'))
    zones.append(zone('text',12,361,1076,34,runs=[
        line('SOLUTION BY: ',11,'#111111',True),line('LUKE STANKE',11),line('     ╠══    ',10,teal),
        line('#WORKOUTWEDNESDAY2019',11,'#111111',True),line('    ══╣    ',10,teal),
        line('CHALLENGE BY: ',11,'#111111',True),line('LUKE STANKE',11)]))
    dashboard(e,zones)

if __name__ == "__main__":
    build()
