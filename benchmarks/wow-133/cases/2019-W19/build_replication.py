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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH=850,700,'state sales'
INPUT=0
REQUIRED_PARAMS=["State"]

def prepare(hp,db,target):
    rows=sql(db,'select "State","Sales","Segment" from @')
    write_model(hp,target,'Market:t|Sales:n|Segment:t',rows)
    return sorted({s for s,v,g in rows})

def render(e,info):
    choose(e,'State',info,'Pennsylvania')
    e.set_field_format('Sales','c£#,##0')
    dimension(e,'Focus',"[Market]=[Parameters].[State]")
    dimension(e,'Tone',"IF [Focus] THEN 'Selected' ELSE 'Other' END")
    e.add_calculated_field('Rank number',"RANK(SUM([Sales]),'desc')",table_calc='Table')
    e.add_calculated_field('Distance',"RANK(SUM([Sales]),'desc')-WINDOW_MAX(IF MAX(INT([Focus]))=1 THEN RANK(SUM([Sales]),'desc') END)",table_calc='Table')
    e.add_calculated_field('Nearby',"IF ABS([Distance])<=2 THEN SUM([Sales]) END",table_calc='Table',default_format='c£#,##0')
    e.add_calculated_field('Row position',"IF ABS([Distance])<=2 THEN 3-[Distance] END",table_calc='Table')
    e.add_calculated_field('Base','IF ABS([Distance])<=2 THEN 0.0 END',table_calc='Table')
    def order(*names):
        spec=dict(ordering_type='Field',ordering_field='Market')
        return {k:[spec]+([dict(spec,field='Distance')] if k!='Rank number' else []) for k in names}
    n='Sales by State'
    colors={'Selected':'#229BD7','Other':'#333333'}
    chart(e,n,'Text',y=['Market'],label='SUM(Sales)',label_extra=['Rank number'],sort_field='Market',sort_descending='SUM(Sales)',table_calc_overrides=order('Rank number'))
    e.configure_custom_label(n,[dict(field='Rank number',bold=True,fontcolor='#253342'),dict(text='  |  '),dict(field='SUM(Sales)',fontcolor='#253342')])
    clean(e,n,pane_cell_style={'font-size':'10','color':'#313131'})
    e.configure_custom_tooltip(n,[dict(field='Market',bold=True),dict(text='  |  Rank  '),dict(field='Rank number'),dict(text='  |  '),dict(field='SUM(Sales)')])
    zones=[text('SALES BY STATE ANALYSIS',12,3,535,53,21),control('State',603,5,223),text('CLICK A STATE ON THE LEFT TO COMPARE ITS RANK IN EACH SEGMENT',8,55,680,32,10),text('Sales by State',11,86,269,36,13),view(n,9,124,300,483,fit='width')]
    for idx,g in enumerate(['Consumer','Corporate','Home Office']):
        chart(e,g,'Bar',['SUM(Sales)'],['Market'],color='ATTR(Tone)',color_map={'Selected':'#80CDF6','Other':'#EBEBEB'},label='SUM(Sales)',label_extra=['Rank number'],sort_field='Market',sort_descending='SUM(Sales)',table_calc_overrides=order('Nearby','Rank number'),filters=[dict(column='Segment',values=[g]),dict(column='Nearby',type='quantitative',min='0')])
        e.configure_custom_label(g,[dict(field='Rank number',fontsize=9),dict(text='  |  '),dict(field='SUM(Sales)',fontsize=9,bold=True)])
        e.configure_custom_tooltip(g,[dict(field='Market',bold=True),dict(text='  |  '+g+'  |  Rank  '),dict(field='Rank number'),dict(text='  |  '),dict(field='SUM(Sales)')])
        clean(e,g,hide_axes=True,hide_gridlines=True,pane_mark_style={'size':'0.74','mark-labels-show':'true','mark-labels-cull':'false'})
        zones.extend([text('States with Similar '+g+' Sales',326,85+idx*175,504,33,13),view(g,325,119+idx*175,505,135)])
    assemble(e,zones+[text('Similar sales means up to two states directly above and below the selected state in each ranking.',9,623,825,49,11)])
    route(e,n,'Market','State')
if __name__=='__main__':build()
